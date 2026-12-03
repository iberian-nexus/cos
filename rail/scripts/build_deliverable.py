#!/usr/bin/env python3
"""AI-CoS — build job (10/08/2026): el MAC construye el binario desde un spec de
TEXTO y lo coloca en el Drive del workspace. El Executor (sesión cloud) NO puede
subir binarios por el conector — re-emitir base64 corrompe determinísticamente
(techo real ~24 KB, colapso de secuencias). Aquí el binario NACE en el Mac, así
que nunca pasa por el modelo. Ley 2: el transporte es de Python.

Job (en scripts/jobs/): {"type":"build","format":"pptx"|"xlsx","ws":"eph|wm|nexus|cos|trd",
  "destino": <clave deliver_map>|null, "task_id":"...", "filename":"YYYYMMDD_...",
  "archivar_previa": false, "override_confidencialidad": false, "spec": {...}}
Destino: eph/wm/nexus vía deliver_path (propiedad correcta por el montaje local);
cos/trd → AI-CoS/00_Global (espacio propio). Filtro S4 sobre lo construido para
eph/wm/nexus. Escribe delta de confirmación (o de retención) con clave raíz ops."""
import os, json, shutil, tempfile, datetime, hashlib

from config import AICOS_ROOT, deliver_path, log
import deliver_queue as dq

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

DELTAS = os.path.join(AICOS_ROOT, "00_Global", "todo_deltas")
ESTILOS = os.path.join(AICOS_ROOT, "00_Global", "estilos_entregables.json")
def _rgb(h):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(h)

def _estilo(ws):
    base = {"fuente":"Arial","dark":"383E42","accent":"4EADEA","header_fill":"383E42",
            "header_text":"FFFFFF","fill1":"E8F6FC","fill2":"F2F4F5","grey":"666666"}
    estado = "neutro"
    try:
        with open(ESTILOS) as f:
            data = json.load(f)
        d = dict(base); d.update({k:v for k,v in (data.get("default") or {}).items() if not k.startswith("_")})
        wsd = data.get(ws) or {}
        d.update({k:v for k,v in wsd.items() if not k.startswith("_")})
        estado = wsd.get("_estado", "neutro")
    except Exception:
        d = base
    return d, estado


