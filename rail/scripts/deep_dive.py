#!/usr/bin/env python3
"""AI-CoS — Trabajos bajo demanda en scripts/jobs/:
- búsqueda: {"name","account","query","max"} -> WS_*/dives/<name>.json
- borrador: {"type":"draft","account":"eph|wm|nex","to":[],"cc":[],"subject","body"
             [,"thread_id"][,"task_id"][,"adjuntos":["<ruta rel.>",...]]}
             -> borrador en Gmail (NUNCA envía — regla S1). COS-20261014-S5:
             adjuntos = rutas relativas al Drive del ws de la cuenta o a
             00_Global/ (tope 20 MB). El que falta o no cabe NO se adjunta y el
             cuerpo empieza con "[FALTA: adjunto X]". Solo entregables del CoS:
             NDA y anexos los adjunta Benjamin. Sin thread_id se busca el hilo
             por destinatario + asunto (60 dias); solo con UNA coincidencia.
             Con hilo, responde A TODOS los del ultimo mensaje real (15/12/2026);
             solo a lo que trae el job si lleva "responder_a_todos": false.
             [,"reemplaza":{"draft_id","hash","motivo","evidencia"}] -> reescribe un
             borrador del CoS solo si su huella sigue intacta (13/11/2026).
- borrar_borrador: {"type":"borrar_borrador","account":"eph|wm|nex","draft_id","hash",
             "motivo","evidencia"} -> borra un borrador del CoS solo si su huella
             sigue intacta; el texto queda en 9_Archivo/00_Global_archiv/borradores_cos_retirados.jsonl
             (13/11/2026, excepcion a S3; ver borradores_cos.py).
- build:    {"type":"build","format","ws","destino",...} -> binario construido por el Mac
- traer:    {"type":"traer","fichero":"<nombre>"} -> copia el fichero a 00_Global/_traidos/
             (22/09/2026) El proyecto Cowork solo puede tener conectada la carpeta
             AI-CoS, asi que un chat del proyecto no ve el Drive de EPH ni el de WM.
             Pero SI ve drive_files_index.json, que es un indice de 5.000+ ficheros
             con su ruta. Este job cierra el hueco: el chat pide el fichero por su
             nombre y el Mac se lo deja dentro de AI-CoS en la siguiente pasada.
- estrategia_respuestas: {"type":"estrategia_respuestas","hoja":"S04","respuestas":[{"id":"Q70","respuesta":"..."}],"listo":false,"origen":"chat de voz"}
  -> escribe en la columna "Respuesta de Benjamin" del tracker de estrategia EPH (18/11/2026)
- traer_correo: {"type":"traer_correo","account":"eph|wm|nex","thread_id":"<id>"}
             -> 00_Global/_traidos/correo_<cuenta>_<hilo>.txt (texto de TODOS los
             mensajes del hilo) + sus adjuntos + .origen.json. COS-20261014-S3:
             el digest solo ve 6-8 dias y en extracto; esto trae un hilo concreto
             entero, tenga la edad que tenga. Tope 25 MB entre texto y adjuntos."""
import json, os, re, shutil, sys, datetime, base64, time
from email.mime.text import MIMEText

from config import load_config, AICOS_ROOT, log
from mail_digest import get_service, _header, _body_text, _cuerpo, _adjuntos, token_listo

JOBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs")
DONE = os.path.join(JOBS, "done")

def _get_msg(svc, mid, intentos=5):
    # 01/10/2026: la busqueda de leads Galaxia (150-500 msgs) reventaba con
    # 403 "Quota exceeded ... Units per minute per user". Gmail se recupera en
    # <60 s, asi que esperar y reintentar en vez de abortar el job entero.
    for i in range(intentos):
        try:
            return svc.users().messages().get(userId="me", id=mid, format="full").execute()
        except Exception as e:
            txt = str(e)
            if i < intentos - 1 and ("Quota exceeded" in txt or "429" in txt or "rateLimit" in txt):
                time.sleep(20 * (i + 1))
                continue
            raise

