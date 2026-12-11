#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""timebox.py — por la noche, tres bloques para el dia siguiente. 22/09/2026.

QUE HACE
  Una vez al dia, en la ventana de la tarde, mira el dia SIGUIENTE y reserva:
    1) La tarea mas importante. Duracion = `duracion_min` de la propia tarea,
       acotada a 30-60 min y redondeada a cuartos; sin dato, 45.
    2) Dos bloques de 20 min para revisar los dos entregables mas importantes
       que esperan el visto bueno de Benjamin (estado `review`).

POR QUE SOLO EL DIA SIGUIENTE
  Regla de Benjamin (21/09): bloquear con dias de antelacion llena la agenda de
  huecos reservados para tareas que ya estaban hechas cuando llegaba la hora. Si
  hoy no cabe, el bloque NO se comprime: caduca y se intenta manana.

LA EXCEPCION QUE NO PUEDE FALLAR
  Si la tarea del dia vence en <= 2 dias y no cabe, no desaparece en silencio:
  queda avisada en timebox_aviso.json y en TIMEBOX.md para el brief.

LIMITES DE ESCRITURA (S2 reformulada el 22/09/2026)
  · Se escribe SOLO en el calendario de IBN.
  · Todo bloque lleva el prefijo RELOJ, se marca como LIBRE (no bloquea a quien
    quiera invitar a Benjamin) y lleva extendedProperties.private.cos_timebox=1.
  · Se borran EXCLUSIVAMENTE bloques con esa marca. Jamas un evento ajeno.
    Esta es la unica excepcion a S3 y esta acotada aqui.

DESPLAZAMIENTOS
  Si un evento trae una direccion de verdad en `location`, los 30 minutos antes y
  despues quedan vetados. Una URL (meet/zoom/teams) no es un desplazamiento.
  Medido el 22/09: de 41 eventos de dos semanas, solo 2 traian `location`. La
  regla solo protege lo que este anotado; no adivina donde hay que ir.