def _render_chart(chart, path, st, oscuro):
    """Genera un PNG de gráfico (matplotlib, Agg) con fondo transparente para
    respetar el fondo del slide. Import perezoso: si matplotlib falta, se omite
    el gráfico y el deck se construye igual (robustez > completitud)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except Exception as e:
        log("build: matplotlib no disponible, grafico omitido (%s)" % e); return None
    fig = None
    try:
        typ = (chart.get("type") or "bar").lower()
        labels = chart.get("labels") or []
        series = chart.get("series") or []
        accent = "#" + str(st.get("accent", "4EADEA")).lstrip("#")
        palette = [accent, "#7BD88F", "#F0A935", "#E0729B", "#9B8CFF", "#5BD1C0", "#4EADEA"]
        fg = "#E7E9F0" if oscuro else "#222222"
        grid = "#3A3F52" if oscuro else "#D8DCE0"
        fig, ax = plt.subplots(figsize=(7.2, 4.6), dpi=150)
        fig.patch.set_alpha(0); ax.set_facecolor("none")
        if typ == "pie":
            data = (series[0].get("data") if series else []) or []
            ax.pie(data, labels=labels, autopct="%1.0f%%", colors=palette,
                   textprops={"color": fg, "fontsize": 10}); ax.axis("equal")
        elif typ == "line":
            for i, ser in enumerate(series):
                ax.plot(labels, ser.get("data", []), marker="o", linewidth=2,
                        color=palette[i % len(palette)], label=ser.get("name", ""))
        elif typ == "barh":
            y = np.arange(len(labels)); n = max(len(series), 1); h = 0.8 / n
            for i, ser in enumerate(series):
                ax.barh(y + (i - (n - 1) / 2) * h, ser.get("data", []), height=h,
                        color=palette[i % len(palette)], label=ser.get("name", ""))
            ax.set_yticks(list(y)); ax.set_yticklabels(labels)
        else:  # bar / grouped
            x = np.arange(len(labels)); n = max(len(series), 1); w = 0.8 / n
            for i, ser in enumerate(series):
                ax.bar(x + (i - (n - 1) / 2) * w, ser.get("data", []), width=w,
                       color=palette[i % len(palette)], label=ser.get("name", ""))
            ax.set_xticks(list(x)); ax.set_xticklabels(labels)
        if typ != "pie":
            for sp in ("top", "right"): ax.spines[sp].set_visible(False)
            for sp in ("left", "bottom"): ax.spines[sp].set_color(grid)
            ax.tick_params(colors=fg, labelsize=9)
            ax.grid(True, axis=("x" if typ == "barh" else "y"), color=grid, linewidth=.6, alpha=.55)
            ax.set_axisbelow(True)
            if chart.get("ylabel"): ax.set_ylabel(chart["ylabel"], color=fg, fontsize=10)
            if chart.get("xlabel"): ax.set_xlabel(chart["xlabel"], color=fg, fontsize=10)
        if chart.get("title"):
            ax.set_title(chart["title"], color=fg, fontsize=12, fontweight="bold")
        if len(series) > 1 or typ == "line":
            ax.legend(facecolor="none", edgecolor="none", labelcolor=fg, fontsize=9)
        fig.tight_layout()
        fig.savefig(path, transparent=True, bbox_inches="tight")
        plt.close(fig)
        return path
    except Exception as e:
        log("build: error generando grafico (%s)" % e)
        try:
            if fig is not None:
                import matplotlib.pyplot as plt; plt.close(fig)
        except Exception:
            pass
        return None


def render_pptx(spec, path, st):
    """Tema-consciente: st['tema']=='oscuro' -> deck EPHEMERALL oscuro; otro -> claro.
    Soporta sd['images']=[rutas] (fila inferior) y sd['chart']={...} (matplotlib B,
    16/08/2026): gráfico grande centrado, o a la derecha si el slide lleva texto."""
    from pptx import Presentation
    from pptx.util import Inches, Pt, Emu
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    import tempfile
    oscuro = str(st.get("tema","")).lower().startswith("osc")
    FUENTE=st.get("fuente","Arial"); DISPLAY=st.get("fuente_display", FUENTE); ACCENT=st["accent"]
    if oscuro:
        BG=st.get("header_fill","17172B"); PANEL=st.get("fill1","1C1C3C")
        TITLE=st.get("header_text","FFFFFF"); BODY=st.get("_gris_claro","C7C7D6"); SUB=st.get("grey","8B8BA0")
    else:
        BG="FFFFFF"; PANEL=st.get("fill2","F2F4F5"); TITLE=st["dark"]; BODY=st["dark"]; SUB=st.get("grey","666666")
    # Un spec con un esquema que no es el nuestro producia un .pptx de CERO
    # laminas sin una sola queja (caso real: job de estrategia del 01/09, que
    # traia 'titulo'/'secciones' en vez de 'title_slide'/'slides'). Un
    # entregable vacio es un fallo, no un resultado.
    if not (spec.get("slides") or spec.get("title_slide")):
        raise ValueError(
            "render_pptx: el spec no trae ni 'title_slide' ni 'slides' (claves recibidas: %s). "
            "Esquema esperado: {'title_slide':{...},'slides':[{...}]}." % sorted(spec.keys()))
    prs=Presentation(); prs.slide_width=Inches(13.333); prs.slide_height=Inches(7.5)
    blank=prs.slide_layouts[6]
    _tmp_charts=[]
    def _bg(sl):
        sl.background.fill.solid(); sl.background.fill.fore_color.rgb=_rgb(BG)
    def _rule(sl):
        r=sl.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,0,prs.slide_width,Pt(2.5))
        r.fill.solid(); r.fill.fore_color.rgb=_rgb(ACCENT); r.line.fill.background(); r.shadow.inherit=False
    def tb(sl,l,t,w,h):
        f=sl.shapes.add_textbox(Inches(l),Inches(t),Inches(w),Inches(h)).text_frame; f.word_wrap=True; return f
    ts=spec.get("title_slide") or {}
    if ts:
        sl=prs.slides.add_slide(blank); _bg(sl); _rule(sl)
        f=tb(sl,0.9,2.5,11.5,2.6); p=f.paragraphs[0]; r=p.add_run(); r.text=ts.get("title","")
        r.font.name=DISPLAY; r.font.size=Pt(32); r.font.bold=True; r.font.color.rgb=_rgb(TITLE)
        if ts.get("subtitle"):
            p2=f.add_paragraph(); p2.space_before=Pt(10); r2=p2.add_run(); r2.text=ts["subtitle"]; r2.font.name=FUENTE; r2.font.size=Pt(16); r2.font.color.rgb=_rgb(BODY)
        if ts.get("date"):
            p3=f.add_paragraph(); p3.space_before=Pt(12); r3=p3.add_run(); r3.text=ts["date"]; r3.font.name=FUENTE; r3.font.size=Pt(12); r3.font.bold=True; r3.font.color.rgb=_rgb(ACCENT)
    for sd in spec.get("slides",[]):
        sl=prs.slides.add_slide(blank); _bg(sl); _rule(sl)
        if sd.get("title"):
            f=tb(sl,0.6,0.38,12.1,1.1); p=f.paragraphs[0]; r=p.add_run(); r.text=sd["title"]
            r.font.name=DISPLAY; r.font.size=Pt(23); r.font.bold=True; r.font.color.rgb=_rgb(TITLE)
        # gráfico (B): genera PNG y decide layout (a la derecha si hay texto, si no centrado)
        chart_png=None
        if sd.get("chart"):
            cp=os.path.join(tempfile.gettempdir(), "cosbuild_chart_%d.png" % len(_tmp_charts))
            chart_png=_render_chart(sd["chart"], cp, st, oscuro)
            if chart_png: _tmp_charts.append(chart_png)
        has_text = bool(sd.get("bullets") or sd.get("paragraphs"))
        tw = 5.7 if chart_png else 12.0
        imgs=sd.get("images") or []; body_h=3.0 if (imgs and not chart_png) else 5.5; top=1.55
        if sd.get("bullets"):
            f=tb(sl,0.7,top,tw,body_h); first=True
            for b in sd["bullets"]:
                sub=isinstance(b,(list,tuple)); items=b if sub else [b]
                for it in items:
                    p=f.paragraphs[0] if first else f.add_paragraph(); first=False; p.level=1 if sub else 0
                    r=p.add_run(); r.text=("\u2013  " if sub else "\u2022  ")+str(it); r.font.name=FUENTE
                    r.font.size=Pt(15 if not sub else 13); r.font.color.rgb=_rgb(BODY if not sub else SUB); p.space_after=Pt(5)
        if sd.get("paragraphs"):
            f=tb(sl,0.7,top,tw,body_h); first=True
            for para in sd["paragraphs"]:
                p=f.paragraphs[0] if first else f.add_paragraph(); first=False; r=p.add_run(); r.text=str(para); r.font.name=FUENTE; r.font.size=Pt(14); r.font.color.rgb=_rgb(BODY); p.space_after=Pt(9)
        if sd.get("table"):
            t=sd["table"]; hdr=t.get("headers",[]); rows=t.get("rows",[])
            nr=len(rows)+1; nc=max(len(hdr),max((len(r) for r in rows),default=1))
            gt=sl.shapes.add_table(nr,nc,Inches(0.7),Inches(top),Inches(12.0),Inches(min(0.45*nr,5.0))).table
            hfill=PANEL if oscuro else st.get("header_fill","383E42"); htext=st.get("header_text","FFFFFF")
            for j in range(nc):
                c=gt.cell(0,j); c.text=str(hdr[j]) if j<len(hdr) else ""; c.fill.solid(); c.fill.fore_color.rgb=_rgb(hfill)
                rr=c.text_frame.paragraphs[0].runs
                if rr: rr[0].font.name=DISPLAY; rr[0].font.size=Pt(11); rr[0].font.bold=True; rr[0].font.color.rgb=_rgb(htext)
            for i,row in enumerate(rows,1):
                for j in range(nc):
                    c=gt.cell(i,j); c.text=str(row[j]) if j<len(row) else ""; c.fill.solid()
                    c.fill.fore_color.rgb=_rgb((BG if i%2 else PANEL) if oscuro else (st.get("fill1","E8F6FC") if i%2 else st.get("fill2","F2F4F5")))
                    rr=c.text_frame.paragraphs[0].runs
                    if rr: rr[0].font.name=FUENTE; rr[0].font.size=Pt(10); rr[0].font.color.rgb=_rgb(BODY if oscuro else st["dark"])
        if chart_png:
            try:
                if has_text:
                    sl.shapes.add_picture(chart_png, Inches(6.7), Inches(1.85), width=Inches(6.0))
                else:
                    sl.shapes.add_picture(chart_png, Inches(2.37), Inches(1.7), width=Inches(8.6))
            except Exception as e:
                log("build: no pude colocar grafico (%s)" % e)
        if imgs and not chart_png:
            try:
                from PIL import Image
                n=len(imgs); gap=0.4; margin=0.7; avail=13.333-2*margin-gap*(n-1); cw=avail/n
                area_top=4.7; area_h=2.4; x=margin
                for ip in imgs:
                    try:
                        iw,ih=Image.open(ip).size; ar=iw/ih; w=cw; h=w/ar
                        if h>area_h: h=area_h; w=h*ar
                        sl.shapes.add_picture(ip, Inches(x+(cw-w)/2), Inches(area_top+(area_h-h)/2), Inches(w), Inches(h))
                    except Exception as e: log("build img err %s: %s" % (ip, e))
                    x+=cw+gap
            except Exception as e:
                log("build: PIL no disponible, imagenes omitidas (%s)" % e)
        if sd.get("notes"): sl.notes_slide.notes_text_frame.text=str(sd["notes"])
    prs.save(path)
    for _c in _tmp_charts:
        try: os.remove(_c)
        except Exception: pass
    return path


def render_xlsx(spec, path, st):
    """Un Excel NO es un deck: SIEMPRE tema claro (fondo blanco, texto casi negro),
    legible e imprimible. Del estilo del ws solo tomamos el ACENTO para la cabecera.
    Decision Benjamin 13/08: los colores oscuros del deck EPH no van en xlsx."""
    FUENTE = st.get("fuente", "Arial")
    ACCENT = st.get("accent", "1F4D78")   # cabecera (por ws: EPH #5B7FFF, WM #3D5AD9, NEXUS #12407D)
    HTEXT = "FFFFFF"                        # texto de cabecera
    BODY = "111111"                        # texto de datos: casi negro
    TITLE = "1A1A2E"                        # titulo de hoja
    Z1, Z2 = "FFFFFF", "F4F5F7"             # zebra clara sobre blanco
    wb = Workbook(); wb.remove(wb.active)
    thin = Side(style="thin", color="D8DCE0"); border = Border(thin, thin, thin, thin)
    for sh in spec.get("sheets", []):
        ws = wb.create_sheet(title=(sh.get("name") or "Hoja")[:31]); ws.sheet_view.showGridLines = False
        cols = sh.get("columns", []); rows = sh.get("rows", []); r0 = 1
        if sh.get("title"):
            ws.cell(1, 1, sh["title"]).font = Font(name=FUENTE, size=16, bold=True, color=TITLE); r0 = 3
        for j, h in enumerate(cols, 1):
            c = ws.cell(r0, j, h); c.font = Font(name=FUENTE, size=10, bold=True, color=HTEXT)
            c.fill = PatternFill("solid", fgColor=ACCENT); c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        for i, row in enumerate(rows):
            for j, v in enumerate(row, 1):
                c = ws.cell(r0 + 1 + i, j, v); c.font = Font(name=FUENTE, size=10, color=BODY)
                c.fill = PatternFill("solid", fgColor=Z1 if i % 2 == 0 else Z2); c.border = border
                c.alignment = Alignment(wrap_text=True, vertical="top")
        for j, h in enumerate(cols, 1):
            vals = [len(str(h))] + [len(str(r[j-1])) for r in rows if j-1 < len(r)]
            ws.column_dimensions[get_column_letter(j)].width = min(max(max(vals)+2, 10), 48)
    if not wb.sheetnames:
        wb.create_sheet("Hoja")
    wb.save(path); return path


FEEDBACK_HDR = "Feedback reunión (Benjamin)"
# 16/11/2026: columna donde weekly_cierre_tracker.py vuelca el acta de la weekly (solo el tracker BB/XG)
RESULT_HDR = "Resultado weekly (CoS)"
RESULT_HDR_FICHEROS = ("EPH_Prep_Weekly_BBXG_Tracker",)

def _sheet_into_wb(wb, sh, st, idx=None, con_feedback=True, hdr=None, control=None, extra_hdr=None):
    """Escribe UNA hoja con el estilo claro estándar dentro de un workbook ya abierto.
    Si con_feedback, garantiza (de forma DETERMINISTA, sin depender del spec) una última
    columna de entrada para el feedback de Benjamin, resaltada como celda editable."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    hdr = hdr or FEEDBACK_HDR
    FUENTE = st.get("fuente", "Arial"); ACCENT = st.get("accent", "1F4D78")
    HTEXT="FFFFFF"; BODY="111111"; TITLE="1A1A2E"; Z1,Z2="FFFFFF","F4F5F7"
    thin = Side(style="thin", color="D8DCE0"); border = Border(thin, thin, thin, thin)
    name = (sh.get("name") or "Hoja")[:31]
    if name in wb.sheetnames:
        del wb[name]
    ws = wb.create_sheet(title=name) if idx is None else wb.create_sheet(title=name, index=idx)
    ws.sheet_view.showGridLines = False
    cols = list(sh.get("columns", [])); rows = [list(r) for r in sh.get("rows", [])]
    if con_feedback and hdr not in cols:
        cols.append(hdr)
    if extra_hdr and extra_hdr not in cols:
        # columna de salida del CoS (16/11/2026), justo antes del feedback; las filas se desplazan igual
        pos = cols.index(hdr) if hdr in cols else len(cols)
        cols.insert(pos, extra_hdr)
        rows = [(r[:pos] + [None] + r[pos:]) if len(r) > pos else r for r in rows]
    fb_i = cols.index(hdr) + 1 if hdr in cols else None
    ex_i = cols.index(extra_hdr) + 1 if extra_hdr and extra_hdr in cols else None
    r0 = 1
    if sh.get("title"):
        ws.cell(1, 1, sh["title"]).font = Font(name=FUENTE, size=14, bold=True, color=TITLE); r0 = 3
    if control:
        # Celda de control: Benjamin escribe una X y el Mac lo detecta en <=30 min.
        # Va SIEMPRE en la misma coordenada para que el lector no la busque.
        et = ws.cell(r0 - 1 if r0 > 1 else 1, 1, control.get("etiqueta", "LISTO PARA LEER"))
        et.font = Font(name=FUENTE, size=10, bold=True, color=TITLE)
        cc = ws.cell(et.row, 2, "")
        cc.fill = PatternFill("solid", fgColor="FFF3B0")
        cc.border = border
        cc.alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(et.row, 3, control.get("ayuda", "")).font = Font(name=FUENTE, size=9, italic=True, color="666666")
        r0 = et.row + 2
    for j, h in enumerate(cols, 1):
        c = ws.cell(r0, j, h); c.font = Font(name=FUENTE, size=10, bold=True, color=HTEXT)
        c.fill = PatternFill("solid", fgColor=("C9A227" if j == fb_i else ("2E6B4F" if j == ex_i else ACCENT))); c.border = border
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    for i, row in enumerate(rows):
        for j in range(1, len(cols) + 1):
            v = row[j-1] if j-1 < len(row) else None
            c = ws.cell(r0 + 1 + i, j, v); c.font = Font(name=FUENTE, size=10, color=BODY)
            c.fill = PatternFill("solid", fgColor=("FFFBEF" if j == fb_i else (Z1 if i % 2 == 0 else Z2)))
            c.border = border; c.alignment = Alignment(wrap_text=True, vertical="top")
    for j, h in enumerate(cols, 1):
        vals = [len(str(h))] + [len(str(r[j-1])) for r in rows if j-1 < len(r)]
        w = min(max(max(vals) + 2, 10), 52)
        ws.column_dimensions[get_column_letter(j)].width = (34 if j == fb_i else (52 if j == ex_i else w))
    ws.freeze_panes = ws.cell(row=r0 + 1, column=1).coordinate
    return ws


