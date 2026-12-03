# -*- coding: utf-8 -*-
"""AI-CoS — construir un .pptx A PARTIR DE UNO ANTERIOR y/o de la biblioteca.

El porque (15/09/2026). El Executor solo sabia CREAR presentaciones desde cero:
titulo + bullets, y el Mac las renderizaba con el estilo generico. Resultado:
laminas de 3 formas, sin fondo, sin imagenes, sin marca — mientras en el Drive ya
habia una version aprobada de ese mismo deck con 15-20 formas por lamina y una
biblioteca de 50 patrones. Benjamin, 15/09: "podria haber leido la v9 y crear la
v10 con las slides de la biblioteca, usando los layouts de la v9 que funcionaban".

Este modulo hace exactamente eso, y NADA MAS: no inventa formato. Toma laminas
que ya existen (de la version anterior o de la biblioteca), las ordena, y cambia
el TEXTO dentro de las cajas que ya estan. El formato lo pone el original.

Contrato del spec (format "pptx_base"):
  base        nombre/ruta del .pptx de partida (obligatorio si alguna lamina usa indice)
  biblioteca  nombre/ruta del .pptx de patrones (obligatorio si alguna usa "B##")
  laminas     lista, EN EL ORDEN FINAL:
     {"de": 4}                        lamina 4 (0-based) de la base, tal cual
     {"de": "B17"}                    patron B17 de la biblioteca (B## es 1-based)
     {"de": 10, "textos": {"3": "titulo\\nsegunda linea", "6": "cuerpo"}}
     {"de": 0, "pie": {"titulo": "URBAN", "texto": "descripcion corta"}}

`textos` mapea INDICE DE FORMA -> texto nuevo. Los indices se leen de la propia
presentacion de partida; si uno no existe o no admite texto, el job FALLA (S7:
antes reventar que colocar el texto en la caja equivocada).

`tablas` (12/11/2026): {"de": 7, "tablas": {"1": [["cab1", null], ["a", "b"]]}}
mapea INDICE DE FORMA -> lista de filas; reescribe solo CELDAS EXISTENTES (null = no
tocar). No crea filas ni columnas: si se piden de mas, el job FALLA.

`pie` pinta una banda inferior sobre una lamina de imagen a toda pagina.
"""
import copy, os
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.text.text import _Paragraph

try:
    from clone_slide import clonar, orden          # si existe como modulo aparte
except Exception:
    clonar = orden = None


def _escribir_tf(tf, nuevo):
    """Reescribe un text frame conservando el formato del primer run. Varias lineas =
    varios parrafos clonados del primero (asi heredan tamano, color y fuente)."""
    lineas = str(nuevo).split("\n")
    p0 = tf.paragraphs[0]
    if not p0.runs:
        p0.add_run()
    p0.runs[0].text = lineas[0]
    for r in p0.runs[1:]:
        r._r.getparent().remove(r._r)
    for p in tf.paragraphs[1:]:
        p._p.getparent().remove(p._p)
    for l in lineas[1:]:
        np = copy.deepcopy(p0._p)
        p0._p.getparent().append(np)
        pp = _Paragraph(np, tf)
        pp.runs[0].text = l
        for r in pp.runs[1:]:
            r._r.getparent().remove(r._r)


def _set_text(shape, nuevo, ref):
    """Cambia el texto de una caja conservando el formato del primer run."""
    if not shape.has_text_frame:
        if getattr(shape, "has_table", False):
            raise ValueError("pptx_base: la forma %s es una TABLA; usa 'tablas', no 'textos'" % ref)
        raise ValueError("pptx_base: la forma %s no admite texto" % ref)
    _escribir_tf(shape.text_frame, nuevo)


def _set_tabla(shape, filas, ref):
    """12/11/2026 (Medico, opcion B de Benjamin en COS-20261021-S2): reescribe CELDAS
    EXISTENTES de una tabla. No crea ni borra filas ni columnas. `filas` = lista de
    listas; None en una celda = dejarla como esta. Mas filas/columnas de las que hay
    -> el job FALLA (S7)."""
    if not getattr(shape, "has_table", False):
        raise ValueError("pptx_base: la forma %s no es una tabla" % ref)
    tbl = shape.table
    nf, nc = len(tbl.rows), len(tbl.columns)
    if not isinstance(filas, (list, tuple)) or not filas:
        raise ValueError("pptx_base: 'tablas' en %s tiene que ser una lista de filas no vacia" % ref)
    if len(filas) > nf:
        raise ValueError("pptx_base: la tabla %s tiene %d filas, pedidas %d (no se crean filas)"
                         % (ref, nf, len(filas)))
    for i, fila in enumerate(filas):
        if not isinstance(fila, (list, tuple)):
            raise ValueError("pptx_base: la fila %d de %s no es una lista" % (i, ref))
        if len(fila) > nc:
            raise ValueError("pptx_base: la tabla %s tiene %d columnas, pedidas %d en la fila %d "
                             "(no se crean columnas)" % (ref, nc, len(fila), i))
    n = 0
    for i, fila in enumerate(filas):
        for j, val in enumerate(fila):
            if val is not None:
                _escribir_tf(tbl.cell(i, j).text_frame, val); n += 1
    return n


