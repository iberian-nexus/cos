#!/usr/bin/env python3
"""AI-CoS — Vuelca el acta de la weekly BB/XG en el tracker Excel (16/11/2026).

PROBLEMA QUE RESUELVE: la tarea programada "EPH Cierre weekly BB/XG" deja el acta en
00_Global/YYYYMMDD_EPH_Weekly_S<NN>_Cierre.json y nadie la veía: Benjamin trabaja en el
tracker (EPH_Prep_Weekly_BBXG_Tracker.xlsx), no en un JSON. La tarea corre en la nube y no
puede escribir un .xlsx binario de forma fiable (ley 2: el transporte es de Python), así que
el JSON queda como transporte y este script, en el Mac, escribe el resultado en la columna
"Resultado weekly (CoS)" de la hoja S<NN>, por ID de tema.

Reglas:
- Solo toca la columna de resultado y, para temas que no estaban en la hoja ("nuevos" del
  acta), añade filas al final con Sección "N Nuevo en la weekly". Nunca toca la columna de
  feedback de Benjamin ni el resto de celdas.
- Si la hoja no tiene la columna, la inserta justo antes de "Feedback reunión (Benjamin)".
- Cada celda escrita lleva un comentario "CoS · <fichero de cierre>" con la evidencia. Una
  celda cuyo comentario ya cita el mismo fichero no se reescribe (respeta retoques a mano);
  si llega un cierre más nuevo de la misma semana (v2), se reescribe.
- Hojas en formato antiguo (sin columna ID, hasta S45): se saltan.
- Copia previa en <destino>/archiv/ antes de escribir; escritura atómica (tmp + os.replace).
Etapa "weekly_cierre_tracker" del pipeline, justo antes de "prep_feedback".
"""
import os, re, json, shutil, datetime

from config import AICOS_ROOT, log
from prep_feedback_extract import _localizar, FEEDBACK_HDR

RESULT_HDR = "Resultado weekly (CoS)"
GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
_RE_CIERRE = re.compile(r"^(\d{8})_EPH_Weekly_(S\d{2})_Cierre(?: \(\d+\))?\.json$")
SECCION_NUEVO = "N Nuevo en la weekly"
ETIQ = {"decidido": "Decidido", "avanzado": "Avanzado", "aplazado": "Aplazado", "no_tratado": "No tratado"}
COLOR = {"decidido": "E3F1E4", "avanzado": "E6EFF9", "aplazado": "FFF1DC", "no_tratado": "F0F0F0"}


def _cierres():
    """Último fichero de cierre por semana: {semana: (fichero, datos)}."""
    por_sem = {}
    for f in os.listdir(GLOBAL):
        m = _RE_CIERRE.match(f)
        if not m:
            continue
        clave = (m.group(1), os.path.getmtime(os.path.join(GLOBAL, f)))
        if m.group(2) not in por_sem or clave > por_sem[m.group(2)][0]:
            por_sem[m.group(2)] = (clave, f)
    out = {}
    for sem, (_, f) in por_sem.items():
        try:
            out[sem] = (f, json.load(open(os.path.join(GLOBAL, f), encoding="utf-8")))
        except Exception as e:
            log("weekly_cierre_tracker: %s ilegible (%s)" % (f, e))
    return out


def _texto(t):
    res = (t.get("resultado") or "").strip()
    s = ETIQ.get(res, res or "?")
    if res != "no_tratado" and (t.get("confianza") or "") == "a_confirmar":
        s += " (a confirmar)"
    if (t.get("texto") or "").strip():
        s += ": " + t["texto"].strip()
    if (t.get("siguiente_paso") or "").strip():
        s += "\n→ " + t["siguiente_paso"].strip()
    return s


def _cabecera(ws):
    for ri, row in enumerate(ws.iter_rows(min_row=1, max_row=6, values_only=True), 1):
        vals = [str(v or "").strip() for v in (row or [])]
        if "ID" in vals:
            return ri, {v: i + 1 for i, v in enumerate(vals) if v}
    return None, {}


def _asegurar_columna(ws, hr, cols):
    """Devuelve el índice de la columna de resultado; la inserta antes del feedback si falta."""
    from copy import copy
    from openpyxl.styles import PatternFill
    from openpyxl.utils import get_column_letter
    if RESULT_HDR in cols:
        return cols[RESULT_HDR], False
    fb = cols.get(FEEDBACK_HDR) or (max(cols.values()) + 1)
    anchos = {k: v.width for k, v in ws.column_dimensions.items()}
    ws.insert_cols(fb)
    for j in range(ws.max_column, fb, -1):          # openpyxl no desplaza los anchos
        w = anchos.get(get_column_letter(j - 1))
        if w:
            ws.column_dimensions[get_column_letter(j)].width = w
    ws.column_dimensions[get_column_letter(fb)].width = 52
    ref = ws.cell(hr, fb - 1)
    c = ws.cell(hr, fb, RESULT_HDR)
    c.font = copy(ref.font); c.border = copy(ref.border); c.alignment = copy(ref.alignment)
    c.fill = PatternFill("solid", fgColor="2E6B4F")
    return fb, True