def _feedback_no_vacio(ws, hdr=None):
    """True si la hoja ya tiene feedback escrito por Benjamin (no la pisamos)."""
    try:
        hdr_row = None; fb_i = None
        for ri, row in enumerate(ws.iter_rows(min_row=1, max_row=6, values_only=True), 1):
            for ci, v in enumerate(row or [], 1):
                if str(v or "").strip() == (hdr or FEEDBACK_HDR):
                    hdr_row, fb_i = ri, ci; break
            if fb_i: break
        if not fb_i: return False
        for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
            v = row[fb_i - 1] if fb_i - 1 < len(row) else None
            if str(v or "").strip(): return True
    except Exception:
        return False
    return False


def _ampliar_hoja(ws, sh, hdr):
    """18/11/2026 (Medico): modo AMPLIAR. El 17/11 la Estrategia mando SOLO las filas nuevas
    (Q153-Q171) para el final de S04, que ya tenia 81 preguntas y 38 respuestas a mano; el
    append normal habria creado 'S04_v2' (o, sin respuestas, BORRADO S04 con del wb[nm]).
    Aqui se anaden al final de la hoja existente, por nombre de columna, copiando el estilo
    de la fila de dos mas arriba (cebra). Nunca escribe en filas existentes ni repite un ID.
    Devuelve las filas anadidas, o None si no reconoce la cabecera (=> camino normal)."""
    from copy import copy
    cols = list(sh.get("columns") or [])
    hdr_row = None; mapa = {}
    for ri in range(1, min(ws.max_row, 10) + 1):
        vals = [str(ws.cell(ri, ci).value or "").strip() for ci in range(1, ws.max_column + 1)]
        if hdr in vals and (not cols or cols[0] in vals):
            hdr_row = ri; mapa = {v: ci + 1 for ci, v in enumerate(vals) if v}; break
    if not hdr_row or not cols or any(c not in mapa for c in cols):
        return None
    ultima = hdr_row
    for ri in range(ws.max_row, hdr_row, -1):
        if any(ws.cell(ri, ci).value not in (None, "") for ci in range(1, ws.max_column + 1)):
            ultima = ri; break
    id_col = mapa.get(cols[0])
    # 18/11 03:20 (Medico): un ID repetido con OTRA pregunta no se descarta (la Estrategia
    # reutilizo Q153); se anade con sufijo (Q153b). Solo se salta si ID y texto coinciden.
    txt_col = mapa.get(cols[2]) if len(cols) > 2 else None
    ids = {str(ws.cell(ri, id_col).value).strip(): str(ws.cell(ri, txt_col).value if txt_col else "").strip()
           for ri in range(hdr_row + 1, ultima + 1) if ws.cell(ri, id_col).value not in (None, "")}
    n = 0
    for row in sh.get("rows") or []:
        row = list(row)
        rid = str(row[0]).strip() if row else ""
        _t = str(row[2] if len(row) > 2 else "").strip()
        if txt_col and _t and _t in ids.values():
            continue          # la misma pregunta ya esta (con este u otro ID): idempotente
        if rid in ids:
            if not txt_col:
                continue
            suf = "b"
            while rid + suf in ids: suf = chr(ord(suf) + 1)
            log("build append: AMPLIAR ID %s ya existe con otra pregunta -> %s" % (rid, rid + suf))
            row[0] = rid + suf
        ids[str(row[0]).strip()] = str(row[2] if len(row) > 2 else "").strip()
        r = ultima + 1 + n
        modelo = r - 2 if r - 2 > hdr_row else (r - 1 if r - 1 > hdr_row else None)
        for ci in range(1, ws.max_column + 1):
            c = ws.cell(r, ci)
            if modelo:
                m = ws.cell(modelo, ci)
                if m.has_style:
                    c.font = copy(m.font); c.fill = copy(m.fill); c.border = copy(m.border)
                    c.alignment = copy(m.alignment); c.number_format = m.number_format
        for j, h in enumerate(cols):
            if j < len(row) and h != hdr:
                ws.cell(r, mapa[h], row[j])
        n += 1
    return n


