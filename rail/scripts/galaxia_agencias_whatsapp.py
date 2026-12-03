#!/usr/bin/env python3
"""galaxia_agencias_whatsapp.py — chats de WhatsApp con las AGENCIAS de Galaxia 31 (13/11/2026).

Orden de Benjamin (13/11/2026): ampliar la lectura de WhatsApp a los telefonos de las
agencias. SOLO LECTURA. No toca ningun lead, ningun Excel ni galaxia_whatsapp.json.
Cada pasada:
  1. Lee las hojas de agencias de la carpeta Galaxia (Agencias/*Contactos_Email*.xlsx y
     Agencias/*Agencias_Seguimiento*.xlsx): nombre, telefono y movil/WhatsApp.
  2. Cruza cada telefono (normalizado) con los chats 1:1 de WhatsApp Desktop. Sin chat
     por telefono, prueba por nombre de agencia y lo marca coincidencia "nombre".
  3. Sobrescribe UN fichero: WS_WhyMalaga/galaxia_agencias_whatsapp.json.
Por agencia: ultimos 30 mensajes de los ultimos 90 dias, con ID de WhatsApp, hora ISO,
quien ("Benjamin" | "Agencia") y texto. Escritor unico de ese fichero: esta etapa.
Reutiliza las funciones de galaxia_whatsapp.py (no las modifica)."""
import glob, json, os, shutil, sqlite3
from datetime import datetime, timedelta, timezone

from config import AICOS_ROOT, log
from puente_util import escribir_json
import galaxia_whatsapp as gw

SALIDA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_agencias_whatsapp.json")
DIAS = 90
EXTRAS = {"Hábitat Mediterránea (Alejandro)": "711 208 811"}


def _carpeta():
    import galaxia_leads as g
    return os.path.join(g.CARPETA, "Agencias")


def _agencias():
    from openpyxl import load_workbook
    carp = _carpeta()
    por_nombre = {}
    fuentes = [("*Agencias_Contactos_Email*.xlsx", "Contactos email", "Agencia", ("Teléfono", "Móvil / WhatsApp"), "Contactada por Galaxia 31"),
               ("*Galaxia31_Agencias_Seguimiento*.xlsx", "Agencias", "Agencia", ("Telefono", "Movil/WhatsApp"), "Estado")]
    for patron, hoja, col_nom, cols_tel, col_estado in fuentes:
        fich = sorted(glob.glob(os.path.join(carp, patron)))
        if not fich:
            continue
        wb = load_workbook(fich[-1], read_only=True, data_only=True)
        ws = wb[hoja] if hoja in wb.sheetnames else wb.active
        filas = list(ws.iter_rows(values_only=True))
        wb.close()
        h = next((i for i, f in enumerate(filas[:6]) if f and col_nom in [str(c) for c in f]), None)
        if h is None:
            continue
        cab = [str(c) if c is not None else "" for c in filas[h]]
        ix = {c: cab.index(c) for c in (col_nom, col_estado) + tuple(cols_tel) if c in cab}
        for f in filas[h + 1:]:
            nom = str(f[ix[col_nom]] or "").strip() if col_nom in ix else ""
            if not nom:
                continue
            d = por_nombre.setdefault(nom, {"agencia": nom, "telefonos": {}, "estado_hoja": ""})
            for c in cols_tel:
                if c in ix and f[ix[c]]:
                    t = gw.norm_tel(f[ix[c]])
                    if t:
                        d["telefonos"][t] = str(f[ix[c]]).strip()
            if col_estado in ix and f[ix[col_estado]]:
                d["estado_hoja"] = str(f[ix[col_estado]])
    # 13/11/2026: moviles dados por Benjamin en el chat que no estan en las hojas
    for nom, tel in EXTRAS.items():
        d = por_nombre.setdefault(nom, {"agencia": nom, "telefonos": {}, "estado_hoja": "Contactada por WhatsApp"})
        t = gw.norm_tel(tel)
        if t:
            d["telefonos"][t] = tel
    return [a for a in por_nombre.values()]


