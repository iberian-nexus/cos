#!/usr/bin/env python3
"""AI-CoS F2 — Digest de correo EPH/WM vía Gmail API (readonly).
Tokens OAuth: SOLO en ~/.aicos/tokens/. Salida: WS_*/inbox_digest.json.
Aislamiento: cada digest se escribe únicamente en la carpeta de su workspace."""
import base64, json, os, re, datetime, html

from config import load_config, AICOS_ROOT, AICOS_LOCAL, log
from gmail_cuota import ejecutar   # 27/11/2026: reintento ante cuota por minuto

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose"]
CLIENT_SECRET = os.path.join(AICOS_LOCAL, "client_secret.json")
TOKENS_DIR = os.path.join(AICOS_LOCAL, "tokens")

TASK_HINTS = re.compile(r"\b(por favor|puedes|podr[ií]as|necesito|urgente|deadline|antes del|bitte|k[oö]nntest|dringend|please|could you|need|asap)\b", re.I)
MEET_HINTS = re.compile(r"\b(reuni[oó]n|cita|llamada|meeting|call|termin|invit|calendar|zoom|meet\.google|teams)\b", re.I)

def token_listo(account_key):
    """25/09/2026: una cuenta sin token NO se autoriza desde el pipeline.
    launchd no tiene pantalla: run_local_server se quedaria esperando un
    navegador que nadie abre y colgaria la pasada entera. La autorizacion se
    hace a mano con scripts/autorizar_cuenta.py; hasta entonces la cuenta se
    salta con un aviso."""
    return os.path.exists(os.path.join(TOKENS_DIR, f"{account_key}.json"))


def get_service(account_key, email, interactivo=False):
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    os.makedirs(TOKENS_DIR, exist_ok=True)
    token_path = os.path.join(TOKENS_DIR, f"{account_key}.json")
    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactivo:
                raise RuntimeError(f"cuenta {account_key} sin autorizar: ejecuta "
                                   f"~/.aicos/venv/bin/python scripts/autorizar_cuenta.py {account_key}")
            if not os.path.exists(CLIENT_SECRET):
                raise RuntimeError(f"Falta {CLIENT_SECRET}")
            print(f"\n>>> Autoriza la cuenta {email} en el navegador que se abre...")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, SCOPES)
            creds = flow.run_local_server(port=0, prompt="select_account")
        with open(token_path, "w") as f:
            f.write(creds.to_json())
        os.chmod(token_path, 0o600)
    return build("gmail", "v1", credentials=creds, cache_discovery=False)

def _header(headers, name):
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")

def _body_text(payload):
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        t = _body_text(part)
        if t:
            return t
    return ""

_HTML_TAG  = re.compile(r"<[^>]+>")
_HTML_DROP = re.compile(r"<(script|style|head)[^>]*>.*?</\1>", re.I | re.S)
_HTML_BR   = re.compile(r"<\s*(br|/p|/div|/tr|/li|/h[1-6])\s*/?>", re.I)


def _html_text(payload):
    """Primer text/html del arbol, pasado a texto plano (sin dependencias)."""
    if payload.get("mimeType") == "text/html" and payload.get("body", {}).get("data"):
        raw = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
        raw = _HTML_DROP.sub(" ", raw)
        raw = _HTML_BR.sub("\n", raw)
        txt = html.unescape(_HTML_TAG.sub(" ", raw))
        txt = re.sub(r"[ \t\r\f\v\xa0]+", " ", txt)
        return re.sub(r"\n\s*\n+", "\n\n", txt).strip()
    for part in payload.get("parts", []) or []:
        t = _html_text(part)
        if t:
            return t
    return ""


def _cuerpo(payload):
    """COS-20261014-S3: texto del mensaje para el digest.

    `_body_text` solo mira text/plain; los correos que solo traen HTML (portales,
    newsletters de proveedores, muchos de WM) salian con body_excerpt VACIO
    (10 de 19 en el digest de WM del 14/10/2026). Aqui se cae a HTML -> texto.
    `_body_text` NO se toca: la importan deep_dive, galaxia_leads, leads_index y
    notas_gemini. Devuelve (texto, fuente) con fuente "plain" | "html" | ""."""
    t = _body_text(payload)
    if t.strip():
        return t, "plain"
    t = _html_text(payload)
    return (t, "html") if t else ("", "")


