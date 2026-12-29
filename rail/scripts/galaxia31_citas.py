"""galaxia31_citas.py (28/12/2026): citas pactadas por WhatsApp -> bloque en el calendario IBN.

Por que existe: el 22/12 Benjamin quedo por WhatsApp con Susana (620 27 32 46) el lunes 28/12 a las 10:00 en el solar.
La cita no entro en ningun calendario y la clienta se quedo esperando. El raiL solo planificaba llamadas y mensajes
desde las fechas del Excel; no leia citas de las conversaciones.

Que hace: lee WS_WhyMalaga/galaxia_whatsapp.json (solo lectura), busca en los ultimos 10 dias de cada chat mensajes con
pinta de cita (dia y hora), pregunta al juez si hay una cita CONCRETA (dia y hora exactos) y, si la hay y no es pasada,
crea un bloque OCUPADO en el calendario IBN con marca privada cos_cita=1. Si la cita cambia o se cancela, mueve o borra
SOLO su propio bloque. No escribe en el Excel ni en los chats; no envia nada.
Solo cuenta citas con hora exacta: "mañana por la mañana te llamo" no es cita.
Uso: python3 galaxia31_citas.py [--dry-run]
"""
import os, re, sys, json, hashlib, datetime
from zoneinfo import ZoneInfo

from config import AICOS_ROOT, log

WA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_whatsapp.json")
ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia31_citas_estado.json")
CALENDAR = "benjamin@iberian-nexus.com"
DIAS = 10
MAX_LLM = 4
DURACION = {"visita": 60, "llamada": 15}
HORA_MIN, HORA_MAX = 7 * 60 + 30, 21 * 60 + 30
# 28/12/2026: tambien ingles y aleman, y horas tipo 12h00 / 12.00h / 12 Uhr (antes se escapo la llamada con Lucia del 30/12 a las 12:00)
PINTA = re.compile(r"(\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|ma[nñ]ana|hoy|pasado|monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|morgen|heute|übermorgen)\b|\b\d{1,2}[:.h]\d{2}(?!\d)|\b\d{1,2}\s?(h|am|pm|uhr)\b|\ba las \d{1,2}|\bat \d{1,2}|\bum \d{1,2}|\d{1,2}/\d{1,2}|\bthe \d{1,2}\s?(st|nd|rd|th)?\b|\b\d{1,2}\.\s?(januar|februar|jänner)\b)", re.I)
CLAVE = re.compile(r"(\ba las \d{1,2}|\bat \d{1,2}|\bum \d{1,2}|\b\d{1,2}[:.h]\d{2}(?!\d)|\b\d{1,2}\s?(h|am|pm|uhr)\b|nos vemos|quedamos|cita|visita|solar|oficina|llamada|reuni[oó]n|\bte llamo\b|\bme llamas\b|\bcall\b|\bmeet(ing)?\b|\bvisit\b|appointment|\banruf|\btermin\b|\btreffen\b|telefonieren)", re.I)

SISTEMA = ("Eres el asistente de Benjamin Bartsch (inmobiliaria WhyMalaga, promocion Galaxia 31 en Malaga). Lees el final de una "
           "conversacion de WhatsApp con un lead y dices si Benjamin y el lead han PACTADO una cita con dia y hora exactos: "
           "una visita al solar o a la oficina (tipo 'visita') o una llamada a una hora exacta (tipo 'llamada'). "
           "Reglas: si falta la hora exacta (por ejemplo 'mañana por la mañana'), hay_cita=false. Si el lead propone y Benjamin aun no "
           "acepta, hay_cita=false. Si despues se cancela o se cambia, vale lo ultimo acordado; si se cancela, cancelada=true. "
           "Resuelve 'mañana', 'el lunes' etc. con la fecha de cada mensaje (ISO) y devuelve la fecha ISO AAAA-MM-DD. "
           "Hora local de Madrid en HH:MM de 24 h. No inventes nada: si dudas, hay_cita=false. Responde solo con el JSON.")
