#!/usr/bin/env python3
"""AI-CoS — registro de decisiones de EPHEMERALL ENERGY (01/09/2026).

Carpeta Decisions/ vacia desde el 19/04: las decisiones se tomaban en los deals
y se enterraban en prosa. Esto las saca a una tabla consultable.

QUE HACE: recorre TODAS las hojas del tracker de estrategia y convierte cada
pregunta CON respuesta en una fila. Copia la respuesta LITERAL — no interpreta,
no resume, no reformula. Ley 2: lo determinista lo hacen scripts.

IDEMPOTENTE Y NO DESTRUCTIVO: si nada cambio, no toca el fichero ni archiva
(13/10/2026). Si algo cambio, se reescribe entera, pero antes
lee la version anterior y CONSERVA lo que ha escrito una persona en 'Estado' y
'Revisar si'. Sin eso, el primer refresco borraria el trabajo de Benjamin — que
es exactamente el fallo que este fichero existe para evitar.

ID = <hoja>-<Qxx>. Si una pregunta se vuelve a responder en una sesion
posterior, aparece como fila NUEVA: la evolucion de un criterio es informacion,
no ruido a deduplicar.
"""
import datetime, os, re, shutil

from config import AICOS_ROOT, deliver_path, log

TRACKER = "EPH_Estrategia_Preguntas.xlsx"
SUBCARPETA = "Decisions"
NOMBRE = "EPH_Registro_Decisiones.xlsx"
HOJA = "Decisiones"
COL_RESP = "Respuesta de Benjamin"

COLUMNAS = ["ID", "Fecha", "Bloque", "Pregunta origen", "Decisión (literal)",
            "Estado", "Revisar si…", "Sesión", "Evidencia"]
# columnas que rellena una persona y que el script NUNCA pisa
MANUALES = ("Estado", "Revisar si…")


def _base():
    return deliver_path("eph", "estrategia")


def _fecha_de_titulo(ws):
    """La hoja lleva '… · dd/mm/aaaa' en su titulo; si no, se usa el mtime."""
    for row in ws.iter_rows(min_row=1, max_row=3, values_only=True):
        for v in (row or []):
            m = re.search(r"(\d{2}/\d{2}/\d{4})", str(v or ""))
            if m:
                return m.group(1)
    return ""


def _filas_de_hoja(ws):
    hdr_row, cols = None, []
    for ri, row in enumerate(ws.iter_rows(min_row=1, max_row=8, values_only=True), 1):
        vals = [("" if v is None else str(v).strip()) for v in (row or [])]
        if COL_RESP in vals:
            hdr_row, cols = ri, vals
            break
    if hdr_row is None:
        return []
    out = []
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        vals = [("" if v is None else str(v).strip()) for v in row]
        if not any(vals):
            continue
        d = dict(zip(cols, vals + [""] * (len(cols) - len(vals))))
        if d.get(COL_RESP):
            out.append(d)
    return out


def _leer_previas(ruta):
    """De la version anterior devuelve (prev, filas_previas):
    prev          = {ID: {columna_manual: valor}}  (para conservar la edicion manual)
    filas_previas = [[valor por COLUMNAS], ...]     (para saber si algo cambio)
    filas_previas es None si la cabecera previa no coincide con COLUMNAS: entonces
    cuenta como cambio y se reescribe."""
    prev, filas_previas = {}, []
    if not os.path.exists(ruta):
        return prev, None
    try:
        from openpyxl import load_workbook
        ws = load_workbook(ruta, data_only=True)[HOJA]
    except Exception as e:
        log("decisiones: no pude leer el registro previo (%s) — NO reescribo" % e)
        raise
    filas = list(ws.iter_rows(values_only=True))
    # La cabecera NO es la fila 1: encima van titulo y nota. Buscarla por su
    # contenido, no por posicion — asumir la fila 1 hacia que el merge no
    # encontrara ningun ID y borrara en silencio toda la edicion manual.
    hi = None
    for i, r in enumerate(filas):
        if r and str(r[0] or "").strip() == "ID":
            hi = i
            break
    if hi is None:
        log("decisiones: no encuentro la cabecera del registro previo — NO reescribo")
        raise ValueError("registro previo sin cabecera 'ID'")
    cab = [str(c or "").strip() for c in filas[hi]]
    cab_ok = [c for c in cab if c] == COLUMNAS
    for r in filas[hi + 1:]:
        d = dict(zip(cab, [("" if v is None else str(v).strip()) for v in r]))
        if d.get("ID"):
            prev[d["ID"]] = {k: d.get(k, "") for k in MANUALES}
            filas_previas.append([d.get(k, "") for k in COLUMNAS])
    return prev, (filas_previas if cab_ok else None)


def _norm(filas):
    """Mismo criterio que _leer_previas: texto, sin espacios en los bordes."""
    return [[("" if v is None else str(v).strip()) for v in f] for f in filas]