def _extracto(texto, limite):
    """Corta a `limite` y DICE que ha cortado (COS-20261014-S3): antes el corte
    era mudo y las sesiones de nube no sabian si veian el correo entero."""
    out = {"body_excerpt": texto[:limite]}
    if len(texto) > limite:
        out["truncado"] = True
        out["longitud_original"] = len(texto)
    return out


_CITA = re.compile(r"^(?:On .{5,200} wrote:|El .{5,200} escribi[oó]:|Am .{5,200} schrieb .{0,120}:"
                   r"|-{2,} ?(?:Original Message|Mensaje original|Urspr[uü]ngliche Nachricht) ?-{2,}"
                   r"|From: .+|De: .+|Von: .+)\s*$", re.M)


def _sin_cita(texto):
    """En un ENVIADO, lo que importa es lo que Benjamin escribio, no el hilo citado
    debajo. Se corta en la primera linea de cita; si no hay, se quitan las '>'."""
    m = _CITA.search(texto)
    if m and m.start() > 0:
        texto = texto[:m.start()]
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith(">")).strip()


def _adjuntos(payload):
    """Inventario de adjuntos (nombre, mimeType, bytes, attachment_id). Sin contenido.
    Las imagenes inline (logos de firma: Content-ID o disposition inline) no se
    listan, solo se cuentan: son ruido y en EPH hay una en casi cada correo."""
    lista, inline = [], 0
    def walk(p):
        nonlocal inline
        fn = p.get("filename") or ""
        body = p.get("body") or {}
        if fn and (body.get("attachmentId") or body.get("data")):
            hh = p.get("headers") or []
            disp = _header(hh, "Content-Disposition").lower()
            es_inline = (p.get("mimeType", "").startswith("image/")
                         and (disp.startswith("inline") or bool(_header(hh, "Content-ID"))))
            if es_inline:
                inline += 1
            else:
                lista.append({"nombre": fn, "mimeType": p.get("mimeType", ""),
                              "bytes": int(body.get("size") or 0),
                              "attachment_id": body.get("attachmentId", "")})
        for q in p.get("parts", []) or []:
            walk(q)
    walk(payload or {})
    return lista, inline


# ---------------------------------------------------------------------------
# COS-20261014-S11 (4): PREGUNTAS DE TERCEROS SIN RESPUESTA.
# Nadie vigilaba los hilos donde un tercero pregunta algo y Benjamin no contesta.
# Regla determinista (Ley 2, sin modelo): por HILO, se marca cuando
#   - el ULTIMO mensaje del hilo (segun Gmail, no segun la bandeja) es de un tercero,
#   - su cuerpo SIN la cita contiene una pregunta directa ('?' o '¿', URLs fuera),
#   - no hay mensaje de Benjamin (etiqueta SENT o From = la cuenta) posterior,
#   - y han pasado mas de PREG_DIAS_MIN dias.
# Ventana propia (pregunta_lookback_days, 21 por defecto): la de la bandeja es de
# 6-8 dias y con "> 5 dias" dejaria ver una pregunta solo uno o dos dias.
PREG_DIAS_MIN = 5
_URL = re.compile(r"(https?://|www\.)\S+", re.I)
_AUTOMATICO = re.compile(r"(no-?reply|do-?not-?reply|notification|notificacion|mailer-daemon|"
                         r"postmaster|bounce|newsletter|calendar-notification|@docs\.google\.com|"
                         r"@accounts\.google\.com|@linkedin\.com|@clickup\.com)", re.I)


_ASUNTO_AUTO = re.compile(r"^\s*(aceptado|accepted|rechazado|declined|tentativ\w*|invitaci[oó]n|invitation|"
                          r"updated invitation|invitaci[oó]n actualizada|reminder|recordatorio|"
                          r"zugesagt|abgelehnt|einladung|automatic reply|respuesta autom[aá]tica|"
                          r"abwesenheitsnotiz|out of office)\b", re.I)


def es_automatico(remitente, asunto=""):
    return bool(_AUTOMATICO.search(remitente or "") or _ASUNTO_AUTO.search(asunto or ""))


