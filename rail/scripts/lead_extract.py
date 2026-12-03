#!/usr/bin/env python3
"""AI-CoS — Extractor de leads reutilizable para búsquedas de interesados (portales/correo).
Aprendizajes 23/07 (Benjamin):
 1) Filtrar remitentes que son la PLATAFORMA, no personas (idealista/pisos.com/no-reply...).
 2) Extraer el NOMBRE del asunto y del contexto, no solo de un campo 'Nombre:'.
 3) Salida siempre con columna 'Comentario'."""
import re

PLATFORM = re.compile(r'(idealista|pisos\.com|fotocasa|habitaclia|no[-_]?reply|noreply|mailer|notif|whymalaga|ephemerall|@01D|image\d)', re.I)
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]{2,}')
TEL = re.compile(r'(?:\+?34[\s.-]?)?[67]\d{2}[\s.-]?\d{2,3}[\s.-]?\d{2,3}[\s.-]?\d{0,2}')

# Patrones de nombre habituales en avisos de portales y reenvíos
NAME_PATTERNS = [
    re.compile(r'([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+){0,2})\s+(?:está interesad|te ha (?:enviado|escrito|contactad)|quiere|ha solicitad)', re.I),
    re.compile(r'(?:de|from)\s+([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+){0,2})\s*[<(]', ),
    re.compile(r'(?:Nombre|Name|Contacto|Cliente)\s*[:\-]\s*([A-ZÁÉÍÓÚÑ][^\n\r,;]{2,40})', re.I),
    re.compile(r'^([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+){1,2})\s+(?:tel|móvil|movil|teléf)', re.I | re.M),
]

def _name_from(text):
    for pat in NAME_PATTERNS:
        m = pat.search(text or "")
        if m:
            cand = m.group(1).strip()
            if 2 < len(cand) < 40 and not PLATFORM.search(cand):
                return cand
    return ""

def _name_from_display(from_hdr):
    # "Nombre Apellido <mail>" -> Nombre Apellido, si no es plataforma
    m = re.match(r'\s*"?([^"<]+?)"?\s*<', from_hdr or "")
    if m:
        cand = m.group(1).strip()
        if cand and not PLATFORM.search(cand) and not EMAIL.search(cand):
            return cand
    return ""

def extract(messages):
    """messages: lista de dicts con from/to/subject/snippet/body_excerpt/date.
    Devuelve leads deduplicados (dict por clave email|tel|nombre)."""
    leads = {}
    for m in sorted(messages, key=lambda x: x.get("date", ""), reverse=True):
        frm = m.get("from", "")
        subj = m.get("subject", "")
        blob = f"{subj}\n{m.get('body_excerpt') or ''}\n{m.get('snippet') or ''}"
        # emails/teléfonos de personas (no plataforma)
        emails = [e for e in EMAIL.findall(blob) if not PLATFORM.search(e)]
        tels = [re.sub(r'[\s.-]+', ' ', t).strip() for t in TEL.findall(blob)]
        nombre = _name_from_display(frm) or _name_from(subj) or _name_from(blob)
        # descartar si NO hay ni persona ni contacto real
        if not (emails or tels) and not nombre:
            continue
        # descartar si el único remitente es la plataforma y no hay nombre ni contacto humano
        if PLATFORM.search(frm) and not nombre and not emails:
            # aún puede ser válido si trae teléfono de interesado -> lo mantenemos
            if not tels:
                continue
        key = (emails[0].lower() if emails else "") or (tels[0].replace(" ", "") if tels else "") or nombre.lower()
        if not key:
            continue
        e = leads.setdefault(key, {"nombre": "", "email": "", "tel": "", "portal": "",
                                   "asunto": subj[:70], "fecha": m.get("date", "")[:16], "n": 0, "comentario": ""})
        e["n"] += 1
        if nombre and not e["nombre"]: e["nombre"] = nombre
        if emails and not e["email"]: e["email"] = emails[0]
        if tels and not e["tel"]: e["tel"] = tels[0]
        if not e["portal"]:
            low = (frm + blob[:200]).lower()
            e["portal"] = "Idealista" if "idealista" in low else ("Pisos.com" if "pisos.com" in low else "Correo")
    return leads

def to_xlsx(leads, path, titulo="Leads"):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = Workbook(); ws = wb.active; ws.title = titulo[:31]
    cols = ["Nombre", "Email", "Teléfono", "Portal", "Asunto del aviso", "Fecha", "Nº", "Estado seguimiento", "Comentario"]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="C1440E")
    for v in sorted(leads.values(), key=lambda x: -x["n"]):
        ws.append([v["nombre"], v["email"], v["tel"], v["portal"], v["asunto"], v["fecha"], v["n"], "", v["comentario"]])
    for col, w in zip("ABCDEFGHI", [22, 30, 16, 11, 44, 15, 5, 18, 30]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    wb.save(path)
    return ws.max_row - 1
