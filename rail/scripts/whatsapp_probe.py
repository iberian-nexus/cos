#!/usr/bin/env python3
"""whatsapp_probe.py — lista de chats de WhatsApp Desktop -> WhatsApp_Chats.xlsx.

22/10/2026: sondeo manual, creaba el Excel una sola vez.
25/10/2026 (decision de Benjamin): corre en el pipeline 1x/dia y AÑADE al
final del Excel los chats que aun no estan, con ws e incluir vacios. Nunca
toca, reordena ni borra una fila existente: las marcas son de Benjamin.
Mismo contrato que galaxia_leads (Excel de Benjamin, el rail SOLO añade filas).

Lee SOLO metadatos (nombre, jid, fecha, recuento). NUNCA el texto de un mensaje.
Si Benjamin ha tocado el Excel hace menos de 15 min, no escribe: lo intenta
en la pasada siguiente (Excel podria guardar encima y perder su edicion).

Uso manual: ~/.aicos/venv/bin/python whatsapp_probe.py
"""
import glob, json, os, shutil, sqlite3, sys, tempfile, time
from datetime import datetime, timedelta, timezone

AICOS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
SALIDA = os.path.join(AICOS_ROOT, "2_Ajustes", "WhatsApp_Chats.xlsx")  # D9
ESTADO = os.path.join(GLOBAL, "whatsapp_probe_estado.json")
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
CABECERA = ["chat", "jid", "tipo", "ultimo_mensaje", "msgs_30d", "ws", "incluir", "nota"]
MIN_SIN_EDITAR = 15 * 60


def _log(msg):
    try:
        from config import log
        log(msg)
    except Exception:
        print(msg)


def localizar_db():
    hits = glob.glob(os.path.join(os.path.expanduser("~/Library/Group Containers"),
                                  "*[Ww]hats[Aa]pp*", "ChatStorage.sqlite"))
    return hits[0] if hits else None


def copia_lectura(db):
    tmp = tempfile.mkdtemp(prefix="wa_probe_")
    for suf in ("", "-wal", "-shm"):
        if os.path.exists(db + suf):
            shutil.copy2(db + suf, os.path.join(tmp, "c.sqlite" + suf))
    return tmp, os.path.join(tmp, "c.sqlite")


def fecha(v):
    """Segundos desde 2001. Valores basura (centinelas, fuera de rango) -> None."""
    try:
        f = float(v)
        if not 0 < f < 3.2e9:
            return None
        return (APPLE_EPOCH + timedelta(seconds=f)).astimezone().replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError):
        return None


def leer_chats(db, esquema=False):
    tmp, copia = copia_lectura(db)
    try:
        con = sqlite3.connect(f"file:{copia}?mode=ro", uri=True)
        cur = con.cursor()
        tablas = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if esquema:
            print("\n== Esquema (tablas ZWA*) ==")
            for t in sorted(tablas):
                if t.startswith("ZWA"):
                    print(f"{t}: {', '.join(r[1] for r in cur.execute(f'PRAGMA table_info({t})'))}")
        if "ZWACHATSESSION" not in tablas or "ZWAMESSAGE" not in tablas:
            raise RuntimeError("esquema de WhatsApp inesperado (faltan ZWACHATSESSION/ZWAMESSAGE)")
        limite = (datetime.now(timezone.utc) - APPLE_EPOCH).total_seconds() - 30 * 86400
        filas = cur.execute("""
            SELECT s.ZPARTNERNAME, s.ZCONTACTJID, s.ZLASTMESSAGEDATE,
                   (SELECT COUNT(*) FROM ZWAMESSAGE m
                     WHERE m.ZCHATSESSION = s.Z_PK AND m.ZMESSAGEDATE >= ?)
            FROM ZWACHATSESSION s
            WHERE s.ZCONTACTJID IS NOT NULL
            ORDER BY s.ZLASTMESSAGEDATE DESC""", (limite,)).fetchall()
        con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    chats = []
    for nombre, jid, ult, n30 in filas:
        if jid.endswith("@broadcast") or jid.endswith("@status") or jid.startswith("status"):
            continue
        chats.append([nombre or "", jid, "grupo" if jid.endswith("@g.us") else "persona",
                      fecha(ult), n30])
    return chats


