#!/usr/bin/env python3
"""AI-CoS — capa Word (31/08/2026). Cierra el hueco que reporto el Executor:
"no tengo ningun rail para poner un .docx en el Drive".

DOS capacidades DISTINTAS, a proposito:

  format "docx"       -> CREAR un documento nuestro desde un spec de TEXTO.
                         Mismo contrato que pptx/xlsx: el binario NACE en el Mac.

  format "docx_edit"  -> EDITAR un .docx que ya existe (tipico: el NDA que manda
                         un tercero con huecos resaltados). Operaciones
                         DETERMINISTAS de busqueda/sustitucion. NUNCA pisa el
                         original: escribe un fichero nuevo (S3).

LIMITE DURO DELIBERADO: docx_edit RECHAZA .doc (formato binario legacy). Se
podria convertir con LibreOffice, pero devolver a un abogado su propio contrato
re-renderizado por otro motor es un riesgo legal, no una comodidad: numeracion,
estilos y control de cambios pueden moverse. En ese caso el rail para y lo dice.
"""
import os, re, shutil, datetime

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


# ─────────────────────────────────────────────────────────── helpers de estilo

def _shade(cell, hex_color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def _linea(par, hex_color, grosor=6):
    """Regla horizontal bajo un parrafo (borde inferior)."""
    pPr = par._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(grosor))
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), hex_color)
    pbdr.append(bottom)
    pPr.append(pbdr)


def _base(doc, st):
    """Fuente y colores del workspace sobre los estilos del documento."""
    fuente = st.get("fuente", "Arial")
    n = doc.styles["Normal"]
    n.font.name = fuente
    n.font.size = Pt(10.5)
    n._element.rPr.rFonts.set(qn("w:eastAsia"), fuente)
    for nombre, tam, color in (("Heading 1", 16, st.get("dark", "383E42")),
                               ("Heading 2", 13, st.get("dark", "383E42")),
                               ("Heading 3", 11, st.get("grey", "666666"))):
        try:
            s = doc.styles[nombre]
            s.font.name = fuente
            s.font.size = Pt(tam)
            s.font.bold = True
            s.font.color.rgb = RGBColor.from_string(color)
        except KeyError:
            pass


# ─────────────────────────────────────────────────────── CREAR  (format: docx)

