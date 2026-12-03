#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""galaxia31_agencias_lote.py — lote diario de borradores para la campaña de
agencias de Galaxia 31 (WhyMalaga). 27/10/2026.

QUE HACE (sin LLM, sin red, sin enviar nada):
  1. Abre el Excel de seguimiento de agencias (Drive WM, carpeta del listing
     Puerto de la Torre / Agencias), hoja "Agencias".
  2. Elige las N siguientes agencias (por defecto 10) que:
       - tienen Email,
       - Confianza dato = Seguro o Probable (nunca Suponiendo),
       - Tier no es MLS / Inst. / Portal (asociaciones y portales van aparte),
       - Estado no es Descartada / No interesada / En decision,
       - no tienen "Fecha 1er contacto" (a esas ya se les escribio: van a mano),
       - no tienen "Borrador creado" (columna propia de este script).
  3. Por cada una deja un job {"type":"draft","account":"wm",...} en
     scripts/jobs/. El rail (deep_dive.py, cada 30 min) lo convierte en un
     BORRADOR en el Gmail de benjamin@whymalaga.com. Nunca se envia (S1):
     Benjamin los manda uno a uno desde Gmail.
  4. Apunta cada borrador en la hoja "Envios_diarios" y marca la fila de la
     agencia ("Borrador creado" = fecha, "Job" = fichero, "Proxima accion").

PLANTILLA: cerrada por Benjamin el 27/10/2026 (sin firma: la pone Gmail /
Benjamin; sin fecha de cierre; sin desglose de hitos de pago; 2 %; formulario
de registro; NO portales / SI web propia). Si cambia, cambiala AQUI y en
ningun otro sitio.

USO:
  python3 galaxia31_agencias_lote.py            # 10 borradores
  python3 galaxia31_agencias_lote.py --n 5
  python3 galaxia31_agencias_lote.py --dry-run  # no escribe nada, solo dice que haria
  python3 galaxia31_agencias_lote.py --xlsx /ruta/al/fichero.xlsx

El Excel se guarda de forma atomica (temporal + replace). Si esta bloqueado
(abierto en Excel con lock), no se escribe NINGUN job: mejor cero que doble.
"""
import argparse, datetime, json, os, re, sys, tempfile, unicodedata

try:
    import openpyxl
except ImportError:
    sys.exit("falta openpyxl (pip install openpyxl)")

AQUI = os.path.dirname(os.path.abspath(__file__))
JOBS = os.path.join(AQUI, "jobs")

# El mismo fichero visto desde el Mac (rail / launchd) y desde la VM Linux del
# chat (device_bash, carpetas montadas en ~/mnt). Primer candidato que exista.
HOME = os.path.expanduser("~")
REL = os.path.join("Listings Benjamin", "20260618_PUERTO DE LA TORRE", "Agencias",
                   "20261027_WM_Galaxia31_Agencias_Seguimiento_v2.xlsx")
CANDIDATOS_XLSX = [
    os.path.join(HOME, "mnt", "Benjamin Shared", REL),
    os.path.join(HOME, "Library", "CloudStorage", "GoogleDrive-benjamin@whymalaga.com",
                 ".shortcut-targets-by-id", "1nTmA5RqPdb_pMJsXigscOjZPXbnvX8qz", "Benjamin Shared", REL),
    os.path.join(HOME, "Library", "CloudStorage", "GoogleDrive-benjamin@whymalaga.com",
                 "Meine Ablage", "Benjamin Shared", REL),
]

HOJA_AGENCIAS = "Agencias"
HOJA_LOG = "Envios_diarios"
FILA_CABECERA = 3            # fila 1 titulo, fila 2 vacia, fila 3 cabecera
TIERS_EXCLUIDOS = {"mls", "inst.", "inst", "portal"}
ESTADOS_EXCLUIDOS = {"descartada", "no interesada", "en decision", "en decisión"}

ASUNTO = 'Colaboración 2%: obra nueva desde 174.000 € en Puerto de la Torre'

CUERPO = """{saludo}

Lanzamos en exclusiva "Galaxia 31", una cooperativa de viviendas de obra nueva en Puerto de la Torre, Málaga. Desde 174.000 € (sin IVA).

6 viviendas, licencia de obras ya concedida, IVA reducido del 10%.

💶 Precio de coste real, sin margen de promotor.

Web "sin contacto" para enviar a vuestros clientes: https://www.galaxia31.com
Material descargable (fotos en alta, planos y vídeo) para vuestras fichas y presentaciones: https://www.galaxia31.com/imagenes

Condiciones de colaboración:

Comisión para ti: 2%

Registra aquí a tu cliente: https://docs.google.com/forms/d/e/1FAIpQLSfR5U6N5aMxuc6O8ZrKdGqU6WDU9HQw2GeHG7XD89lrpZwpRQ/viewform

