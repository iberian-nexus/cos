#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diagnostico.py — de "algo falla" a "haz esto". 29/09/2026.

Problema que resuelve: el Tablero decia "Etapa(s) en error: dives: 1 job(s) sin
procesar..." y nada mas. Benjamin no sabia que hacer, y el Scan repetia el mismo
error con otras palabras. Este modulo:

  1. Lee los fallos del rail (pipeline_status.json) y los MEMORIZA: una etapa que
     corre una vez al dia (timebox) falla a las 19:02 y a las 19:32 ya sale "ok"
     porque "todavia no es la ventana". Sin memoria el fallo desaparecia solo.
  2. Pasa cada error por un catalogo de recetas. Cada receta devuelve pasos
     concretos, comandos listos para pegar en la Terminal y un texto listo para
     pegar en un chat con Claude.
  3. Escribe 3_Sistema/REPARAR.md (D9) (propietario: este modulo; se reescribe en
     cada pasada, no se edita a mano) y devuelve una linea corta por problema
     para el Tablero.

Arregla solo lo reversible y propio del CoS: un job que lleva >72 h fallando se
aparca en jobs/_bloqueados/ (se devuelve con un mv). Nada mas se toca solo:
mover ficheros entre Drives o reautorizar cuentas son decisiones de Benjamin.
"""
import os, re, sys, json, glob, datetime, shutil

from config import AICOS_ROOT, SCRIPTS_DIR, load_config, log


def _handoff_vigente():
    """30/10/2026 (Benjamin): el Handoff se cita por patron, nunca por version fija
    (antes apuntaba al v7 con el v12 vigente). La version mas alta fuera de archiv/.
    12/12/2026: la Arquitectura sustituye al Handoff; si existe, se cita ella.
    Copia previa: 9_Archivo/scripts__archiv/diagnostico_261212_ANTES_arquitectura.py"""
    if os.path.isfile(os.path.join(AICOS_ROOT, "3_Sistema", "COS_Arquitectura.md")):
        return "COS_Arquitectura.md"
    fs = glob.glob(os.path.join(AICOS_ROOT, "3_Sistema", "*_CoS_Handoff_v*.md"))  # D9
    def num(f):
        m = re.search(r"_v(\d+)\.md$", f)
        return int(m.group(1)) if m else -1
    return os.path.basename(max(fs, key=num)) if fs else "el *_CoS_Handoff_v*.md vigente"

G = os.path.join(AICOS_ROOT, "00_Global")
STATUS = os.path.join(G, "pipeline_status.json")
ESTADO = os.path.join(G, "diagnostico_estado.json")
INFORME = os.path.join(AICOS_ROOT, "3_Sistema", "REPARAR.md")  # D9
IDX = os.path.join(G, "drive_files_index.json")
JOBS = os.path.join(SCRIPTS_DIR, "jobs")
BLOQ = os.path.join(JOBS, "_bloqueados")
PY = "~/.aicos/venv/bin/python"
HORAS_APARCAR = 72
DIAS_OLVIDO = 3          # un fallo que no se repite en 3 dias se da por pasado

# Donde vive cada tipo de fichero de partida por workspace. Solo se usa para
# PROPONER el destino en el comando; nunca se mueve nada solo (S7).
PLANTILLAS = {
    "eph": "08_MARKETING & PROOF/Decks & One-Pagers/00_Plantillas",
}


def _q(p):
    return '"%s"' % str(p).replace('"', '\\"')


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defecto


def _es_salto(det):
    """ok=True pero sin haber hecho nada ("todavia no es la ventana")."""
    if isinstance(det, dict):
        m = str(det.get("motivo") or "").lower()
        return bool(m) and any(k in m for k in ("todavia no", "todavía no", "desactivad", "no toca", "fuera de"))
    return False


class LineaDiag(str):
    """Una linea del Tablero que ademas lleva el enlace de la accion (si lo hay).
    Hereda de str para que todo el codigo que trata avisos como texto siga igual."""
    def __new__(cls, txt, url=None):
        o = str.__new__(cls, txt); o.url = url; return o


# ------------------------------------------------------------------ recetas
def _receta_falta_fichero(comp, err, cfg):
    m = re.search(r"(\S+\.json): no encuentro '(.+?)' bajo el Drive de (\w+)", err)
    if not m:
        return None
    job, fichero, ws = m.group(1), m.group(2), m.group(3).lower()
    raiz = ((cfg.get("deliver_map") or {}).get(ws) or {}).get("root") or "?"
    idx = _leer(IDX, {})
    fuera = idx.get(fichero.lower())
    destino = os.path.join(raiz, PLANTILLAS[ws]) if ws in PLANTILLAS else None
    checks = ["busqué '%s' en todo el Drive de %s: no está" % (fichero, ws.upper())]
    if fuera and not str(fuera).startswith(raiz) and not os.path.exists(str(fuera)):
        return {"titulo": "Build parado: falta el fichero de partida (quizá ya resuelto)",
                "linea": "%s ya no está donde decía el índice; si lo acabas de mover, la próxima pasada lo confirma" % fichero,
                "pasos": ["El índice de Drive lo situaba en %s, pero ahí ya no está." % fuera,
                          "Si lo moviste al Drive de %s, no hagas nada: en ≤30 min el build lo encuentra y esta línea desaparece." % ws.upper(),
                          "Si en 1 h sigue aquí, dime dónde lo pusiste."],
                "comandos": [], "checks": checks, "leer": ["scripts/jobs/%s" % job], "job": job}
    if fuera and not str(fuera).startswith(raiz):
        checks.append("el índice de Drive lo tiene en: %s" % fuera)
        pasos = ["El fichero existe, pero fuera del Drive de %s (S4 impide usarlo desde ahí)." % ws.upper(),
                 "Muévelo a la carpeta de %s donde deba vivir%s." % (
                     ws.upper(), " — para plantillas: %s" % PLANTILLAS[ws] if ws in PLANTILLAS else ""),
                 "No hace falta tocar el job: en la siguiente pasada (≤30 min) lo encuentra y construye."]
        cmds = ["mv %s %s/" % (_q(fuera), _q(destino))] if destino else []
        linea = "falta %s en el Drive %s; está en %s → muévelo%s" % (
            fichero, ws.upper(), os.path.dirname(str(fuera)).split("/")[-1] or "?",
            " a %s" % PLANTILLAS[ws].split("/")[-1] if ws in PLANTILLAS else "")
    else:
        checks.append("tampoco está en el índice de ningún otro Drive")
        pasos = ["'%s' no existe en ningún Drive indexado: o el job lo nombra mal, o el fichero se borró." % fichero,
                 "Si sabes dónde está: muévelo al Drive de %s (o dime la ruta en un chat)." % ws.upper(),
                 "Si el job ya no hace falta: apárcalo con el comando de abajo."]
        cmds = ["mv %s %s/" % (_q(os.path.join(JOBS, job)), _q(BLOQ))]
        linea = "el job %s pide %s y no existe en ningún Drive → dime dónde está o apárcalo" % (job[:40], fichero)
    return {"titulo": "Build parado: falta el fichero de partida", "linea": linea,
            "pasos": pasos, "comandos": cmds, "checks": checks,
            "leer": ["scripts/jobs/%s" % job, "scripts/build_deliverable.py (_localizar_origen)"],
            "job": job}


def _receta_ambiguo(comp, err, cfg):
    m = re.search(r"(\S+\.json):.*?'(.+?)' es ambiguo, (\d+) coincidencias: (.+?)\. Da la ruta", err)
    if not m:
        return None
    job, fichero, n, hits = m.groups()
    return {"titulo": "Build parado: fichero de partida duplicado",
            "linea": "%s existe %s veces → deja una sola copia o pon la ruta completa en el job" % (fichero, n),
            "pasos": ["Hay %s copias de '%s': %s" % (n, fichero, hits),
                      "Opción A: mueve las copias sobrantes a archiv/ en su carpeta.",
                      "Opción B: en scripts/jobs/%s cambia el nombre por la ruta completa de la buena." % job],
            "comandos": [], "checks": ["coincidencias: %s" % hits],
            "leer": ["scripts/jobs/%s" % job], "job": job}


def _receta_calendario(comp, err, cfg):
    if not (comp == "timebox" or "calendar" in err.lower() or "calendario" in err.lower()):
        return None
    if not re.search(r"403|insufficient|forbidden|no esta autorizado|invalid_grant|expired|revoked|has not been used|disabled", err, re.I):
        return None
    # A) API de Calendar apagada en el proyecto de Google Cloud (reautorizar NO sirve)
    if re.search(r"has not been used|is disabled|accessNotConfigured|SERVICE_DISABLED", err, re.I):
        url = re.search(r"https://console\.(?:developers|cloud)\.google\.com/\S+?project=\d+", err)
        url = url.group(0) if url else _url_activar_calendar()
        return {"titulo": "Timebox: la API de Google Calendar está apagada en tu proyecto de Google Cloud",
                "linea": "la API de Google Calendar está desactivada en tu proyecto de Google Cloud → abre el enlace y pulsa «Habilitar» (1 clic)",
                "url_accion": url,
                "pasos": ["Abre este enlace con la cuenta benjamin@iberian-nexus.com: %s" % url,
                          "Pulsa «Habilitar» (Enable). No hay que reautorizar nada: el token es válido, lo que falta es la API.",
                          "Espera 2-3 minutos y fuerza una pasada con el comando de abajo: debe devolver \"ok\": true."],
                "comandos": ["cd %s && AICOS_TIMEBOX_AHORA=1 %s timebox.py" % (_q(SCRIPTS_DIR), PY)],
                "checks": ["Google responde 403 porque la API no está habilitada en el proyecto del client_secret"],
                "leer": ["scripts/timebox.py (_servicio)"]}
    # B) permisos/token
    if re.search(r"insufficient|invalid_grant|expired|revoked|no esta autorizado", err, re.I):
        return {"titulo": "Timebox sin permiso en Google Calendar",
                "linea": "el token del calendario IBN no vale → reautorizar (2 comandos en REPARAR.md)",
                "pasos": ["Aparta el token viejo (no se borra, S3) y autoriza de nuevo. En el navegador elige benjamin@iberian-nexus.com — no la cuenta de EPH.",
                          "Fuerza una pasada para comprobarlo: debe devolver \"ok\": true."],
                "comandos": ["mv ~/.aicos/tokens/cal_nex.json ~/.aicos/tokens/cal_nex_%s.json.bak" % datetime.date.today().strftime("%Y%m%d"),
                             "cd %s && AICOS_TIMEBOX_AUTORIZAR=1 %s timebox.py" % (_q(SCRIPTS_DIR), PY),
                             "cd %s && AICOS_TIMEBOX_AHORA=1 %s timebox.py" % (_q(SCRIPTS_DIR), PY)],
                "checks": ["token usado: ~/.aicos/tokens/cal_nex.json, scope calendar.events"],
                "leer": ["scripts/timebox.py (_servicio)"]}
    # C) 403 sin motivo legible (fallos de antes del 30/09, con el texto cortado)
    return {"titulo": "Timebox: 403 de Google Calendar, motivo aún desconocido",
            "linea": "403 de Google Calendar; el motivo se cortaba. Lanza 1 comando y verás si es la API apagada o el token",
            "pasos": ["Lanza el comando de abajo. Imprime el motivo completo de Google.",
                      "Si dice «has not been used… or it is disabled»: habilita la API de Calendar en %s y vuelve a lanzarlo." % _url_activar_calendar(),
                      "Si dice «insufficientPermissions»: reautoriza (esta línea cambiará sola a los comandos de reautorizar en la siguiente pasada)."],
            "comandos": ["cd %s && AICOS_TIMEBOX_AHORA=1 %s timebox.py" % (_q(SCRIPTS_DIR), PY)],
            "checks": ["el texto del error se cortaba a 300 caracteres antes de llegar al motivo (arreglado el 30/09)"],
            "leer": ["scripts/timebox.py (_servicio)"]}


def _url_activar_calendar():
    """Enlace directo a «Habilitar» de la API de Calendar en el proyecto del client_secret."""
    try:
        from config import AICOS_LOCAL
        cs = _leer(os.path.join(AICOS_LOCAL, "client_secret.json"), {})
        pid = (cs.get("installed") or cs.get("web") or {}).get("project_id")
        if pid:
            return "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com?project=%s" % pid
    except Exception:
        pass
    return "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com"


def _receta_gmail(comp, err, cfg):
    if not re.search(r"invalid_grant|Token has been expired|revoked|unauthorized_client", err, re.I):
        return None
    cuentas = cfg.get("mail_accounts") or {}
    cual = next((k for k, v in cuentas.items() if k in err.lower() or str(v.get("email", "")).lower() in err.lower()), None)
    cmd = "cd %s && %s autorizar_cuenta.py %s" % (_q(SCRIPTS_DIR), PY, cual or "<%s>" % "|".join(cuentas))
    return {"titulo": "Cuenta de correo sin autorización",
            "linea": "el token de Gmail%s caducó → 1 comando en REPARAR.md" % (" (%s)" % cual if cual else ""),
            "pasos": ["Autoriza otra vez la cuenta. En el navegador acepta leer + borradores (nunca enviar)."],
            "comandos": [cmd], "checks": [], "leer": ["scripts/autorizar_cuenta.py"]}


def _receta_drive(comp, err, cfg):
    if not re.search(r"CloudStorage|Drive no disponible|Geteilte Ablagen", err):
        return None
    return {"titulo": "Una unidad de Google Drive no está montada",
            "linea": "el Mac no ve una unidad de Drive → abre Google Drive y espera a que sincronice",
            "pasos": ["Abre la app Google Drive en el Mac y comprueba que la cuenta del error está conectada.",
                      "En Finder deben verse Meine Ablage (IBN) y las Geteilte Ablagen de EPH/WM.",
                      "La siguiente pasada (≤30 min) reintenta sola."],
            "comandos": ["ls ~/Library/CloudStorage/"], "checks": [], "leer": []}


def _url_activar_api(api):
    u = _url_activar_calendar()
    return u.replace("calendar-json.googleapis.com", api)


def _receta_gemini(comp, err, cfg):
    """01/10/2026: transcripcion completa de Gemini sin traer."""
    if comp != "notas_gemini" or "transcripcion completa" not in err:
        return None
    m = re.search(r"drive sin autorizar para la cuenta (\w+)", err)
    if re.search(r"Drive API has not been used|accessNotConfigured|SERVICE_DISABLED", err, re.I):
        url = _url_activar_api("drive.googleapis.com")
        return {"titulo": "Gemini: la API de Google Drive está apagada en tu proyecto",
                "linea": "las transcripciones completas de Gemini no llegan: la API de Drive está apagada → «Habilitar» (1 clic)",
                "url_accion": url,
                "pasos": ["Abre %s con benjamin@iberian-nexus.com y pulsa «Habilitar»." % url,
                          "Espera 2-3 minutos. La siguiente pasada (≤30 min) trae solas las transcripciones de los últimos 7 días."],
                "comandos": [], "checks": [err[:200]], "leer": ["scripts/notas_gemini.py"]}
    if m:
        k = m.group(1)
        cuenta = ((cfg.get("mail_accounts") or {}).get(k) or {}).get("email", k)
        url = _url_activar_api("drive.googleapis.com")
        return {"titulo": "Gemini: falta autorizar la lectura de Drive (%s)" % k,
                "linea": "las transcripciones completas de Gemini no llegan: falta activar la API de Drive y autorizar %s (1 clic + 1 comando)" % cuenta,
                "url_accion": url,
                "pasos": ["Abre %s y pulsa «Habilitar» (si ya pone «Gestionar», ya está activa)." % url,
                          "Lanza el comando de abajo. En el navegador elige %s y acepta «Ver tus archivos de Google Drive» (solo lectura)." % cuenta,
                          "Listo: la siguiente pasada (≤30 min) trae solas las transcripciones completas de los últimos 7 días. No tienes que descargar nada más."],
                "comandos": ["cd %s && AICOS_DRIVE_AUTORIZAR=1 %s notas_gemini.py %s" % (_q(SCRIPTS_DIR), PY, k)],
                "checks": ["el correo de Gemini trae solo el resumen; el Doc enlazado trae la transcripción"],
                "leer": ["scripts/notas_gemini.py"]}
    if re.search(r"HTTP 40[34]|not found|insufficientPermissions", err, re.I):
        return {"titulo": "Gemini: un Doc de notas no es accesible desde tu cuenta",
                "linea": "hay Docs de Gemini que tu cuenta no puede leer (son del organizador) → pide que se compartan o ábrelos una vez",
                "pasos": ["El Doc de notas vive en el Drive de quien organizó la reunión. Si no está compartido contigo, la API no lo ve.",
                          "Opción: en Meet, que el organizador active «Compartir notas con los invitados» (Xavi, para las suyas).",
                          "Mientras tanto el CoS sigue usando el resumen del correo para esas reuniones."],
                "comandos": [], "checks": [err[:300]], "leer": ["scripts/notas_gemini.py"]}
    return None


def _receta_credito(comp, err, cfg):
    """02/10/2026: la API de Anthropic sin saldo (mail_triage, clickup_ingress)."""
    if not re.search(r"credit balance|insufficient.?credit|billing", err, re.I):
        return None
    url = "https://console.anthropic.com/settings/billing"
    return {"titulo": "API de Claude sin crédito",
            "linea": "la API de Claude se ha quedado sin crédito: el triaje de correo y el enlace de ClickUp están parados → recargar",
            "url_accion": url,
            "pasos": ["Recarga crédito en %s (cuenta de la API, no la suscripción de claude.ai)." % url,
                      "Mientras tanto no se rompe nada: los correos esperan sin borrador y las tarjetas de ClickUp quedan en revisar/.",
                      "El consumo por día está en ~/.aicos/llm_uso.json."],
            "comandos": ["cat ~/.aicos/llm_uso.json"], "checks": [err[:200]], "leer": ["scripts/llm.py"]}


def _receta_sin_red(comp, err, cfg):
    """18/10/2026 (Medico): el Mac sin red/DNS (Power Nap, wifi caida). Todas las etapas
    con red fallan a la vez con el mismo error; no es un token ni un script roto."""
    if not re.search(r"nodename nor servname|NameResolutionError|Temporary failure in name resolution|"
                     r"Name or service not known|Network is unreachable|getaddrinfo failed|"
                     # 06/12/2026 (Medico): git y conexiones que caducan sin red salian 'sin receta'
                     r"Could not resolve host|Failed to establish a new connection|\[Errno (?:50|51|60|65)\]", err, re.I):
        return None
    return {"titulo": "El Mac no tenía red (DNS)",
            "linea": "el Mac estaba sin internet (DNS) → nada que arreglar en el CoS; se apaga solo con la próxima pasada con red",
            "pasos": ["No es un token caducado ni un script roto: el Mac no resolvía nombres (oauth2.googleapis.com, api.clickup.com).",
                      "Suele pasar con el Mac en reposo (Power Nap) o sin wifi. Despiértalo / comprueba la conexión.",
                      "La siguiente pasada con red (≤30 min) vuelve a ok sola; si sigue con red y el error persiste, entonces sí es otra cosa."],
            "comandos": ["ping -c 2 oauth2.googleapis.com", "pmset -g log | grep -E 'Wake|Sleep' | tail -10"],
            "checks": [err[:200]], "leer": []}


def _receta_remotos_rechazado(comp, err, cfg):
    """31/10/2026 (Medico): un delta remoto apartado por conflicto de huella. Antes salia
    'sin receta' (29/10 y 30/10). Dice que campos no entraron y si ya se reinyecto."""
    m = re.search(r"rechazados sin revisar en todo_deltas/remotos/rechazados/: (.+)$", err)
    if comp != "remotos" or not m:
        return None
    rem = os.path.join(G, "todo_deltas", "remotos")
    rech, arch = os.path.join(rem, "rechazados"), os.path.join(rem, "rechazados", "archiv")
    reiny = []
    for f in glob.glob(os.path.join(rem, "procesados", "*reinyect*.json")):
        reiny.append((os.path.basename(f), (_leer(f, {}) or {}).get("ops")))
    pasos, cmds, checks, todos_hechos = [], [], [], True
    for fn in [x.strip() for x in m.group(1).split(",") if x.strip()]:
        ruta = os.path.join(rech, fn)
        try:
            with open(ruta + ".motivo.txt", encoding="utf-8") as f:
                campos = [l[2:].strip() for l in f if l.startswith("- ")]
        except Exception:
            campos = []
        ops = (_leer(ruta, {}) or {}).get("ops")
        hecho = [n for n, o in reiny if ops and o == ops]
        checks.append("%s: %s" % (fn, "; ".join(campos) or "sin motivo legible"))
        if hecho:
            checks.append("ya reinyectado como procesados/%s" % hecho[0])
            pasos.append("%s ya se reinyectó (%s): solo falta acusarlo moviéndolo a archiv/." % (fn, hecho[0]))
        else:
            todos_hechos = False
            pasos.append("%s: no entró → %s. Elige UNA línea de la Terminal: la primera lo reinyecta (lleva la huella actual), la segunda lo acusa sin aplicarlo." % (
                fn, "; ".join(campos) or "ver .motivo.txt"))
            cmds.append("mv -n %s %s" % (_q(ruta), _q(os.path.join(rem, fn.replace("_NO_APLICADO", "_reinyectado")))))
        cmds.append("mv -n %s %s %s/" % (_q(ruta), _q(ruta + ".motivo.txt"), _q(arch)))
    pasos.append("El aviso se apaga solo cuando el fichero sale del primer nivel de rechazados/ (o a las 24 h).")
    linea = ("delta remoto ya reinyectado; falta moverlo a archiv/" if todos_hechos else
             "delta remoto con campos que no entraron (cambiaron tras la foto) → reinyectar o acusar")
    return {"titulo": "Delta remoto con conflicto parcial", "linea": linea, "pasos": pasos,
            "comandos": cmds, "checks": checks, "leer": ["scripts/remotos.py"]}


def _receta_banco_aspsp(comp, err, cfg):
    """21/11/2026 (Medico): el banco (ASPSP) o Enable Banking devuelve un error de su lado
    (ASPSP_ERROR, 5xx, 429). No es un script roto ni un consentimiento caducado: bancos_ibn.py
    no marca el dia como hecho y reintenta solo en cada pasada. Antes salia 'sin receta'."""
    if comp != "banco" or not re.search(r"ASPSP_ERROR|Error interacting with ASPSP|HTTP (5\d\d|429)", err):
        return None
    m = re.match(r"\s*(\w+):", err)
    banco = m.group(1) if m else "el banco"
    return {"titulo": "Error del banco (%s), no del CoS" % banco,
            "linea": "%s devolvió un error de su lado → se reintenta solo cada 30 min; actuar solo si sigue mañana" % banco,
            "pasos": ["Es un fallo del banco o de Enable Banking (ASPSP_ERROR / 5xx), no un script roto ni un consentimiento caducado: la caducidad sale con su propio aviso y su comando.",
                      "bancos_ibn.py no marca el día como hecho cuando falla, así que cada pasada del raíl (≤30 min) lo reintenta y el aviso se apaga solo cuando el banco responde.",
                      "Los movimientos no se pierden: al volver, relee los últimos 14 días.",
                      "Si el mismo error sigue más de 24 h, prueba a renovar la autorización en la Terminal (confirma en el móvil): python3 scripts/bancos_ibn.py autorizar %s" % banco],
            "comandos": ["grep -i %s ~/.aicos/pipeline.log | tail -20" % banco],
            "checks": [err[:200]], "leer": ["scripts/bancos_ibn.py"]}


RECETAS = [_receta_sin_red, _receta_credito, _receta_banco_aspsp, _receta_gemini, _receta_remotos_rechazado, _receta_falta_fichero, _receta_ambiguo, _receta_calendario, _receta_gmail, _receta_drive]


def _generica(comp, err):
    return {"titulo": "Error sin receta conocida",
            "linea": "error sin receta → copia el bloque de REPARAR.md en un chat con Claude",
            "pasos": ["No hay receta para este error todavía. Pega el bloque de chat de abajo en una conversación con Claude.",
                      "Cuando quede arreglado, pide que se añada la receta a scripts/diagnostico.py para que la próxima vez salga sola."],
            "comandos": ["grep -i %s ~/.aicos/pipeline.log | tail -30" % comp], "checks": [],
            "leer": ["scripts/%s.py" % comp]}


# ------------------------------------------------------------------ atascos
# COS-20261014-S6 (fallos silenciosos del rail): ficheros que se quedan en una
# carpeta de rechazo sin que nadie los consuma. pipeline_status.json dice "ok"
# porque la etapa SI corrio; el trabajo perdido solo se veia mirando a mano.
HORAS_ATASCO = 24
HORAS_HUERFANO = 2
CARPETAS_ATASCO = [
    # (ruta relativa mostrada, ruta absoluta, que hacer para resolverlo)
    # 14/10: todo_deltas/rechazados, remotos/rechazados y deliver_queue/error ya los cubre
    # tablero.py ("🔧 Atascados >48h"); aqui solo lo que nadie vigila.
    ("scripts/jobs/_bloqueados", BLOQ,
     "devuelvelo a scripts/jobs/ si aun hace falta (mv); si esta superado, archivalo"),
    ("clickup_jobs/rechazados", os.path.join(G, "clickup_jobs", "rechazados"),
     "corrige el job y devuelvelo a clickup_jobs/, o archivalo si era una prueba"),
    ("contable_jobs/rechazados", os.path.join(G, "contable_jobs", "rechazados"),
     "corrige el job y devuelvelo a contable_jobs/, o archivalo"),
]
_RE_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:]+$")


def _motivo_de(dd, nombre):
    """Linea util del .motivo.txt de un fichero (o "")."""
    base = nombre[:-len(".deliver.json")] if nombre.endswith(".deliver.json") else nombre
    for m in (os.path.join(dd, nombre + ".motivo.txt"), os.path.join(dd, base + ".motivo.txt"),
              os.path.join(dd, base + ".deliver.json.motivo.txt")):
        if os.path.isfile(m):
            try:
                ls = [l.strip() for l in open(m, encoding="utf-8", errors="replace") if l.strip()]
            except Exception:
                return "", m
            err = next((l for l in ls if l.startswith("Error:")), None)
            return (err or next((l for l in ls if not _RE_TS.match(l)), "")), m
    return "", None


def _atascos(ahora):
    """Un item (formato receta) por carpeta con ficheros de >HORAS_ATASCO h, y uno
    para entregables sin sidecar en la raiz de deliver_queue con >HORAS_HUERFANO h.
    Solo mira el primer nivel: lo que ya esta en archiv/ no cuenta."""
    items, t = [], ahora.timestamp()
    for rel, dd, remedio in CARPETAS_ATASCO:
        if not os.path.isdir(dd):
            continue
        viejos, vistos = [], set()
        for n in sorted(os.listdir(dd)):
            fp = os.path.join(dd, n)
            if n.startswith(".") or n.endswith(".motivo.txt") or not os.path.isfile(fp):
                continue
            base = n[:-len(".deliver.json")] if n.endswith(".deliver.json") else n
            if base in vistos:
                continue
            vistos.add(base)
            motivo, mpath = _motivo_de(dd, n)
            # edad = desde el RECHAZO (el .motivo.txt), no desde que se escribio el
            # fichero: shutil.move conserva el mtime original.
            try:
                edad_h = (t - os.path.getmtime(mpath or fp)) / 3600.0
            except OSError:
                continue
            if edad_h >= HORAS_ATASCO:
                viejos.append((edad_h, base, motivo))
        if not viejos:
            continue
        viejos.sort(reverse=True)
        h, base, motivo = viejos[0]
        dias = "%d d" % (h // 24) if h >= 48 else "%.0f h" % h
        linea = "%d fichero(s) >%d h en %s; el más antiguo: %s (%s)%s" % (
            len(viejos), HORAS_ATASCO, rel, base[:50], dias, " — " + motivo[:90] if motivo else "")
        items.append({
            "comp": "atascos", "titulo": "Ficheros parados en %s" % rel, "linea": linea,
            "error": "%d fichero(s) en %s sin consumir desde hace >%d h" % (len(viejos), rel, HORAS_ATASCO),
            "desde": (ahora - datetime.timedelta(hours=h)).isoformat(timespec="minutes"),
            "pasos": ["Nadie consume esta carpeta: lo que entra aquí se pierde si no lo mira alguien.",
                      "Por cada fichero: %s." % remedio,
                      "La línea desaparece sola cuando no quede ningún fichero de >%d h en el primer nivel de la carpeta." % HORAS_ATASCO],
            "comandos": ["ls -la %s" % _q(dd)],
            "checks": ["%s (%s) — %s" % (b[:70], ("%d d" % (x // 24)) if x >= 48 else "%.0f h" % x, m[:120] or "sin .motivo.txt")
                       for x, b, m in viejos[:6]],
            "leer": [], "objetivo": "que %s quede sin ficheros de más de %d h" % (rel, HORAS_ATASCO)})
    # entregables sin sidecar en la raiz de la cola
    q = os.path.join(G, "deliver_queue")
    if os.path.isdir(q):
        huerf = []
        for n in sorted(os.listdir(q)):
            fp = os.path.join(q, n)
            if (not os.path.isfile(fp) or n.startswith((".", "_")) or n.upper().startswith("LEEME")
                    or n.endswith((".deliver.json", ".motivo.txt", ".tmp"))):
                continue
            binario = re.sub(r"\.parte\d+\.b64$", "", n)
            if os.path.exists(os.path.join(q, binario + ".deliver.json")):
                continue
            try:
                h = (t - os.path.getmtime(fp)) / 3600.0
            except OSError:
                continue
            if h >= HORAS_HUERFANO:
                huerf.append((h, n))
        if huerf:
            huerf.sort(reverse=True)
            h, n = huerf[0]
            items.append({
                "comp": "atascos", "titulo": "Entregables sin sidecar en deliver_queue/",
                "linea": "%d fichero(s) en deliver_queue/ sin .deliver.json >%d h; el más antiguo: %s (%d d) → nunca se entregarán solos" % (
                    len(huerf), HORAS_HUERFANO, n[:70], h // 24),
                "error": "%d entregable(s) sin sidecar en deliver_queue/" % len(huerf),
                "desde": (ahora - datetime.timedelta(hours=h)).isoformat(timespec="minutes"),
                "pasos": ["La cola solo procesa ficheros con su <nombre>.deliver.json al lado; estos no lo tienen y se quedan ahí para siempre.",
                          "Si aún hacen falta: crea el sidecar (ws, destino, task_id) junto al binario.",
                          "Si están superados (partes .b64 de un ensamblado viejo, borradores): muévelos a deliver_queue/_to_delete/."],
                "comandos": ["ls -la %s" % _q(q)],
                "checks": ["%s (%d d)" % (x[1][:80], x[0] // 24) for x in huerf[:8]],
                "leer": ["scripts/deliver_queue.py (contrato del sidecar)"],
                "objetivo": "que deliver_queue/ no tenga binarios sin sidecar de más de %d h" % HORAS_HUERFANO})
    return items


# ------------------------------------------------------------------ vigilancia
# COS-20261014-S7: senales de frescura que pipeline_status no da ("ok" solo dice
# que la etapa no revento). Cada una devuelve un item en formato receta.
HORAS_PIPELINE = 1.0
HORAS_DIGEST = 6.0
HORAS_ENTRADA = 1.0
HORAS_CALENDARIO = 1.0
RE_BLOQUE_ENTRADA = re.compile(r"^## (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", re.M)


def _edad_h(iso, ahora):
    try:
        return (ahora - datetime.datetime.fromisoformat(str(iso)[:19])).total_seconds() / 3600.0
    except Exception:
        return None


def _en_pipeline():
    """L27: dentro de run_pipeline, pipeline_status.json es SIEMPRE la pasada anterior
    (se escribe despues de la etapa tablero). Ahi su edad mide el HUECO entre pasadas,
    no si el pipeline vive: si este codigo corre, el pipeline esta vivo."""
    return os.path.basename(sys.argv[0] or "").startswith("run_pipeline")


def _vacaciones(ahora):
    d = _leer(os.path.join(AICOS_ROOT, "2_Ajustes", "modo_vacaciones.json"), {})  # D9
    try:
        return bool(d.get("activo")) and d["desde"] <= ahora.date().isoformat() <= d["hasta"]
    except Exception:
        return False


def _item(comp, titulo, linea, error, desde, pasos, comandos=(), checks=(), leer=(), objetivo=None):
    return {"comp": comp, "titulo": titulo, "linea": linea, "error": error, "desde": desde,
            "pasos": list(pasos), "comandos": list(comandos), "checks": list(checks),
            "leer": list(leer), "objetivo": objetivo}


def _causa_digest(st, ahora, h_digest):
    """21/10/2026 (Medico): un digest viejo no es por fuerza un token caducado.
    (a) la etapa mail fallo por red/DNS -> el Mac sin internet;
    (b) el pipeline no paso durante casi todo ese tiempo (Mac dormido/apagado;
        dentro del pipeline, last_run es la pasada ANTERIOR, L27) -> el digest
        no pudo refrescarse. Devuelve (causa, pasos, comandos) o (None, ...)."""
    comp = (st.get("components") or {}).get("mail") or {}
    err = str(comp.get("error") or "")
    if comp.get("ok") is False and _receta_sin_red("mail", err, None):
        return ("el Mac sin internet (DNS): no es el token; se refresca solo con la próxima pasada con red",
                ["No es un token caducado: mail_digest falló porque el Mac no resolvía nombres (%s)." % err[:120],
                 "Comprueba la wifi del Mac. La primera pasada con red refresca el digest."],
                ["ping -c 2 oauth2.googleapis.com"])
    hueco = _edad_h(st.get("last_run"), ahora)
    if hueco is not None and hueco >= max(1.0, h_digest - 1.0):
        return ("el pipeline no pasó en %.0f h (Mac dormido, apagado o sin red): no es el token" % hueco,
                ["Entre la última pasada (%s) y esta no corrió el pipeline: el digest no podía refrescarse." % st.get("last_run"),
                 "Si en la próxima pasada (≤30 min, con el Mac despierto y con red) sigue viejo, entonces mira el log de mail_digest."],
                ["grep -i 'mail_digest' ~/.aicos/pipeline.log | tail -20"])
    return (None, None, None)


def _vigilancia(ahora):
    items = []
    vac = _vacaciones(ahora)
    # 1) pipeline sin pasar >1 h — solo fuera del pipeline (L27). Dentro no puede
    #    detectar su propia caida; eso lo vigilan el Scan y la edad del Tablero.
    st = _leer(STATUS, {})
    h = _edad_h(st.get("last_run"), ahora)
    if not _en_pipeline() and not vac and h is not None and h > HORAS_PIPELINE:
        items.append(_item("vigilancia", "El pipeline no corre",
            "pipeline sin pasar desde hace %.1f h (last_run %s) → ¿Mac dormido o launchd parado?" % (h, st.get("last_run")),
            "pipeline_status.json last_run > %d h" % HORAS_PIPELINE, st.get("last_run"),
            ["Comprueba que el Mac está encendido y despierto.",
             "Si lo está: el agente launchd no lanza run_pipeline. Relánzalo con el comando de abajo y mira el final del log."],
            ["launchctl kickstart -k gui/$(id -u)/com.aicos.pipeline", "tail -40 ~/.aicos/pipeline.log"],
            leer=["scripts/agent/com.aicos.pipeline.plist", "scripts/run_pipeline.py"],
            objetivo="que last_run de pipeline_status.json tenga menos de 1 h"))
    # 2) inbox_digest viejo (mail_digest no refresca un buzon)
    for p in sorted(glob.glob(os.path.join(AICOS_ROOT, "WS_*", "inbox_digest.json"))):
        d = _leer(p, None)
        if d is None:
            continue
        gen = d.get("generated") or d.get("generado")
        h = _edad_h(gen, ahora)
        if h is not None and h > HORAS_DIGEST:
            ws = os.path.basename(os.path.dirname(p))
            acc = d.get("account") or "?"
            causa, pasos, cmds = _causa_digest(st, ahora, h)
            if causa is None:
                causa = "token de Gmail de %s caducado o mail_digest saltándose ese buzón" % acc
                pasos = ["Busca en el log la última línea de mail_digest para esa cuenta; si dice invalid_grant/expired, reautoriza la cuenta (scripts/autorizar_cuenta.py)."]
                cmds = ["grep -i 'mail_digest' ~/.aicos/pipeline.log | tail -20"]
            items.append(_item("vigilancia", "Digest de correo parado: %s" % ws,
                "%s/inbox_digest.json sin refrescar desde hace %.0f h (%s) → %s" % (ws, h, gen, causa),
                "inbox_digest.json de %s con generated > %d h" % (ws, HORAS_DIGEST), gen,
                ["El Scan y la triage trabajan con este digest: con %.0f h de retraso no ven el correo nuevo de %s." % (h, d.get("account") or ws)] + pasos,
                cmds,
                leer=["scripts/mail_digest.py", "REPARAR.md (receta gmail)"],
                objetivo="que %s/inbox_digest.json tenga generated de menos de %d h" % (ws, HORAS_DIGEST)))
    # 3) entrada_reader_log.md: vigilancia retirada el 02/12/2026 (D8, Entrada_CoS retirada).
    # 4) calendario: sqlite_fallback es el estado NORMAL bajo launchd (L: TCC sin resolver,
    #    lessons L46: vigilar el sintoma, no el metodo). Solo avisa si en fallback ademas
    #    faltan titulos (<80 %) o el export esta viejo.
    av = _leer(os.path.join(G, "availability.json"), {})
    if av.get("method") == "sqlite_fallback":
        bl = [b for b in (av.get("busy_blocks") or []) if isinstance(b, dict)]
        con = sum(1 for b in bl if str(b.get("titulo") or b.get("title") or "").strip())
        h = _edad_h(av.get("generated"), ahora)
        malo = []
        if bl and con < 0.8 * len(bl):
            malo.append("solo %d de %d bloques con título" % (con, len(bl)))
        # 06/12/2026 (Medico): en viaje/vacaciones el Mac corre a ratos; la edad del export
        # mide el hueco entre pasadas, no un fallo (L27). Si calendar falla, sale por su etapa.
        if h is not None and h > HORAS_CALENDARIO and not vac:
            malo.append("export de hace %.1f h" % h)
        if malo:
            items.append(_item("vigilancia", "Calendario en sqlite_fallback y degradado",
                "calendar_export en sqlite_fallback con %s → el timeboxing y el Brief planifican con datos malos" % " y ".join(malo),
                "availability.json method=sqlite_fallback; %s" % "; ".join(malo), av.get("generated"),
                ["sqlite_fallback lee la caché de Calendar.app (normal bajo launchd); con Full Disk Access trae títulos.",
                 "Si faltan títulos: revisa Full Disk Access de ~/.aicos/venv/bin/python3 en Ajustes → Privacidad.",
                 "Si el export es viejo: abre Calendar.app para que sincronice y mira la etapa 'calendar' en el log."],
                ["grep -i 'calendar_export' ~/.aicos/pipeline.log | tail -10"],
                leer=["scripts/calendar_export.py", "9_Archivo/2026-12/20261213_COS_lessons_archivado.md (L42, L46)"],
                objetivo="que availability.json traiga títulos en ≥80 % de los bloques y menos de 1 h de edad"))
    return items


def _retenidos_s4():
    """COS-20261014-S9 (3): una linea por entregable retenido por S4 con el termino
    que lo disparo y la linea EXACTA para entidades_overrides.jsonl. Al anadirla,
    deliver_queue re-evalua retenidos/ en la pasada siguiente (por mtime)."""
    ret = os.path.join(G, "deliver_queue", "retenidos")
    if not os.path.isdir(ret):
        return []
    try:
        import deliver_queue as dq
        remedio = dq.remedio_override
    except Exception:
        remedio = None
    items = []
    for n in sorted(os.listdir(ret)):
        if not n.endswith(".motivo.txt"):
            continue
        base = n[:-len(".motivo.txt")]
        mot = os.path.join(ret, n)
        try:
            txt = open(mot, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        terminos = []
        for m in re.finditer(r"^\s*-\s*\[([^\]]+)\]\s*(.+?)\s*(?:\((?:workspace de )?origen:\s*([^)]*)\))?\s*$", txt, re.M):
            terminos.append((m.group(1), m.group(2), m.group(3) or "?"))
        sc = _leer(os.path.join(ret, base + ".deliver.json"), {})
        ws = sc.get("ws")
        lineas_ovr, ids = [], []
        try:   # ts fijo (el de la retencion): la linea no cambia en cada pasada
            ts_ret = datetime.datetime.fromtimestamp(os.path.getmtime(mot)).isoformat(timespec="seconds")
        except OSError:
            ts_ret = None
        for tipo, valor, _o in terminos:
            if tipo == "id_tarea":
                ids.append(valor)
            elif remedio and ws:
                lineas_ovr.append(remedio(valor, ws, ts_ret))
        desc = ", ".join("%s (%s)" % (v, o) for _t, v, o in terminos[:4]) or "?"
        limpio = False
        if ws and os.path.isfile(os.path.join(ret, base)):
            try:   # la lista de entidades cambia: lo retenido ayer puede pasar hoy
                limpio = not dq._filtro_confidencialidad(os.path.join(ret, base), ws)
            except Exception:
                pass
        if limpio:
            desc += " — con la lista de hoy YA sale limpio"
        if ids and not lineas_ovr:
            accion = "contiene ID de tarea ajeno (%s): pide una versión limpia" % ", ".join(ids[:3])
        elif lineas_ovr:
            accion = "si es falso positivo, añade a entidades_overrides.jsonl: %s" % lineas_ovr[0] + (
                " (+%d más en REPARAR.md)" % (len(lineas_ovr) - 1) if len(lineas_ovr) > 1 else "")
        else:
            accion = "sin sidecar: no se puede soltar solo; mira el .motivo.txt"
        try:
            desde = datetime.datetime.fromtimestamp(os.path.getmtime(mot)).isoformat(timespec="minutes")
        except OSError:
            desde = None
        items.append(_item("S4", "Entregable retenido por confidencialidad: %s" % base,
            "%s retenido por %s → %s" % (base[:60], desc, accion),
            "retenido S4: %s" % desc, desde,
            ["Si el término es legítimo en %s: añade al final de 2_Ajustes/entidades_overrides.jsonl la(s) línea(s) de abajo, tal cual." % (ws or "ese workspace").upper(),
             "En la pasada siguiente (≤30 min) deliver_queue re-evalúa todo retenidos/ y entrega lo que ya salga limpio.",
             "Si el término SÍ es una fuga: no añadas nada; pide al Executor una versión sin él y archiva este retenido."]
            + (["IDs de tarea ajenos (%s): no tienen override, hace falta versión limpia." % ", ".join(ids)] if ids else []),
            ["cat >> %s <<'EOF'" % _q(os.path.join(AICOS_ROOT, "2_Ajustes", "entidades_overrides.jsonl"))] + lineas_ovr + ["EOF"] if lineas_ovr else [],
            checks=["%s: %s (origen %s)" % (t, v, o) for t, v, o in terminos[:8]],
            leer=["00_Global/deliver_queue/retenidos/%s" % n],
            objetivo="que %s salga de retenidos/ (entregado o archivado)" % base))
    return items


# ------------------------------------------------------------------ nucleo
def _aparcar(job, error):
    """Unico arreglo automatico: sacar de la cola un job que lleva >72 h
    fallando. Reversible con un mv. Deja el motivo al lado."""
    src = os.path.join(JOBS, job)
    if not os.path.isfile(src):
        return None
    edad_h = (datetime.datetime.now().timestamp() - os.path.getmtime(src)) / 3600.0
    # Si el Executor ya dejo una version corregida (<nombre>_v2.json) y el raíl
    # la proceso, el viejo sobra ya: no hace falta esperar a las 72 h.
    v2 = job[:-5] + "_v2.json"
    corregido = os.path.exists(os.path.join(JOBS, "done", v2))
    if edad_h < HORAS_APARCAR and not corregido:
        return None
    os.makedirs(BLOQ, exist_ok=True)
    dst = os.path.join(BLOQ, job)
    shutil.move(src, dst)
    with open(dst + ".motivo.txt", "w", encoding="utf-8") as f:
        f.write("Aparcado por diagnostico.py el %s tras %.0f h fallando.\nError: %s\n"
                "Para devolverlo a la cola: mv %s %s/\n"
                % (datetime.datetime.now().isoformat(timespec="minutes"), edad_h, error, _q(dst), _q(JOBS)))
    log("diagnostico: job %s aparcado en _bloqueados tras %.0f h" % (job, edad_h))
    return dst


def run():
    """Devuelve lista de lineas para el Tablero (una por problema vivo)."""
    cfg = load_config()
    ahora = datetime.datetime.now()
    est = _leer(ESTADO, {})
    st = _leer(STATUS, {})
    for comp, v in (st.get("components") or {}).items():
        if not isinstance(v, dict):
            continue
        if v.get("ok"):
            if not _es_salto(v.get("detalle")):
                est.pop(comp, None)          # corrio de verdad y fue bien
            continue
        err = str(v.get("error") or "?")
        prev = est.get(comp) or {}
        est[comp] = {"error": err, "desde": prev.get("desde") if prev.get("error") == err else ahora.isoformat(timespec="minutes"),
                     "ultimo": ahora.isoformat(timespec="minutes")}
    # olvido: lo que no se repite en DIAS_OLVIDO
    for comp in list(est):
        try:
            if (ahora - datetime.datetime.fromisoformat(est[comp]["ultimo"])).days >= DIAS_OLVIDO:
                est.pop(comp)
        except Exception:
            est.pop(comp, None)

    items, lineas = [], []
    for comp, e in sorted(est.items()):
        # un error puede traer varios jobs separados por " | "
        for trozo in [x for x in re.split(r"\s\|\s|; (?=\S+\.json:)", e["error"]) if x.strip()]:
            r = None
            for rec in RECETAS:
                try:
                    r = rec(comp, trozo, cfg)
                except Exception as ex:
                    log("diagnostico: receta %s fallo (%s)" % (rec.__name__, ex))
                if r:
                    break
            r = r or _generica(comp, trozo)
            r.update({"comp": comp, "error": trozo, "desde": e.get("desde")})
            if r.get("job"):
                try:
                    if _aparcar(r["job"], trozo):
                        r["pasos"].insert(0, "AUTO: el job llevaba >%d h fallando y lo he aparcado en jobs/_bloqueados/ (junto a él, .motivo.txt con el comando para devolverlo)." % HORAS_APARCAR)
                except Exception as ex:
                    log("diagnostico: no pude aparcar %s (%s)" % (r["job"], ex))
            items.append(r)
    try:
        items += _atascos(ahora)
    except Exception as ex:
        log("diagnostico: deteccion de atascos fallo (%s)" % ex)
    for _f in (_vigilancia, _retenidos_s4):
        try:
            items += _f(ahora) if _f is _vigilancia else _f()
        except Exception as ex:
            log("diagnostico: %s fallo (%s)" % (_f.__name__, ex))
    for i, r in enumerate(items, 1):
        lineas.append(LineaDiag("🔧 %s: %s  [REPARAR.md #%d]" % (r["comp"], r["linea"], i), r.get("url_accion")))

    # jobs aparcados (informativo, solo en el informe)
    aparcados = sorted(f for f in glob.glob(os.path.join(BLOQ, "*.json")))
    _escribir_informe(items, aparcados, ahora)
    try:
        with open(ESTADO + ".tmp", "w", encoding="utf-8") as f:
            json.dump(est, f, ensure_ascii=False, indent=1)
        os.replace(ESTADO + ".tmp", ESTADO)
    except Exception as ex:
        log("diagnostico: no pude guardar estado (%s)" % ex)
    return lineas


def _escribir_informe(items, aparcados, ahora):
    L = ["# REPARAR — qué está roto y qué hacer",
         "",
         "_Lo escribe `scripts/diagnostico.py` (se reescribe solo cuando cambia algo). No editar a mano._",
         ""]
    if not items:
        L += ["Nada roto. ✅", ""]
    for i, r in enumerate(items, 1):
        L += ["## #%d · %s — %s" % (i, r["comp"], r["titulo"]), "",
              "- **Desde:** %s" % (r.get("desde") or "?"),
              "- **Error literal:** `%s`" % r["error"].replace("`", "'")]
        for c in r.get("checks") or []:
            L.append("- **Comprobado:** %s" % c)
        L += ["", "**Qué hacer**", ""]
        L += ["%d. %s" % (k, p) for k, p in enumerate(r["pasos"], 1)]
        if r.get("comandos"):
            L += ["", "Terminal del Mac (copia y pega, una línea cada vez):", "", "```bash"] + r["comandos"] + ["```"]
        L += ["", "**Si prefieres arreglarlo conmigo**, pega esto en un chat del proyecto AI-CoS:", "", "```",
              "Arreglo del CoS — etapa %s (REPARAR.md #%d)" % (r["comp"], i),
              "Error literal: %s" % r["error"],
              "Desde: %s" % (r.get("desde") or "?")]
        L += ["Ya comprobado: %s" % "; ".join(r.get("checks") or ["nada"])]
        if r.get("leer"):
            L.append("Lee antes: %s, y la parte de esta etapa en 3_Sistema/%s." % (", ".join(r["leer"]), _handoff_vigente()))
        L += ["Objetivo: %s. No edites a mano ficheros que reescribe el raíl." % (
                  r.get("objetivo") or "que '%s' vuelva a ok en 00_Global/pipeline_status.json" % r["comp"]),
              "```", ""]
    if aparcados:
        L += ["## Jobs aparcados en jobs/_bloqueados/", "",
              "No se reintentan solos. Para devolver uno: `mv scripts/jobs/_bloqueados/<fichero> scripts/jobs/`", ""]
        for p in aparcados:
            mot = p + ".motivo.txt"
            m = ""
            if os.path.exists(mot):
                try:
                    m = open(mot, encoding="utf-8").read().splitlines()[1][:160]
                except Exception:
                    m = ""
            fecha = datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%d/%m")
            L.append("- `%s` (desde %s)%s" % (os.path.basename(p), fecha, " — " + m if m else ""))
        L.append("")
    # 30/09/2026: escribir EN SITIO. Con os.replace el fichero era nuevo en cada
    # pasada, Google Drive le daba otro id y el Tablero no podia enlazarlo.
    texto = "\n".join(L) + "\n"
    try:
        if open(INFORME, encoding="utf-8").read() == texto:
            return
    except Exception:
        pass
    with open(INFORME, "w", encoding="utf-8") as f:
        f.write(texto)


if __name__ == "__main__":
    for l in run():
        print(l)
