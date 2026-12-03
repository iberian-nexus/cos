#!/usr/bin/env python3
"""AI-CoS - Indice unico de leads (WhyMalaga).

Problema que resuelve (03/08/2026): los leads solo eran visibles en ventanas
cortas (inbox_digest = 2 dias, dives = 6 dias). Un lead de hace 3 semanas sin
ficha era invisible. Ademas los datos de contacto viven en campos distintos
segun quien creo la ficha, asi que un cruce que lea solo titulo/nota da falsos
"sin telefono" (caso Victoria, 24/07).

Que hace:
  1. Barre TODO el historico de correo de la cuenta (paginado, sin newer_than).
  2. Extrae de cada aviso: nombre, telefonos, email de contacto, ref del
     inmueble, portal, fecha y msg id.
  3. Cruza contra master_todo.json leyendo el REGISTRO COMPLETO de cada ficha
     (todos los campos, no solo titulo y nota).
  4. Escribe WS_WhyMalaga/leads_index.json con todo el historico y marca los
     HUERFANOS (lead sin ficha).
  5. Si AUTO_DELTA, deja un delta con los huerfanos en estado 'inbox' con id
     determinista WM-L-<msgid[-8:]>, de modo que re-ejecutarlo no duplica nada.

Las dependencias de Google se importan dentro de fetch() a proposito: asi el
modulo se puede importar y testear sin credenciales.
"""
import json, os, re, datetime

WS_FOLDER = "WS_WhyMalaga"
ACCOUNT = "wm"
AUTO_DELTA = True
MIN_HORAS = 20          # barrido completo como mucho 1 vez al dia
PAGES_MAX = 12          # 12 x 100 = hasta 1200 mensajes

# Numeros propios que aparecen en firmas y pies de correo: NUNCA son un lead.
# Si aparecen en el cruce, generan falsos positivos en cadena. Ampliar aqui.
INTERNAL_TELS = {
    "615225195",   # Borja Moreno (firma de sus reenvios)
}
QUERY = ("(from:idealista.com OR from:pisos.com OR from:fotocasa.es OR "
         "from:habitaclia.com OR from:inmobalia.com OR from:borja@whymalaga.com) "
         "-in:spam -in:trash")

# --- Reconocimiento de avisos que SI son un lead -------------------------
LEAD_HINTS = re.compile(
    r"(nuevo mensaje de|llamada atendida|llamada perdida|est[aá] interesad|"
    r"te ha (?:escrito|contactado|enviado)|solicita informaci[oó]n|"
    r"nueva petici[oó]n|quiere visitar|pide (?:cita|visita))", re.I)
# Avisos automaticos que NO son un lead directo
NOISE = re.compile(r"(REMS \d|weekly update|open house|newsletter|"
                   r"invitaci[oó]n actualizada|nuevas coincidencias)", re.I)

REF = re.compile(r"WM-\d{4,6}[A-Z]?")
RELAY = re.compile(r"[\w.+-]+@contacts\.idealista\.com", re.I)
MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")
PLATFORM_MAIL = re.compile(r"(idealista|pisos\.com|fotocasa|habitaclia|inmobalia|"
                           r"whymalaga|ephemerall|no-?reply|noresponder|notif)", re.I)

def phones(text):
    """Movil/fijo ES de 9 digitos que empieza por 6 o 7, tolerando separadores.
    Excluye los ids de tracking de los portales (cadenas de >9 digitos)."""
    if not text:
        return []
    norm = re.sub(r"(?<=\d)[ .\-](?=\d)", "", text)
    out = []
    for m in re.finditer(r"(?<!\d)(?:\+?34)?([67]\d{8})(?!\d)", norm):
        out.append(m.group(1))
    seen, res = set(), []
    for p in out:
        if p not in seen:
            seen.add(p); res.append(p)
    return res

NAME_PATS = [
    re.compile(r"nuevo mensaje de\s+(.+?)\s+sobre tu inmueble", re.I),
    re.compile(r"^\s*([A-Za-zÁÉÍÓÚÑáéíóúñ][\wÁÉÍÓÚÑáéíóúñ'’-]*(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ'’-]+){0,2})\s+para\s+", re.M),
    re.compile(r"(?:Nombre|Contacto|Cliente)\s*[:\-]\s*([^\n\r,;]{2,40})", re.I),
]