NO publicar en portales. SÍ en vuestra web propia.

Cualquier duda, me dices."""

CABECERA_LOG = ["Fecha lote", "Agencia", "Email", "Asunto", "Job", "Estado",
                "Enviado por Benjamin (S/N)", "Fecha envio", "Observaciones"]


# ------------------------------------------------------------------ utilidades
def _slug(s, n=28):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    return s[:n] or "agencia"


def _nombre_pila(persona):
    """'Elias Manuel Ortiz Sanchez; Cristina Ros (agente)' -> 'Elias'.
    Devuelve '' si el campo no parece un nombre limpio (varios nombres con '/',
    'segun', 'NO confirmados', etc.): entonces el saludo es 'Hola,' a secas."""
    p = (persona or "").strip()
    if not p:
        return ""
    bajo = p.lower()
    if "/" in p or "no confirmado" in bajo or "segun" in bajo or "según" in bajo:
        return ""
    p = re.split(r"[;,(]", p)[0].strip()
    partes = p.split()
    if not partes:
        return ""
    n = partes[0]
    # solo un nombre de pila limpio: letras (con tildes), inicial mayuscula, sin
    # puntos/barras/dos puntos (URLs, dominios) y que no sea un cargo o un rol.
    if not re.match(r"^[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü]{1,20}$", n):
        return ""
    if n.lower() in {"presidencia", "tesoreria", "tesorería", "secretaria", "secretaría",
                     "oficina", "agente", "equipo", "gerente", "direccion", "dirección",
                     "asesor", "asesora", "departamento", "atencion", "atención"}:
        return ""
    return n


def _saludo(persona):
    n = _nombre_pila(persona)
    return "Hola %s," % n if n else "Hola,"


def _email_valido(e):
    e = (e or "").strip()
    if not e or " " in e:
        return False
    return re.match(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$", e) is not None


DIVE_0109 = os.path.join(os.path.dirname(AQUI), "WS_WhyMalaga", "dives",
                         "galaxia31_envio_agencias_0109.json")


def _destinatarios_0109():
    """Emails (minusculas) a los que salio el correo de agencias del 01/09/2026,
    leidos del dive del rail. Si el fichero no existe: conjunto vacio."""
    out = set()
    if not os.path.isfile(DIVE_0109):
        return out
    try:
        with open(DIVE_0109, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return out
    # 27/10/2026: el correo del 01/09 salio a benjamin@whymalaga.com con las
    # agencias en BCC, y el dive no trae BCC. Asi que esto solo sirve si algun
    # dia se repite la busqueda con cabecera Bcc. Mientras tanto, las filas de
    # la lista v1 estan marcadas a mano como contactadas el 01/09 en el Excel.
    for m in d.get("messages", []):
        asunto = (m.get("subject") or "").lower()
        if "galaxia" not in asunto or "colaboraci" not in asunto:
            continue
        for campo in ("to", "cc", "bcc"):
            for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", m.get(campo) or ""):
                out.add(e.lower())
    out.discard("benjamin@whymalaga.com")
    return out


def _xlsx(arg):
    if arg:
        if not os.path.isfile(arg):
            sys.exit("no existe: %s" % arg)
        return arg
    for c in CANDIDATOS_XLSX:
        if os.path.isfile(c):
            return c
    sys.exit("no encuentro el Excel de agencias en ninguna ruta conocida:\n  " +
             "\n  ".join(CANDIDATOS_XLSX))


def _guardar_atomico(wb, ruta):
    d = os.path.dirname(ruta)
    fd, tmp = tempfile.mkstemp(prefix=".lote_", suffix=".xlsx", dir=d)
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, ruta)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--xlsx")
    ap.add_argument("--fecha", help="YYYY-MM-DD (por defecto hoy)")
    a = ap.parse_args()

    ruta = _xlsx(a.xlsx)
    hoy = a.fecha or datetime.date.today().isoformat()
    ahora = datetime.datetime.now()
    lock = os.path.join(os.path.dirname(ruta), ".~lock." + os.path.basename(ruta) + "#")
    if os.path.exists(lock) and not a.dry_run:
        sys.exit("el Excel esta abierto (lock %s): no toco nada, reintenta luego" % lock)

    wb = openpyxl.load_workbook(ruta)
    if HOJA_AGENCIAS not in wb.sheetnames:
        sys.exit("falta la hoja %s en %s" % (HOJA_AGENCIAS, ruta))
    ws = wb[HOJA_AGENCIAS]
    cab = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(FILA_CABECERA, c).value
        if v:
            cab[str(v).strip()] = c
    for req in ("Agencia", "Email", "Tier", "Estado", "Confianza dato", "Persona de contacto",
                "Fecha 1er contacto", "Proxima accion", "Borrador creado", "Job"):
        if req not in cab:
            sys.exit("la hoja %s no tiene la columna '%s'" % (HOJA_AGENCIAS, req))

    def val(r, k):
        v = ws.cell(r, cab[k]).value
        return "" if v is None else str(v).strip()

    # hoja de log
    if HOJA_LOG in wb.sheetnames:
        wl = wb[HOJA_LOG]
    else:
        wl = wb.create_sheet(HOJA_LOG)
        wl.append(CABECERA_LOG)
    ya_en_log = set()
    for r in range(2, wl.max_row + 1):
        e = wl.cell(r, 3).value
        if e:
            ya_en_log.add(str(e).strip().lower())

    # Envio real del 01/09/2026 desde el buzon WM ("Galaxia 31 - nueva promocion
    # ... colaboracion 2%"): el rail lo busco en enviados (job busqueda del
    # 27/10). Quien ya lo recibio NO entra en el lote automatico: se marca como
    # contactada el 01/09 y el seguimiento lo decide Benjamin.
    ya_escritas = _destinatarios_0109()
    marcadas_0109 = 0

    # candidatas
    cands = []
    for r in range(FILA_CABECERA + 1, ws.max_row + 1):
        ag = val(r, "Agencia")
        if not ag:
            continue
        em = val(r, "Email")
        if em.lower() in ya_escritas and not val(r, "Fecha 1er contacto"):
            if not a.dry_run:
                ws.cell(r, cab["Fecha 1er contacto"]).value = "2026-09-01"
                if "Canal usado" in cab:
                    ws.cell(r, cab["Canal usado"]).value = "Email"
                if "Resultado 1er contacto" in cab:
                    ws.cell(r, cab["Resultado 1er contacto"]).value = "Email campana 01/09/2026 (respuesta no registrada)"
                ws.cell(r, cab["Estado"]).value = "Contactada"
                ws.cell(r, cab["Proxima accion"]).value = "Seguimiento a mano (ya recibio el email del 01/09)"
            marcadas_0109 += 1
            continue
        if not _email_valido(em):
            continue
        if val(r, "Tier").lower() in TIERS_EXCLUIDOS:
            continue
        if val(r, "Estado").lower() in ESTADOS_EXCLUIDOS:
            continue
        if val(r, "Confianza dato").lower() not in ("seguro", "probable"):
            continue
        if val(r, "Fecha 1er contacto"):
            continue
        if val(r, "Borrador creado"):
            continue
        if em.lower() in ya_en_log:
            continue
        cands.append(r)
    lote = cands[: a.n]
    print("Excel: %s" % ruta)
    if ya_escritas:
        print("envio del 01/09 (buzon WM): %d destinatarios conocidos · %d filas marcadas como contactadas"
              % (len(ya_escritas), marcadas_0109))
    else:
        print("AVISO: no tengo la lista de destinatarios del envio del 01/09 (dive ausente o vacio)")
    print("candidatas pendientes: %d · lote de hoy: %d" % (len(cands), len(lote)))
    if not lote:
        print("nada que hacer: no quedan agencias pendientes con email")
        return 0

    jobs = []
    for i, r in enumerate(lote, 1):
        ag, em = val(r, "Agencia"), val(r, "Email")
        fname = "%s_draft_g31_%02d_%s.json" % (ahora.strftime("%Y%m%d_%H%M"), i, _slug(ag))
        job = {"type": "draft", "account": "wm", "to": [em], "subject": ASUNTO,
               "body": CUERPO.format(saludo=_saludo(val(r, "Persona de contacto")))}
        jobs.append((r, fname, job))
        print("  %2d. %-45s %-40s %s" % (i, ag[:45], em[:40], job["body"].split("\n")[0]))

    if a.dry_run:
        print("(dry-run: no se ha escrito nada)")
        return 0

    # 1) Excel primero: si falla, no se escribe ningun job
    for r, fname, job in jobs:
        ws.cell(r, cab["Borrador creado"]).value = hoy
        ws.cell(r, cab["Job"]).value = fname
        ws.cell(r, cab["Proxima accion"]).value = "Enviar borrador desde Gmail WM"
        if "Canal usado" in cab and not val(r, "Canal usado"):
            ws.cell(r, cab["Canal usado"]).value = "Email"
        wl.append([hoy, val(r, "Agencia"), job["to"][0], ASUNTO, fname,
                   "Borrador en cola del rail", "", "", ""])
    _guardar_atomico(wb, ruta)

    # 2) jobs
    os.makedirs(JOBS, exist_ok=True)
    for r, fname, job in jobs:
        with open(os.path.join(JOBS, fname), "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=1)
    print("OK: %d jobs en %s · Excel actualizado (%s, hoja %s)" % (len(jobs), JOBS, hoy, HOJA_LOG))
    print("quedan pendientes despues de hoy: %d" % (len(cands) - len(lote)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
