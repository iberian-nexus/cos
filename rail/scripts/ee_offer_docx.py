#!/usr/bin/env python3
"""ee_offer_docx.py · Genera ofertas y term sheets de Ephemerall Energy con el formato de casa.

Formato tomado de la oferta enviada a Wenea (O26015, v04, 28/10/2026):
portada con logo, «Resumen del documento» + «Índice», cuerpo con cabecera y pie,
tablas con cabecera azul, Arial, A4.

Uso:  python3 ee_offer_docx.py spec.json salida.docx [--logo ee_logo.png]

spec.json:
{
  "ref": "O26031_A3_EE_ES_ENDESA_ALBACETE",
  "etiqueta": "TERM SHEET · FASE F0",            # línea azul de portada
  "titulo": "WAYPOINT SMART STOP · ALBACETE",
  "subtitulo": "Parcela junto a la A-31, Albacete",
  "descripcion": "Una o dos frases de qué es el documento",
  "fase": "Fase F0 (documento preliminar y no vinculante)",
  "version": "v04",
  "fecha": "17 de noviembre de 2026",
  "preparado_para": "Ricardo Torrecillas",
  "tipo_cabecera": "Term sheet",                  # u "Oferta comercial"
  "pie_extra": "Documento preliminar y no vinculante",   # opcional; en ofertas: "Bon pour accord: ____"
  "resumen": [["Referencia","..."], ...],          # tabla «Resumen del documento»
  "secciones": [
    {"titulo": "La propuesta en una página", "bloques": [
       {"tipo":"p","texto":"..."},
       {"tipo":"bullets","items":["...","..."]},
       {"tipo":"callout","etiqueta":"VERSIÓN 04","texto":"..."},
       {"tipo":"nota","texto":"texto pequeño gris"},
       {"tipo":"tabla","cabecera":["Concepto","Condición"],"filas":[["..",".."]],"anchos":[3100,6260]},
       {"tipo":"h2","titulo":"Subapartado"}   # se numera solo (1.1., 1.2.) y entra en el índice
    ]}
  ],
  "anexos": [ {"titulo":"Anexo I · Planos", "bloques":[...]} ]   # opcional, sin numerar
}
Los títulos se numeran solos. No escribas números en «titulo».
"""
import json, sys, argparse
from docx import Document
from docx.shared import Pt, Cm, RGBColor, Emu
from docx.enum.text import WD_BREAK
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

AZUL = "1242C8"; NEGRO = "07090B"; GRIS = "3D4B5C"; BORDE = "C9CDD1"; FONDO = "F2F4F5"
EMPRESA = "EPHEMERALL ENERGY"  # 18/11/2026: sin Fugifour (en causa de disolución, aviso de J.M. Murciano)
FONT = "Arial"


def rgb(h): return RGBColor.from_string(h)


def run(p, text, size=10, bold=False, italic=False, color=NEGRO):
    r = p.add_run(text)
    r.font.name = FONT; r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    r.font.size = Pt(size); r.font.bold = bold; r.font.italic = italic
    r.font.color.rgb = rgb(color)
    return r


def spacing(p, before=0, after=0, line=None):
    pf = p.paragraph_format
    pf.space_before = Pt(before); pf.space_after = Pt(after)
    if line: pf.line_spacing = line


def border_bottom(p, color=AZUL, sz=18, space=10):
    pPr = p._p.get_or_add_pPr()
    b = OxmlElement("w:pBdr"); bt = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", str(sz)), ("space", str(space)), ("color", color)):
        bt.set(qn("w:" + k), v)
    b.append(bt); pPr.append(b)


def cell_fmt(cell, fill=None):
    tcPr = cell._tc.get_or_add_tcPr()
    if fill:
        shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear"); shd.set(qn("w:fill"), fill); tcPr.append(shd)
    mar = OxmlElement("w:tcMar")
    for side, w in (("top", 70), ("left", 100), ("bottom", 70), ("right", 100)):
        e = OxmlElement("w:" + side); e.set(qn("w:w"), str(w)); e.set(qn("w:type"), "dxa"); mar.append(e)
    tcPr.append(mar)


def table(doc, cabecera, filas, anchos=None):
    n = len(cabecera)
    if not anchos:
        anchos = [3100, 6260] if n == 2 else [int(9360 / n)] * n
    t = doc.add_table(rows=1 + len(filas), cols=n)
    tblPr = t._tbl.tblPr
    bd = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement("w:" + side)
        for k, v in (("val", "single"), ("sz", "2"), ("space", "0"), ("color", BORDE)):
            e.set(qn("w:" + k), v)
        bd.append(e)
    tblPr.append(bd)
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)
    for e in tblPr.findall(qn("w:tblW")): e.set(qn("w:w"), str(sum(anchos))); e.set(qn("w:type"), "dxa")
    for gc, w in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), anchos): gc.set(qn("w:w"), str(w))
    for ri, fila in enumerate([cabecera] + filas):
        tr = t.rows[ri]
        if ri == 0:
            trPr = tr._tr.get_or_add_trPr(); h = OxmlElement("w:tblHeader"); h.set(qn("w:val"), "1"); trPr.append(h)
        for ci, txt in enumerate(fila):
            c = tr.cells[ci]; c.width = Emu(int(anchos[ci] * 635))
            fill = AZUL if ri == 0 else (FONDO if ci == 0 else None)
            cell_fmt(c, fill)
            p = c.paragraphs[0]; spacing(p, 0, 0, 1.0)
            run(p, str(txt), 9.5, bold=(ri == 0), color=("FFFFFF" if ri == 0 else NEGRO))
    doc.add_paragraph().paragraph_format.space_after = Pt(4)
    return t