def tiene_pregunta(texto):
    """'?' o '¿' en lo que escribio el tercero (sin cita, sin URLs con ?query)."""
    t = _URL.sub(" ", _sin_cita(texto or ""))
    return ("?" in t) or ("¿" in t)


def primera_pregunta(texto, n=160):
    t = " ".join(_URL.sub(" ", _sin_cita(texto or "")).split())
    i = t.find("?")
    if i < 0:
        i = t.find("¿")
        return t[i:i + n] if i >= 0 else ""
    ini = max(t.rfind(". ", 0, i), t.rfind("\n", 0, i), t.rfind("¿", 0, i) - 1)
    return t[ini + 1:i + 1].strip()[-n:]


def _preguntas_sin_respuesta(svc, cuenta, cfg, acct):
    """Devuelve {thread_id: {...}} con las preguntas abiertas de terceros."""
    dias_min = _limite(cfg, acct, "pregunta_dias_min", PREG_DIAS_MIN)
    ventana  = _limite(cfg, acct, "pregunta_lookback_days", 21)
    tope     = _limite(cfg, acct, "pregunta_max_hilos", 60)
    q = f"in:inbox newer_than:{ventana}d older_than:{dias_min}d -in:spam -category:promotions"
    out = {}
    ahora_ms = datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000
    resp = ejecutar(svc.users().threads().list(userId="me", q=q, maxResults=tope), "mail_digest")
    for th in resp.get("threads", []) or []:
        try:
            t = ejecutar(svc.users().threads().get(userId="me", id=th["id"], format="metadata",
                                          metadataHeaders=["From", "Date", "Subject",
                                                           "List-Unsubscribe"]), "mail_digest")
        except Exception as e:
            log(f"mail_digest pregunta hilo {th.get('id')}: {e}")
            continue
        msgs = sorted(t.get("messages") or [], key=lambda m: int(m.get("internalDate") or 0))
        if not msgs:
            continue
        ult = msgs[-1]
        hh = (ult.get("payload") or {}).get("headers") or []
        de = _header(hh, "From")
        if ("SENT" in (ult.get("labelIds") or []) or cuenta.lower() in de.lower()
                or "DRAFT" in (ult.get("labelIds") or [])):
            continue                      # lo ultimo es de Benjamin: contestado
        if _header(hh, "List-Unsubscribe") or es_automatico(de, _header(hh, "Subject")):
            continue
        dias = int((ahora_ms - int(ult.get("internalDate") or 0)) / 86400000)
        if dias <= dias_min:
            continue
        try:
            full = ejecutar(svc.users().messages().get(userId="me", id=ult["id"], format="full"), "mail_digest")
            txt, _f = _cuerpo(full.get("payload", {}))
        except Exception as e:
            log(f"mail_digest pregunta msg {ult.get('id')}: {e}")
            continue
        if not tiene_pregunta(txt):
            continue
        out[th["id"]] = {"thread_id": th["id"], "message_id": ult["id"],
                         "de": de, "asunto": _header(hh, "Subject"),
                         "desde": datetime.datetime.fromtimestamp(
                             int(ult.get("internalDate") or 0) / 1000).date().isoformat(),
                         "dias": dias, "pregunta": primera_pregunta(txt)}
    return out


def _limite(cfg, acct, clave, por_defecto):
    """Los recortes se afinan POR CUENTA, no globalmente (21/09/2026).

    El digest de EPH pesaba 128 KB y lo leen las ~51 pasadas programadas de la
    semana: el 41 % de todo el consumo medido. El 51 % de ese peso eran los
    `body_excerpt`. Desde hoy `mail_triage` se trae el hilo COMPLETO por API
    cuando de verdad va a redactar, asi que esos extractos largos se pagaban dos
    veces. En EPH se recortan.

    En WhyMalaga NO se recorta: ahi el digest es casi la unica ventana que el
    CoS tiene sobre lo que pasa, y pesa 16 KB — recortarlo ahorraria calderilla
    y costaria vision. Decision de Benjamin, 21/09/2026.
    """
    v = (acct.get("limites") or {}).get(clave)
    return int(v) if v is not None else int(cfg.get(clave, por_defecto))