def _procesar_xlsx_append(job, dest_dir, fname, st, ws_key):
    """Añade la(s) hoja(s) del spec a un workbook EXISTENTE (tracker semanal), creándolo si falta.
    Excepción consciente a S3 (no sobreescribir): aquí el fichero es un acumulado por diseño.
    - S4 se aplica SOLO a la hoja nueva (render aislado en tmp), no a todo el histórico.
    - Nunca destruye una hoja que ya tenga feedback de Benjamin: la deja y crea '<hoja>_v2'.
    - La hoja nueva se inserta como PRIMERA pestaña (lo actual primero).
    - Escritura atómica: tmp + os.replace; si el fichero está bloqueado, el job se reintenta."""
    from openpyxl import Workbook, load_workbook
    sheets = (job.get("spec") or {}).get("sheets") or []
    if not sheets:
        raise ValueError("xlsx_append: spec.sheets vacío")
    target = os.path.join(dest_dir, fname + ".xlsx")

    # (a) S4 sobre la hoja NUEVA aislada
    tmpd = tempfile.mkdtemp()
    probe = os.path.join(tmpd, "nueva.xlsx")
    hdr = job.get("col_entrada") or FEEDBACK_HDR
    control = job.get("control")
    extra = RESULT_HDR if fname in RESULT_HDR_FICHEROS else None
    wbp = Workbook(); wbp.remove(wbp.active)
    for sh in sheets:
        _sheet_into_wb(wbp, sh, st, hdr=hdr, control=control, extra_hdr=extra)
    wbp.save(probe)
    if ws_key in ("eph", "wm", "nexus"):
        hits = dq._filtro_confidencialidad(probe, ws_key)
        if hits and not job.get("override_confidencialidad"):
            os.makedirs(dq.RETENIDOS_DIR, exist_ok=True)
            dest = os.path.join(dq.RETENIDOS_DIR, fname + "_" + (sheets[0].get("name") or "hoja") + ".xlsx")
            shutil.move(probe, dest)
            with open(dest + ".motivo.txt", "w") as f:
                f.write("%s\nAPPEND RETENIDO por S4. Hits:\n" % datetime.datetime.now().isoformat(timespec="seconds"))
                for h in hits: f.write(" - [%s] %s (workspace de origen: %s)\n" % (h["tipo"], h["valor"], h["ws_origen"]))
            shutil.rmtree(tmpd, ignore_errors=True)
            log("build APPEND RETENIDO %s: %d hits S4" % (fname, len(hits)))
            return "retenido"
        if hits: dq._registrar_overrides(hits, ws_key)

    # (b) cargar el tracker existente (o crearlo) y meter la hoja como primera
    if os.path.exists(target):
        # Copia previa ANTES de tocar nada. El fichero contiene respuestas que
        # Benjamin ha escrito a mano: no son reproducibles. Drive guarda
        # versiones, pero recuperarlas exige saber que hubo un problema.
        try:
            _arch = os.path.join(dest_dir, "archiv")
            os.makedirs(_arch, exist_ok=True)
            shutil.copy2(target, os.path.join(
                _arch, "%s_%s.xlsx" % (fname, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))))
        except Exception as _e:
            log("build append: copia previa no critica (%s)" % _e)
        wb = load_workbook(target)
        _ampliar = bool(job.get("ampliar")) or str(job.get("nota_para_el_mac") or "").lstrip().upper().startswith("AMPLIAR")
        for sh in sheets:
            nm = (sh.get("name") or "Hoja")[:31]
            if _ampliar and nm in wb.sheetnames:
                _n = _ampliar_hoja(wb[nm], sh, hdr)
                if _n is not None:
                    log("build append: AMPLIAR '%s' +%d fila(s) al final (no se toca lo existente)" % (nm, _n))
                    continue
                log("build append: AMPLIAR '%s' sin cabecera reconocible -> camino normal" % nm)
            if nm in wb.sheetnames and (_feedback_no_vacio(wb[nm], hdr) or (extra and _feedback_no_vacio(wb[nm], extra))):
                base = nm[:28]; n = 2
                while ("%s_v%d" % (base, n)) in wb.sheetnames: n += 1
                sh = dict(sh); sh["name"] = "%s_v%d" % (base, n)
                log("build append: '%s' ya tiene feedback -> nueva hoja '%s'" % (nm, sh["name"]))
            _sheet_into_wb(wb, sh, st, idx=0, hdr=hdr, control=control, extra_hdr=extra)
    else:
        wb = Workbook(); wb.remove(wb.active)
        for sh in sheets:
            _sheet_into_wb(wb, sh, st, idx=0, hdr=hdr, control=control, extra_hdr=extra)
    tmp_out = os.path.join(dest_dir, "." + fname + ".tmp.xlsx")
    wb.save(tmp_out)
    os.replace(tmp_out, target)
    shutil.rmtree(tmpd, ignore_errors=True)
    hojas = ", ".join(wb.sheetnames[:4])
    if job.get("task_id"):
        _delta({"id": job["task_id"], "estado": "review",
                "actualizada": datetime.datetime.now().date().isoformat(),
                "enlace": "Drive %s: %s" % (ws_key.upper(), target),
                "entregable": "%s.xlsx — hoja '%s' añadida por el Mac el %s" % (
                    fname, sheets[0].get("name"), datetime.datetime.now().strftime("%d/%m %H:%M")),
                "nota": "Tracker acumulado. Hojas: %s. Escribe en la columna '%s' de la hoja nueva." % (hojas, hdr)})
    log("build APPEND OK %s -> %s (hojas: %s)" % (fname, target, hojas))
    return "ok:" + target