def h1(doc, text):
    p = doc.add_paragraph(style="Heading 1")
    spacing(p, 16, 8); run(p, text, 13.5, bold=True)
    border_bottom(p, BORDE, 6, 4)
    p.paragraph_format.keep_with_next = True
    return p


def h2(doc, text):
    p = doc.add_paragraph(style="Heading 2")
    spacing(p, 10, 4); run(p, text, 11, bold=True, color=AZUL)
    p.paragraph_format.keep_with_next = True
    return p


def para(doc, text, size=10, color=NEGRO, italic=False, after=6):
    p = doc.add_paragraph(); spacing(p, 0, after, 1.1); run(p, text, size, italic=italic, color=color); return p


def bullets(doc, items):
    for it in items:
        p = doc.add_paragraph(style="List Bullet"); spacing(p, 0, 3.5, 1.08)
        p.paragraph_format.left_indent = Emu(403 * 635); p.paragraph_format.first_line_indent = Emu(-288 * 635)
        run(p, it, 9.5)
    doc.paragraphs[-1].paragraph_format.space_after = Pt(7)


def callout(doc, etiqueta, texto):
    p = doc.add_paragraph(); spacing(p, 2, 7, 1.1)
    run(p, etiqueta + "  ", 9.5, bold=True, color=AZUL); run(p, texto, 9.5, italic=True, color=GRIS)


def page_field(p, size=7):
    r = run(p, "", size, color=GRIS)
    for typ, txt in (("begin", None), (None, " PAGE "), ("separate", None), (None, "1"), ("end", None)):
        rr = run(p, "", size, color=GRIS)
        if typ:
            fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), typ); rr._r.append(fc)
        elif txt.strip() == "PAGE":
            it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = txt; rr._r.append(it)
        else:
            rr.text = txt


def bloques(doc, bl, num, sub):
    for b in bl:
        t = b.get("tipo")
        if t == "p": para(doc, b["texto"])
        elif t == "bullets": bullets(doc, b["items"])
        elif t == "callout": callout(doc, b["etiqueta"], b["texto"])
        elif t == "nota": para(doc, b["texto"], 9, GRIS)
        elif t == "tabla": table(doc, b["cabecera"], b["filas"], b.get("anchos"))
        elif t == "h2":
            sub[0] += 1; h2(doc, f"{num}.{sub[0]}.  {b['titulo']}")
        else: raise ValueError("bloque desconocido: %s" % t)