def _validaciones(ws, desde, hasta):
    from openpyxl.worksheet.datavalidation import DataValidation
    if hasta < desde:
        return
    dv_ws = DataValidation(type="list", formula1='"EPH,WM,NEX"', allow_blank=True)
    dv_in = DataValidation(type="list", formula1='"si,no"', allow_blank=True)
    ws.add_data_validation(dv_ws); ws.add_data_validation(dv_in)
    dv_ws.add(f"F{desde}:F{hasta}"); dv_in.add(f"G{desde}:G{hasta}")


def crear(chats):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Chats"
    ws.append(CABECERA)
    for c in chats:
        ws.append(c + ["", "", ""])
    _validaciones(ws, 2, len(chats) + 1)
    for col, w in zip("ABCDEFGH", (34, 30, 9, 18, 9, 7, 8, 30)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    leeme = wb.create_sheet("Leeme")
    for linea in (
        "Lista blanca de WhatsApp para el CoS.",
        "Solo entra un chat con incluir = si Y un ws (EPH, WM o NEX).",
        "Vacio o 'no' = el CoS no lo ve nunca.",
        "Un chat que mezcla workspaces no se incluye (S4).",
        "El rail AÑADE una vez al dia los chats nuevos al final, sin marcar. Nunca toca tus filas.",
    ):
        leeme.append([linea])
    wb.save(SALIDA)
    return len(chats)


def anadir_nuevos(chats):
    """Añade al final los jid que no estan. Devuelve cuantos."""
    from openpyxl import load_workbook
    wb = load_workbook(SALIDA)
    ws = wb["Chats"]
    cab = [str(c.value or "").strip().lower() for c in ws[1]]
    col_jid = cab.index("jid") + 1
    existentes = {str(ws.cell(row=r, column=col_jid).value or "").strip()
                  for r in range(2, ws.max_row + 1)}
    nuevos = [c for c in chats if c[1] not in existentes]
    if not nuevos:
        return 0
    # 25/10: ws.max_row cuenta filas vacias con formato (el Excel real traia 1.000);
    # se escribe justo detras de la ULTIMA fila con jid, no al final de la hoja.
    ultima = max([r for r in range(2, ws.max_row + 1)
                  if str(ws.cell(row=r, column=col_jid).value or "").strip()] or [1])
    for i, c in enumerate(nuevos, start=ultima + 1):
        for col, v in enumerate(c + ["", "", ""], start=1):
            ws.cell(row=i, column=col, value=v)
    _validaciones(ws, ultima + 1, ultima + len(nuevos))
    tmp = SALIDA + ".tmp.xlsx"
    wb.save(tmp)
    os.replace(tmp, SALIDA)
    return len(nuevos)


def run():
    """Etapa del pipeline: 1x/dia."""
    hoy = datetime.now().date().isoformat()
    try:
        est = json.load(open(ESTADO, encoding="utf-8"))
    except Exception:
        est = {}
    if est.get("ultimo_ok") == hoy:
        return {"ok": True, "motivo_salto": "ya hecho hoy"}
    db = localizar_db()
    if not db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop"}
    if os.path.exists(SALIDA) and time.time() - os.path.getmtime(SALIDA) < MIN_SIN_EDITAR:
        return {"ok": True, "motivo_salto": "WhatsApp_Chats.xlsx editado hace <15 min, espero"}
    try:
        chats = leer_chats(db)
        n = anadir_nuevos(chats) if os.path.exists(SALIDA) else crear(chats)
    except PermissionError:
        return {"ok": False, "motivo": "sin Acceso total al disco para leer ChatStorage.sqlite"}
    except Exception as e:
        return {"ok": False, "motivo": "whatsapp_probe: %s" % e}
    est.update({"ultimo_ok": hoy, "anadidos": n, "total_en_whatsapp": len(chats)})
    tmp = ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(est, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ESTADO)
    _log("whatsapp_probe OK: %d chats nuevos añadidos al Excel" % n)
    return {"ok": True, "anadidos": n}


if __name__ == "__main__":
    db = localizar_db()
    if not db:
        sys.exit("No encuentro ChatStorage.sqlite. ¿Acceso total al disco para Terminal?")
    print("Base:", db)
    chats = leer_chats(db, esquema=True)
    if os.path.exists(SALIDA):
        print("\nAñadidos %d chats nuevos a %s" % (anadir_nuevos(chats), SALIDA))
    else:
        print("\nCreado %s con %d chats" % (SALIDA, crear(chats)))