def _search(svc, cfg, job, acct):
    resp = svc.users().messages().list(userId="me", q=job["query"], maxResults=job.get("max", 30)).execute()
    items = []
    pausa = float(job.get("pausa", 0))   # 01/10/2026: opcional; por defecto sin cambio
    for m in resp.get("messages", []):
        msg = _get_msg(svc, m["id"])
        if pausa:
            time.sleep(pausa)
        h = msg.get("payload", {}).get("headers", [])
        items.append({"id": m["id"], "thread_id": msg.get("threadId"), "date": _header(h, "Date"),
                      "from": _header(h, "From"), "to": _header(h, "To"), "cc": _header(h, "Cc"),
                      "subject": _header(h, "Subject"), "snippet": msg.get("snippet", ""),
                      "body_excerpt": _body_text(msg.get("payload", {}))[:2500]})
    outdir = os.path.join(AICOS_ROOT, acct["ws_folder"], "dives")
    os.makedirs(outdir, exist_ok=True)
    out = {"job": job, "generated": datetime.datetime.now().isoformat(timespec="seconds"),
           "count": len(items), "messages": items}
    with open(os.path.join(outdir, f"{job.get('name','job')}.json"), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return f"search OK: {len(items)}"

# ---- COS-20261014-S5: adjuntos y busqueda de hilo -------------------------
MAX_ADJ_BYTES = 18 * 1024 * 1024  # 18 MB: en base64 queda <25 MB (limite Gmail)
WS_DE_CUENTA = {"eph": "eph", "wm": "wm", "nex": "nexus"}     # cuenta -> deliver_map
# Marca de workspace en el nombre (YYYYMMDD_EPH_...). Si contradice a la cuenta,
# no se adjunta (S4): 00_Global mezcla material de los tres negocios.
_WS_NOMBRE = {"EPH": "eph", "EE": "eph", "WM": "wm", "NEX": "nexus", "IBN": "nexus"}
_PUNTEROS = (".gdoc", ".gsheet", ".gslides", ".gform", ".gdraw", ".gmap", ".gsite")


def _base_ws(cuenta):
    from config import load_config, resolver_root
    ws = WS_DE_CUENTA.get(cuenta)
    dm = load_config().get("deliver_map", {})
    if not ws or ws not in dm:
        raise ValueError("cuenta %s sin deliver_map" % cuenta)
    return resolver_root(dm[ws])


def _resolver_adjunto(rel, cuenta):
    """Devuelve (ruta_abs, None) o (None, motivo). Nunca adivina (S7)."""
    r = str(rel or "").strip().replace("\\", "/")
    if not r or r.startswith(("/", "~")) or ".." in r.split("/"):
        return None, "ruta no relativa o con '..'"
    nombre = os.path.basename(r)
    if re.search(r"(^|[^a-z])(nda|anexo|annex|anhang)([^a-z]|$)", nombre.lower()):
        return None, "NDA/anexo: lo adjunta Benjamin (regla de negocio)"
    if nombre.lower().endswith(_PUNTEROS):
        return None, "puntero de Drive (%s), no un fichero" % os.path.splitext(nombre)[1]
    m = re.match(r"^(?:\d{8}(?:_\d{4})?_)?([A-Za-z]+)_", nombre)
    marca = _WS_NOMBRE.get(m.group(1).upper()) if m else None
    if marca and marca != WS_DE_CUENTA.get(cuenta):
        return None, "es material %s y la cuenta es %s (S4)" % (marca.upper(), cuenta)
    cab = r.split("/")[0]
    # 11/12/2026: las entregas directas de NEX viven en WS_IberianNexus (decision de Benjamin).
    if cab == "00_Global" or (cab == "WS_IberianNexus" and cuenta == "nex"):
        base = os.path.join(AICOS_ROOT, cab); r = r.split("/", 1)[1] if "/" in r else ""
    else:
        try:
            base = _base_ws(cuenta)
        except Exception as e:
            return None, "Drive de %s no accesible (%s)" % (cuenta, e)
    ruta = os.path.realpath(os.path.join(base, r))
    if not ruta.startswith(os.path.realpath(base) + os.sep):
        return None, "fuera de su raiz"
    if not os.path.isfile(ruta):
        return None, "no existe"
    return ruta, None


def _cargar_adjuntos(job):
    """-> (lista [(nombre, bytes)], lineas [FALTA: ...])."""
    adj, faltas, total = [], [], 0
    for rel in job.get("adjuntos") or []:
        ruta, motivo = _resolver_adjunto(rel, job.get("account"))
        if ruta:
            tam = os.path.getsize(ruta)
            if total + tam > MAX_ADJ_BYTES:
                ruta, motivo = None, "supera el tope de 20 MB (%.1f MB)" % (tam / 1e6)
        if not ruta:
            faltas.append("[FALTA: adjunto %s — %s]" % (os.path.basename(str(rel)), motivo))
            log("draft: adjunto %r no adjuntado: %s" % (rel, motivo))
            continue
        with open(ruta, "rb") as f:
            datos = f.read()
        total += len(datos)
        adj.append((os.path.basename(ruta), datos))
    return adj, faltas


_PREFIJO_RE = re.compile(r"^\s*((re|aw|antw)\s*:\s*)+", re.I)


def _norm_asunto(s):
    return re.sub(r"\s+", " ", _PREFIJO_RE.sub("", s or "")).strip().casefold()


def _addr(x):
    m = re.search(r"<([^>]+)>", x or "")
    return (m.group(1) if m else (x or "")).strip().lower()


def _buscar_hilo(svc, job):
    """Sin thread_id: hilo de los ultimos 60 dias con ese destinatario y ese
    asunto (sin Re:/AW:). Devuelve (thread_id | None, motivo para el log)."""
    para = job.get("to") or []
    para = [para] if isinstance(para, str) else para
    dest = _addr(para[0]) if para else ""
    asunto = _norm_asunto(job.get("subject"))
    if not dest or not asunto:
        return None, "sin destinatario o asunto"
    q = '{from:%s to:%s cc:%s} subject:"%s" newer_than:60d' % (
        dest, dest, dest, asunto.replace('"', ""))
    res = svc.users().threads().list(userId="me", q=q, maxResults=20).execute()
    hits = []
    for t in res.get("threads", []) or []:
        th = svc.users().threads().get(userId="me", id=t["id"], format="metadata",
                                       metadataHeaders=["Subject", "From", "To", "Cc"]).execute()
        msgs = [m for m in th.get("messages") or [] if "DRAFT" not in (m.get("labelIds") or [])]
        ok = any(_norm_asunto(_header(m.get("payload", {}).get("headers", []), "Subject")) == asunto
                 and dest in " ".join(_header(m.get("payload", {}).get("headers", []), h).lower()
                                      for h in ("From", "To", "Cc"))
                 for m in msgs)
        if ok:
            hits.append(t["id"])
    if len(hits) == 1:
        return hits[0], "hilo %s encontrado por destinatario+asunto (%s)" % (hits[0], dest)
    return None, "%d hilos coinciden (%s / %r) -> correo nuevo" % (len(hits), dest, asunto)


def _draft(svc, job):
    # 24/09/2026: HTML + firma (ver borrador_mime.py). En text/plain Gmail
    # partia las frases a ~70 caracteres al enviar.
    import borrador_mime
    # 25/09/2026: con thread_id hay que poner In-Reply-To/References del ultimo
    # mensaje del hilo y su mismo asunto ("Re: ..."). Sin eso Gmail acepta el
    # threadId pero NO muestra el borrador dentro del hilo: el de Cesar (IBN)
    # se creo "OK" y Benjamin no lo encontro en la conversacion.
    asunto = job.get("subject", "")
    irt = refs = ""
    nota_hilo = ""
    # 13/11/2026 (limpieza de borradores, excepcion S3): "reemplaza" = reescribir
    # un borrador del CoS. Se comprueba la huella ANTES de crear nada: si Benjamin
    # lo ha tocado (o ya no existe) no se crea el nuevo y el viejo se queda.
    import borradores_cos
    viejo = None
    rem = job.get("reemplaza") or None
    if rem:
        ok, mot, b_old, e_old = borradores_cos.comprobar(svc, job.get("account"), rem.get("draft_id"), rem.get("hash"))
        if not ok:
            return "draft (reemplazo) NO creado: %s (%s)" % (mot, rem.get("draft_id"))
        viejo = (b_old, e_old)
    if not job.get("thread_id"):
        try:
            hid, nota_hilo = _buscar_hilo(svc, job)
        except Exception as e:
            hid, nota_hilo = None, "busqueda de hilo fallida (%s) -> correo nuevo" % str(e)[:120]
        log("draft: %s" % nota_hilo)
        if hid:
            job = dict(job, thread_id=hid)
    # 11/12/2026 (Benjamin): Gmail enseña un solo borrador por hilo. Si en este hilo ya
    # hay un borrador del CoS sin tocar (p. ej. el automatico del triaje) y llega otro
    # (de un chat, del Executor), el nuevo no se veia. Ahora el viejo se retira despues
    # de crear el nuevo, con la misma comprobacion de huella que "reemplaza". Si Benjamin
    # lo toco, no se retira y se dice en el resultado.
    viejos_hilo, tocados_hilo = [], []
    if not rem and job.get("thread_id"):
        try:
            for _e in list((borradores_cos._reg().get("borradores") or {}).values()):
                if _e.get("estado") != "abierto" or _e.get("thread_id") != job["thread_id"] \
                   or _e.get("cuenta") != job.get("account"):
                    continue
                _ok, _mot, _b, _ee = borradores_cos.comprobar(svc, job.get("account"), _e.get("draft_id"), _e.get("hash"))
                if _ok:
                    viejos_hilo.append((_b, _ee))
                elif _b is not None:          # existe pero Benjamin lo toco
                    tocados_hilo.append(_e.get("draft_id"))
        except Exception as _x:
            log("draft: no pude mirar borradores previos del hilo %s (%s)" % (job.get("thread_id"), _x))
    adjuntos, faltas = _cargar_adjuntos(job)
    cuerpo = ("\n".join(faltas) + "\n\n" + job["body"]) if faltas else job["body"]
    th = None
    if job.get("thread_id"):
        # 20/11/2026 (Medico): si el hilo ya no existe (404: p. ej. era el hilo de un
        # borrador que Benjamin borro), el job se quedaba en jobs/ para siempre y
        # 'dives' en rojo. Ahora se crea como correo nuevo y se dice en el log.
        try:
            th = svc.users().threads().get(userId="me", id=job["thread_id"], format="metadata",
                                           metadataHeaders=["Message-ID", "Message-Id", "References", "Subject",
                                                            "From", "To", "Cc", "Reply-To"]).execute()
        except Exception as e:
            if getattr(getattr(e, "resp", None), "status", None) not in (404, "404"):
                raise
            log("draft: hilo %s no existe (404) -> correo nuevo" % job["thread_id"])
            job = dict(job, thread_id=None)
    nota_todos = ""
    if th is not None:
        # 15/12/2026: se contesta al ultimo mensaje REAL del hilo. Antes podia ser un
        # borrador (Gmail los devuelve dentro del hilo) y el In-Reply-To apuntaba a un
        # correo que nunca salio.
        _msgs = th.get("messages") or [{}]
        ult = ([m for m in _msgs if "DRAFT" not in (m.get("labelIds") or [])] or _msgs)[-1]
        hh = ult.get("payload", {}).get("headers", [])
        # 15/12/2026 (Benjamin): responder a todos. Opt-out solo con "responder_a_todos": false.
        if job.get("responder_a_todos", True) is not False:
            _to0 = job.get("to") or []
            _to0 = [_to0] if isinstance(_to0, str) else list(_to0)
            _cc0 = job.get("cc") or []
            _cc0 = [_cc0] if isinstance(_cc0, str) else list(_cc0)
            _mias = borrador_mime.mis_direcciones(svc)
            _b_to, _b_cc = borrador_mime.responder_a_todos([], _mias, _to0, _cc0)
            _to, _cc = borrador_mime.responder_a_todos(hh, _mias, _to0, _cc0)
            _extra = len(_to) + len(_cc) - len(_b_to) - len(_b_cc)
            job = dict(job, to=_to, cc=_cc)
            if _extra > 0:
                nota_todos = " a todos(+%d)" % _extra
        irt = _header(hh, "Message-ID") or _header(hh, "Message-Id") or ""
        refs = _header(hh, "References") or ""
        orig = (_header(hh, "Subject") or "").strip()
        if orig:
            asunto = orig if orig.lower().startswith(("re:", "aw:")) else "Re: " + orig
    kw = dict(para=job.get("to"), cc=job.get("cc"), asunto=asunto, in_reply_to=irt,
              references=refs, firma=borrador_mime.firma_html(svc), adjuntos=adjuntos)
    if adjuntos:
        # Con adjuntos, subida media (message/rfc822, hasta 35 MB): el 'raw' en el
        # cuerpo JSON no admite mensajes de varios MB.
        from googleapiclient.http import MediaIoBaseUpload
        import io
        datos = borrador_mime.construir(cuerpo, como_bytes=True, **kw)
        body = {"message": {"threadId": job["thread_id"]}} if job.get("thread_id") else {}
        res = svc.users().drafts().create(userId="me", body=body, media_body=MediaIoBaseUpload(
            io.BytesIO(datos), mimetype="message/rfc822", resumable=True)).execute()
    else:
        raw = borrador_mime.construir(cuerpo, **kw)
        body = {"message": {"raw": raw}}
        if job.get("thread_id"): body["message"]["threadId"] = job["thread_id"]
        res = svc.users().drafts().create(userId="me", body=body).execute()
    # 29/09/2026: PRUEBA DE CIERRE. Si el job trae `task_id`, la tarea guarda el
    # hilo del borrador. Cuando Benjamin lo envia, ese hilo aparece en enviados y
    # tablero.py cierra la tarea sola (evidencia dura, L56). Sin esto, "el
    # borrador ya esta en Gmail" se quedaba pidiendote confirmacion para siempre.
    hilo = ((res or {}).get("message") or {}).get("threadId")
    # 13/11/2026: huella del borrador recien creado (borradores_cos.json). Sin ella
    # el Medico no lo tocara nunca.
    borradores_cos.registrar(svc, job.get("account"), res, job.get("_fichero") or "job draft", job.get("task_id"))
    nota_rem = ""
    if viejo:
        try:
            borradores_cos._retirar(svc, job.get("account"), viejo[0], viejo[1],
                                    rem.get("motivo") or "reescrito", rem.get("evidencia") or "",
                                    sustituto=(res or {}).get("id"))
            nota_rem = " reemplaza %s" % rem.get("draft_id")
        except Exception as e:
            nota_rem = " (nuevo creado; NO pude retirar %s: %s)" % (rem.get("draft_id"), str(e)[:100])
    for _b, _ee in viejos_hilo:
        try:
            borradores_cos._retirar(svc, job.get("account"), _b, _ee, "sustituido por un borrador nuevo en el mismo hilo",
                                    job.get("_fichero") or "job draft", sustituto=(res or {}).get("id"))
            nota_rem += " retira %s (mismo hilo)" % _ee.get("draft_id")
        except Exception as e:
            nota_rem += " (NO pude retirar %s: %s)" % (_ee.get("draft_id"), str(e)[:80])
    if tocados_hilo:
        nota_rem += " (en el hilo queda otro borrador tocado por Benjamin: %s)" % ", ".join(map(str, tocados_hilo))
    if job.get("task_id") and hilo:
        try:
            ts = datetime.datetime.now()
            dd = os.path.join(AICOS_ROOT, "00_Global", "todo_deltas")
            with open(os.path.join(dd, ts.strftime("%Y%m%d_%H%M%S_borrador_hilo.json")), "w") as f:
                json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "deep_dive_draft",
                           "ops": [{"op": "update", "task": {"id": job["task_id"],
                                    "borrador_hilo": {"thread_id": hilo, "draft_id": res.get("id"),
                                                      "subject": asunto, "cuenta": job.get("account"),
                                                      "fecha": ts.date().isoformat()}}}]},
                          f, ensure_ascii=False, indent=1)
        except Exception as e:
            log("draft: no pude enlazar el hilo %s a %s (%s)" % (hilo, job.get("task_id"), e))
    # 21/12/2026: aviso de estilo en el resultado del job (no en el borrador). Solo si se
    # acumulan varias senales; nunca bloquea.
    try:
        import estilo_correo
        _av = estilo_correo.revisar(job.get("body") or "")[2]
        nota_rem = nota_rem + (" · " + _av if _av else "")
    except Exception as _x:
        log("draft: revision de estilo fallida (%s)" % _x)
    return ("draft OK" + nota_rem + (" (hilo, in-reply-to)" if irt else "") + nota_todos
            + (" adjuntos=%d" % len(adjuntos) if adjuntos else "")
            + (" FALTAN=%d" % len(faltas) if faltas else "")
            + (" [%s]" % nota_hilo if nota_hilo else "")
            + (" -> %s" % job["task_id"] if job.get("task_id") and hilo else ""))