def _delta(op_task):
    os.makedirs(DELTAS, exist_ok=True)
    ts=datetime.datetime.now()
    # microsegundos + hash del id: dos builds en el mismo segundo NO colisionan
    suf=hashlib.sha1((op_task.get("id","") + ts.isoformat()).encode()).hexdigest()[:4]
    fn=os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_%f")+"_"+suf+"_build_delta.json")
    json.dump({"generado":ts.isoformat(timespec="seconds"),"source":"build_deliverable","ops":[{"op":"update","task":op_task}]},
              open(fn,"w"), ensure_ascii=False, indent=1)


def _resolver_destino(ws, destino, nombre):
    """Router de destino (21/08/2026): 'raiz'/None dejan de significar PRIMER NIVEL.
    Se infiere del nombre del fichero y, si no hay señal clara, va al Inbox del ws."""
    try:
        import destino_router
        from config import load_config
        validos = list((load_config().get("deliver_map", {}).get(ws, {}).get("destinos") or {}).keys())
        d, motivo = destino_router.resolver(ws, destino, nombre, validos)
        log("build destino: %r -> %r (%s)" % (destino, d, motivo))
        return d
    except Exception as e:
        log("build: router de destino no critico (%s); uso el destino tal cual" % e)
        return None if str(destino).strip() in ("raiz", "None", "null", "") else destino