ESQUEMA = ('{"hay_cita": true|false, "tipo": "visita"|"llamada", "fecha": "AAAA-MM-DD", "hora": "HH:MM", '
           '"lugar": "texto corto o vacio", "cancelada": true|false, "motivo": "una frase"}')


def _estado():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def _guardar(d):
    json.dump(d, open(ESTADO, "w"), ensure_ascii=False, indent=1)


def _recientes(chat, ahora):
    desde = (ahora - datetime.timedelta(days=DIAS)).isoformat()
    ms = [m for m in (chat.get("mensajes") or []) if isinstance(m, dict) and str(m.get("fecha", "")) >= desde and (m.get("texto") or "").strip()]
    return ms[-14:]


def _valida(dato, hoy_dt):
    """(cita|None, motivo). Valida con codigo lo que dice el juez."""
    if not isinstance(dato, dict):
        return None, "sin respuesta"
    if dato.get("cancelada"):
        return {"cancelada": True}, "cancelada"
    if not dato.get("hay_cita"):
        return None, str(dato.get("motivo") or "sin cita")
    try:
        f = datetime.date.fromisoformat(str(dato.get("fecha")))
        hh, mm = [int(x) for x in str(dato.get("hora")).split(":")[:2]]
    except Exception:
        return None, "fecha u hora no validas"
    mins = hh * 60 + mm
    if not (HORA_MIN <= mins <= HORA_MAX):
        return None, "hora fuera de rango"
    if f > hoy_dt.date() + datetime.timedelta(days=60):
        return None, "fecha demasiado lejana"
    tipo = "llamada" if dato.get("tipo") == "llamada" else "visita"
    return {"fecha": f.isoformat(), "hora": "%02d:%02d" % (hh, mm), "tipo": tipo, "lugar": str(dato.get("lugar") or "")[:80]}, "ok"


def _eventos_cita(svc, lead_id):
    out, tok = [], None
    while True:
        r = svc.events().list(calendarId=CALENDAR, privateExtendedProperty="cos_cita_lead=%s" % lead_id, singleEvents=True,
                              maxResults=50, pageToken=tok).execute()
        out += [e for e in r.get("items", []) if e.get("status") != "cancelled"]
        tok = r.get("nextPageToken")
        if not tok:
            break
    return out