def _escribir(ws, r, col, tema, fichero):
    from copy import copy
    from openpyxl.comments import Comment
    from openpyxl.styles import PatternFill, Font, Alignment
    c = ws.cell(r, col)
    marca = "CoS · %s" % fichero
    if c.comment and marca in (c.comment.text or ""):
        return False
    ref = ws.cell(r, col - 1)
    c.value = _texto(tema)
    c.border = copy(ref.border)
    c.font = Font(name=ref.font.name or "Arial", size=ref.font.size or 10,
                  italic=(tema.get("confianza") == "a_confirmar"), color="111111")
    c.alignment = Alignment(wrap_text=True, vertical="top")
    c.fill = PatternFill("solid", fgColor=COLOR.get(tema.get("resultado"), "FFFFFF"))
    ev = (tema.get("evidencia") or "").strip()
    c.comment = Comment(marca + ("\nEvidencia: " + ev if ev else ""), "CoS", width=320, height=120)
    return True


def _volcar(ws, fichero, datos):
    hr, cols = _cabecera(ws)
    if not hr or "ID" not in cols:
        return {"hoja": ws.title, "saltada": "formato antiguo sin columna ID"}
    col, insertada = _asegurar_columna(ws, hr, cols)
    hr, cols = _cabecera(ws)
    c_id, c_sec, c_tema = cols["ID"], cols.get("Sección"), cols.get("Tema")
    filas = {}
    ultima = hr
    for r in range(hr + 1, ws.max_row + 1):
        vals = [ws.cell(r, j).value for j in range(1, ws.max_column + 1)]
        if not any(str(v or "").strip() for v in vals):
            continue
        ultima = r
        filas.setdefault(str(ws.cell(r, c_id).value or "").strip(), []).append(r)
    escritas = 0; anadidas = 0
    extra = []
    for t in datos.get("temas") or []:
        tid = str(t.get("id") or "").strip()
        if tid and tid in filas:
            for r in filas[tid]:
                escritas += _escribir(ws, r, col, t, fichero)
        else:
            extra.append(t)
    extra += list(datos.get("nuevos") or [])
    for t in extra:
        tid = str(t.get("id") or "NUEVO").strip(); tema = str(t.get("tema") or "").strip()
        r = None
        for rr in filas.get(tid, []):
            if c_sec and str(ws.cell(rr, c_sec).value or "") == SECCION_NUEVO and \
               (not c_tema or str(ws.cell(rr, c_tema).value or "").strip() == tema):
                r = rr; break
        if r is None:
            ultima += 1; r = ultima; anadidas += 1
            filas.setdefault(tid, []).append(r)
            from copy import copy
            for j in range(1, ws.max_column + 1):
                ws.cell(r, j)._style = copy(ws.cell(hr + 1, j)._style)
                ws.cell(r, j).value = None
            if c_sec: ws.cell(r, c_sec, SECCION_NUEVO)
            ws.cell(r, c_id, tid)
            if c_tema: ws.cell(r, c_tema, tema)
        escritas += _escribir(ws, r, col, t, fichero)
    return {"hoja": ws.title, "fichero": fichero, "celdas": escritas, "filas_nuevas": anadidas,
            "columna_insertada": insertada}


def run(path_override=None):
    src = _localizar(path_override)
    if not src:
        return {"ok": True, "motivo_salto": "sin tracker o Drive de EPH no montado"}
    cierres = _cierres()
    from openpyxl import load_workbook
    wb = load_workbook(src)
    res = []
    cambios = False
    for sem, (f, datos) in sorted(cierres.items()):
        hoja = datos.get("hoja") if datos.get("hoja") in wb.sheetnames else (sem if sem in wb.sheetnames else None)
        if not hoja:
            res.append({"semana": sem, "saltada": "hoja no encontrada en el tracker"}); continue
        r = _volcar(wb[hoja], f, datos)
        res.append(r)
        if r.get("celdas") or r.get("filas_nuevas") or r.get("columna_insertada"):
            cambios = True
    # La hoja vigente (1ª pestaña) lleva la columna desde el principio, aunque aún no haya acta
    if wb.sheetnames:
        ws0 = wb[wb.sheetnames[0]]
        hr0, cols0 = _cabecera(ws0)
        if hr0 and RESULT_HDR not in cols0:
            _asegurar_columna(ws0, hr0, cols0)
            res.append({"hoja": ws0.title, "celdas": 0, "filas_nuevas": 0, "columna_insertada": True})
            cambios = True
    if not cambios:
        return {"ok": True, "cambios": 0}
    dest_dir = os.path.dirname(src); base = os.path.splitext(os.path.basename(src))[0]
    try:
        arch = os.path.join(dest_dir, "archiv"); os.makedirs(arch, exist_ok=True)
        shutil.copy2(src, os.path.join(arch, "%s_%s.xlsx" % (base, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))))
    except Exception as e:
        log("weekly_cierre_tracker: copia previa no crítica (%s)" % e)
    tmp = os.path.join(dest_dir, "." + base + ".cierre.tmp.xlsx")
    wb.save(tmp)
    os.replace(tmp, src)
    resumen = "; ".join("%s: %s celdas, %s filas nuevas" % (r["hoja"], r.get("celdas", 0), r.get("filas_nuevas", 0))
                        for r in res if "celdas" in r)
    log("weekly_cierre_tracker: %s" % resumen)
    return {"ok": True, "cambios": 1, "resumen": resumen}


if __name__ == "__main__":
    import sys
    print(run(sys.argv[1] if len(sys.argv) > 1 else None))