def _ruta_o_raiz(ws, destino):
    """Resuelve la ruta. Si la carpeta del destino inferido no existe todavia (p.ej.
    00.00_Inbox aun sin crear en ese Drive), NO rompe la entrega: cae a la raiz y avisa."""
    try:
        return deliver_path(ws, destino)
    except Exception as e:
        log("build: destino %r no disponible (%s) -> entrego en la RAIZ de %s" % (destino, e, ws))
        return deliver_path(ws, None)


def _localizar_origen(ws, origen):
    """Resuelve un fichero de partida (docx_edit, pptx_base). Acepta ruta absoluta, ruta
    relativa a la raiz del Drive del ws, o nombre de fichero (se busca).
    S7: si no lo encuentra, FALLA — no elige un fichero parecido por su cuenta."""
    if not origen:
        raise ValueError("falta el fichero de partida")
    if os.path.isabs(origen) and os.path.exists(origen):
        return origen
    raiz = deliver_path(ws, None)
    cand = os.path.join(raiz, origen)
    if os.path.exists(cand):
        return cand
    base = os.path.basename(origen)
    hits = []
    for dp, dn, fn in os.walk(raiz):
        dn[:] = [d for d in dn if not d.startswith(".")]
        if base in fn:
            hits.append(os.path.join(dp, base))
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise FileNotFoundError("no encuentro %r bajo el Drive de %s" % (origen, ws.upper()))
    raise ValueError("%r es ambiguo, %d coincidencias: %s. Da la ruta completa."
                     % (origen, len(hits), " | ".join(h[len(raiz):] for h in hits[:5])))