def render_docx(spec, path, st):
    """spec = {"titulo","subtitulo","meta":[...],"bloques":[{tipo,...}]}

    tipos: h1 | h2 | h3 | p | bullets | numerada | tabla | cita | salto | kv
    """
    doc = Document()
    _base(doc, st)
    for s in doc.sections:
        s.left_margin = s.right_margin = Inches(0.9)
        s.top_margin = Inches(0.8)
        s.bottom_margin = Inches(0.8)

    accent = st.get("accent", "4EADEA")
    dark = st.get("dark", "383E42")
    grey = st.get("grey", "666666")

    if spec.get("titulo"):
        p = doc.add_paragraph()
        r = p.add_run(spec["titulo"])
        r.font.size = Pt(22)
        r.font.bold = True
        r.font.color.rgb = RGBColor.from_string(dark)
        _linea(p, accent, 12)
    if spec.get("subtitulo"):
        p = doc.add_paragraph()
        r = p.add_run(spec["subtitulo"])
        r.font.size = Pt(12)
        r.font.color.rgb = RGBColor.from_string(grey)
    if spec.get("meta"):
        p = doc.add_paragraph()
        r = p.add_run("  ·  ".join(str(x) for x in spec["meta"]))
        r.font.size = Pt(8.5)
        r.font.color.rgb = RGBColor.from_string(grey)
    if spec.get("titulo") or spec.get("subtitulo"):
        doc.add_paragraph()

    for b in (spec.get("bloques") or []):
        t = (b.get("tipo") or "p").lower()
        if t == "salto":
            doc.add_page_break()
        elif t in ("h1", "h2", "h3"):
            doc.add_heading(b.get("texto", ""), level=int(t[1]))
        elif t == "p":
            doc.add_paragraph(b.get("texto", ""))
        elif t == "bullets":
            for it in (b.get("items") or []):
                doc.add_paragraph(str(it), style="List Bullet")
        elif t == "numerada":
            for it in (b.get("items") or []):
                doc.add_paragraph(str(it), style="List Number")
        elif t == "kv":
            # pares etiqueta/valor sin rejilla: para fichas y cabeceras de oferta
            for k, v in (b.get("items") or []):
                p = doc.add_paragraph()
                r = p.add_run("%s: " % k)
                r.font.bold = True
                r.font.color.rgb = RGBColor.from_string(dark)
                p.add_run(str(v))
        elif t == "cita":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.35)
            r = p.add_run(b.get("texto", ""))
            r.font.italic = True
            r.font.color.rgb = RGBColor.from_string(grey)
        elif t == "tabla":
            cab = b.get("cabecera") or []
            filas = b.get("filas") or []
            ncol = len(cab) or (len(filas[0]) if filas else 1)
            tb = doc.add_table(rows=0, cols=ncol)
            tb.style = "Table Grid"
            tb.alignment = WD_TABLE_ALIGNMENT.LEFT
            if cab:
                fila = tb.add_row().cells
                for i, c in enumerate(cab[:ncol]):
                    fila[i].text = ""
                    r = fila[i].paragraphs[0].add_run(str(c))
                    r.font.bold = True
                    r.font.size = Pt(9.5)
                    r.font.color.rgb = RGBColor.from_string(st.get("header_text", "FFFFFF"))
                    _shade(fila[i], st.get("header_fill", dark))
            for j, f in enumerate(filas):
                fila = tb.add_row().cells
                for i, c in enumerate(list(f)[:ncol]):
                    fila[i].text = ""
                    r = fila[i].paragraphs[0].add_run("" if c is None else str(c))
                    r.font.size = Pt(9.5)
                    if j % 2 == 1:
                        _shade(fila[i], st.get("fill2", "F2F4F5"))
            doc.add_paragraph()
        else:
            raise ValueError("render_docx: bloque de tipo desconocido %r" % t)

    if spec.get("pie"):
        p = doc.add_paragraph()
        _linea(p, grey, 4)
        r = doc.add_paragraph().add_run(spec["pie"])
        r.font.size = Pt(8)
        r.font.color.rgb = RGBColor.from_string(grey)

    doc.save(path)
    return path


# ────────────────────────────────────────────── EDITAR  (format: docx_edit)

def _parrafos_todos(doc):
    """Cuerpo + tablas + cabeceras/pies: un placeholder legal suele estar en tabla."""
    for p in doc.paragraphs:
        yield p
    for tb in doc.tables:
        for fila in tb.rows:
            for cel in fila.cells:
                for p in cel.paragraphs:
                    yield p
    for s in doc.sections:
        for cont in (s.header, s.footer):
            for p in cont.paragraphs:
                yield p


def _reemplazar_en_parrafo(par, buscar, poner, max_veces=None):
    """Sustituye conservando el formato del primer run afectado.

    Word parte el texto en runs por motivos arbitrarios (corrector, revisiones),
    asi que 'COMPANY NAME' puede vivir en 3 runs. Si no cabe en uno solo,
    fusiono el tramo minimo de runs que lo contiene y escribo ahi.

    Se calculan TODAS las ocurrencias de una vez y se sustituyen de ATRAS hacia
    DELANTE. Nunca se re-escanea el texto ya escrito: si no, un reemplazo como
    '00000000' -> 'B-00000000' se encuentra a si mismo y el bucle no termina.
    """
    texto = par.text
    if buscar not in texto:
        return 0
    ocur = []
    i = texto.find(buscar)
    while i != -1:
        ocur.append(i)
        i = texto.find(buscar, i + len(buscar))
    if max_veces is not None:
        ocur = ocur[:max_veces]
    if not ocur:
        return 0

    for ini in reversed(ocur):
        runs = par.runs
        if not runs:
            break
        pos, idx = [], 0
        for r in runs:
            pos.append((idx, idx + len(r.text)))
            idx += len(r.text)
        fin = ini + len(buscar)
        afectados = [k for k, (a, b) in enumerate(pos) if b > ini and a < fin]
        if not afectados:
            continue
        primero, ultimo = afectados[0], afectados[-1]
        pre = runs[primero].text[: ini - pos[primero][0]]
        post = runs[ultimo].text[fin - pos[ultimo][0]:]
        runs[primero].text = pre + poner + post
        for k in range(ultimo, primero, -1):
            runs[k]._element.getparent().remove(runs[k]._element)
    return len(ocur)