TRAIDOS   = "_traidos"
MAX_BYTES = 25 * 1024 * 1024
RAICES_OK = ("/Library/CloudStorage/GoogleDrive-",)   # nada fuera de los Drive


def _traer(job):
    """Copia UN fichero del Drive a 00_Global/_traidos/ para que lo lea un chat.

    Nunca mueve ni borra el original: es una copia, y el original sigue siendo la
    version buena. La copia envejece: quien la lea debe mirar el sidecar para
    saber de cuando es.
    """
    indice_p = os.path.join(AICOS_ROOT, "00_Global", "drive_files_index.json")
    origen = (job.get("ruta") or "").strip()
    if not origen:
        nombre = (job.get("fichero") or "").strip().lower()
        if not nombre:
            raise ValueError("traer: hace falta 'fichero' o 'ruta'")
        with open(indice_p) as f:
            indice = json.load(f)
        if nombre not in indice:
            # sin adivinar: se ofrecen los parecidos y se para (S7)
            cerca = [k for k in indice if nombre in k][:8]
            raise FileNotFoundError(
                "no esta en el indice: %s%s" % (nombre,
                (". Parecidos: " + ", ".join(cerca)) if cerca else ""))
        origen = indice[nombre]
    if not any(r in origen for r in RAICES_OK):
        raise ValueError("traer: solo desde los Drive montados, no %s" % origen)
    if not os.path.isfile(origen):
        raise FileNotFoundError("el indice apunta a algo que ya no esta: %s" % origen)
    tam = os.path.getsize(origen)
    if tam > MAX_BYTES:
        raise ValueError("traer: %.1f MB supera el tope de %d MB; pide el fichero "
                         "concreto o trocealo" % (tam / 1e6, MAX_BYTES // 1024 // 1024))
    destino_dir = os.path.join(AICOS_ROOT, "00_Global", TRAIDOS)
    os.makedirs(destino_dir, exist_ok=True)
    base = os.path.basename(origen)
    destino = os.path.join(destino_dir, base)
    shutil.copy2(origen, destino)
    with open(destino + ".origen.json", "w") as f:
        json.dump({"origen": origen, "bytes": tam,
                   "copiado": datetime.datetime.now().isoformat(timespec="seconds"),
                   "aviso": "COPIA. El original manda. Si lo editas, edita el original."},
                  f, ensure_ascii=False, indent=1)
    return "traer OK: %s (%.1f MB)" % (base, tam / 1e6)


_NOMBRE_OK = re.compile(r"[^A-Za-z0-9._ -]+")


def _seguro(nombre):
    n = _NOMBRE_OK.sub("_", os.path.basename(nombre or "")).strip(" .") or "adjunto"
    return n[:120]


def _sidecar(ruta, datos):
    with open(ruta + ".origen.json", "w") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)


def _traer_correo(svc, job, cuenta, email):
    """COS-20261014-S3. Trae UN hilo completo a 00_Global/_traidos/.

    Solo lectura en Gmail (threads.get + attachments.get). Nunca toca etiquetas
    ni el estado leido/no leido. El texto siempre se trae; los adjuntos, mientras
    quepan en el tope de 25 MB (texto incluido). Los que no caben se listan en el
    .txt y en el sidecar como 'no traido', sin abortar: el chat sabe que existen
    y puede pedir otra cosa. Las imagenes inline de firma no se traen."""
    hilo = (job.get("thread_id") or "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{6,32}", hilo):
        raise ValueError("traer_correo: thread_id invalido: %r" % hilo)
    th = svc.users().threads().get(userId="me", id=hilo, format="full").execute()
    msgs = th.get("messages") or []
    if not msgs:
        raise FileNotFoundError("traer_correo: el hilo %s no tiene mensajes" % hilo)
    destino_dir = os.path.join(AICOS_ROOT, "00_Global", TRAIDOS)
    os.makedirs(destino_dir, exist_ok=True)
    base = "correo_%s_%s" % (cuenta, hilo)
    ahora = datetime.datetime.now().isoformat(timespec="seconds")

    bloques, pendientes = [], []
    for i, m in enumerate(msgs, 1):
        pl = m.get("payload", {})
        hh = pl.get("headers", [])
        texto, fuente = _cuerpo(pl)
        adj, _n = _adjuntos(pl)
        cab = ["=== Mensaje %d/%d  id=%s ===" % (i, len(msgs), m.get("id")),
               "Fecha: " + _header(hh, "Date"), "De: " + _header(hh, "From"),
               "Para: " + _header(hh, "To")]
        if _header(hh, "Cc"):
            cab.append("Cc: " + _header(hh, "Cc"))
        cab.append("Asunto: " + _header(hh, "Subject"))
        if "SENT" in (m.get("labelIds") or []):
            cab.append("(enviado por Benjamin)")
        if "DRAFT" in (m.get("labelIds") or []):   # 08/12/2026 (Medico): L92
            cab.append("(BORRADOR SIN ENVIAR: no ha salido, no es prueba de nada)")
        if fuente == "html":
            cab.append("(cuerpo convertido desde HTML)")
        for a in adj:
            cab.append("Adjunto: %s (%s, %d bytes)" % (a["nombre"], a["mimeType"], a["bytes"]))
            pendientes.append((m.get("id"), a))
        bloques.append("\n".join(cab) + "\n\n" + (texto.strip() or "[sin cuerpo de texto]"))

    usados = len("\n\n".join(bloques).encode("utf-8"))
    if usados > MAX_BYTES:
        raise ValueError("traer_correo: el texto del hilo ya supera %d MB" % (MAX_BYTES // 1024 // 1024))
    traidos, no_traidos, nombres = [], [], set()
    for mid, a in pendientes:
        if usados + a["bytes"] > MAX_BYTES:
            no_traidos.append({"nombre": a["nombre"], "bytes": a["bytes"], "motivo": "tope 25 MB"})
            continue
        try:
            if a.get("attachment_id"):
                r = svc.users().messages().attachments().get(
                    userId="me", messageId=mid, id=a["attachment_id"]).execute()
                datos = base64.urlsafe_b64decode(r.get("data", ""))
            else:
                raise ValueError("sin attachment_id")
        except Exception as e:
            no_traidos.append({"nombre": a["nombre"], "bytes": a["bytes"], "motivo": str(e)[:200]})
            continue
        nombre = "%s__%s" % (base, _seguro(a["nombre"]))
        raiz, ext = os.path.splitext(nombre)
        k = 2
        while nombre in nombres:
            nombre = "%s_%d%s" % (raiz, k, ext); k += 1
        nombres.add(nombre)
        ruta = os.path.join(destino_dir, nombre)
        with open(ruta, "wb") as f:
            f.write(datos)
        usados += len(datos)
        _sidecar(ruta, {"origen": "gmail:%s thread=%s message=%s" % (email, hilo, mid),
                        "adjunto": a["nombre"], "mimeType": a["mimeType"], "bytes": len(datos),
                        "copiado": ahora,
                        "aviso": "COPIA. El original manda (el correo en Gmail)."})
        traidos.append({"nombre": a["nombre"], "fichero": nombre, "bytes": len(datos)})

    pie = ""
    if no_traidos:
        pie = "\n\n=== Adjuntos NO traidos ===\n" + "\n".join(
            "- %s (%d bytes): %s" % (x["nombre"], x["bytes"], x["motivo"]) for x in no_traidos)
    ruta_txt = os.path.join(destino_dir, base + ".txt")
    with open(ruta_txt, "w", encoding="utf-8") as f:
        f.write("\n\n".join(bloques) + pie + "\n")
    _sidecar(ruta_txt, {"origen": "gmail:%s thread=%s" % (email, hilo), "cuenta": cuenta,
                        "mensajes": len(msgs), "bytes_total": usados, "copiado": ahora,
                        "adjuntos_traidos": traidos, "adjuntos_no_traidos": no_traidos,
                        "aviso": "COPIA. El original manda (el hilo en Gmail). Foto de este momento: "
                                 "mensajes posteriores no estan."})
    return "traer_correo OK: %s (%d mensajes, %d adjuntos, %d no traidos, %.1f MB)" % (
        base, len(msgs), len(traidos), len(no_traidos), usados / 1e6)


def _crm(job, fname):
    """{"type":"crm","herramienta":"query_x|create_x|update_x|invoke_...","args":{...},"escribir":true|false}.
    Resultado en 00_Global/_traidos/<AAAAMMDD_HHMM>_crm_<herramienta>.json."""
    import crm_conexion as cc
    out = {"job": fname, "herramienta": job.get("herramienta"), "cuando": datetime.datetime.now().isoformat(timespec="seconds")}
    try:
        res = cc.Crm().llamar(job["herramienta"], escribir=bool(job.get("escribir")), **(job.get("args") or {}))
        out.update(ok=True, resultado=res)
    except Exception as e:
        out.update(ok=False, motivo=str(e)[:500])
    dest = os.path.join(AICOS_ROOT, "00_Global", "_traidos",
                        "%s_crm_%s.json" % (datetime.datetime.now().strftime("%Y%m%d_%H%M"), job.get("herramienta")))
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=str)
    return {"ok": out["ok"], "fichero": os.path.basename(dest), "motivo": out.get("motivo")}


def process_jobs():
    if not os.path.isdir(JOBS):
        return
    os.makedirs(DONE, exist_ok=True)
    cfg = load_config()
    fallos = []
    for fname in sorted(os.listdir(JOBS)):
        path = os.path.join(JOBS, fname)
        if not fname.endswith(".json") or not os.path.isfile(path):
            continue
        try:
            if "estrategia_respuesta" in fname.lower() or "estrategia_respuesta" in open(path, errors="replace").read(300):
                # 18/11/2026: respuestas a la hoja de estrategia EPH desde el chat (voz o
                # texto). Parser tolerante y recibo en estrategia_estado.py; un formato
                # imposible va a _bloqueados con motivo, nunca bloquea la etapa.
                res = __import__("estrategia_estado").procesar_fichero(path)
                log(f"deep_dive {fname} {res}")
                continue
            with open(path) as f:
                job = json.load(f)
            if job.get("type") == "traer":
                res = _traer(job)
                shutil.move(path, os.path.join(DONE, fname))
                log(f"deep_dive {fname} {res}")
                continue
            if job.get("type") == "build":
                # binario construido en el Mac (no correo): no necesita Gmail
                res = __import__("build_deliverable").process(job)
                shutil.move(path, os.path.join(DONE, fname))
                log(f"deep_dive {fname} {res}")
                continue
            if job.get("type") == "crm":
                # 23/12/2026: CRM Why Malaga desde el Mac (via A, crm_conexion.py). Lectura o escritura con la
                # barrera de crm_conexion (crear y editar en las tablas del embudo; borrar, nunca). Una escritura
                # no se reintenta sola: si falla, el job va a _bloqueados con su motivo (podria duplicar).
                res = _crm(job, fname)
                shutil.move(path, os.path.join(DONE if res.get("ok") else os.path.join(JOBS, "_bloqueados"), fname))
                log(f"deep_dive {fname} {res}")
                continue
            if job.get("type") == "buscar_correo":
                # 02/12/2026: busqueda en el archivo local de correo de las tres cuentas
                # (~/.aicos/correo.sqlite, programa ~/cos). Resultado en 00_Global/_traidos/.
                codigo = os.path.expanduser("~/cos")
                if codigo not in sys.path:
                    sys.path.insert(0, codigo)
                from cos import correo as cos_correo
                res = cos_correo.procesar_job(job, os.path.join(AICOS_ROOT, "00_Global", "_traidos"))
                shutil.move(path, os.path.join(DONE, fname))
                log(f"deep_dive {fname} {res}")
                continue
            acct = cfg["mail_accounts"][job["account"]]
            if job.get("type") == "traer_correo":
                if not token_listo(job["account"]):
                    raise RuntimeError("traer_correo: cuenta %s sin token" % job["account"])
                svc = get_service(job["account"], acct["email"])
                res = _traer_correo(svc, job, job["account"], acct["email"])
                shutil.move(path, os.path.join(DONE, fname))
                log(f"deep_dive {fname} {res}")
                continue
            if job.get("type") == "borrar_borrador":
                # 13/11/2026: excepcion a S3 decidida por Benjamin. Solo borradores
                # del CoS con la huella intacta (ver borradores_cos.py).
                if not token_listo(job["account"]):
                    raise RuntimeError("borrar_borrador: cuenta %s sin token" % job["account"])
                svc = get_service(job["account"], acct["email"])
                res = __import__("borradores_cos").job_borrar(svc, job)
                shutil.move(path, os.path.join(DONE, fname))
                log(f"deep_dive {fname} {res}")
                continue
            if job.get("type") == "draft" and not token_listo(job["account"]):
                raise RuntimeError("draft: cuenta %s sin token (autorizar con "
                                   "scripts/autorizar_cuenta.py %s)" % (job["account"], job["account"]))
            svc = get_service(job["account"], acct["email"])
            res = _draft(svc, dict(job, _fichero=fname)) if job.get("type") == "draft" else _search(svc, cfg, job, acct)
            shutil.move(path, os.path.join(DONE, fname))
            log(f"deep_dive {fname} {res}")
        except Exception as e:
            log(f"deep_dive {fname} ERROR: {e}")
            fallos.append(f"{fname}: {e}")
    # Un job que revienta se queda en jobs/ sin avisar a nadie: sin esto, la etapa
    # 'dives' del pipeline se reportaba ok y los entregables se perdian en silencio
    # (rail de build caido 11-12/08/2026, 8 jobs atascados). Propagar hace que
    # run_pipeline marque la etapa con error y pipeline_status.json lo muestre, y el
    # Scan/Brief lo avisan (leen pipeline_status). Los exitos ya se movieron a done/.
    if fallos:
        raise RuntimeError(f"{len(fallos)} job(s) sin procesar (siguen en jobs/): " + " | ".join(fallos[:6]))

if __name__ == "__main__":
    process_jobs()