def process(job):
    fmt=job.get("format"); ws=(job.get("ws") or "").lower(); spec=job.get("spec") or {}
    fname=job.get("filename") or ("entregable_"+datetime.datetime.now().strftime("%H%M%S"))
    ext={"pptx":".pptx","pptx_base":".pptx","xlsx":".xlsx","xlsx_append":".xlsx","docx":".docx","docx_edit":".docx","pdf":".pdf"}.get(fmt)
    if not ext:
        raise ValueError("build: format desconocido %r (pptx|pptx_base|xlsx|xlsx_append|docx|docx_edit|pdf)" % fmt)
    st, estado_estilo = _estilo(ws if ws in ("eph","wm","nexus") else "default")
    if ws in ("eph", "wm"):
        # 18/11/2026 (COS-20261109-S1): redaccion neutra aprendida por el Medico,
        # antes del filtro S4. Solo frases exactas registradas en S4_redaccion_neutra.jsonl.
        try:
            import s4_redaccion as _s4r
            _cnt = {}
            job["spec"] = spec = _s4r.aplicar_obj(spec, ws, _cnt)
            _s4r.registrar(fname, ws, _cnt, "build")
        except Exception as _e:
            log("build: s4_redaccion no aplicada (%s)" % _e)
    if fmt == "xlsx_append":
        if ws in ("cos","trd"):
            _dd = os.path.join(AICOS_ROOT, "00_Global")
        else:
            _d2 = _resolver_destino(ws, job.get("destino"), fname + ext)
            _dd = _ruta_o_raiz(ws, _d2)
        return _procesar_xlsx_append(job, _dd, fname, st, ws)
    tmpd=tempfile.mkdtemp(); local=os.path.join(tmpd, fname+ext)
    if fmt in ("docx", "pdf"):
        import render_docx as _rd
        (_rd.render_docx if fmt == "docx" else _rd.render_pdf)(spec, local, st)
    elif fmt == "docx_edit":
        import render_docx as _rd
        _org = _localizar_origen(ws, job.get("origen") or spec.get("origen"))
        _inf = _rd.edit_docx(_org, local, spec.get("ops") or job.get("ops"),
                             exigir_todos=spec.get("exigir_todos", True))
        log("docx_edit sobre %s -> %s" % (os.path.basename(_org),
            "; ".join("%r x%d" % (i["buscar"], i["sustituciones"]) for i in _inf)))
    elif fmt == "pptx_base":
        # 15/09/2026: construir SOBRE una version anterior y/o la biblioteca en vez
        # de desde cero. El formato lo pone el original; aqui solo se eligen laminas,
        # se ordenan y se cambia el texto de las cajas que ya existen.
        from render_pptx_base import render_pptx_base as _rpb
        _inf = _rpb(spec, local, lambda n: _localizar_origen(ws, n))
        log("pptx_base: %d laminas (%d de la base, %d de la biblioteca)"
            % (_inf["laminas"], _inf["de_base"], _inf["de_biblioteca"]))
    else:
        (render_pptx if fmt=="pptx" else render_xlsx)(spec, local, st)

    # S4 sobre lo construido (solo destinos de cliente)
    if ws in ("eph","wm","nexus"):
        hits=dq._filtro_confidencialidad(local, ws)
        if hits and not job.get("override_confidencialidad"):
            os.makedirs(dq.RETENIDOS_DIR, exist_ok=True)
            dest=os.path.join(dq.RETENIDOS_DIR, fname+ext); shutil.move(local, dest)
            # SIDECAR DE RETENCION (10/09/2026). Sin el, un build retenido no se
            # puede soltar NUNCA: rechequear_retenidos() recorre sidecars, y el
            # camino de build no escribia ninguno. Ademas al descartarse el job
            # se perdian ws/destino/task_id, asi que aunque se soltara no habria
            # sitio al que entregarlo. Es el mismo fichero que usa la cola.
            with open(dest+dq.SIDECAR_SUF,"w") as f:
                json.dump({"ws": ws, "destino": job.get("destino") or "raiz",
                           "task_id": job.get("task_id"), "archivar_previa": False,
                           "origen": "build"}, f, ensure_ascii=False)
            with open(dest+".motivo.txt","w") as f:
                f.write("%s\nBUILD RETENIDO por S4. Hits:\n" % datetime.datetime.now().isoformat(timespec="seconds"))
                for h in hits: f.write(" - [%s] %s (workspace de origen: %s)\n" % (h["tipo"],h["valor"],h["ws_origen"]))
            if job.get("task_id"):
                _delta({"id":job["task_id"],"actualizada":datetime.datetime.now().date().isoformat(),
                        "siguiente_accion":"Benjamin: build '%s' RETENIDO por S4 (%s). Ver deliver_queue/retenidos/." %
                        (fname+ext, "; ".join(h["valor"] for h in hits[:4]))})
            log("build RETENIDO %s: %d hits S4" % (fname+ext, len(hits)))
            return "retenido"
        if hits: dq._registrar_overrides(hits, ws)

    # destino
    if ws in ("cos","trd"):
        dest_dir=os.path.join(AICOS_ROOT,"00_Global")
    else:
        _dst = _resolver_destino(ws, job.get("destino"), fname + ext)
        dest_dir = _ruta_o_raiz(ws, _dst)
    final=os.path.join(dest_dir, fname+ext)
    if os.path.exists(final):
        raise FileExistsError("build: ya existe %s en destino (no sobreescribo, S3)" % (fname+ext))
    shutil.copy2(local, final); shutil.rmtree(tmpd, ignore_errors=True)
    if job.get("task_id"):
        _delta({"id":job["task_id"],"estado":"review","actualizada":datetime.datetime.now().date().isoformat(),
                "enlace":"Drive %s: %s" % (ws.upper(), final),
                "entregable":"%s — construido por el Mac y colocado en Drive %s el %s" % (fname+ext, ws.upper(), datetime.datetime.now().strftime("%d/%m %H:%M")),
                "nota":"Ruta: %s | estilo %s: %s%s" % (final, ws.upper(), estado_estilo,
                        " (PROVISIONAL — sin aprobar por Bia; revisar antes de enviar a terceros)" if estado_estilo=="provisional"
                        else (" (NEUTRO — este ws no tiene estilo propio definido)" if estado_estilo=="neutro" else ""))})
    log("build OK %s -> %s" % (fname+ext, final))
    return "ok:"+final