def _body(chat, c):
    f = datetime.date.fromisoformat(c["fecha"])
    h0 = int(c["hora"][:2]) * 60 + int(c["hora"][3:])
    h1 = h0 + DURACION[c["tipo"]]
    nombre = chat.get("nombre") or chat.get("lead")
    tel = str(chat.get("telefono") or "")
    digitos = re.sub(r"\D", "", tel)
    titulo = ("⏳ 🤝 Visita · %s" if c["tipo"] == "visita" else "⏳ 📞 Llamada pactada · %s") % nombre
    desc = ("%s · %s\nCita pactada por WhatsApp: %s a las %s%s.\nLead: %s\nAnotada por el CoS desde el chat; si cambia, avisa en el chat de Galaxia."
            % (nombre, tel, f.strftime("%d/%m/%Y"), c["hora"], (" · " + c["lugar"]) if c.get("lugar") else "", chat.get("lead")))
    body = {"summary": titulo, "description": desc,
            "start": {"dateTime": "%sT%02d:%02d:00" % (f.isoformat(), h0 // 60, h0 % 60), "timeZone": "Europe/Madrid"},
            "end": {"dateTime": "%sT%02d:%02d:00" % (f.isoformat(), h1 // 60, h1 % 60), "timeZone": "Europe/Madrid"},
            "extendedProperties": {"private": {"cos_cita": "1", "cos_cita_lead": str(chat.get("lead")), "cos_cita_clave": "%s %s" % (c["fecha"], c["hora"])}}}
    if digitos:
        body["location"] = "tel:+%s" % (digitos if len(digitos) > 9 else "34" + digitos)
    return body


def run(dry=False):
    ahora = datetime.datetime.now(ZoneInfo("Europe/Madrid"))
    try:
        wa = json.load(open(WA))
    except Exception as e:
        log("galaxia31_citas: no leo galaxia_whatsapp.json (%s)" % e)
        return dict(ok=False)
    est = _estado()
    res = dict(ok=True, revisados=0, juez=0, citas=[], creados=0, movidos=0, borrados=0)
    svc = None
    llm = None
    for chat in wa.get("leads", []):
        lid = chat.get("lead")
        ms = _recientes(chat, ahora)
        if not ms or not any(m.get("quien") == "Benjamin" for m in ms):
            continue
        if not any(CLAVE.search(m["texto"]) and PINTA.search(m["texto"]) for m in ms):
            continue
        res["revisados"] += 1
        hu = hashlib.sha1(json.dumps([(m["fecha"], m["texto"]) for m in ms], ensure_ascii=False).encode()).hexdigest()[:16]
        prev = est.get(lid) or {}
        if prev.get("huella") == hu:
            cita = prev.get("cita")
        else:
            if res["juez"] >= MAX_LLM:
                continue
            try:
                import llm as _llm
                llm = _llm
                if not (llm.disponible() and llm.presupuesto_restante() > 0):  # 29/12/2026: las citas van primero; los textos paran antes
                    log("galaxia31_citas: juez no disponible")
                    continue  # 28/12/2026: antes break; dejaba sin procesar los chats con la cita ya en cache
                res["juez"] += 1
                usuario = json.dumps({"hoy": ahora.strftime("%Y-%m-%d %A %H:%M"),
                                      "mensajes": [{"fecha": m["fecha"][:16], "quien": m.get("quien"), "texto": m["texto"][:400]} for m in ms]},
                                     ensure_ascii=False)
                dato, motivo = llm.preguntar_json(SISTEMA, usuario, max_tokens=300, esquema_pista=ESQUEMA, proposito="whatsapp")
            except Exception as e:
                log("galaxia31_citas: juez fallo en %s (%s)" % (lid, e))
                continue
            cita, why = _valida(dato, ahora)
            est[lid] = {"huella": hu, "cita": cita, "nombre": chat.get("nombre"), "ts": ahora.isoformat(timespec="seconds"), "why": why}
        if not cita:
            continue
        res["citas"].append({"lead": lid, "nombre": chat.get("nombre"), "cita": cita})
        # fin de la cita: si ya paso, no se crea nada
        if not cita.get("cancelada"):
            fin = datetime.datetime.fromisoformat("%sT%s:00" % (cita["fecha"], cita["hora"])).replace(tzinfo=ZoneInfo("Europe/Madrid")) \
                + datetime.timedelta(minutes=DURACION[cita["tipo"]])
            if fin < ahora:
                continue
        if dry:
            continue
        try:
            if svc is None:
                import timebox
                svc = timebox._servicio()
            propios = _eventos_cita(svc, lid)
            if cita.get("cancelada"):
                for e in propios:
                    svc.events().delete(calendarId=CALENDAR, eventId=e["id"]).execute()
                    res["borrados"] += 1
                continue
            clave = "%s %s" % (cita["fecha"], cita["hora"])
            if any((e.get("extendedProperties", {}).get("private", {}) or {}).get("cos_cita_clave") == clave for e in propios):
                continue
            body = _body(chat, cita)
            if propios:
                svc.events().patch(calendarId=CALENDAR, eventId=propios[0]["id"], body=body).execute()
                res["movidos"] += 1
                for e in propios[1:]:
                    svc.events().delete(calendarId=CALENDAR, eventId=e["id"]).execute()
            else:
                svc.events().insert(calendarId=CALENDAR, body=body).execute()
                res["creados"] += 1
        except Exception as e:
            log("galaxia31_citas: calendario fallo en %s (%s)" % (lid, e))
            res["ok"] = False
    if not dry:
        _guardar(est)
        log("galaxia31_citas: %s" % json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    out = run(dry="--dry-run" in sys.argv)
    print(json.dumps(out, ensure_ascii=False, indent=1))
