#!/usr/bin/env python3
"""Fase 2 del rail de decks: CLONAR una lamina real y sustituirle el texto.

Por que asi y no rellenando huecos por posicion: las laminas buenas de EPH tienen
10-16 cajas compuestas (cifras, etiquetas, columnas). Un renderer que asigna texto
"por orden de caja" las descuadra en cuanto una lamina tiene una cifra grande. Aqui
se hereda el mismo contrato que ya funciona en edit_docx: operaciones DETERMINISTAS
de sustitucion, y si una no encuentra su texto, se ABORTA en vez de escribir un
fichero medio bien (leccion L31).
"""
import copy, io, re
from pptx import Presentation

RE_RID = re.compile(rb'r:(?:id|embed|link)="(rId\d+)"')


def _clonar(src_slide, dest, layout=None):
    # CLAVE (10/09/2026): la lamina nueva se crea sobre el LAYOUT DE ORIGEN, no
    # sobre uno en blanco. Muchas laminas no llevan <p:bg> propio: heredan el
    # fondo del master. Clonadas a una Presentation() nueva, ese fondo se pierde
    # y el deck entero sale con texto blanco sobre blanco. Con el layout de
    # origen (posible porque el destino es una COPIA del deck fuente) el fondo
    # heredado viaja con la lamina.
    nueva = dest.slides.add_slide(layout or src_slide.slide_layout)
    for shp in list(nueva.shapes):
        shp._element.getparent().remove(shp._element)
    mapa = {}
    for rId, rel in src_slide.part.rels.items():
        if rel.reltype.endswith("slideLayout") or rel.reltype.endswith("notesSlide"):
            continue
        try:
            if rel.is_external:
                nuevo = nueva.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
            elif "image" in rel.reltype:
                # Reimportar el blob: dos decks distintos suelen traer media/image1.jpg
                # y si se reusa la parte, las fotos se pisan entre si.
                ip = nueva.part.get_or_add_image_part(io.BytesIO(rel._target.blob))
                nuevo = nueva.part.relate_to(ip[0] if isinstance(ip, tuple) else ip,
                                             rel.reltype)
            else:
                nuevo = nueva.part.relate_to(rel._target, rel.reltype)
            mapa[rId] = nuevo
        except Exception as e:
            print("   aviso rel %s: %s" % (rId, str(e)[:70]))
    from lxml import etree
    for shp in src_slide.shapes:
        xml = etree.tostring(copy.deepcopy(shp._element))
        def _remap(m):
            viejo = m.group(1).decode()
            nuevo = mapa.get(viejo, viejo)
            return m.group(0).replace(m.group(1), nuevo.encode())
        xml = RE_RID.sub(_remap, xml)
        nueva.shapes._spTree.append(etree.fromstring(xml))
    # EL FONDO VIVE EN <p:sld><p:cSld><p:bg>, NO como hijo directo de <p:sld>.
    # Buscarlo en la raiz (lo que hacia la v1) devuelve None SIEMPRE, asi que el
    # fondo no se clonaba nunca: un deck oscuro con texto blanco salia blanco
    # sobre blanco e ilegible. No se detecto antes porque las laminas con foto a
    # sangre sí se veian bien — tienen la imagen como shape, no como fondo.
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    src_c = src_slide._element.find(P + "cSld")
    bg = src_c.find(P + "bg") if src_c is not None else None
    if bg is not None:
        dst_c = nueva._element.find(P + "cSld")
        dst_c.insert(0, copy.deepcopy(bg))   # <p:bg> va SIEMPRE el primero en cSld
    return nueva


def _cajas(slide):
    out = []
    for sh in slide.shapes:
        if sh.has_text_frame and sh.text_frame.text.strip():
            out.append(sh)
    return out


def _poner_texto(sh, lineas):
    """Reescribe el text frame conservando el formato del primer run de cada
    parrafo. Si hay mas lineas que parrafos, se clona el ultimo parrafo."""
    tf = sh.text_frame
    pars = tf.paragraphs
    while len(pars) < len(lineas):
        nuevo = copy.deepcopy(pars[-1]._p)
        pars[-1]._p.getparent().append(nuevo)
        pars = tf.paragraphs
    for i, txt in enumerate(lineas):
        p = pars[i]
        runs = p.runs
        if not runs:
            continue
        runs[0].text = txt
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
    for p in list(tf.paragraphs)[len(lineas):]:
        p._p.getparent().remove(p._p)


def construir(plan, destino):
    """plan = [{"origen": Presentation, "lamina": n(1-based), "ops": [...]}]

    ops:
      {"buscar": "texto", "poner": "otro"}                    sustitucion literal
      {"caja": "prefijo actual", "lineas": ["...", "..."]}    reescribe la caja
    """
    # El destino es una COPIA del deck fuente: asi heredamos su tema, sus
    # masters y sus layouts. Al final se borran las laminas originales.
    dest = plan[0]["origen"]
    originales = [(e, e.get(
        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"))
        for e in list(dest.slides._sldIdLst)]
    fallos = []
    for n, paso in enumerate(plan, 1):
        if paso["origen"] is not dest:
            raise ValueError("pptx_clone: todas las laminas del plan tienen que salir "
                             "del mismo deck fuente (el destino es una copia suya). "
                             "Mezclar temas pierde fondos heredados.")
        src = list(dest.slides)[paso["lamina"] - 1]
        s = _clonar(src, dest)
        for op in paso.get("ops", []):
            if "lineas" in op:
                pref = op["caja"]
                objetivo = next((c for c in _cajas(s)
                                 if c.text_frame.text.strip().startswith(pref)), None)
                if objetivo is None:
                    fallos.append("L%d: no encuentro la caja que empieza por %r" % (n, pref))
                    continue
                _poner_texto(objetivo, op["lineas"])
            else:
                # PowerPoint parte el texto en runs por motivos arbitrarios (el
                # corrector, un cambio de idioma). Buscar dentro de cada run deja
                # fuera cualquier frase larga. Se trabaja a nivel de PARRAFO y se
                # reescribe en el primer run, que es el que lleva el formato.
                hecho = 0
                for c in _cajas(s):
                    for par in c.text_frame.paragraphs:
                        runs = par.runs
                        if not runs:
                            continue
                        entero = "".join(r.text for r in runs)
                        if op["buscar"] not in entero:
                            continue
                        runs[0].text = entero.replace(op["buscar"], op["poner"])
                        for r in runs[1:]:
                            r._r.getparent().remove(r._r)
                        hecho += 1
                if not hecho:
                    fallos.append("L%d: no encuentro %r" % (n, op["buscar"]))
    # Quitar la lamina de la lista NO basta: su parte sigue relacionada con el
    # presentation part y se serializa igual, con lo que el .pptx sale con
    # 'ppt/slides/slideN.xml' DUPLICADO y PowerPoint lo da por corrupto. Hay que
    # soltar tambien la relacion (10/09/2026).
    for d, rId in originales:
        dest.slides._sldIdLst.remove(d)
        if rId:
            try:
                dest.part.drop_rel(rId)
            except Exception as e:
                print("   aviso drop_rel %s: %s" % (rId, str(e)[:60]))
    if fallos:
        raise ValueError("pptx_clone: %d operacion(es) sin efecto — no escribo nada:\n  %s"
                         % (len(fallos), "\n  ".join(fallos)))
    dest.save(destino)
    return destino