def construir(cur, agencias, ahora, lid_map=None):
    lid_map = lid_map or {}
    sesiones = cur.execute("SELECT Z_PK, ZCONTACTJID, COALESCE(ZPARTNERNAME, ''), COALESCE(ZCONTACTIDENTIFIER, '') "
                           "FROM ZWACHATSESSION WHERE ZCONTACTJID IS NOT NULL").fetchall()
    por_tel, unos = {}, []
    for spk, jid, nombre, ident in sesiones:
        dom = jid.split("@", 1)[1] if "@" in jid else ""
        if dom not in ("s.whatsapp.net", "lid"):
            continue
        tels = set()
        if dom == "s.whatsapp.net":
            tels.add(jid.split("@")[0])
        t = gw.norm_tel(str(ident).split("@")[0])
        if t:
            tels.add(t)
        if dom == "lid":
            t = lid_map.get(jid.split("@")[0])
            if t:
                tels.add(t)
        for t in tels:
            por_tel.setdefault(t, (spk, jid, nombre))
        unos.append((spk, jid, nombre, gw._norm_nombre(nombre)))
    desde = (ahora - timedelta(days=DIAS)).astimezone(timezone.utc)
    desde_seg = (desde - gw.APPLE_EPOCH).total_seconds()
    usados, salida = set(), []
    for A in agencias:
        s, coincid, tel_ok = None, None, ""
        for t, orig in A["telefonos"].items():
            if t in por_tel and por_tel[t][0] not in usados:
                s, coincid, tel_ok = por_tel[t], "telefono", orig
                break
        if s is None:
            toks = [x for x in gw._norm_nombre(A["agencia"]) if len(x) > 3]
            cand = [x for x in unos if len(toks) >= 2 and set(toks[:2]) <= set(x[3]) and x[0] not in usados]
            if len(cand) == 1:
                s, coincid = (cand[0][0], cand[0][1], cand[0][2]), "nombre"
        if s is None:
            continue
        spk, jid, nombre = s
        usados.add(spk)
        msgs = gw._mensajes(cur, spk, desde_seg)
        if not msgs:
            continue
        for m in msgs:
            m.pop("_seg", None)
            m["quien"] = "Benjamin" if m["quien"] == "Benjamin" else "Agencia"
        salida.append({"agencia": A["agencia"], "telefono": tel_ok, "coincidencia": coincid, "chat": nombre,
                       "estado_hoja": A["estado_hoja"], "ultimo_quien": msgs[-1]["quien"],
                       "ultimo_fecha": msgs[-1]["fecha"], "mensajes": msgs})
    salida.sort(key=lambda b: b["ultimo_fecha"], reverse=True)
    return salida


def run():
    import whatsapp_triage as wt
    ahora = datetime.now(gw.TZ)
    try:
        ags = _agencias()
    except Exception as e:
        return {"ok": False, "motivo": "hojas de agencias ilegibles: %s" % e}
    if not ags:
        return {"ok": False, "motivo": "no encuentro agencias en %s" % _carpeta()}
    db = wt._localizar_db()
    if not db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop"}
    tmp, copia = wt._copia(db)
    try:
        con = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        salida = construir(con.cursor(), ags, ahora, gw._lid_map(db))
        con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    escribir_json(SALIDA, {"generado": ahora.isoformat(timespec="seconds"),
                           "escritor": "galaxia_agencias_whatsapp.py (solo lectura para cualquier otro)",
                           "ventana": {"mensajes": gw.MAX_MSGS, "dias": DIAS},
                           "agencias_en_hojas": len(ags), "agencias_con_chat": len(salida), "agencias": salida})
    log("galaxia_agencias_whatsapp OK: %d agencias en hojas, %d con chat" % (len(ags), len(salida)))
    return {"ok": True, "agencias_en_hojas": len(ags), "con_chat": len(salida)}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