def name_of(subject, body):
    for pat in NAME_PATS:
        m = pat.search(subject or "") or pat.search((body or "")[:600])
        if m:
            cand = " ".join(m.group(1).split())
            if 2 < len(cand) < 45 and not PLATFORM_MAIL.search(cand):
                return cand
    return ""

def portal_of(text):
    low = (text or "").lower()
    for k, v in (("idealista", "Idealista"), ("pisos.com", "Pisos.com"),
                 ("fotocasa", "Fotocasa"), ("habitaclia", "Habitaclia"),
                 ("inmobalia", "Inmobalia")):
        if k in low:
            return v
    return "Correo"

def parse(messages):
    """messages: dicts con id/date/from/subject/snippet/body_excerpt."""
    leads = []
    for m in messages:
        subj = m.get("subject") or ""
        body = (m.get("body_excerpt") or "") + "\n" + (m.get("snippet") or "")
        blob = subj + "\n" + body
        if NOISE.search(subj) and not LEAD_HINTS.search(subj):
            continue
        if not LEAD_HINTS.search(blob):
            continue
        tels = [t for t in phones(blob) if t not in INTERNAL_TELS]
        relay = RELAY.findall(blob)
        mails = [e for e in MAIL.findall(blob)
                 if not PLATFORM_MAIL.search(e) and "@01D" not in e]
        if not (tels or relay or mails):
            continue
        leads.append({
            "msg_id": m.get("id", ""),
            "fecha": (m.get("date") or "")[:31],
            "nombre": name_of(subj, body),
            "tels": tels,
            "email": (mails[0] if mails else (relay[0] if relay else "")),
            "ref": (REF.search(blob).group(0) if REF.search(blob) else ""),
            "portal": portal_of(blob),
            "asunto": subj[:110],
        })
    return leads

def index_fichas(master_path):
    """Devuelve (por_telefono, por_nombre, ids) leyendo el REGISTRO COMPLETO."""
    with open(master_path) as f:
        data = json.load(f)
    tasks = data["tasks"] if isinstance(data, dict) and "tasks" in data else data
    by_tel, by_name, ids = {}, {}, set()
    for t in tasks:
        ids.add(t.get("id"))
        blob = json.dumps(t, ensure_ascii=False)
        for p in phones(blob):
            if p in INTERNAL_TELS:
                continue
            by_tel.setdefault(p, []).append(t)
        nm = (t.get("titulo") or "").lower()
        by_name[nm] = t
    return by_tel, by_name, ids, tasks

def match(lead, by_tel, tasks):
    for p in lead["tels"]:
        if p in by_tel:
            t = by_tel[p][0]
            return {"ficha": t.get("id"), "estado": t.get("estado"), "via": "telefono"}
    nm = (lead["nombre"] or "").lower().strip()
    if len(nm) > 3:
        for t in tasks:
            if nm in (t.get("titulo") or "").lower():
                return {"ficha": t.get("id"), "estado": t.get("estado"), "via": "nombre"}
    if lead["email"]:
        for t in tasks:
            if lead["email"].lower() in json.dumps(t, ensure_ascii=False).lower():
                return {"ficha": t.get("id"), "estado": t.get("estado"), "via": "email"}
    return None

def _when(lead):
    """Orden cronologico real: la cabecera Date es texto RFC2822, no ordenable."""
    from email.utils import parsedate_to_datetime
    try:
        d = parsedate_to_datetime(lead["fecha"])
        return d.replace(tzinfo=None)
    except Exception:
        return datetime.datetime.min

def build(messages, master_path):
    by_tel, _by_name, ids, tasks = index_fichas(master_path)
    vistos, unicos = set(), []
    for m in messages:                      # mismo mensaje puede venir de 2 fuentes
        if m.get("id") in vistos:
            continue
        vistos.add(m.get("id")); unicos.append(m)
    leads = parse(unicos)
    leads.sort(key=_when, reverse=True)
    for l in leads:
        mt = match(l, by_tel, tasks)
        l["ficha"] = mt["ficha"] if mt else None
        l["estado_ficha"] = mt["estado"] if mt else None
        l["match_via"] = mt["via"] if mt else None
        l["lead_id"] = "WM-L-" + (l["msg_id"] or "")[-8:]
    huerfanos, vistos_h = [], set()
    for l in leads:
        if l["ficha"] or l["lead_id"] in ids or l["lead_id"] in vistos_h:
            continue
        vistos_h.add(l["lead_id"]); huerfanos.append(l)
    return leads, huerfanos

