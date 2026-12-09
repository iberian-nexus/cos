#!/usr/bin/env python3
"""galaxia_whatsapp.py — conversaciones de WhatsApp con los leads de Galaxia 31 (05/11/2026).

Para el chat de Galaxia (decision de Benjamin, 05/11/2026, condiciones del chat
de Galaxia). Cada pasada del pipeline:
  1. Lee (solo lee) el Excel de leads de Galaxia: columna A ID, B nombre, C telefono.
  2. Cruza cada telefono, normalizado, con los chats 1:1 de WhatsApp Desktop.
     Si no hay chat por telefono, prueba por nombre y lo marca
     coincidencia "nombre" (no es un hallazgo seguro).
  3. Sobrescribe UN fichero: WS_WhyMalaga/galaxia_whatsapp.json. Nunca crea otro.

Por lead: ultimos 30 mensajes de los ultimos 60 dias, cada uno con su ID estable
de WhatsApp (ZSTANZAID), hora ISO con zona, quien ("Benjamin" | "Lead") y texto.
"truncado": true si entre dos pasadas hubo mas de 30 mensajes nuevos.
"generado" por lead = cuando cambio por ultima vez el bloque de ese lead.
"fallos": leads sin chat por telefono, con motivo.

Escritor unico de galaxia_whatsapp.json: esta etapa. No escribe nada mas.
No pasa por la lista blanca de WhatsApp_Chats.xlsx: el Excel de leads manda.
No crea borradores (eso lo hace el chat de Galaxia).
"""
import json, os, re, shutil, sqlite3, unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from config import AICOS_ROOT, log
from puente_util import escribir_json

TZ = ZoneInfo("Europe/Madrid")
SALIDA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_whatsapp.json")
MAX_MSGS = 30
DIAS = 60
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)


def _excel():
    import galaxia_leads as g
    return os.path.join(g.CARPETA, g.EXCEL)


def _norm_nombre(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]", " ", s.lower()).split()