def edit_docx(origen, destino, ops, exigir_todos=True):
    """Aplica ops deterministas sobre `origen` y guarda en `destino`.

    ops: [{"op":"replace","buscar":"...","poner":"...","max":n?}, ...]
    Devuelve el informe por operacion. NUNCA toca `origen`.
    """
    ext = os.path.splitext(origen)[1].lower()
    if ext == ".doc":
        raise ValueError(
            "docx_edit: %s es .doc (binario legacy). No lo edito: convertirlo con "
            "otro motor puede mover numeracion, estilos y control de cambios, y "
            "esto suele ser un contrato que vuelve a un tercero. Pideselo en .docx "
            "o abrelo tu en Word." % os.path.basename(origen))
    if ext != ".docx":
        raise ValueError("docx_edit: extension no soportada %r (solo .docx)" % ext)
    if not os.path.exists(origen):
        raise FileNotFoundError("docx_edit: no existe el origen %s" % origen)
    if os.path.abspath(origen) == os.path.abspath(destino):
        raise ValueError("docx_edit: destino == origen. No sobreescribo (S3).")

    doc = Document(origen)
    informe = []
    for o in (ops or []):
        if (o.get("op") or "replace") != "replace":
            raise ValueError("docx_edit: op no soportada %r (solo 'replace')" % o.get("op"))
        buscar = o.get("buscar")
        poner = o.get("poner", "")
        if not buscar:
            raise ValueError("docx_edit: op sin 'buscar'")
        restantes = o.get("max")
        n = 0
        for par in _parrafos_todos(doc):
            if restantes is not None and n >= restantes:
                break
            n += _reemplazar_en_parrafo(
                par, buscar, poner,
                None if restantes is None else restantes - n)
        informe.append({"buscar": buscar, "poner": poner, "sustituciones": n})

    vacias = [i["buscar"] for i in informe if i["sustituciones"] == 0]
    if vacias and exigir_todos:
        raise ValueError(
            "docx_edit: %d operacion(es) no encontraron su texto y no se ha "
            "escrito nada: %s. Un reemplazo que no encuentra nada es un fallo "
            "silencioso, no un no-op." % (len(vacias), "; ".join(repr(v) for v in vacias)))

    doc.save(destino)
    return informe


# ─────────────────────────────────────────────── PDF  (format: pdf)

SOFFICE_CANDIDATOS = [
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/local/bin/soffice", "/opt/homebrew/bin/soffice",
    "/usr/bin/soffice", "soffice", "libreoffice",
]


def _buscar_soffice():
    import shutil as _sh
    for c in SOFFICE_CANDIDATOS:
        if os.path.isabs(c):
            if os.path.exists(c):
                return c
        else:
            w = _sh.which(c)
            if w:
                return w
    return None


def render_pdf(spec, path, st):
    """Genera el .docx y lo convierte a PDF con LibreOffice headless.

    Si LibreOffice no esta instalado, FALLA con instrucciones — no entrega un
    .docx renombrado a .pdf, que es peor que no entregar nada.
    """
    import subprocess, tempfile
    soffice = _buscar_soffice()
    if not soffice:
        raise RuntimeError(
            "render_pdf: no encuentro LibreOffice en este Mac. Instalalo "
            "(brew install --cask libreoffice) o pide el entregable en .docx.")
    tmpd = tempfile.mkdtemp()
    docx_tmp = os.path.join(tmpd, os.path.splitext(os.path.basename(path))[0] + ".docx")
    render_docx(spec, docx_tmp, st)
    r = subprocess.run([soffice, "--headless", "--convert-to", "pdf",
                        "--outdir", tmpd, docx_tmp],
                       capture_output=True, timeout=180)
    pdf_tmp = os.path.splitext(docx_tmp)[0] + ".pdf"
    if not os.path.exists(pdf_tmp):
        raise RuntimeError("render_pdf: LibreOffice no produjo el PDF: %s"
                           % (r.stderr or b"")[:300].decode("utf-8", "ignore"))
    shutil.move(pdf_tmp, path)
    shutil.rmtree(tmpd, ignore_errors=True)
    return path