def fetch():
    from config import load_config
    from mail_digest import get_service, _header, _body_text
    cfg = load_config()
    acct = cfg["mail_accounts"][ACCOUNT]
    svc = get_service(ACCOUNT, acct["email"])
    items, token, pages = [], None, 0
    while pages < PAGES_MAX:
        resp = svc.users().messages().list(userId="me", q=QUERY, maxResults=100,
                                           pageToken=token).execute()
        for m in resp.get("messages", []):
            msg = svc.users().messages().get(userId="me", id=m["id"], format="full").execute()
            h = msg.get("payload", {}).get("headers", [])
            items.append({"id": m["id"], "date": _header(h, "Date"),
                          "from": _header(h, "From"), "subject": _header(h, "Subject"),
                          "snippet": msg.get("snippet", ""),
                          "body_excerpt": _body_text(msg.get("payload", {}))[:2500]})
        token = resp.get("nextPageToken")
        pages += 1
        if not token:
            break
    return items

def run(force=False):
    from config import AICOS_ROOT, log
    master = os.path.join(AICOS_ROOT, "00_Global", "master_todo.json")
    idx = os.path.join(AICOS_ROOT, WS_FOLDER, "leads_index.json")
    # El barrido historico son cientos de llamadas a la API: no puede correr
    # cada 30 min con el resto del pipeline.
    if not force and os.path.exists(idx):
        edad = (datetime.datetime.now() -
                datetime.datetime.fromtimestamp(os.path.getmtime(idx)))
        if edad.total_seconds() < MIN_HORAS * 3600:
            log("leads_index: saltado (indice de hace %dh)" % int(edad.total_seconds() // 3600))
            return {"saltado": True}
    msgs = fetch()
    leads, huerfanos = build(msgs, master)
    outdir = os.path.join(AICOS_ROOT, WS_FOLDER)
    os.makedirs(outdir, exist_ok=True)
    now = datetime.datetime.now()
    with open(os.path.join(outdir, "leads_index.json"), "w") as f:
        json.dump({"generated": now.isoformat(timespec="seconds"),
                   "query": QUERY, "mensajes_barridos": len(msgs),
                   "leads": len(leads), "huerfanos": len(huerfanos),
                   "detalle": leads}, f, ensure_ascii=False, indent=1)
    if AUTO_DELTA and huerfanos:
        ops = []
        for l in huerfanos:
            tel = (" (tel " + l["tels"][0] + ")") if l["tels"] else ""
            ref = (" " + l["ref"]) if l["ref"] else ""
            ops.append({"op": "add", "task": {
                "id": l["lead_id"], "ws": "WM", "estado": "inbox",
                "prioridad": "Normal", "score": 50,
                "creada": now.strftime("%Y-%m-%d"),
                "titulo": "LEAD SIN TRIAR: " + (l["nombre"] or "sin nombre") + ref + tel,
                "contacto": ", ".join(l["tels"] + ([l["email"]] if l["email"] else [])) or "sin datos",
                "origen": l["portal"] + " / " + l["fecha"],
                "nota": "Detectado por leads_index.py (barrido historico completo). "
                        "Aviso original: " + l["asunto"] + ". msg " + l["msg_id"] +
                        ". Sin ficha previa. Triar: llamar, descartar o fusionar.",
                "siguiente_accion": "Triar este lead y darle estado real."}})
        dpath = os.path.join(AICOS_ROOT, "00_Global", "todo_deltas",
                             now.strftime("%Y%m%d_%H%M") + "_leads_index_huerfanos_delta.json")
        with open(dpath, "w") as f:
            json.dump({"ops": ops}, f, ensure_ascii=False, indent=1)
    log("leads_index OK: %d mensajes, %d leads, %d huerfanos" % (len(msgs), len(leads), len(huerfanos)))
    return {"mensajes": len(msgs), "leads": len(leads), "huerfanos": len(huerfanos)}

if __name__ == "__main__":
    import sys
    print(run(force="--force" in sys.argv))