def build(spec, out, logo):
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    s0 = doc.sections[0]
    s0.page_width, s0.page_height = Cm(21.0), Cm(29.7)
    for a, v in (("left_margin", 1100), ("right_margin", 1100), ("top_margin", 1100), ("bottom_margin", 1000)):
        setattr(s0, a, Emu(v * 635))
    # PORTADA
    p = doc.add_paragraph(); spacing(p, 60, 0)
    if logo: p.add_run().add_picture(logo, width=Cm(8.73))
    p = doc.add_paragraph(); spacing(p, 70, 0); border_bottom(p)
    p = doc.add_paragraph(); spacing(p, 20, 3); run(p, spec["etiqueta"], 10, True, color=AZUL)
    p = doc.add_paragraph(); spacing(p, 0, 4, 1.0); run(p, spec["titulo"], 23, True)
    p = doc.add_paragraph(); spacing(p, 0, 14); run(p, spec.get("subtitulo", ""), 13, color=GRIS)
    p = doc.add_paragraph(); spacing(p, 0, 26, 1.1); run(p, spec.get("descripcion", ""), 10.5)
    p = doc.add_paragraph(); spacing(p, 0, 2); run(p, spec["ref"], 10.5, True)
    p = doc.add_paragraph(); spacing(p, 0, 2); run(p, f"{spec['fase']}  ·  {spec['version']}  ·  {spec['fecha']}", 9.5, color=GRIS)
    p = doc.add_paragraph(); spacing(p, 0, 40); run(p, f"Preparado para {spec['preparado_para']}", 9.5, color=GRIS)
    p = doc.add_paragraph(); spacing(p, 0, 2); run(p, EMPRESA, 7.5, color=GRIS)
    p = doc.add_paragraph(); run(p, "Confidencial", 7.5, True, color=AZUL)
    # CUERPO (sección nueva con cabecera y pie)
    s1 = doc.add_section(WD_SECTION.NEW_PAGE)
    for a in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(s1, a, Emu(1000 * 635))
    s1.header.is_linked_to_previous = False; s1.footer.is_linked_to_previous = False
    hp = s1.header.paragraphs[0]
    run(hp, f"EPHEMERALL ENERGY  ·  {spec.get('tipo_cabecera','Oferta comercial')}  ·  {spec['ref']}  ·  F0  ·  {spec['version']}", 7, color=GRIS)
    fp = s1.footer.paragraphs[0]; fp.alignment = 1
    run(fp, EMPRESA + "  ·  Página ", 7, color=GRIS); page_field(fp, 7)
    if spec.get("pie_extra"): run(fp, "  ·  " + spec["pie_extra"], 7, color=GRIS)
    # portada sin cabecera
    s0.header.is_linked_to_previous = False; s0.footer.is_linked_to_previous = False
    # RESUMEN + ÍNDICE
    h1(doc, "Resumen del documento")
    table(doc, ["Concepto", "Dato"], spec["resumen"])
    h2(doc, "Índice")
    for i, sec in enumerate(spec["secciones"], 1):
        p = doc.add_paragraph(); spacing(p, 0, 2.5); run(p, f"{i}.  {sec['titulo']}", 9.5)
        j = 0
        for b in sec["bloques"]:
            if b.get("tipo") == "h2":
                j += 1; p = doc.add_paragraph(); spacing(p, 0, 2.5); run(p, f"     {i}.{j}.  {b['titulo']}", 9.5)
    for an in spec.get("anexos", []):
        p = doc.add_paragraph(); spacing(p, 0, 2.5); run(p, an["titulo"], 9.5)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    # SECCIONES
    for i, sec in enumerate(spec["secciones"], 1):
        h1(doc, f"{i}.  {sec['titulo']}")
        bloques(doc, sec["bloques"], i, [0])
    for an in spec.get("anexos", []):
        h1(doc, an["titulo"]); bloques(doc, an["bloques"], 0, [0])
    doc.save(out)


def _main():
    if len(sys.argv) > 1 and sys.argv[1] == "--portada":
        ap = argparse.ArgumentParser(); ap.add_argument("src"); ap.add_argument("out"); ap.add_argument("cover")
        ap.add_argument("--logo", default=None); a = ap.parse_args(sys.argv[2:])
        add_cover(a.src, a.out, json.load(open(a.cover, encoding="utf-8")), a.logo); print("OK", a.out); return
    ap = argparse.ArgumentParser()
    ap.add_argument("spec"); ap.add_argument("out"); ap.add_argument("--logo", default=None)
    a = ap.parse_args()
    build(json.load(open(a.spec, encoding="utf-8")), a.out, a.logo)
    print("OK", a.out)


# ---------------------------------------------------------------------------
# Portada para documentos que ya existen (contratos, borradores de acuerdo)
# python3 ee_offer_docx.py --portada entrada.docx salida.docx portada.json --logo ee_offer_logo.png
# portada.json: {"etiqueta","titulo","subtitulo","descripcion","ref","meta","preparado_para"}
def add_cover(src, out, c, logo):
    d = Document(src)
    first = d.paragraphs[0]
    def np():
        return first.insert_paragraph_before()
    p = np(); spacing(p, 60, 0)
    if logo: p.add_run().add_picture(logo, width=Cm(8.73))
    p = np(); spacing(p, 70, 0); border_bottom(p)
    p = np(); spacing(p, 20, 3); run(p, c["etiqueta"], 10, True, color=AZUL)
    p = np(); spacing(p, 0, 4, 1.0); run(p, c["titulo"], 23, True)
    p = np(); spacing(p, 0, 14, 1.1); run(p, c.get("subtitulo", ""), 13, color=GRIS)
    if c.get("descripcion"):
        p = np(); spacing(p, 0, 26, 1.1); run(p, c["descripcion"], 10.5)
    p = np(); spacing(p, 0, 2); run(p, c["ref"], 10.5, True)
    p = np(); spacing(p, 0, 2); run(p, c["meta"], 9.5, color=GRIS)
    if c.get("preparado_para"):
        p = np(); spacing(p, 0, 40); run(p, "Preparado para " + c["preparado_para"], 9.5, color=GRIS)
    p = np(); run(p, "Confidencial", 7.5, True, color=AZUL)
    p.add_run().add_break(WD_BREAK.PAGE)
    s = d.sections[0]
    s.different_first_page_header_footer = True
    for hf in (s.first_page_header, s.first_page_footer):
        hf.is_linked_to_previous = False
        for q in hf.paragraphs: 
            for r in q.runs: r.text = ""
    d.save(out)


if __name__ == "__main__":
    _main()