def run():
    try:
        base = _base()
    except Exception as e:
        log("decisiones: destino no disponible (%s)" % e)
        return {"ok": False, "motivo": str(e)[:120]}
    tracker = os.path.join(base, TRACKER)
    if not os.path.exists(tracker):
        return {"ok": True, "filas": 0, "motivo": "sin tracker todavia"}

    from openpyxl import load_workbook, Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    try:
        wbt = load_workbook(tracker, data_only=True)
    except Exception as e:
        log("decisiones: tracker bloqueado (%s)" % e)
        return {"ok": False, "motivo": "tracker bloqueado"}

    carpeta = os.path.join(base, SUBCARPETA)
    if not os.path.isdir(carpeta):
        # S6: no invento estructura. Decisions/ ya existe desde el 19/04.
        log("decisiones: no existe la carpeta %s — no la creo (S6)" % carpeta)
        return {"ok": False, "motivo": "falta la carpeta Decisions/"}
    destino = os.path.join(carpeta, NOMBRE)

    prev, filas_previas = _leer_previas(destino)

    filas = []
    # de la hoja mas antigua a la mas nueva: el registro se lee en orden
    for nombre in reversed(wbt.sheetnames):
        ws = wbt[nombre]
        fecha = _fecha_de_titulo(ws)
        for d in _filas_de_hoja(ws):
            qid = d.get("ID", "") or "Q?"
            rid = "%s-%s" % (nombre, qid)
            man = prev.get(rid, {})
            filas.append([
                rid, fecha, d.get("Bloque", ""), d.get("Pregunta", ""),
                d.get(COL_RESP, ""),
                man.get("Estado") or "vigente",
                man.get("Revisar si…", ""),
                nombre, d.get("Evidencia", ""),
            ])

    # 13/10/2026: sin cambios = no se toca NADA. Antes se archivaba y reescribia en
    # cada pasada (cada 30 min): 1.220 copias identicas en archiv/ entre el 01/09 y
    # el 13/10, y el fichero aparecia como modificado en la unidad del grupo sin
    # motivo. Xavi lo detecto sin saber de donde salia.
    if filas_previas is not None and _norm(filas) == filas_previas:
        return {"ok": True, "filas": len(filas), "sin_cambios": True}

    if os.path.exists(destino):
        arch = os.path.join(carpeta, "archiv")
        os.makedirs(arch, exist_ok=True)
        shutil.copy2(destino, os.path.join(
            arch, "%s_%s.xlsx" % (NOMBRE[:-5], datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))))

    wb = Workbook()
    ws = wb.active
    ws.title = HOJA
    ws.sheet_view.showGridLines = False
    ACC = "1242C8"
    thin = Side(style="thin", color="D8DCE0")
    bd = Border(thin, thin, thin, thin)
    ws.cell(1, 1, "EPHEMERALL ENERGY · Registro de decisiones").font = Font(
        name="Arial", size=14, bold=True, color="07090B")
    ws.cell(2, 1, "Lo escribe el Mac desde EPH_Estrategia_Preguntas.xlsx. "
                  "'Estado' y 'Revisar si…' los editas tú y no se pisan.").font = Font(
        name="Arial", size=9, italic=True, color="666666")
    r0 = 4
    for j, h in enumerate(COLUMNAS, 1):
        c = ws.cell(r0, j, h)
        c.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=("C9A227" if h in MANUALES else ACC))
        c.border = bd
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    for i, fila in enumerate(filas):
        for j, v in enumerate(fila, 1):
            c = ws.cell(r0 + 1 + i, j, v)
            c.font = Font(name="Arial", size=10, color="111111")
            c.fill = PatternFill("solid", fgColor=(
                "FFFBEF" if COLUMNAS[j-1] in MANUALES else ("FFFFFF" if i % 2 == 0 else "F4F2EE")))
            c.border = bd
            c.alignment = Alignment(wrap_text=True, vertical="top")
    anchos = {"ID": 12, "Fecha": 11, "Bloque": 16, "Pregunta origen": 44,
              "Decisión (literal)": 52, "Estado": 12, "Revisar si…": 30,
              "Sesión": 9, "Evidencia": 34}
    for j, h in enumerate(COLUMNAS, 1):
        ws.column_dimensions[get_column_letter(j)].width = anchos.get(h, 18)
    ws.freeze_panes = ws.cell(row=r0 + 1, column=1).coordinate

    tmp = os.path.join(carpeta, "." + NOMBRE + ".tmp")
    wb.save(tmp)
    os.replace(tmp, destino)
    log("decisiones: %d decisiones registradas (%d conservaban edicion manual)"
        % (len(filas), sum(1 for f in filas if f[0] in prev)))
    return {"ok": True, "filas": len(filas)}


if __name__ == "__main__":
    print(run())