def pasada_ligera():
    """02/12/2026: run_pipeline pone AICOS_PASADA=ligera en las pasadas de la franja de 10 min."""
    return os.environ.get("AICOS_PASADA") == "ligera"


CACHE_DIR = os.path.join(AICOS_LOCAL, "mail_cache")


def _cache_leer(key):
    try:
        with open(os.path.join(CACHE_DIR, f"{key}.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _cache_guardar(key, d):
    try:
        os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        ruta = os.path.join(CACHE_DIR, f"{key}.json")
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(ruta + ".tmp", ruta)
    except Exception as e:
        log(f"mail_digest {key}: no pude guardar la cache ({e})")


def digest_account(cfg, key, acct):
    svc = get_service(key, acct["email"])
    _snippet  = _limite(cfg, acct, "snippet_chars", 300)
    _excerpt  = _limite(cfg, acct, "body_excerpt_chars", 1500)
    _lookback = _limite(cfg, acct, "mail_lookback_days", 8)
    q = f"newer_than:{_lookback}d in:inbox -in:spam"
    # 02/12/2026 (franja de 10 min): cache por id de mensaje en ~/.aicos/mail_cache/.
    # Un correo no cambia: se baja entero UNA vez y en las pasadas siguientes solo
    # se lista (1 llamada) y se baja lo nuevo. Antes cada pasada bajaba en "full"
    # los ~90 de la bandeja y los enviados: era el origen del tope por minuto (L86).
    # "Sin leer" si cambia: se refresca con una lista extra (1 llamada).
    cache = _cache_leer(key)
    c_rec, c_env = cache.get("recibidos") or {}, cache.get("enviados") or {}
    resp = ejecutar(svc.users().messages().list(userId="me", q=q, maxResults=cfg["mail_max_messages"]), "mail_digest")
    ids = [m["id"] for m in resp.get("messages", [])]
    try:
        r_unread = ejecutar(svc.users().messages().list(userId="me", q=q + " is:unread",
                                                        maxResults=cfg["mail_max_messages"]), "mail_digest")
        no_leidos = {m["id"] for m in r_unread.get("messages", [])}
    except Exception as e:
        log(f"mail_digest {key} sin leer: {e}")
        no_leidos = None
    nuevos_rec = 0
    items = []
    for mid in ids:
        base = c_rec.get(mid)
        if base is None:
            msg = ejecutar(svc.users().messages().get(userId="me", id=mid, format="full"), "mail_digest")
            nuevos_rec += 1
            headers = msg.get("payload", {}).get("headers", [])
            if _header(headers, "List-Unsubscribe"):
                c_rec[mid] = {"_saltar": True}
                continue
            subject = _header(headers, "Subject")
            snippet = (msg.get("snippet") or "")[:_snippet]
            text, fuente = _cuerpo(msg.get("payload", {}))
            blob = f"{subject} {snippet} {text[:2000]}"
            base = {
                "id": mid,
                "thread_id": msg.get("threadId"),
                "date": _header(headers, "Date"),
                "from": _header(headers, "From"),
                "to": _header(headers, "To"),
                "subject": subject,
                "snippet": snippet,
                "unread": "UNREAD" in msg.get("labelIds", []),
                "flags": {
                    "task_hint": bool(TASK_HINTS.search(blob)),
                    "meeting_hint": bool(MEET_HINTS.search(blob)),
                },
                "_ext": _extracto(text, _excerpt),
                "_html": fuente == "html",
            }
            adj, n_inline = _adjuntos(msg.get("payload", {}))
            if adj:
                # sin attachment_id: en Gmail mide 200-700 caracteres por adjunto y el
                # chat no lo necesita (traer_correo lo resuelve por thread_id).
                base["adjuntos"] = [{k: v for k, v in a.items() if k != "attachment_id"} for a in adj]
            if n_inline:
                base["imagenes_inline"] = n_inline
            c_rec[mid] = base
        if base.get("_saltar"):
            continue
        item = {k: v for k, v in base.items() if not k.startswith("_")}
        if no_leidos is not None:
            item["unread"] = mid in no_leidos
        if item["flags"]["task_hint"] or item["flags"]["meeting_hint"] or item["unread"]:
            item.update(base.get("_ext") or {})
            if base.get("_html"):
                item["cuerpo_de_html"] = True
        items.append(item)
    c_rec = {k: v for k, v in c_rec.items() if k in set(ids)}
    # ENVIADOS (13/08): para que el CoS vea lo que Benjamin YA mando y pueda sugerir cerrar
    # tareas de tipo "enviar X a Y". Solo metadatos (to/subject/date), sin cuerpo: barato.
    # COS-20261014-S3: los enviados de los ultimos `sent_excerpt_days` (por defecto
    # la misma ventana que la bandeja) llevan tambien body_excerpt (solo lo que
    # escribio Benjamin, sin la cita) y adjuntos. Los mas viejos siguen siendo solo
    # metadatos: 45 dias con cuerpo duplicarian el digest (ver estimacion S3).
    # 02/12/2026: tambien con cache por id (un enviado no cambia).
    _sent_chars = _limite(cfg, acct, "sent_excerpt_chars", _excerpt)
    _sent_days  = _limite(cfg, acct, "sent_excerpt_days", _lookback)
    _corte_sent = (datetime.datetime.now(datetime.timezone.utc)
                   - datetime.timedelta(days=_sent_days)).timestamp() * 1000
    enviados = []
    ids_env = []
    try:
        # 45 dias (12/09/2026): el anexo mensual de justificacion de viajes se
        # genera sobre el mes cerrado, asi que la prueba mas antigua que hace falta
        # tiene ~35 dias. Con 14 no llegaba.
        dias_sent = max(int(cfg.get("mail_sent_lookback_days", 45)), 14)
        qs = f"newer_than:{dias_sent}d in:sent"
        rs = ejecutar(svc.users().messages().list(userId="me", q=qs, maxResults=cfg["mail_max_messages"]), "mail_digest")
        ids_env = [m["id"] for m in rs.get("messages", [])]
        for mid in ids_env:
            e = c_env.get(mid)
            if e is not None:
                enviados.append(e)
                continue
            mm = ejecutar(svc.users().messages().get(userId="me", id=mid, format="metadata",
                                            metadataHeaders=["To", "Subject", "Date"]), "mail_digest")
            hh = mm.get("payload", {}).get("headers", [])
            # threadId: es lo unico que permite cerrar una tarea por EVIDENCIA y no
            # por parecido de palabras (11/09/2026). La tarea nacida de un correo
            # guarda `origen_hilo.thread_id`; si ese hilo aparece aqui, respondio.
            e = {"date": _header(hh, "Date"), "to": _header(hh, "To"),
                 "subject": _header(hh, "Subject"),
                 "thread_id": mm.get("threadId")}
            completo = True
            if _sent_chars > 0 and int(mm.get("internalDate") or 0) >= _corte_sent:
                try:
                    full = ejecutar(svc.users().messages().get(userId="me", id=mid, format="full"), "mail_digest")
                    txt, fuente = _cuerpo(full.get("payload", {}))
                    e.update(_extracto(_sin_cita(txt), _sent_chars))
                    if fuente == "html":
                        e["cuerpo_de_html"] = True
                    adj, _n = _adjuntos(full.get("payload", {}))
                    if adj:
                        e["adjuntos"] = [{k: v for k, v in x.items() if k != "attachment_id"} for x in adj]
                except Exception as ex:
                    completo = False          # sin cuerpo: no se guarda, se reintenta
                    log(f"mail_digest {key} enviado {mid} sin cuerpo: {ex}")
            if completo:
                c_env[mid] = e
            enviados.append(e)
    except Exception as e:
        log(f"mail_digest {key} enviados error: {e}")
    if ids_env:
        c_env = {k: v for k, v in c_env.items() if k in set(ids_env)}
    # COS-20261014-S11 (4): preguntas de terceros sin respuesta, por hilo.
    # 02/12/2026: es la parte cara (hasta 60 hilos). Solo en las pasadas completas;
    # las ligeras de la franja de 10 min reutilizan las de la ultima completa.
    preguntas = cache.get("preguntas") or {}
    if not pasada_ligera() or "preguntas" not in cache:
        try:
            preguntas = _preguntas_sin_respuesta(svc, acct["email"], cfg, acct)
        except Exception as e:
            log(f"mail_digest {key} preguntas sin respuesta error: {e}")
    _cache_guardar(key, {"recibidos": c_rec, "enviados": c_env, "preguntas": preguntas})
    log(f"mail_digest {key}: {nuevos_rec} recibidos nuevos bajados, {len(ids) - nuevos_rec} de cache")
    for it in items:
        p = preguntas.get(it.get("thread_id"))
        if p and p["message_id"] == it.get("id"):
            it["pregunta_sin_respuesta"] = {"desde": p["desde"], "dias": p["dias"]}
    out = {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "account": acct["email"],
        "query": q,
        "count": len(items),
        "messages": items,
        "enviados": enviados,
        # lista compacta, mas antiguas primero (la ventana es mas ancha que la bandeja)
        "preguntas_sin_respuesta": sorted(
            [{k: v for k, v in p.items() if k != "message_id"} for p in preguntas.values()],
            key=lambda x: -x["dias"]),
    }
    dest = os.path.join(AICOS_ROOT, acct["ws_folder"], "inbox_digest.json")
    with open(dest, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    _acumular(acct, items, enviados)
    log(f"mail_digest {key} OK: {len(items)} mensajes")

EVIDENCIA = None   # se resuelve en _acumular (depende de AICOS_ROOT)

def _acumular(acct, recibidos, enviados):
    """ACUMULADOR DE EVIDENCIA DE CORREO (12/09/2026, decision de Benjamin).

    `inbox_digest.json` es una FOTO de los ultimos N dias: se sobrescribe cada
    pasada y lo que sale de la ventana desaparece. Para acreditar el motivo de
    negocio de un viaje hace falta lo contrario — una memoria que no olvide. Aqui
    se van apilando los METADATOS (nunca el cuerpo) en un jsonl que solo crece.
    Acumular es barato; reconstruir el pasado siempre acaba dependiendo de que la
    ventana fuera lo bastante ancha el dia que tocaba.

    Solo referencias citables: fecha, con quien, asunto, hilo, buzon. Ni snippet ni
    body_excerpt: este fichero alimenta un anexo fiscal que se deposita en una
    unidad compartida a la que accede la asesoria externa."""
    ruta = os.path.join(AICOS_ROOT, "00_Global", "evidencia_correo.jsonl")
    vistos = set()
    if os.path.exists(ruta):
        try:
            with open(ruta) as f:
                for ln in f:
                    try: vistos.add(json.loads(ln).get("k"))
                    except Exception: pass
        except Exception as e:
            log(f"mail_digest: no pude leer el acumulador ({e})")
            return
    nuevas = []
    def _add(d, direccion, con, asunto, hilo):
        k = "%s|%s|%s" % (direccion, hilo or "", (d or "")[:31])
        if not hilo or k in vistos: return
        vistos.add(k)
        nuevas.append({"k": k, "buzon": acct["email"], "ws": acct["ws_folder"],
                       "direccion": direccion, "fecha": d, "con": con,
                       "asunto": asunto, "thread_id": hilo})
    for m in recibidos:
        _add(m.get("date"), "recibido", m.get("from"), m.get("subject"), m.get("thread_id"))
    for e in enviados:
        _add(e.get("date"), "enviado", e.get("to"), e.get("subject"), e.get("thread_id"))
    if not nuevas: return
    try:
        with open(ruta, "a") as f:
            for n in nuevas:
                f.write(json.dumps(n, ensure_ascii=False) + "\n")
        log("mail_digest: %d evidencia(s) de correo acumuladas (%s)" % (len(nuevas), acct["email"]))
    except Exception as e:
        log(f"mail_digest: no pude escribir el acumulador ({e})")


def run():
    cfg = load_config()
    errors = []
    for key, acct in cfg["mail_accounts"].items():
        if not token_listo(key):
            log(f"mail_digest {key}: sin token, la salto (autorizar con scripts/autorizar_cuenta.py {key})")
            continue
        try:
            digest_account(cfg, key, acct)
        except Exception as e:
            errors.append(f"{key}: {e}")
            log(f"mail_digest {key} ERROR: {e}")
    if errors:
        raise RuntimeError("; ".join(errors))

if __name__ == "__main__":
    run()