def norm_tel(v):
    """Digitos con prefijo de pais. 9 cifras espanolas -> 34 delante.
    00xx -> xx. Un numero que no se puede normalizar -> ''."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    d = re.sub(r"\D", "", s)
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9 and d[0] in "6789":
        d = "34" + d
    return d if 10 <= len(d) <= 15 else ""


def _iso(seg):
    try:
        f = float(seg)
        if not 0 < f < 3.2e9:
            return None
        return (APPLE_EPOCH + timedelta(seconds=f)).astimezone(TZ)
    except (TypeError, ValueError, OverflowError):
        return None


class SinColumnaEstado(Exception):
    pass


def inactivo(estado):
    """05/11/2026 (Benjamin): fuera del fichero todo lead en Descartado, Pre-reserva o
    Reserva firme. Se compara normalizado; cualquier variante con 'descart' o
    'reserv' (Reservado, Pre reserva...) cuenta como inactiva."""
    e = "".join(_norm_nombre(estado))
    return "descart" in e or "reserv" in e


def _leads():
    from openpyxl import load_workbook
    wb = load_workbook(_excel(), read_only=True, data_only=True)
    ws = wb["Leads"]
    cab = [" ".join(_norm_nombre(c)) for c in next(ws.iter_rows(min_row=1, max_row=1, values_only=True))]
    col_estado = next((i for i, c in enumerate(cab) if c.split()[:1] == ["estado"]), None)
    if col_estado is None:
        wb.close()
        raise SinColumnaEstado("no encuentro la columna Estado en la hoja Leads")
    # 09/12/2026: estado y fecha de 1er contacto viajan con el lead (para el primer WhatsApp sin chat)
    col_1er = next((i for i, c in enumerate(cab) if c.split()[:1] == ["1er"]), None)
    out = []
    for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        r = list(r) + [None] * (len(cab) + 4)
        lid = str(r[0] or "").strip()
        if not lid:
            continue
        if inactivo(r[col_estado]):
            continue
        nom = str(r[1] or "").strip()
        if nom.lower() in ("(sin nombre)", "sin nombre"):
            nom = ""
        pc = r[col_1er] if col_1er is not None else None
        out.append({"lead": lid, "nombre": nom, "telefono_excel": str(r[2] or "").strip(),
                    "tel": norm_tel(r[2]), "estado": str(r[col_estado] or "").strip(),
                    "primer_contacto": pc.strftime("%Y-%m-%d") if hasattr(pc, "strftime") else ""})
    wb.close()
    return out


# 05/11: sin texto Y sin fichero = aviso de sistema de WhatsApp (cifrado, ficha de
# contacto). Salia como "Lead · [sin texto: adjunto]" en el mismo segundo que el primer
# mensaje de Benjamin y ponia ultimo_quien = Lead en chats ya contestados. [Probable]
REAL = ("(NULLIF(TRIM(COALESCE(m.ZTEXT, '')), '') IS NOT NULL OR m.ZMEDIAITEM IS NOT NULL)")
SQL = """SELECT m.Z_PK, m.ZSTANZAID, m.ZISFROMME, m.ZMESSAGEDATE, m.ZTEXT,
                COALESCE(mi.ZTITLE, '')
         FROM ZWAMESSAGE m LEFT JOIN ZWAMEDIAITEM mi ON mi.Z_PK = m.ZMEDIAITEM
         WHERE m.ZCHATSESSION = ? AND COALESCE(m.ZMESSAGETYPE, 0) != 6 AND """ + REAL + """
           AND m.ZMESSAGEDATE >= ?
         ORDER BY m.ZMESSAGEDATE DESC, m.Z_PK DESC LIMIT ?"""


def _mensajes(cur, spk, desde_seg):
    out = []
    for pk, stanza, yo, fecha, texto, titulo in cur.execute(SQL, (spk, desde_seg, MAX_MSGS)):
        dt = _iso(fecha)
        if dt is None:
            continue
        t = (texto or "").strip() or ("[sin texto: adjunto%s]" % ((" «%s»" % titulo) if titulo else ""))
        out.append({"id": stanza or "pk:%d" % pk, "fecha": dt.isoformat(timespec="seconds"),
                    "quien": "Benjamin" if yo else "Lead", "texto": t, "_seg": float(fecha)})
    out.reverse()
    return out


def _nuevos_desde(cur, spk, seg):
    return cur.execute("SELECT COUNT(*) FROM ZWAMESSAGE m WHERE m.ZCHATSESSION = ? "
                       "AND COALESCE(m.ZMESSAGETYPE, 0) != 6 AND " + REAL +
                       " AND m.ZMESSAGEDATE > ?", (spk, seg)).fetchone()[0]


def _previo():
    try:
        d = json.load(open(SALIDA, encoding="utf-8"))
        return {x["lead"]: x for x in d.get("leads") or []}
    except Exception:
        return {}


def _lid_map(db):
    """05/11: LID.sqlite (junto a ChatStorage) -> {lid_digitos: telefono_normalizado}.
    Si falta o cambia el esquema, mapa vacio: se cae al resto de metodos."""
    import whatsapp_triage as wt
    ruta = os.path.join(os.path.dirname(db), "LID.sqlite")
    if not os.path.exists(ruta):
        return {}
    tmp, copia = wt._copia(ruta)
    try:
        con = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        filas = con.execute("SELECT ZLID, ZPHONENUMBER FROM ZWAPHONENUMBERLIDPAIR").fetchall()
        con.close()
    except Exception as e:
        log("galaxia_whatsapp: LID.sqlite ilegible (%s)" % e)
        return {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = {}
    for lid, tel in filas:
        l = re.sub(r"\D", "", str(lid or "").split("@")[0])
        t = norm_tel(str(tel or "").split("@")[0])
        if l and t:
            out[l] = t
    return out


def construir(cur, leads, ahora, lid_map=None):
    lid_map = lid_map or {}
    sesiones = cur.execute("SELECT Z_PK, ZCONTACTJID, COALESCE(ZPARTNERNAME, ''), "
                           "COALESCE(ZCONTACTIDENTIFIER, '') FROM ZWACHATSESSION "
                           "WHERE ZCONTACTJID IS NOT NULL").fetchall()
    por_tel, unos = {}, []
    for spk, jid, nombre, ident in sesiones:
        dom = jid.split("@", 1)[1] if "@" in jid else ""
        if dom not in ("s.whatsapp.net", "lid"):
            continue
        # 05/11: los chats con numeros no guardados son @lid; el telefono esta en
        # ZCONTACTIDENTIFIER o en LID.sqlite. Orden: jid, identificador, mapa LID.
        tels = set()
        if dom == "s.whatsapp.net":
            tels.add(jid.split("@")[0])
        t = norm_tel(str(ident).split("@")[0])
        if t:
            tels.add(t)
        if dom == "lid":
            t = lid_map.get(jid.split("@")[0])
            if t:
                tels.add(t)
        for t in tels:
            por_tel.setdefault(t, (spk, jid, nombre))
        unos.append((spk, jid, nombre, _norm_nombre(nombre)))
    previo = _previo()
    desde = (ahora - timedelta(days=DIAS)).astimezone(timezone.utc)
    desde_seg = (desde - APPLE_EPOCH).total_seconds()
    usados = set()
    salida, fallos = [], []
    for L in leads:
        s, coincid = None, None
        if L["tel"] and L["tel"] in por_tel:
            s, coincid = por_tel[L["tel"]], "telefono"
        if s is None:
            fallo = {"lead": L["lead"], "nombre": L["nombre"], "telefono": L["telefono_excel"],
                     "estado": L.get("estado", ""), "primer_contacto": L.get("primer_contacto", "")}
            cand = []
            toks = _norm_nombre(L["nombre"])
            if len(toks) >= 2:                 # un solo nombre ("Ana") no basta para cruzar
                cand = [x for x in unos if set(toks) <= set(x[3]) and x[0] not in usados]
            if len(cand) == 1:
                spk, jid, nombre, _ = cand[0]
                s, coincid = (spk, jid, nombre), "nombre"
                fallo["motivo"] = "@lid" if jid.endswith("@lid") else (
                    "sin teléfono" if not L["tel"] else "teléfono distinto")
                fallo["coincidencia_nombre"] = nombre
            else:
                fallo["motivo"] = "sin teléfono" if not L["tel"] else "sin chat"
                if len(cand) > 1:
                    fallo["nota"] = "%d chats con ese nombre: no elijo" % len(cand)
            fallos.append(fallo)
            if s is None:
                continue
        spk, jid, nombre = s
        usados.add(spk)
        msgs = _mensajes(cur, spk, desde_seg)
        if not msgs:
            continue
        prev = previo.get(L["lead"]) or {}
        truncado = False
        prev_msgs = prev.get("mensajes") or []
        if prev_msgs:
            try:
                ult_prev = datetime.fromisoformat(prev_msgs[-1]["fecha"]).astimezone(timezone.utc)
                truncado = _nuevos_desde(cur, spk, (ult_prev - APPLE_EPOCH).total_seconds()) > MAX_MSGS
            except Exception:
                pass
        for m in msgs:
            m.pop("_seg", None)
        bloque = {"lead": L["lead"], "nombre": L["nombre"], "telefono": L["telefono_excel"],
                  "coincidencia": coincid, "chat": nombre, "truncado": truncado,
                  "ultimo_quien": msgs[-1]["quien"], "ultimo_fecha": msgs[-1]["fecha"],
                  "mensajes": msgs}
        comparable = {k: v for k, v in prev.items() if k != "generado"}
        bloque["generado"] = (prev.get("generado") if comparable == bloque and prev.get("generado")
                              else ahora.isoformat(timespec="seconds"))
        salida.append(bloque)
    salida.sort(key=lambda b: b["ultimo_fecha"], reverse=True)
    return salida, fallos


def run():
    import whatsapp_triage as wt
    ahora = datetime.now(TZ)
    try:
        if not os.path.exists(_excel()):
            return {"ok": False, "motivo": "no encuentro el Excel de leads de Galaxia (%s)" % os.path.basename(_excel())}
        leads = _leads()
    except SinColumnaEstado as e:
        # Sin estado no se puede saber quien esta activo: fichero vacio, nunca de mas.
        escribir_json(SALIDA, {"generado": ahora.isoformat(timespec="seconds"),
                               "aviso": str(e), "leads": [], "fallos": []})
        return {"ok": False, "motivo": "%s: galaxia_whatsapp.json vaciado" % e}
    except Exception as e:
        return {"ok": False, "motivo": "Excel de leads ilegible: %s" % e}
    db = wt._localizar_db()
    if not db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop"}
    tmp, copia = wt._copia(db)
    try:
        con = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        salida, fallos = construir(con.cursor(), leads, ahora, _lid_map(db))
        con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    por_tel = sum(1 for b in salida if b["coincidencia"] == "telefono")
    escribir_json(SALIDA, {
        "generado": ahora.isoformat(timespec="seconds"),
        "escritor": "galaxia_whatsapp.py (solo lectura para cualquier otro)",
        "ventana": {"mensajes": MAX_MSGS, "dias": DIAS},
        "leads_en_excel": len(leads),
        "excluidos": "leads en Descartado, Pre-reserva o Reserva firme: no aparecen en ninguna lista",
        "leads": salida,
        "fallos": fallos,
    })
    log("galaxia_whatsapp OK: %d leads con chat (%d por telefono), %d fallos"
        % (len(salida), por_tel, len(fallos)))
    return {"ok": True, "leads_activos": len(leads), "con_chat": len(salida),
            "por_telefono": por_tel, "fallos": len(fallos),
            "truncados": sum(1 for b in salida if b["truncado"])}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
