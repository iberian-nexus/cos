import copy, io
from pptx import Presentation
from pptx.oxml.ns import qn

def clonar(dest, src_slide):
    """Copia src_slide (de otra presentacion) al final de dest. Devuelve el slide nuevo."""
    # layout en blanco
    blank = None
    for lay in dest.slide_layouts:
        if not lay.placeholders or lay.name.lower().startswith("blank"):
            blank = lay; break
    if blank is None: blank = dest.slide_layouts[-1]
    nueva = dest.slides.add_slide(blank)
    # vaciar lo que traiga el layout
    for sh in list(nueva.shapes):
        sh._element.getparent().remove(sh._element)
    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    # fondo: <p:sld><p:cSld><p:bg> y va SIEMPRE primero dentro de cSld
    src_c = src_slide._element.find(P+"cSld")
    bg = src_c.find(P+"bg") if src_c is not None else None
    if bg is not None:
        nueva._element.find(P+"cSld").insert(0, copy.deepcopy(bg))
    # formas
    dst_tree = nueva.shapes._spTree
    src_tree = src_slide.shapes._spTree
    for el in list(src_tree):
        if el.tag.endswith("}nvGrpSpPr") or el.tag.endswith("}grpSpPr"):
            continue
        dst_tree.append(copy.deepcopy(el))
    # relaciones (imagenes, etc.)
    remap = {}
    for rId, rel in src_slide.part.rels.items():
        if rel.reltype.endswith("/slideLayout") or rel.reltype.endswith("/notesSlide"):
            continue   # relacionarse con el layout de la OTRA presentacion duplica master+theme
        if rel.is_external:
            remap[rId] = nueva.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
        else:
            part = rel.target_part
            # NO relacionar con el part de la OTRA presentacion: arrastra su paquete
            # entero y el zip sale con partes duplicadas. Reimportamos el blob.
            if "image" in rel.reltype:
                ip, nuevo = nueva.part.get_or_add_image_part(io.BytesIO(part.blob))
                remap[rId] = nuevo
            else:
                remap[rId] = nueva.part.relate_to(part, rel.reltype)
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for el in dst_tree.iter():
        for at in list(el.attrib):
            if at.startswith(R):
                v = el.get(at)
                if v in remap: el.set(at, remap[v])
    return nueva

def orden(dest, indices):
    """Reordena sldIdLst segun 'indices' (lista de posiciones actuales) y BORRA el resto
    soltando su relacion (si no: slideN.xml duplicado -> fichero corrupto)."""
    lst = dest.slides._sldIdLst
    ids = list(lst)
    quedan = [ids[i] for i in indices]
    for el in ids:
        lst.remove(el)
    for el in quedan:
        lst.append(el)
    fuera = [el for el in ids if el not in quedan]
    for el in fuera:
        rId = el.get(qn("r:id"))
        if rId: dest.part.drop_rel(rId)