def _pie(slide, titulo, texto, ancho_in, alto_in):
    """Banda inferior sobre una foto a toda pagina: nombre grande + una linea."""
    caja = slide.shapes.add_textbox(Inches(0), Inches(alto_in - 1.35),
                                    Inches(ancho_in), Inches(1.35))
    caja.fill.solid(); caja.fill.fore_color.rgb = RGBColor(0x0A, 0x0A, 0x14)
    caja.line.fill.background()
    tf = caja.text_frame; tf.word_wrap = True
    tf.margin_left = Inches(0.7); tf.margin_top = Inches(0.18)
    r = tf.paragraphs[0].add_run(); r.text = str(titulo or "")
    r.font.size = Pt(24); r.font.bold = True; r.font.name = "Arial"
    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    if texto:
        r2 = tf.add_paragraph().add_run(); r2.text = str(texto)
        r2.font.size = Pt(12); r2.font.name = "Arial"
        r2.font.color.rgb = RGBColor(0xD6, 0xDA, 0xE3)


def render_pptx_base(spec, destino, localizar):
    """`localizar(nombre)` resuelve un nombre de fichero a ruta absoluta (lo aporta
    build_deliverable, que ya sabe buscar dentro del Drive del workspace)."""
    laminas = spec.get("laminas") or []
    if not laminas:
        raise ValueError("pptx_base: 'laminas' vacio")

    usa_base = any(not str(l.get("de", "")).upper().startswith("B") for l in laminas)
    usa_bib  = any(str(l.get("de", "")).upper().startswith("B") for l in laminas)
    if usa_base and not spec.get("base"):
        raise ValueError("pptx_base: hay laminas por indice pero falta 'base'")
    if usa_bib and not spec.get("biblioteca"):
        raise ValueError("pptx_base: hay laminas B## pero falta 'biblioteca'")

    ruta_base = localizar(spec["base"]) if usa_base else None
    prs = Presentation(ruta_base) if usa_base else Presentation()
    n_orig = len(prs.slides)
    bib = Presentation(localizar(spec["biblioteca"])) if usa_bib else None

    # 1) clonar los patrones de biblioteca al final, anotando donde cayeron
    pos, clonadas = [], 0
    for l in laminas:
        de = l.get("de")
        if isinstance(de, str) and de.upper().startswith("B"):
            i = int(de[1:]) - 1                     # B01 es la primera
            if not (0 <= i < len(bib.slides)):
                raise ValueError("pptx_base: %s fuera de la biblioteca (%d patrones)" % (de, len(bib.slides)))
            clonar(prs, bib.slides[i])
            pos.append(n_orig + clonadas); clonadas += 1
        else:
            i = int(de)
            if not (0 <= i < n_orig):
                raise ValueError("pptx_base: la base tiene %d laminas, pedida la %d" % (n_orig, i))
            pos.append(i)

    # 2) dejar solo esas, en ese orden
    orden(prs, pos)

    # 3) textos y pies
    anch = prs.slide_width / 914400.0
    alto = prs.slide_height / 914400.0
    celdas = 0
    for k, l in enumerate(laminas):
        s = prs.slides[k]
        for idx, nuevo in (l.get("textos") or {}).items():
            j = int(idx)
            if not (0 <= j < len(s.shapes)):
                raise ValueError("pptx_base: lamina %d (de=%s) tiene %d formas, pedida la %d"
                                 % (k, l.get("de"), len(s.shapes), j))
            _set_text(s.shapes[j], nuevo, "%d/%d" % (k, j))
        for idx, filas in (l.get("tablas") or {}).items():
            j = int(idx)
            if not (0 <= j < len(s.shapes)):
                raise ValueError("pptx_base: lamina %d (de=%s) tiene %d formas, pedida la %d"
                                 % (k, l.get("de"), len(s.shapes), j))
            celdas += _set_tabla(s.shapes[j], filas, "%d/%d" % (k, j))
        p = l.get("pie")
        if p:
            _pie(s, p.get("titulo"), p.get("texto"), anch, alto)

    prs.save(destino)
    return {"laminas": len(laminas), "de_base": len(laminas) - clonadas, "de_biblioteca": clonadas,
            "celdas_tabla": celdas}