"""
import os, re, json, datetime

from config import load_config, AICOS_ROOT, AICOS_LOCAL, log, jornada, almuerzo
from puente_util import (Cerrojo, PuenteError, leer_json_estricto, leer_estado,
                         escribir_json)

GLOBAL     = os.path.join(AICOS_ROOT, "00_Global")
TODO       = os.path.join(GLOBAL, "master_todo.json")
DISPO      = os.path.join(GLOBAL, "availability.json")
SELLO      = os.path.join(GLOBAL, "timebox_estado.json")
AVISO      = os.path.join(GLOBAL, "timebox_aviso.json")
INFORME    = os.path.join(AICOS_ROOT, "1_Hoy", "TIMEBOX.md")  # D9
TOKENS_DIR = os.path.join(AICOS_LOCAL, "tokens")
CLIENT_SECRET = os.path.join(AICOS_LOCAL, "client_secret.json")

SCOPES   = ["https://www.googleapis.com/auth/calendar.events"]
TOKEN    = "cal_nex"                      # token propio, distinto al del correo
CALENDAR = "benjamin@iberian-nexus.com"   # el UNICO calendario donde se escribe

MARCA        = "⏳"
HORA_CORRE   = 20      # a partir de las 20:00 se planifica el dia siguiente
VENTANA      = ("09:00", "18:30")   # solo RESERVA; la franja real la da config.jornada(dia) (27/10/2026)
ALMUERZO     = ("14:00", "15:00")
DESPLAZA_MIN = 30
HOLGURA_MIN  = 10      # aire entre una reunion y un bloque
DUR_MIN, DUR_MAX, DUR_DEF = 30, 60, 45
REVISION_MIN = 20
NO_REPETIR_REVISION_DIAS = 3

URL = re.compile(r"^(https?://|meet\.|zoom\.|teams\.)", re.I)
# 19/10/2026 (Benjamin): de viaje (evento de dia completo con ✈️/Viaje/Reise) no se ponen bloques.
SIN_JORNADA = re.compile(r"(vacacion|urlaub|festivo|feiertag|holiday|libre|viaje|reise|✈)", re.I)


# ------------------------------------------------------------------ utilidades
def _m(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(minutos):
    return "%02d:%02d" % (minutos // 60, minutos % 60)


def _cfg(cfg, clave, por_defecto):
    return (cfg.get("timebox") or {}).get(clave, por_defecto)


# ------------------------------------------------------------------ calendario
def _servicio():
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    os.makedirs(TOKENS_DIR, exist_ok=True)
    ruta = os.path.join(TOKENS_DIR, TOKEN + ".json")
    cred = None
    if os.path.exists(ruta):
        cred = Credentials.from_authorized_user_file(ruta, SCOPES)
    if not cred or not cred.valid:
        if cred and cred.expired and cred.refresh_token:
            cred.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRET):
                raise PuenteError("falta %s" % CLIENT_SECRET)
            # Esto abre un navegador: solo puede pasar cuando Benjamin lo lanza a
            # mano. En la pasada automatica se convierte en un fallo limpio.
            if not os.environ.get("AICOS_TIMEBOX_AUTORIZAR"):
                raise PuenteError(
                    "el calendario no esta autorizado todavia. Una vez: "
                    "AICOS_TIMEBOX_AUTORIZAR=1 python3 timebox.py")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, SCOPES)
            cred = flow.run_local_server(port=0, prompt="select_account")
        with open(ruta, "w") as f:
            f.write(cred.to_json())
        os.chmod(ruta, 0o600)
    return build("calendar", "v3", credentials=cred, cache_discovery=False)


def _mios_del_dia(svc, dia):
    """Solo los bloques que puso el CoS. Nada mas se toca nunca."""
    ini = dia.isoformat() + "T00:00:00+02:00"
    fin = (dia + datetime.timedelta(days=1)).isoformat() + "T00:00:00+02:00"
    r = svc.events().list(calendarId=CALENDAR, timeMin=ini, timeMax=fin,
                          privateExtendedProperty="cos_timebox=1",
                          singleEvents=True, maxResults=50).execute()
    return r.get("items", [])


def _crear(svc, dia, desde, hasta, titulo, cuerpo, tarea_id, clase=None):
    ev = {
        "summary": "%s %s" % (MARCA, titulo),
        "description": cuerpo,
        "start": {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(desde)),
                  "timeZone": "Europe/Madrid"},
        "end":   {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(hasta)),
                  "timeZone": "Europe/Madrid"},
        "transparency": "transparent",     # LIBRE: no bloquea invitaciones
        "extendedProperties": {"private": {"cos_timebox": "1", "tarea": tarea_id,
                                           "clase": clase or ""}},
    }
    return svc.events().insert(calendarId=CALENDAR, body=ev).execute()


# ------------------------------------------------------------------ los huecos
def _aplicar_config(cfg):
    """Los numeros que Benjamin puede querer mover viven en config.json."""
    global VENTANA, ALMUERZO, DESPLAZA_MIN, HOLGURA_MIN, REVISION_MIN
    c = cfg.get("timebox") or {}
    try:
        VENTANA = tuple(c.get("ventana", VENTANA))
        # 27/10/2026: el almuerzo vive en config.jornada.almuerzo (null = sin veto).
        ALMUERZO = almuerzo(cfg) or ("00:00", "00:00")
        DESPLAZA_MIN = int(c.get("desplazamiento_min", DESPLAZA_MIN))
        HOLGURA_MIN = int(c.get("holgura_min", HOLGURA_MIN))
        REVISION_MIN = int(c.get("revision_min", REVISION_MIN))
    except Exception as e:
        log("timebox: config rara, sigo con los valores por defecto (%s)" % e)


def _ocupado(dispo, dia):
    """Minutos ocupados del dia, incluidos los desplazamientos.

    Fuente: availability.json, que sale de la base local de Calendario y ve los
    NUEVE calendarios (el conector solo veria libre/ocupado de uno). Contrapartida
    conocida: si el Mac aun no ha sincronizado un borrado, aqui sigue ocupado.
    """
    fecha = dia.isoformat()
    for ev in dispo.get("all_day_events", []) or []:
        if fecha in json.dumps(ev, ensure_ascii=False) and SIN_JORNADA.search(
                json.dumps(ev, ensure_ascii=False)):
            return None                     # dia sin jornada: no se bloquea nada
    fuera = []
    for b in dispo.get("busy_blocks", []):
        if not str(b.get("start", "")).startswith(fecha):
            continue
        if b.get("all_day"):
            return None
        ini, fin = _m(b["start"][11:16]), _m(b["end"][11:16])
        loc = (b.get("location") or "").strip()
        if loc and not URL.match(loc):
            ini -= DESPLAZA_MIN
            fin += DESPLAZA_MIN
        else:
            fin += HOLGURA_MIN              # aire tras una reunion
        fuera.append((max(0, ini), fin))
    a, b2 = ALMUERZO
    fuera.append((_m(a), _m(b2)))
    return sorted(fuera)


def _huecos(ocupado, ventana=None):
    """ventana = (ini, fin) del dia segun config.jornada; sin ella, VENTANA de reserva."""
    ventana = ventana or VENTANA
    ini, fin = _m(ventana[0]), _m(ventana[1])
    libres, cursor = [], ini
    for a, b in ocupado:
        if b <= cursor or a >= fin:
            continue
        if a > cursor:
            libres.append((cursor, min(a, fin)))
        cursor = max(cursor, b)
        if cursor >= fin:
            break
    if cursor < fin:
        libres.append((cursor, fin))
    return [(a, b) for a, b in libres if b - a >= 20]


def _colocar(libres, minutos, antes_de=None):
    """Devuelve (desde, hasta) y consume el hueco. None si no cabe."""
    for i, (a, b) in enumerate(libres):
        arranque = a
        if antes_de is not None and arranque + minutos > antes_de:
            continue
        if b - arranque >= minutos:
            libres[i] = (arranque + minutos, b)
            return arranque, arranque + minutos
    return None


def _mayor(libres, minutos):
    mejor = None
    for i, (a, b) in enumerate(libres):
        if b - a >= minutos and (mejor is None or (b - a) > (libres[mejor][1] - libres[mejor][0])):
            mejor = i
    if mejor is None:
        return None
    a, b = libres[mejor]
    libres[mejor] = (a + minutos, b)
    return a, a + minutos


# ------------------------------------------------------------------ selección
def _dias_a(fecha, hoy):
    try:
        return (datetime.date.fromisoformat(str(fecha)[:10]) - hoy).days
    except Exception:
        return None


def _duracion(t):
    d = t.get("duracion_min")
    try:
        d = int(d)
    except Exception:
        d = DUR_DEF
    d = max(DUR_MIN, min(DUR_MAX, d))
    return int(round(d / 15.0) * 15)


def _tarea_del_dia(tareas, objetivo):
    vivas = [t for t in tareas
             if t.get("estado") in ("next", "in_progress", "inbox")
             and not t.get("archivado")]
    def orden(t):
        d = _dias_a(t.get("deadline"), objetivo)
        urgente = 1 if (d is not None and d <= 2) else 0
        return (-urgente, -(t.get("score") or 0))
    vivas.sort(key=orden)
    return vivas[0] if vivas else None


def _revisiones(tareas, estado, objetivo):
    recientes = estado.get("revisiones_recientes") or {}
    def fresca(t):
        f = recientes.get(t.get("id"))
        d = _dias_a(f, objetivo)
        return d is None or abs(d) > NO_REPETIR_REVISION_DIAS
    rev = [t for t in tareas
           if t.get("estado") == "review" and not t.get("archivado")
           and (t.get("entregable") or t.get("enlace"))]
    rev.sort(key=lambda t: -(t.get("score") or 0))
    frescas = [t for t in rev if fresca(t)]
    return (frescas or rev)[:2]


def _cuerpo_tarea(t, objetivo):
    d = _dias_a(t.get("deadline"), objetivo)
    lineas = ["Timebox del CoS. Score %s." % t.get("score")]
    if d is not None:
        lineas[0] += " Vence %s (%s)." % (t.get("deadline"),
                                          "en %d dias" % d if d >= 0 else "vencida hace %d dias" % -d)
    lineas += ["", "Tarea %s — %s" % (t.get("id"), t.get("titulo") or "")]
    if t.get("siguiente_accion"):
        lineas += ["", "Siguiente accion: " + t["siguiente_accion"][:400]]
    ent = t.get("entregable") or t.get("enlace")
    if ent:
        lineas += ["", "Fichero: " + str(ent)[:250]]
    lineas += ["", "Al terminar, marcalo en el Tablero. Mientras siga abierta, la tarea "
                   "viaja entera en cada pasada."]
    return "\n".join(lineas)


def _titulo(clase, t):
    return ("Revision · %s (%s)" if clase == "revision"
            else "Tarea del dia · %s (%s)") % ((t.get("titulo") or "")[:70], t.get("id"))


# ------------------------------------------------------------------ mantenimiento
# 17/11/2026 (Benjamin, COS-20261117-S1). Antes el timebox solo trabajaba por la
# tarde: si una tarea se cerraba por la mañana, su bloque seguia en el calendario
# (caso: "Llamar a Antonio de Aramark", 17/11 13:25, tarea ya done). Ahora, en
# CADA pasada:
#   · se quita el bloque propio cuya tarea ya no esta viva (cerrada, en espera,
#     aplazada, archivada), salvo que el bloque ya haya terminado (queda de
#     historico);
#   · si el hueco liberado empieza dentro de >= margen_sustitucion_min, se pone en
#     el MISMO hueco la siguiente tarea con el criterio de la tarde. Nunca se
#     alarga el hueco ni se reordena el dia: solo se rellena lo que se libera.
#   · un bloque cuya tarea no aparece en master_todo ni en ningun archivo NO se
#     toca: sin pruebas de que este cerrada, no se borra (S3).
#   · si availability.json muestra algo nuevo encima del hueco, no se sustituye.
ESTADOS_TAREA = ("next", "in_progress", "inbox")


def _clase_ev(ev):
    priv = (ev.get("extendedProperties") or {}).get("private") or {}
    if priv.get("clase") in ("tarea", "revision"):
        return priv["clase"]
    s = ev.get("summary") or ""
    if s.startswith(MARCA + " Tarea del dia"):
        return "tarea"
    if s.startswith(MARCA + " Revision"):
        return "revision"
    return None


def _dia_min(ev, clave):
    from zoneinfo import ZoneInfo
    s = (ev.get(clave) or {}).get("dateTime")
    if not s:
        return None
    dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("Europe/Madrid"))
    dt = dt.astimezone(ZoneInfo("Europe/Madrid"))
    return dt.date(), dt.hour * 60 + dt.minute


def _archivadas(ids):
    import glob
    vistos = set()
    for f in glob.glob(os.path.join(GLOBAL, "master_todo_archivo_*.json")):
        try:
            d = leer_json_estricto(f)
        except Exception:
            continue
        lista = d.get("tasks") if isinstance(d, dict) else d
        for t in lista or []:
            if isinstance(t, dict) and t.get("id") in ids:
                vistos.add(t["id"])
    return vistos


def _viva(t, clase):
    if not t or t.get("archivado"):
        return False
    if clase == "tarea":
        return t.get("estado") in ESTADOS_TAREA
    return t.get("estado") == "review"


def _ocupado_sin(dispo, dia, a, b):
    """_ocupado sin el propio bloque recien quitado (availability.json puede ir atrasado)."""
    ini = "%sT%s" % (dia.isoformat(), _hhmm(a))
    d2 = dict(dispo)
    d2["busy_blocks"] = [x for x in dispo.get("busy_blocks", [])
                         if not (str(x.get("start", "")).startswith(ini)
                                 and str(x.get("titulo") or "").startswith(MARCA))]
    return _ocupado(d2, dia)


def _anotar_informe(cambios, ahora):
    try:
        L = ["", "## Cambios durante el dia (%s)" % ahora.strftime("%d/%m %H:%M"), ""]
        for c in cambios:
            linea = "- %s %s · quitado `%s` (%s)" % (c["dia"], c["hueco"], c["quitada"], c["motivo"])
            if c.get("sustituta"):
                linea += " → puesto `%s`" % c["sustituta"]
            elif c.get("por_que_no"):
                linea += " · sin sustituta: %s" % c["por_que_no"]
            L.append(linea)
        with open(INFORME, "a", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    except Exception:
        pass


def _limpiar_aviso(por_id):
    """Leccion 30 (15/10): el aviso de la tarde no se reescribia al cerrar la tarea."""
    try:
        if not os.path.exists(AVISO):
            return
        av = leer_json_estricto(AVISO)
        ts = av.get("tareas") or []
        quedan = [x for x in ts if _viva(por_id.get(x.get("id")), "tarea")]
        if len(quedan) != len(ts):
            av["tareas"] = quedan
            escribir_json(AVISO, av)
    except Exception as e:
        log("timebox: no pude limpiar el aviso (%s)" % e)


def mantener(cfg, svc=None, ahora=None):
    if not _cfg(cfg, "mantener", True):
        return {"ok": True, "motivo": "mantenimiento desactivado en config"}
    from zoneinfo import ZoneInfo
    _aplicar_config(cfg)
    ahora = ahora or datetime.datetime.now(ZoneInfo("Europe/Madrid"))
    hoy, ahora_min = ahora.date(), ahora.hour * 60 + ahora.minute
    margen = int(_cfg(cfg, "margen_sustitucion_min", 30))
    tareas = leer_json_estricto(TODO)["tasks"]
    por_id = {t.get("id"): t for t in tareas if isinstance(t, dict)}
    _limpiar_aviso(por_id)
    cambios = []
    with Cerrojo("timebox"):
        estado, aviso = leer_estado(SELLO)
        dias = [hoy]
        manana = hoy + datetime.timedelta(days=1)
        if estado.get("dia_objetivo") == manana.isoformat():
            dias.append(manana)
        svc = svc or _servicio()
        dispo = None
        for dia in dias:
            bloques = []
            for ev in _mios_del_dia(svc, dia):
                clase = _clase_ev(ev)
                tid = ((ev.get("extendedProperties") or {}).get("private") or {}).get("tarea")
                ini, fin = _dia_min(ev, "start"), _dia_min(ev, "end")
                if clase and tid and ini and fin and ini[0] == dia:
                    bloques.append((ev, clase, tid, ini[1], fin[1]))
            if not bloques:
                continue
            desconocidas = {b[2] for b in bloques if b[2] not in por_id}
            archivadas = _archivadas(desconocidas) if desconocidas else set()
            puestas = {b[2] for b in bloques}
            for ev, clase, tid, a, b in bloques:
                if dia == hoy and b <= ahora_min:
                    continue
                t = por_id.get(tid)
                if t is None and tid not in archivadas:
                    continue
                if _viva(t, clase):
                    continue
                svc.events().delete(calendarId=CALENDAR, eventId=ev["id"]).execute()
                puestas.discard(tid)
                c = {"dia": dia.isoformat(), "hueco": "%s-%s" % (_hhmm(a), _hhmm(b)),
                     "clase": clase, "quitada": tid,
                     "motivo": (t or {}).get("estado") or "archivada", "sustituta": None}
                cambios.append(c)
                if dia == hoy and a < ahora_min + margen:
                    c["por_que_no"] = "el hueco empieza en menos de %d min" % margen
                    continue
                if dispo is None:
                    dispo = leer_json_estricto(DISPO)
                ocu = _ocupado_sin(dispo, dia, a, b)
                if ocu is None or any(x < b and y > a for x, y in ocu):
                    c["por_que_no"] = "el hueco ya no esta libre en el calendario"
                    continue
                candidatas = [x for x in tareas if isinstance(x, dict)
                              and x.get("id") not in puestas and x.get("id") != tid]
                nueva, mins = None, b - a
                if clase == "tarea":
                    nueva = _tarea_del_dia(candidatas, dia)
                    if nueva:
                        mins = min(_duracion(nueva), b - a)
                        if mins < DUR_MIN:
                            nueva = None
                else:
                    revs = _revisiones(candidatas, estado, dia)
                    nueva = revs[0] if revs else None
                if not nueva:
                    c["por_que_no"] = "no hay otra tarea candidata"
                    continue
                _crear(svc, dia, a, a + mins, _titulo(clase, nueva),
                       _cuerpo_tarea(nueva, dia), nueva.get("id") or "", clase)
                puestas.add(nueva.get("id"))
                c["sustituta"] = nueva.get("id")
                if clase == "revision":
                    rec = estado.get("revisiones_recientes") or {}
                    rec[nueva.get("id")] = dia.isoformat()
                    estado["revisiones_recientes"] = rec
        if cambios:
            hist = (estado.get("mantenimiento") or {}).get("cambios") or []
            estado["mantenimiento"] = {"ultimo": ahora.isoformat(timespec="minutes"),
                                       "cambios": (hist + cambios)[-20:]}
            escribir_json(SELLO, estado)
            _anotar_informe(cambios, ahora)
            log("timebox mantener: %d bloque(s) quitados, %d sustituidos"
                % (len(cambios), sum(1 for c in cambios if c.get("sustituta"))))
    return {"ok": True, "cambios": cambios}


# ------------------------------------------------------------------ entrada
def _motivo_legible(e):
    """HttpError -> 'HTTP 403 — <motivo de Google>'. Resto -> str(e) recortado."""
    resp = getattr(e, "resp", None)
    if resp is not None and hasattr(e, "reason"):
        det = ""
        try:
            det = " [" + ", ".join(str(d.get("reason")) for d in (e.error_details or []) if isinstance(d, dict)) + "]"
        except Exception:
            det = ""
        return ("HTTP %s — %s%s" % (getattr(resp, "status", "?"), e.reason, det))[:600]
    return str(e)[:600]


def run():
    cfg = load_config()
    if not _cfg(cfg, "activo", True):
        return {"ok": True, "motivo": "timebox desactivado en config"}
    # 17/11/2026: el mantenimiento corre en todas las pasadas. Un fallo aqui no
    # para la planificacion de la tarde, pero deja rastro en el log y en el sello.
    mant = None
    try:
        mant = mantener(cfg)
    except Exception as e:
        log("timebox mantener ERROR: %s" % _motivo_legible(e))
        mant = {"ok": False, "motivo": _motivo_legible(e)}
    ahora = datetime.datetime.now()
    if (ahora.hour < int(_cfg(cfg, "hora", HORA_CORRE))
            and not os.environ.get("AICOS_TIMEBOX_AHORA")):
        return {"ok": True, "motivo": "todavia no es la ventana de la tarde",
                "mantenimiento": mant,
                # escalares: pipeline_status.json descarta listas y dicts del detalle
                "mant_ok": bool((mant or {}).get("ok")),
                "mant_cambios": len((mant or {}).get("cambios") or []),
                "mant_error": (mant or {}).get("motivo") if not (mant or {}).get("ok") else None}
    objetivo = (ahora + datetime.timedelta(days=1)).date()
    _aplicar_config(cfg)

    try:
        with Cerrojo("timebox"):
            estado, aviso = leer_estado(SELLO)
            if aviso:
                log("timebox: %s" % aviso)
            if estado.get("dia_objetivo") == objetivo.isoformat():
                return {"ok": True, "motivo": "el %s ya esta planificado" % objetivo}

            # Sabado y domingo no se bloquean (regla de Benjamin, 11/10/2026).
            # Se sella el dia para no reintentar cada 30 min; el lunes lo
            # planifica la pasada del domingo por la tarde.
            if objetivo.weekday() >= 5:
                estado["dia_objetivo"] = objetivo.isoformat()
                escribir_json(SELLO, estado)
                _informe([], objetivo, "fin de semana: no se bloquea nada")
                return {"ok": True, "bloques": 0, "motivo": "fin de semana"}

            dispo = leer_json_estricto(DISPO)
            tareas = leer_json_estricto(TODO)["tasks"]
            ocupado = _ocupado(dispo, objetivo)
            if ocupado is None:
                estado["dia_objetivo"] = objetivo.isoformat()
                escribir_json(SELLO, estado)
                _informe([], objetivo, "dia sin jornada: no se bloquea nada")
                return {"ok": True, "bloques": 0, "motivo": "dia sin jornada"}

            # 27/10/2026: franja del dia desde config.jornada (lunes 09:30-16:45,
            # ... viernes corto/largo segun evento 'Paloma libre'). Sin entrada -> reserva.
            ventana = jornada(objetivo, cfg, dispo.get("all_day_events")) or VENTANA
            log("timebox: jornada del %s %s-%s" % (objetivo, ventana[0], ventana[1]))
            libres = _huecos(ocupado, ventana)
            svc = _servicio()

            # Idempotencia: los bloques propios del dia objetivo se retiran y se
            # vuelven a colocar. Solo los propios, identificados por la marca.
            for ev in _mios_del_dia(svc, objetivo):
                svc.events().delete(calendarId=CALENDAR, eventId=ev["id"]).execute()

            puestos, pendientes = [], []

            # 1) las dos revisiones, preferentemente por la mañana
            revs = _revisiones(tareas, estado, objetivo)
            tarde = []
            for t in revs:
                hueco = _colocar(libres, REVISION_MIN, antes_de=_m("14:00"))
                if hueco:
                    puestos.append(("revision", t, hueco))
                else:
                    tarde.append(t)

            # 2) la tarea del dia, en el hueco mas ancho que la admita
            td = _tarea_del_dia(tareas, objetivo)
            if td:
                mins = _duracion(td)
                hueco = _mayor(libres, mins)
                if not hueco and (_dias_a(td.get("deadline"), objetivo) or 99) <= 2:
                    # Una tarea vencida que pide 60 min y nunca encuentra 60 min
                    # se aplazaria para siempre, avisando cada dia sin que pase
                    # nada. Medido el 23/09: el hueco mas ancho era de 50 min y
                    # la tarea de Compass llevaba un mes vencida. Un mordisco de
                    # 30 minutos vale mas que otro aviso.
                    hueco = _mayor(libres, DUR_MIN)
                    if hueco:
                        mins = DUR_MIN
                if hueco:
                    puestos.append(("tarea", td, hueco))
                else:
                    pendientes.append(td)

            # 3) las revisiones que no cupieron por la mañana, por la tarde
            for t in tarde:
                hueco = _colocar(libres, REVISION_MIN)
                if hueco:
                    puestos.append(("revision", t, hueco))
                else:
                    pendientes.append(t)

            puestos.sort(key=lambda p: p[2][0])
            for clase, t, (a, b) in puestos:
                _crear(svc, objetivo, a, b, _titulo(clase, t),
                       _cuerpo_tarea(t, objetivo), t.get("id") or "", clase)

            # aviso: lo urgente que no cupo NO desaparece en silencio
            urgentes = [t for t in pendientes
                        if (_dias_a(t.get("deadline"), objetivo) or 99) <= 2]
            if urgentes:
                escribir_json(AVISO, {
                    "dia": objetivo.isoformat(),
                    "motivo": "sin hueco libre para tareas con vencimiento <= 2 dias",
                    "tareas": [{"id": t.get("id"), "titulo": t.get("titulo"),
                                "deadline": t.get("deadline")} for t in urgentes]})
            elif os.path.exists(AVISO):
                escribir_json(AVISO, {"dia": objetivo.isoformat(), "tareas": []})

            rec = estado.get("revisiones_recientes") or {}
            for clase, t, _h in puestos:
                if clase == "revision":
                    rec[t.get("id")] = objetivo.isoformat()
            estado["revisiones_recientes"] = rec
            estado["dia_objetivo"] = objetivo.isoformat()
            estado["ultimo"] = {"bloques": len(puestos), "sin_hueco": len(pendientes)}
            escribir_json(SELLO, estado)
            _informe(puestos, objetivo, None, pendientes)
            log("timebox %s: %d bloques, %d sin hueco"
                % (objetivo, len(puestos), len(pendientes)))
            return {"ok": True, "dia": objetivo.isoformat(),
                    "bloques": len(puestos), "sin_hueco": len(pendientes)}
    except PuenteError as e:
        log("timebox no corre: %s" % e)
        _informe_fallo(objetivo, str(e))
        return {"ok": False, "motivo": str(e)}
    except Exception as e:
        # 30/09/2026: str(HttpError) empieza por la URL entera y el corte a 300
        # caracteres se comia justo el motivo ("Google Ca..."). Primero el motivo.
        m = _motivo_legible(e)
        log("timebox ERROR: %s" % m)
        _informe_fallo(objetivo, m)
        return {"ok": False, "motivo": m}


def _informe_fallo(dia, motivo):
    # 24/09/2026: el 23/09 la etapa fallo en cada pasada de la tarde y nadie lo vio:
    # el motivo solo iba a pipeline.log y pipeline_status.json se pisa cada 30 min.
    # Un fallo tiene que dejar rastro donde Benjamin y el Brief miran (lessons.md,
    # los fallos caros son los silenciosos).
    try:
        _informe([], dia, "**FALLO — no se ha colocado ningun bloque.** Motivo: %s" % motivo)
    except Exception:
        pass


def _informe(puestos, dia, nota=None, pendientes=()):
    L = ["# Timebox — %s" % dia.strftime("%d/%m/%Y"), "",
         "_Generado %s. Los bloques estan marcados como LIBRES: te reservan el tiempo "
         "pero no impiden que alguien te invite._" % datetime.datetime.now().strftime("%d/%m %H:%M"), ""]
    if nota:
        L += [nota, ""]
    if not puestos and not nota:
        L += ["No cabia ningun bloque. Los intentos se repiten manana para pasado manana.", ""]
    for clase, t, (a, b) in puestos:
        L.append("- **%s–%s** · %s · `%s` %s" % (_hhmm(a), _hhmm(b),
                 "Revision" if clase == "revision" else "Tarea del dia",
                 t.get("id"), (t.get("titulo") or "")[:80]))
    if pendientes:
        L += ["", "## Sin hueco (caducan, se reintentan manana)", ""]
        for t in pendientes:
            L.append("- `%s` %s%s" % (t.get("id"), (t.get("titulo") or "")[:80],
                     " — **vence %s**" % t.get("deadline") if t.get("deadline") else ""))
    with open(INFORME, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


if __name__ == "__main__":
    # AICOS_TIMEBOX_AUTORIZAR=1 -> solo abre el navegador y guarda el token.
    # No planifica: la autorizacion se hace de dia y la planificacion de noche,
    # asi que mezclarlas hacia que el guardian de la hora abortara antes de
    # llegar al navegador (22/09/2026).
    if os.environ.get("AICOS_TIMEBOX_AUTORIZAR"):
        try:
            svc = _servicio()
            cal = svc.calendars().get(calendarId=CALENDAR).execute()
            print(json.dumps({"ok": True, "autorizado": cal.get("id"),
                              "token": os.path.join(TOKENS_DIR, TOKEN + ".json"),
                              "siguiente": "nada mas que hacer: a partir de las %d:00 "
                                           "la pasada planifica el dia siguiente. Para "
                                           "forzarlo ya: AICOS_TIMEBOX_AHORA=1 python3 "
                                           "timebox.py" % HORA_CORRE},
                             ensure_ascii=False, indent=1))
        except Exception as e:
            print(json.dumps({"ok": False, "motivo": str(e)}, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(run(), ensure_ascii=False, indent=1))
