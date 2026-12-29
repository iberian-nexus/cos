"""embudo_citas.py (28/12/2026): citas pactadas por WhatsApp en las propiedades del motor de embudos -> bloque en el calendario IBN.

Por que existe: el 28/12 se paso una cita de Galaxia 31 que solo estaba en el WhatsApp. El chat de Galaxia anadio
galaxia31_citas.py; Benjamin pidio lo mismo para el motor general. Este modulo reutiliza la validacion, el texto del juez
y el bloque de galaxia31_citas.py (sin tocarlo) y lee WS_WhyMalaga/embudos_whatsapp.json (lo escribe embudo.py).

Vale para clientes y para propietarios (firma, visita a la vivienda, llamada a hora fija). Solo citas con dia y hora exactos.
Bloque OCUPADO en IBN, marca privada cos_cita=1 y cos_cita_lead=<clave>:<contacto> (no choca con los de Galaxia).
Si la cita cambia, mueve su propio bloque; si se cancela, lo borra. No escribe en el CRM ni en el Excel; no envia nada.
Uso: python3 embudo_citas.py [--dry-run]
"""
import os, sys, json, hashlib, datetime
from zoneinfo import ZoneInfo

from config import AICOS_ROOT, log
import galaxia31_citas as gc

WA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "embudos_whatsapp.json")
CONF = os.path.join(AICOS_ROOT, "2_Ajustes", "embudos.json")
ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "embudo_citas_estado.json")
SISTEMA = gc.SISTEMA.replace("promocion Galaxia 31 en Malaga", "propiedades en venta y captacion de propietarios") \
    .replace("con un lead", "con un cliente o con un propietario") \
    .replace("una visita al solar o a la oficina", "una visita a la propiedad, a la oficina o una reunion de firma")


def _estado():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def chats_embudo():
    """Lista de chats con la forma de galaxia_whatsapp.json: lead, nombre, telefono, mensajes."""
    wa = json.load(open(WA))
    try:
        props = json.load(open(CONF)).get("propiedades") or {}
    except Exception:
        props = {}
    out = []
    for clave, bloques in (wa.get("propiedades") or {}).items():
        corto = (props.get(clave) or {}).get("corto") or clave
        for b in bloques or []:
            nombre = (b.get("nombre") or b.get("lead") or "").split(" ")[0]
            out.append(dict(lead="%s:%s" % (clave, b.get("lead")), nombre="%s · %s" % (nombre, corto),
                            telefono=b.get("telefono") or "", mensajes=b.get("mensajes") or []))
    return out


def run(dry=False):
    ahora = datetime.datetime.now(ZoneInfo("Europe/Madrid"))
    try:
        chats = chats_embudo()
    except Exception as e:
        log("embudo_citas: no leo embudos_whatsapp.json (%s)" % e)
        return dict(ok=False)
    est = _estado()
    res = dict(ok=True, revisados=0, juez=0, citas=[], creados=0, movidos=0, borrados=0)
    svc = None
    for chat in chats:
        lid = chat["lead"]
        ms = gc._recientes(chat, ahora)
        if not ms or not any(m.get("quien") == "Benjamin" for m in ms):
            continue
        if not any(gc.CLAVE.search(m["texto"]) and gc.PINTA.search(m["texto"]) for m in ms):
            continue
        res["revisados"] += 1
        hu = hashlib.sha1(json.dumps([(m["fecha"], m["texto"]) for m in ms], ensure_ascii=False).encode()).hexdigest()[:16]
        prev = est.get(lid) or {}
        if prev.get("huella") == hu:
            cita = prev.get("cita")
        else:
            if res["juez"] >= gc.MAX_LLM:
                continue
            try:
                import llm
                if not (llm.disponible() and llm.presupuesto_restante() > 0):  # 29/12/2026: las citas van primero; los textos paran antes
                    log("embudo_citas: juez no disponible")
                    continue
                res["juez"] += 1
                usuario = json.dumps({"hoy": ahora.strftime("%Y-%m-%d %A %H:%M"),
                                      "mensajes": [{"fecha": m["fecha"][:16], "quien": m.get("quien"), "texto": m["texto"][:400]} for m in ms]},
                                     ensure_ascii=False)
                dato, _ = llm.preguntar_json(SISTEMA, usuario, max_tokens=300, esquema_pista=gc.ESQUEMA, proposito="whatsapp")
            except Exception as e:
                log("embudo_citas: juez fallo en %s (%s)" % (lid, e))
                continue
            cita, why = gc._valida(dato, ahora)
            est[lid] = {"huella": hu, "cita": cita, "nombre": chat["nombre"], "ts": ahora.isoformat(timespec="seconds"), "why": why}
        if not cita:
            continue
        res["citas"].append({"lead": lid, "nombre": chat["nombre"], "cita": cita})
        if not cita.get("cancelada"):
            fin = datetime.datetime.fromisoformat("%sT%s:00" % (cita["fecha"], cita["hora"])).replace(tzinfo=ZoneInfo("Europe/Madrid")) \
                + datetime.timedelta(minutes=gc.DURACION[cita["tipo"]])
            if fin < ahora:
                continue
        if dry:
            continue
        try:
            if svc is None:
                import timebox
                svc = timebox._servicio()
            propios = gc._eventos_cita(svc, lid)
            if cita.get("cancelada"):
                for e in propios:
                    svc.events().delete(calendarId=gc.CALENDAR, eventId=e["id"]).execute()
                    res["borrados"] += 1
                continue
            clave = "%s %s" % (cita["fecha"], cita["hora"])
            if any((e.get("extendedProperties", {}).get("private", {}) or {}).get("cos_cita_clave") == clave for e in propios):
                continue
            body = gc._body(chat, cita)
            body["description"] = body["description"].replace("en el chat de Galaxia", "en el chat de la promoción")
            if propios:
                svc.events().patch(calendarId=gc.CALENDAR, eventId=propios[0]["id"], body=body).execute()
                res["movidos"] += 1
                for e in propios[1:]:
                    svc.events().delete(calendarId=gc.CALENDAR, eventId=e["id"]).execute()
            else:
                svc.events().insert(calendarId=gc.CALENDAR, body=body).execute()
                res["creados"] += 1
        except Exception as e:
            log("embudo_citas: calendario fallo en %s (%s)" % (lid, e))
            res["ok"] = False
    if not dry:
        json.dump(est, open(ESTADO, "w"), ensure_ascii=False, indent=1)
        log("embudo_citas: %s" % json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    print(json.dumps(run(dry="--dry-run" in sys.argv), ensure_ascii=False, indent=1))
