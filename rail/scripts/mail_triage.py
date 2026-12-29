#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mail_triage.py — cada correo que pide respuesta sale con borrador (completo o con huecos).
21/09/2026.

POR QUE EXISTE (y por que NO es "un LLM que contesta correos"):
  El 21/09 escribi el correo a Tania de Endesa sin leer la transcripcion de la
  reunion del 14/09 — una transcripcion que el propio CoS habia guardado siete
  dias antes. El correo decia lo contrario de lo acordado: que nos engancharamos
  al suministro de Endesa (hay que pedir punto propio) y que el contrato era con
  Endesa (es con Ricardo Torrecillas). El fallo no fue "faltaba un borrador".
  Fue redactar sin leer lo que ya estaba escrito.

  Por eso esta etapa hace las cosas en este orden y no en otro:
    1) REUNE lo que el CoS ya sabe del interlocutor: transcripciones de
       reuniones, hilo completo, tareas abiertas, correos previos.
    2) Solo entonces pregunta si con ESO basta para responder.
    3) Si basta -> borrador en Gmail, citando de donde sale cada cosa.
       Si no basta -> tarea que dice exactamente QUE falta.

  La regla dura, en codigo y no en el prompt: si el modelo no puede nombrar las
  fuentes concretas que ha usado, no hay borrador. Un texto plausible sin
  fuentes es justo el fallo de Endesa, pero automatizado.

  CAMBIO 23/09/2026 (decision de Benjamin): ya NO se abren tareas. Las tareas de
  "responder a X" se acumulaban y Benjamin escribia el correo antes de verlas.
  Ahora, si el material no basta, igual hay borrador, pero "CON HUECOS": lo que
  falta va en el texto como [FALTA: ...] y la linea de aviso lo dice. La regla
  de Endesa sigue en pie de otra forma: el modelo sigue sin poder inventar, lo
  que no sabe lo marca, y el borrador con huecos no se puede enviar sin tocarlo.
  Los correos que no piden respuesta (recibos, avisos) ni borrador ni tarea.
  Ademas el dossier lleva la disponibilidad del calendario, para que las
  peticiones de reunion salgan con huecos reales.

  CAMBIO 24/09/2026 (peticion de Benjamin): APRENDE de lo que envia.
    · Forma: sus ultimos correos enviados (al mismo interlocutor si los hay)
      van al dossier como ejemplos.
    · Correcciones: cuando envia la respuesta a un hilo con borrador del CoS,
      se compara borrador vs enviado y se guardan hechos, huecos rellenados y
      reglas de estilo en 00_Global/correo_aprendizaje.jsonl (escritor unico:
      esta etapa). Los siguientes borradores del mismo ws los usan.
    · Reuniones: se ofrecen ventanas enteras (>= 30 min) para que el otro
      elija dentro; la reunion dura 60 min por defecto, 30 si procede.

  CAMBIO 29/12/2026 (Benjamin, chat «borradores que no uso»):
    · Un hilo se juzga UNA vez por mensaje nuevo. Antes, con dos mensajes del mismo hilo en el
      digest, cada uno pisaba la marca del otro y se rejuzgaban en cada pasada (~90 % de las
      llamadas de correo de diciembre). Ahora: solo el ultimo del hilo, y "vistos" en el estado.
    · El juez ve Para y Cc y decide primero A QUIEN LE TOCA. Si le toca a otro, no hay borrador.
    · Un borrador que Benjamin borra queda descartado: no se rehace para el mismo correo, y si
      llega otro mensaje el juez sabe que aquel lo descarto.
    · El aprendizaje ya no se pierde cuando el hilo se vuelve a juzgar ("previos" en el estado),
      no se atasca en los 6 mas viejos, y mide cuanto se parece lo enviado al borrador.

LO QUE ESTA ETAPA NO HACE, NUNCA:
  · Enviar. Solo crea borradores (S1). El borrador nace con una linea de aviso
    arriba del todo que hay que borrar a mano para poder mandarlo: borrar esa
    linea ES el acto de revision.
  · Cruzar buzones (S4): el borrador vive en la cuenta donde entro el correo.
  · Tocar etiquetas, archivar o responder a listas de distribucion.
"""
import base64, difflib, json, os, re, datetime, unicodedata
from email.mime.text import MIMEText

from config import load_config, AICOS_ROOT, log, jornada, almuerzo
from gmail_cuota import ejecutar   # 27/11/2026: reintento ante cuota por minuto
import llm
import borrador_mime
import estilo_correo   # 21/12/2026: estilo de Benjamin y aviso suave
from puente_util import (Cerrojo, PuenteError, leer_json_estricto, leer_estado,
                         escribir_json)

GLOBAL      = os.path.join(AICOS_ROOT, "00_Global")
TODO        = os.path.join(GLOBAL, "master_todo.json")
ARCHIV      = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global_archiv")  # D9
ESTADO      = os.path.join(GLOBAL, "mail_triage_estado.json")
INFORME     = os.path.join(AICOS_ROOT, "1_Hoy", "MAIL_TRIAGE.md")  # D9
REUNIONES   = os.path.join(AICOS_ROOT, "5_Reuniones")  # D9
EVIDENCIA   = os.path.join(GLOBAL, "evidencia_correo.jsonl")
ENTIDADES   = os.path.join(GLOBAL, "entidades.json")

MAX_POR_PASE   = 8      # correos juzgados por pasada (comparte el tope de llm.py)

# 02/10/2026 (decision de Benjamin, opcion B): el JUICIO ya no lo hace la API de
# Anthropic (se quedo sin credito y no queremos un gasto aparte). El raíl arma el
# dossier de cada correo y lo deja en MAIL_COLA_SCAN.json; el Scan (tarea
# programada de la suscripcion, 09/13/17) lo juzga y deja su veredicto en
# 00_Global/scans/YYYYMMDD_HHMM_mail_veredictos.json; la pasada siguiente lo
# aplica con EXACTAMENTE la misma logica de siempre (borrador limpio o con
# huecos). Lo mismo para "aprender de lo enviado". config: mail_triage.juez =
# "scan" (por defecto) | "api" (el camino antiguo, si algun dia vuelve la clave).
COLA_SCAN   = os.path.join(GLOBAL, "MAIL_COLA_SCAN.json")
SCANS_DIR   = os.path.join(GLOBAL, "scans")
JUEZ        = "scan"
VEREDICTOS  = {}          # (thread_id, msg_id) -> dato
APRENDIDOS  = {}          # thread_id -> dato
COLA        = {"juicios": {}, "aprender": {}}
DIAS_VENTANA   = 7      # mas viejo que esto ya no es "pendiente de responder"
UMBRAL         = 0.70   # por debajo el borrador sale "con huecos" (23/09: ya no hay tarea)
MAX_REUNIONES  = 2
CHARS_REUNION  = 2500
CHARS_HILO     = 6000

# 02/11/2026: un solo bloque de aviso, ARRIBA. Antes el aviso se repetia en un
# pie al final y Benjamin a veces enviaba el correo con el pie dentro.
AVISO = "— BORRADOR DEL CoS · revisa y BORRA ESTE BLOQUE (hasta la raya) antes de enviar —"
AVISO_HUECOS = ("— BORRADOR DEL CoS CON HUECOS · completa cada [FALTA: ...], "
                "revisa y BORRA ESTE BLOQUE (hasta la raya) antes de enviar —")
RAYA = "────────────"
AVAILABILITY = os.path.join(GLOBAL, "availability.json")
DIAS_HUECOS  = 8          # dias laborables de calendario (24/09: 5 no cubria "la semana que viene")
MIN_HUECO    = 30         # minutos: una ventana mas corta no se ofrece nunca
# APRENDIZAJE (24/09/2026, peticion de Benjamin): el CoS aprende de lo que
# Benjamin ENVIA. Escritor unico: esta etapa. Una linea por hecho/regla.
APRENDIZAJE  = os.path.join(GLOBAL, "correo_aprendizaje.jsonl")
AJ_ESTILO = {}            # 2_Ajustes/estilo_correo.json, se lee una vez por cuenta
MAX_APRENDER = 6          # hilos comparados por pasada (una llamada al modelo cada uno)
DIAS_APRENDER = 14        # un borrador sin envio en este plazo se da por descartado

# SIMULACRO (por defecto SI, decision de arranque): la etapa juzga y escribe el
# informe, pero no toca ni el buzon ni el Tablero. Asi Benjamin ve varios dias
# de juicios reales antes de que nada empiece a aparecer en sus borradores. Se
# apaga en config.json -> mail_triage.simulacro = false.
def _aplicar_config(cfg):
    """Los tres numeros que Benjamin puede querer mover viven en config.json."""
    global MAX_POR_PASE, DIAS_VENTANA, UMBRAL, JUEZ
    c = cfg.get("mail_triage") or {}
    JUEZ = str(c.get("juez", "scan")).lower()
    # 02/12/2026 (D7): al tope del juez, o sin clave, el juicio vuelve solo al Scan.
    if JUEZ == "api" and not llm.disponible():
        log("mail_triage: juez por API no disponible (tope, credito o sin clave): juzga el Scan")
        JUEZ = "scan"
    try:
        MAX_POR_PASE = int(c.get("max_por_pase", MAX_POR_PASE))
        DIAS_VENTANA = int(c.get("dias_ventana", DIAS_VENTANA))
        UMBRAL = float(c.get("umbral_confianza", UMBRAL))
    except Exception as e:
        log("mail_triage: config rara, sigo con los valores por defecto (%s)" % e)


def _simulacro(cfg):
    if os.environ.get("AICOS_TRIAGE_REAL") == "1":
        return False
    return bool((cfg.get("mail_triage") or {}).get("simulacro", True))

WS_DE_CARPETA = {"WS_Ephemerall": "EPH", "WS_WhyMalaga": "WM",
                 "WS_IberianNexus": "NEX"}   # 25/09/2026: buzon de IBN (robo de cables con Mila)

# Remitentes que nunca esperan una respuesta de Benjamin. El digest ya quita lo
# que trae List-Unsubscribe; esto cubre lo que no lo trae (notificaciones).
NO_RESPONDER = re.compile(
    r"(no[-_.]?reply|noreply|notifications?@|mailer-daemon|postmaster@|"
    r"clickup\.com|calendar-notification|drive-shares-noreply|"
    r"linkedin\.com|docusign|@resend\.|@sendgrid\.|@mailchimp|"
    r"@boardy|"
    # 02/10/2026: lo que el modelo descarto 64 veces de 93, ahora gratis
    r"@idealista\.com|@cal\.com|invoice\+|statements?@|@stripe\.com|"
    r"atencion\.cliente|soporte@ionos|@360imprimir)", re.I)   # boardy: agente que notifica, no interlocutor. Quitalo si quieres contestarle.

# Asuntos que no son correspondencia: autorespuestas y el trafico del calendario.
# Medido el 21/09 sobre la bandeja real: de 29 candidatos del prefiltro, 13 eran
# esto. Cada uno habria costado una llamada al modelo para concluir nada.
ASUNTO_NO_ES_CORREO = re.compile(
    r"^\s*(re:\s*)?("
    r"automatische antwort|automatic reply|out of office|abwesenheits|"
    r"respuesta autom|auto[- ]?reply|"
    r"invitation|updated invitation|invitaci[oó]n|einladung|"
    r"canceled event|evento cancelado|accepted:|declined:|tentative:|"
    r"aceptada:|rechazada:|aceptado:|rechazado:|tentativa:|zugesagt:|abgelehnt:|"
    r"notification|daily summary|"
    r"su opini[oó]n es importante|encuesta|survey|producto enviado|su pedido|"
    r"your refund|reembolso|receipt|recibo de pago|"
    r"notas:|notes:|apuntes:)", re.I)


# ------------------------------------------------------------------ utilidades
def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _correo_de(cabecera):
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", cabecera or "")
    return (m.group(0) if m else "").lower()


def _nombre_de(cabecera):
    c = (cabecera or "").split("<")[0].strip().strip('"')
    return c or _correo_de(cabecera)


def _fecha_iso(cadena):
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(cadena).date().isoformat()
    except Exception:
        return ""


def _dias(cadena):
    f = _fecha_iso(cadena)
    if not f:
        return 999
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(f)).days
    except Exception:
        return 999


_EPOCA = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def _momento(cadena):
    """Fecha RFC 2822 -> datetime con zona, o None."""
    try:
        from email.utils import parsedate_to_datetime
        d = parsedate_to_datetime(cadena)
        return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)   # "-0000" venia sin zona
    except Exception:
        return None


def _header(headers, name):
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")


def _cuerpo_plano(payload):
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        t = _cuerpo_plano(part)
        if t:
            return t
    return ""


def _cuerpo(payload):
    """04/12/2026: los correos que solo traen HTML (Outlook, muchos de WM) llegaban al juez
    VACIOS: el borrador a Victor (NetworkCore) salio con «su correo llegó vacío» cuando
    proponia llamada el miercoles 9 a las 10:30. mail_digest ya caia a HTML desde el 14/10
    (COS-20261014-S3); aqui faltaba. Misma funcion que el digest."""
    t = _cuerpo_plano(payload)
    if t.strip():
        return t
    try:
        from mail_digest import _html_text
        return _html_text(payload) or ""
    except Exception:
        return ""


# Cabecera de cita ("El vie, 4 dic 2026 a las 17:11, X (<x@y>) escribió:"), que Gmail parte
# en hasta 4 lineas: fecha con cifra cerca del inicio y el verbo con sus dos puntos.
_CABECERA_CITA = re.compile(
    r"^\s*(?:El|On|Am)\s(?=.{0,30}\d)(?:.{3,300}?\b(?:escribi[oó]|wrote)\s*:"
    r"|.{3,120}?\bschrieb\b.{0,200}?:)", re.I)


def _sin_citas(texto):
    """Quita las lineas citadas y las firmas largas: el modelo no necesita leer
    tres veces el mismo hilo, y cada repeticion se paga en tokens."""
    fuera = []
    lineas = (texto or "").splitlines()
    for i, ln in enumerate(lineas):
        if ln.strip().startswith(">"):
            continue
        if re.match(r"^\s*(De:|From:|Enviado desde|Sent from)", ln):
            break
        # 07/12/2026 (Medico): "El ", "On " y "Am " solo cortan si abren una cabecera de
        # cita. Antes "El objetivo del Business Case es..." (Xavi, 04/12) cortaba el correo
        # y el borrador le decia que habia llegado incompleto.
        if re.match(r"^\s*(El|On|Am)\s", ln) and _CABECERA_CITA.match(" ".join(lineas[i:i + 4])):
            break
        fuera.append(ln)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(fuera)).strip()


# ------------------------------------------------------------------ contexto
def _entidad_del_correo(remitente, asunto, entidades, ws):
    """Que interlocutor es este, segun la lista viva de entidades del CoS."""
    aguja = _norm(_nombre_de(remitente) + " " + asunto)
    dominio = _correo_de(remitente).split("@")[-1].split(".")[0]
    # "benjamin bartsch" y el dominio propio son entidades del CoS, pero no son
    # NUNCA el interlocutor: emparejar con ellas trae transcripciones al azar.
    PROPIAS = ("benjamin bartsch", "ephemerallgroup com", "ephemerall group",
               "whymalaga com", "iberian nexus")
    mejor = None
    for e in entidades:
        if ws not in (e.get("ws") or []) and not e.get("compartida"):
            continue
        clave = _norm(e.get("nombre") or e.get("clave"))
        if not clave or len(clave) < 4 or clave in PROPIAS:
            continue
        if clave in aguja or (dominio and len(dominio) > 3 and _norm(dominio) in clave):
            if not mejor or len(clave) > len(_norm(mejor.get("nombre") or "")):
                mejor = e
    return mejor


def _whatsapp_con(ws, terminos, max_chats=2, max_lineas=15):
    """04/12/2026: el juez de correo no veia los WhatsApp. Si el interlocutor o su entidad
    tienen chat en la lista blanca del MISMO ws (S4), van sus ultimas lineas al dossier.
    Fuente: WS_*/whatsapp_conversaciones.md (lo escribe cos whatsapp)."""
    carpeta = {"EPH": "WS_Ephemerall", "WM": "WS_WhyMalaga", "NEX": "WS_IberianNexus"}.get(ws)
    if not carpeta:
        return []
    ruta = os.path.join(AICOS_ROOT, carpeta, "whatsapp_conversaciones.md")
    try:
        txt = open(ruta, encoding="utf-8").read()
    except Exception:
        return []
    agujas = []
    for t in terminos:
        for w in re.findall(r"[a-z0-9]{4,}", _norm(t or "")):
            if w not in ("info", "contacto", "hola", "admin", "gmail", "group", "grupo"):
                agujas.append(w)
    if not agujas:
        return []
    out = []
    for bloque in txt.split("\n## ")[1:]:
        titulo, _, cuerpo = bloque.partition("\n")
        if any(a in _norm(titulo) for a in agujas):
            lineas = [l[2:] for l in cuerpo.splitlines() if l.startswith("- ")]
            out.append({"chat": titulo.strip(), "ultimas": lineas[-max_lineas:]})
            if len(out) >= max_chats:
                break
    return out


def _reuniones_relevantes(terminos):
    """Transcripciones donde aparece el interlocutor. Es EXACTAMENTE lo que no
    lei el 21/09: aqui se lee siempre, antes de redactar."""
    if not os.path.isdir(REUNIONES) or not terminos:
        return []
    agujas = [t for t in {_norm(x) for x in terminos} if len(t) >= 4]
    if not agujas:
        return []
    # Ordenar solo por fecha era un error medido el 21/09: buscando "Endesa"
    # salian dos weeklies del 17/09 donde Endesa se menciona de pasada, y la
    # reunion del 14/09 con Endesa —la que importaba— se quedaba fuera. Manda
    # de que va la reunion (su nombre) y cuanto se habla del interlocutor.
    puntuados = []
    for nombre in os.listdir(REUNIONES):
        if not nombre.endswith(".md"):
            continue
        try:
            with open(os.path.join(REUNIONES, nombre), encoding="utf-8", errors="replace") as f:
                texto = f.read()
        except Exception:
            continue
        plano = _norm(texto)
        veces = sum(plano.count(a) for a in agujas)
        if not veces:
            continue
        en_titulo = 40 if any(a in _norm(nombre) for a in agujas) else 0
        if not en_titulo and veces < 3:
            # Una mencion suelta en una weekly no es contexto: son 2.500
            # caracteres de ruido que el modelo se cree y que se pagan.
            continue
        puntuados.append((en_titulo + min(veces, 30), nombre, texto))
    puntuados.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [{"fichero": n, "extracto": _extracto(t, agujas), "relevancia": p}
            for p, n, t in puntuados[:MAX_REUNIONES]]


def _extracto(texto, agujas):
    """Los parrafos donde se habla del interlocutor, no la transcripcion entera."""
    parrafos = [p.strip() for p in re.split(r"\n\s*\n", texto) if p.strip()]
    elegidos, total = [], 0
    for i, p in enumerate(parrafos):
        if any(a in _norm(p) for a in agujas):
            trozo = "\n\n".join(parrafos[max(0, i - 1):i + 2])
            if trozo in elegidos:
                continue
            elegidos.append(trozo)
            total += len(trozo)
            if total >= CHARS_REUNION:
                break
    return ("\n\n[...]\n\n".join(elegidos))[:CHARS_REUNION] or texto[:CHARS_REUNION]


def _tareas_abiertas(tareas, ws, terminos):
    agujas = [t for t in {_norm(x) for x in terminos} if len(t) >= 4]
    fuera = []
    for t in tareas:
        if t.get("ws") != ws or t.get("archivado"):
            continue
        if t.get("estado") in ("done", "cancelled"):
            continue
        blob = _norm("%s %s" % (t.get("titulo"), t.get("siguiente_accion")))
        if any(a in blob for a in agujas):
            fuera.append({"id": t.get("id"), "titulo": t.get("titulo"),
                          "estado": t.get("estado"),
                          "siguiente_accion": (t.get("siguiente_accion") or "")[:200]})
        if len(fuera) >= 8:
            break
    return fuera


def _correos_previos(interlocutor, thread_id):
    if not os.path.exists(EVIDENCIA):
        return []
    aguja = (interlocutor or "").lower()
    filas = []
    try:
        with open(EVIDENCIA, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except Exception:
                    continue
                if d.get("thread_id") == thread_id:
                    continue
                if aguja and aguja in (d.get("con") or "").lower():
                    filas.append({"fecha": d.get("fecha"), "direccion": d.get("direccion"),
                                  "asunto": d.get("asunto")})
    except Exception as e:
        log("mail_triage: no pude leer evidencia_correo (%s)" % e)
    return filas[-6:]


# 08/12/2026 (Medico): el borrador iba solo al remitente y se avisaba arriba.
# 15/12/2026 (Benjamin): responde A TODOS los del ultimo entrante (borrador_mime.responder_a_todos).
# 29/12/2026: lo que un hilo recuerda entre juicios.
RES_BORRADOR = ("borrador", "borrador_con_huecos")
VISTOS = {}          # thread_id -> ids de los mensajes leidos en _hilo en esta pasada
MAX_VISTOS, MAX_PREVIOS = 60, 5
_CAMPOS_PREVIO = ("ws", "asunto", "de", "cuando", "resultado", "draft_id", "texto", "faltan")


def _ahora_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _marcar_vistos(e, tid):
    e["vistos"] = sorted(set(e.get("vistos") or []) | set(VISTOS.get(tid) or [])
                         | ({e["ultimo_msg"]} if e.get("ultimo_msg") else set()))[-MAX_VISTOS:]


def _sellar(estado, tid, nuevo, visto=True):
    """Unico sitio que reemplaza la entrada de un hilo. Conserva los mensajes ya juzgados, el
    ultimo descarte y los borradores anteriores que aun no se han comparado con lo enviado."""
    prev = estado.get(tid) or {}
    previos = list(prev.get("previos") or [])
    if prev.get("resultado") in RES_BORRADOR and not prev.get("aprendido"):
        previos.append(dict({k: prev.get(k) for k in _CAMPOS_PREVIO}, hasta=nuevo.get("cuando")))
    if previos:
        nuevo["previos"] = previos[-MAX_PREVIOS:]
    if prev.get("descartado") and "descartado" not in nuevo:
        nuevo["descartado"] = prev["descartado"]
    if prev.get("vistos"):
        nuevo["vistos"] = prev["vistos"]
    if visto:
        _marcar_vistos(nuevo, tid)
    estado[tid] = nuevo


def _ya_juzgado(prev, m):
    """El mensaje ya entro en un juicio de este hilo (el juez lee el hilo entero)."""
    if not prev:
        return False
    if prev.get("ultimo_msg") == m.get("id") or m.get("id") in (prev.get("vistos") or []):
        return True
    if "vistos" in prev or prev.get("resultado") == "en_cola_scan":
        return False
    # entradas de antes del 29/12/2026, sin "vistos": cuenta lo recibido antes del juicio
    try:
        return _momento(m.get("date")) <= datetime.datetime.fromisoformat(prev["cuando"]).astimezone()
    except Exception:
        return False


def _registro_borradores():
    try:
        with open(os.path.join(GLOBAL, "borradores_cos.json"), encoding="utf-8") as f:
            return json.load(f).get("borradores") or {}
    except Exception:
        return {}


def _escribio_despues(mensajes, cuando):
    try:
        t0 = datetime.datetime.fromisoformat(cuando).astimezone()
    except Exception:
        return True                      # sin fecha no se afirma un descarte
    for x in mensajes:
        t = _momento(x.get("fecha"))
        if x.get("mio") and (t is None or t.tzinfo is None or t > t0):
            return True
    return False


def _mirar_descarte(svc, prev, mensajes):
    """Si el ultimo borrador del CoS en el hilo ya no existe y Benjamin no ha escrito despues, lo
    borro el: queda descartado. Los que retira el propio CoS (estado «retirado») no cuentan."""
    if not prev or prev.get("resultado") not in RES_BORRADOR or prev.get("aprendido") or not prev.get("draft_id"):
        return
    if (_registro_borradores().get(prev["draft_id"]) or {}).get("estado") == "retirado":
        return
    if _escribio_despues(mensajes, prev.get("cuando")):
        return
    try:
        if __import__("borradores_cos").leer_borrador(svc, prev["draft_id"]) is not None:
            return
    except Exception as e:
        log("mail_triage: no pude comprobar el borrador %s (%s)" % (prev["draft_id"], e))
        return
    _apuntar_descarte(prev)


def _apuntar_descarte(e):
    e["descartado"] = {"cuando": _ahora_iso(), "borrador_de": e.get("cuando"),
                       "texto": (e.get("texto") or "")[:1200]}
    e["aprendido"] = "descartado"
    e.pop("texto", None)
    _guardar_aprendido([{"fecha": datetime.date.today().isoformat(), "ws": e.get("ws"),
                         "thread_id": e.get("tid"), "interlocutor": _correo_de(e.get("de") or ""),
                         "asunto": e.get("asunto"), "fuente": "borrador del %s borrado sin enviar" % str(e.get("cuando"))[:10],
                         "tipo": "descartado", "texto": e.get("asunto") or ""}])


def _guardar_aprendido(lineas):
    if lineas:
        with open(APRENDIZAJE, "a", encoding="utf-8") as f:
            for n in lineas:
                f.write(json.dumps(n, ensure_ascii=False) + "\n")


def _parecido(a, b):
    """0 a 1: cuanto del borrador llego al correo enviado (por palabras, en orden)."""
    pa, pb = re.findall(r"\w+", (a or "").lower()), re.findall(r"\w+", (b or "").lower())
    return round(difflib.SequenceMatcher(None, pa, pb, autojunk=False).ratio(), 2) if pa and pb else 0.0


_DOMINIOS_CASA = ("ephemerallgroup.com", "whymalaga.com", "iberian-nexus.com")


def _papel(hh, mias):
    """Donde va Benjamin en el ultimo entrante y quien mas lo recibio."""
    def dirs(n):
        return [d.strip().lower() for _, d in _eu.getaddresses([_header(hh or [], n)]) if "@" in (d or "")]
    para, cc = dirs("To"), dirs("Cc")
    donde = ("Para" if any(d in mias for d in para) else "Cc" if any(d in mias for d in cc)
             else "ni en Para ni en Cc (alias, lista o copia oculta)")
    otros = [d for d in para + cc if d not in mias]
    return {"benjamin_va_en": donde, "otros_en_para": [d for d in para if d not in mias][:10],
            "otros_en_cc": [d for d in cc if d not in mias][:10],
            "companeros_que_lo_recibieron": [d for d in otros if d.split("@")[-1] in _DOMINIOS_CASA][:10]}


_OTROS = {}   # thread_id -> direcciones del ultimo entrante que no son el remitente ni tu
_CAB_ENTRANTE = {}   # thread_id -> cabeceras del ultimo entrante (para responder a todos)


def _otros_destinatarios(hh, mi_correo):
    fuera = {mi_correo.lower(), _correo_de(_header(hh, "From")).lower()}
    otros = []
    for _, d in _eu.getaddresses([_header(hh, "To"), _header(hh, "Cc")]):
        d = (d or "").strip().lower()
        if "@" in d and d not in fuera:
            fuera.add(d)
            otros.append(d)
    return otros


def _hilo(svc, thread_id, mi_correo):
    """El hilo completo, en orden, sin citas. Devuelve (mensajes, ultimo_es_mio,
    message_id_del_ultimo_entrante)."""
    th = ejecutar(svc.users().threads().get(userId="me", id=thread_id, format="full"), "mail_triage")
    mensajes, ultimo_mio, mid, ref = [], False, "", ""
    VISTOS[thread_id] = [m.get("id") for m in th.get("messages", [])
                         if m.get("id") and "DRAFT" not in (m.get("labelIds") or [])]
    for m in th.get("messages", []):
        hh = m.get("payload", {}).get("headers", [])
        de = _header(hh, "From")
        mio = mi_correo.lower() in de.lower()
        if "DRAFT" in (m.get("labelIds") or []):
            # 08/12/2026 (Medico): threads.get trae tambien los borradores. El juez los leia
            # como enviados (CARTS 07/12: citaba un «correo enviado» que no habia salido).
            # No entran en el dossier; si es lo ultimo del hilo, sigue contando como tuyo.
            ultimo_mio = mio
            continue
        texto = _sin_citas(_cuerpo(m.get("payload", {})))
        if len(texto) > CHARS_HILO:   # 07/12/2026 (Medico): el corte se dice, no es del correo
            texto = texto[:CHARS_HILO] + ("\n[... recortado por el CoS; a Benjamin le llego "
                                          "entero: no pidas que lo reenvien]")
        mensajes.append({"de": de, "para": _header(hh, "To")[:300], "cc": _header(hh, "Cc")[:300],
                         "fecha": _header(hh, "Date"),
                         "mio": mio, "texto": texto})
        ultimo_mio = mio
        if not mio:
            mid = _header(hh, "Message-ID")
            ref = _header(hh, "References")
            _OTROS[thread_id] = _otros_destinatarios(hh, mi_correo)
            _CAB_ENTRANTE[thread_id] = hh
    return mensajes, ultimo_mio, mid, ref


def _disponibilidad(zona=None):
    """Ventanas libres de >= MIN_HUECO min de los proximos DIAS_HUECOS dias laborables,
    a partir de manana. Sale de availability.json (escritor: calendar_export.py,
    aqui solo se lee). Franja = config.jornada(dia) (27/10/2026: distinta cada dia
    de la semana, viernes corto salvo evento 'Paloma libre'); comida vetada. Los
    bloques propios del timebox (prefijo ⏳) son 'libre' por contrato S2 y no
    cuentan como ocupado. Si el fichero falta, lista vacia: el modelo pondra
    [FALTA: huecos] en vez de inventarse horas."""
    try:
        with open(AVAILABILITY, encoding="utf-8") as f:
            av = json.load(f)
    except Exception as e:
        log("mail_triage: sin availability.json (%s), no ofrezco huecos" % e)
        return []
    ocup = []
    for b in av.get("busy_blocks") or []:
        if b.get("all_day") or str(b.get("titulo") or "").startswith("⏳"):
            continue
        try:
            ocup.append((datetime.datetime.fromisoformat(b["start"][:16]),
                         datetime.datetime.fromisoformat(b["end"][:16])))
        except Exception:
            continue
    DIAS_ES = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
    cfg = load_config()
    alm = almuerzo(cfg)
    fuera, dia, n = [], datetime.date.today(), 0
    while n < DIAS_HUECOS:
        dia += datetime.timedelta(days=1)
        jor = jornada(dia, cfg, av.get("all_day_events"))
        if dia.weekday() >= 5 or not jor:
            continue
        n += 1
        t = lambda hhmm: datetime.datetime.combine(dia, datetime.time.fromisoformat(hhmm))
        ini_d, fin_d = t(jor[0]), t(jor[1])
        # 08/10/2026 (Benjamin): con Australia la jornada de Madrid empieza a
        # las 08:00 (lunes y miercoles no). 27/10/2026: se conserva como
        # min(inicio de la jornada, 08:00); el jueves ya empieza a las 08:00.
        if (zona and str(zona.get("iana") or "").startswith("Australia/")
                and dia.weekday() not in (0, 2)):
            ini_d = min(ini_d, t("08:00"))
        if alm:
            tramos = [(ini_d, min(fin_d, t(alm[0]))), (max(ini_d, t(alm[1])), fin_d)]
        else:
            tramos = [(ini_d, fin_d)]
        tramos = [(a, b) for a, b in tramos if b > a]
        for ini, fin in tramos:
            cursor = ini
            for a, b in sorted(o for o in ocup if o[1] > ini and o[0] < fin):
                if a - cursor >= datetime.timedelta(minutes=MIN_HUECO):
                    fuera.append((cursor, a))
                cursor = max(cursor, b)
            if fin - cursor >= datetime.timedelta(minutes=MIN_HUECO):
                fuera.append((cursor, fin))
    if not zona or zona.get("misma_hora_que_madrid", True):
        return ["%s %s %s-%s (%d min libres)" % (DIAS_ES[a.weekday()], a.strftime("%d/%m"),
                                 a.strftime("%H:%M"), b.strftime("%H:%M"),
                                 int((b - a).total_seconds() // 60)) for a, b in fuera]
    # 08/10/2026: contacto en otra zona. Cada ventana se pasa a SU hora y se
    # recorta a su jornada (08:00-19:00 suyas): no se le ofrece una llamada a
    # las 6 de la manana de Melbourne. El texto lleva primero su hora (la que
    # va al correo) y entre parentesis la de Madrid (para que Benjamin la vea).
    tz = _tz_de(zona)
    salida = []
    for a, b in fuera:
        a_c = a.replace(tzinfo=MADRID).astimezone(tz)
        b_c = b.replace(tzinfo=MADRID).astimezone(tz)
        ini = max(a_c, a_c.replace(hour=JORNADA_CONTACTO[0], minute=0))
        fin = min(b_c, a_c.replace(hour=JORNADA_CONTACTO[1], minute=0))
        if fin - ini < datetime.timedelta(minutes=MIN_HUECO):
            continue
        ini_m, fin_m = ini.astimezone(MADRID), fin.astimezone(MADRID)
        salida.append("%s %s %s-%s hora de %s (= %s-%s en Madrid, %d min libres)" % (
            DIAS_ES[ini.weekday()], ini.strftime("%d/%m"), ini.strftime("%H:%M"),
            fin.strftime("%H:%M"), zona["ciudad"], ini_m.strftime("%H:%M"),
            fin_m.strftime("%H:%M"), int((fin - ini).total_seconds() // 60)))
    return salida


# 08/10/2026 (Benjamin): los huecos iban siempre en hora de Madrid, tambien a
# contactos de UK, Brasil o Australia. Ahora se deduce la zona del contacto y
# los huecos van en SU hora. Orden de pruebas: (1) dominio de pais del remitente,
# (2) desfase horario de la cabecera Date de su ultimo correo. Un +0000 solo no
# basta (muchos servidores firman en UTC) y un dominio .es manda Madrid siempre.
from zoneinfo import ZoneInfo
import email.utils as _eu
MADRID = ZoneInfo("Europe/Madrid")
JORNADA_CONTACTO = (8, 19)
_ZONA_POR_DOMINIO = [  # mas especifico primero
    (".co.uk", "Europe/London", "Londres"), (".uk", "Europe/London", "Londres"),
    (".com.au", "Australia/Melbourne", "Melbourne"), (".au", "Australia/Melbourne", "Melbourne"),
    (".com.br", "America/Sao_Paulo", "São Paulo"), (".br", "America/Sao_Paulo", "São Paulo"),
    (".pt", "Europe/Lisbon", "Lisboa"), (".ie", "Europe/Dublin", "Dublín"),
    (".com.mx", "America/Mexico_City", "Ciudad de México"), (".mx", "America/Mexico_City", "Ciudad de México"),
    (".cl", "America/Santiago", "Santiago de Chile"), (".com.ar", "America/Argentina/Buenos_Aires", "Buenos Aires"),
]
_DOMINIOS_MADRID = (".es", ".de", ".fr", ".it", ".nl", ".be", ".at", ".ch", ".dk", ".se", ".no", ".pl")
_ZONA_POR_DESFASE = {  # horas UTC -> (zona, ciudad); solo si no hay dominio de pais
    -3: ("America/Sao_Paulo", "São Paulo"), 10: ("Australia/Melbourne", "Melbourne"),
    11: ("Australia/Melbourne", "Melbourne"), 1: ("Europe/London", "Londres"),
    -4: ("America/New_York", "Nueva York"), -5: ("America/New_York", "Nueva York"),
    -6: ("America/Mexico_City", "Ciudad de México"), 8: ("Australia/Perth", "Perth"),
}


def _tz_de(zona):
    if zona.get("iana"):
        return ZoneInfo(zona["iana"])
    return datetime.timezone(datetime.timedelta(hours=zona.get("desfase_h", 0)))


def _zona_contacto(remitente, fecha_cabecera):
    """{'iana','ciudad','fuente','misma_hora_que_madrid'} o None si no se sabe."""
    correo = _correo_de(remitente or "").lower()
    dominio = correo.split("@")[-1] if "@" in correo else ""
    ahora_madrid = datetime.datetime.now(MADRID).utcoffset()
    zona = None
    for suf, iana, ciudad in _ZONA_POR_DOMINIO:
        if dominio.endswith(suf):
            zona = {"iana": iana, "ciudad": ciudad, "fuente": "dominio %s" % suf}
            break
    if zona is None and dominio.endswith(_DOMINIOS_MADRID):
        return {"iana": "Europe/Madrid", "ciudad": "Madrid", "fuente": "dominio europeo",
                "misma_hora_que_madrid": True}
    if zona is None:
        try:
            dt = _eu.parsedate_to_datetime(fecha_cabecera or "")
            off = dt.utcoffset()
        except Exception:
            off = None
        if off is not None and off != ahora_madrid and off != datetime.timedelta(0):
            h = int(off.total_seconds() // 3600)
            if h in _ZONA_POR_DESFASE:
                iana, ciudad = _ZONA_POR_DESFASE[h]
                zona = {"iana": iana, "ciudad": ciudad,
                        "fuente": "desfase UTC%+d de la cabecera Date (estimado)" % h}
            else:
                zona = {"iana": None, "desfase_h": h, "ciudad": "UTC%+d" % h,
                        "fuente": "desfase UTC%+d de la cabecera Date (estimado)" % h}
    if zona is None:
        return None
    zona["misma_hora_que_madrid"] = (datetime.datetime.now(_tz_de(zona)).utcoffset() == ahora_madrid)
    return zona


# ------------------------------------------------------------------ aprendizaje
# 24/09/2026. Dos fuentes, las dos de lo que Benjamin ENVIA (nunca de lo que
# recibe ni de lo que el CoS supone):
#   1) FORMA: sus ultimos correos enviados van al dossier como ejemplos. Cero
#      llamadas al modelo; solo API de Gmail.
#   2) CORRECCIONES: cuando envia la respuesta a un hilo donde el CoS dejo
#      borrador, se compara borrador vs enviado (una llamada al modelo) y se
#      guardan los hechos/decisiones con que relleno los [FALTA] y las reglas de
#      estilo que se ven en sus cambios. Van a correo_aprendizaje.jsonl.
# S4: cada linea lleva su ws y solo se reutiliza en ese ws.

FIRMA = re.compile(r"^\s*(\[image:|--\s*$|Benjamin Bartsch\s*$|MANAGING DIRECTOR|"
                   r"Este mensaje y sus archivos|This message and any)", re.I)


def _sin_firma(texto):
    fuera = []
    for ln in (texto or "").splitlines():
        if FIRMA.match(ln):
            break
        fuera.append(ln)
    return "\n".join(fuera).strip()


def _texto_enviado(msg):
    return _sin_firma(_sin_citas(_cuerpo(msg.get("payload", {}))))


def _ejemplos_enviados(svc, interlocutor, cache):
    """Hasta 3 correos que Benjamin envio: primero a este interlocutor, y si no
    llegan, los mas recientes de la cuenta (misma cuenta = mismo ws, S4).
    21/12/2026: fuera los enviados en hilos con borrador del CoS. Casi siempre eran
    el texto del CoS y el juez acababa imitandose a si mismo."""
    fuera, vistos = [], set()
    if "hilos_cos" not in cache:
        cache["hilos_cos"] = estilo_correo.hilos_con_borrador_cos()
    hilos_cos = cache["hilos_cos"]

    def _traer(q, n):
        try:
            rs = ejecutar(svc.users().messages().list(userId="me", q=q, maxResults=n), "mail_triage")
        except Exception as e:
            log("mail_triage: no pude buscar enviados (%s)" % e)
            return
        for r in rs.get("messages", []) or []:
            if len(fuera) >= 3 or r["id"] in vistos or r.get("threadId") in hilos_cos:
                continue
            try:
                mm = ejecutar(svc.users().messages().get(userId="me", id=r["id"], format="full"), "mail_triage")
            except Exception:
                continue
            t = _texto_enviado(mm)
            if len(t) < 40:            # "ok gracias" no ensena nada
                continue
            vistos.add(r["id"])
            hh = mm.get("payload", {}).get("headers", [])
            fuera.append({"para": _header(hh, "To"), "fecha": _fecha_iso(_header(hh, "Date")),
                          "texto": t[:1200]})

    if interlocutor:
        _traer("in:sent to:%s newer_than:120d" % interlocutor, 5)
    if len(fuera) < 3:
        if "generales" not in cache:
            cache["generales"] = []
            antes = list(fuera)
            fuera.clear()
            _traer("in:sent newer_than:30d", 8)
            cache["generales"] = list(fuera)
            fuera[:] = antes
        for g in cache["generales"]:
            if len(fuera) >= 3:
                break
            if g not in fuera:
                fuera.append(g)
    return fuera


def _leer_aprendizaje():
    filas = []
    if not os.path.exists(APRENDIZAJE):
        return filas
    try:
        with open(APRENDIZAJE, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    filas.append(json.loads(ln))
                except Exception:
                    continue
    except Exception as e:
        log("mail_triage: no pude leer correo_aprendizaje (%s)" % e)
    return filas[-800:]


def _aprendizaje_para(filas, ws, interlocutor, terminos):
    """Correcciones de estilo que Benjamin hizo a borradores para ESTA persona (las 5 mas
    recientes; 29/12/2026, las del ws entero se contradecian) y hechos que tocan a este
    interlocutor o a su entidad (los 10 mas recientes)."""
    agujas = [t for t in {_norm(x) for x in terminos if x} if len(t) >= 4]
    estilo, hechos, vistos = [], [], set()
    for f in reversed(filas):
        if f.get("ws") != ws:
            continue
        txt = (f.get("texto") or "").strip()
        if not txt or _norm(txt) in vistos:
            continue
        if (f.get("tipo") == "estilo" and len(estilo) < 5 and interlocutor
                and interlocutor in (f.get("interlocutor") or "").lower()):
            estilo.append(txt)
            vistos.add(_norm(txt))
        elif f.get("tipo") in ("hecho", "hueco") and len(hechos) < 10:
            blob = _norm("%s %s %s" % (f.get("interlocutor"), f.get("sobre"), txt))
            if (interlocutor and interlocutor in (f.get("interlocutor") or "").lower()) \
                    or any(a in blob for a in agujas):
                hechos.append({"hecho": txt, "fuente": f.get("fuente")})
                vistos.add(_norm(txt))
    return estilo, hechos


SISTEMA_APRENDER = """Comparas el borrador que propuso el Chief of Staff con el
correo que Benjamin envio de verdad en el mismo hilo. Extrae SOLO lo que se ve
en el texto enviado; no deduzcas ni generalices mas alla de lo escrito.

- "hechos": datos o decisiones concretas que Benjamin escribio (cifras, fechas,
  quien hace que, que se acepta o se descarta). Frase corta y autosuficiente,
  con el nombre de la entidad o persona. Nada que ya estuviera en el borrador.
- "huecos": para cada [FALTA: ...] del borrador, con que lo relleno Benjamin
  (o "lo quito" si lo borro).
- "estilo": reglas de FORMA que se ven en sus cambios (acorta, quita un
  parrafo de cortesia, cambia el saludo, no recuerda pendientes del otro,
  no pregunta lo que ya decide el...). Instruccion corta y general. Maximo 4.
  Si no hay borrador del CoS, solo lo evidente del correo enviado.
- OJO: lo que depende de fechas o de la agenda (quita un dia, cambia una hora,
  elige videollamada para ESTA reunion) NO es estilo: es un hecho con su fecha
  ("el martes 29/09 no estaba disponible"). Convertirlo en regla general haria
  que el CoS no ofreciera nunca los martes.
Si no hay nada, listas vacias."""

ESQUEMA_APRENDER = """{
 "hechos": [{"hecho": "...", "sobre": "entidad o persona"}],
 "huecos": [{"falta": "...", "relleno": "..."}],
 "estilo": ["..."]
}"""


def _descartes_con(filas, ws, interlocutor):
    return [f.get("asunto") for f in filas if f.get("tipo") == "descartado" and f.get("ws") == ws
            and interlocutor and interlocutor == (f.get("interlocutor") or "").lower()][-5:]


def _aprender_de_enviados(svc, ws, mi, estado, ultimo_envio):
    """Para cada borrador del CoS en este ws: si Benjamin ya envio su respuesta, comparar y
    guardar lo aprendido. Devuelve cuantos aprendio.
    29/12/2026: mira tambien los borradores anteriores del hilo ("previos") y solo abre en Gmail
    los hilos donde el digest ve un envio posterior (`ultimo_envio`). Antes leia siempre los 6 mas
    viejos, casi siempre sin envio, y los nuevos esperaban dias."""
    hoy = datetime.date.today()
    registro = _registro_borradores()
    pendientes = []
    for tid, e in estado.items():
        if e.get("ws") != ws:
            continue
        for x in list(e.get("previos") or []) + [e]:
            if not x.get("aprendido") and x.get("resultado") in RES_BORRADOR:
                pendientes.append((tid, x))
    pendientes.sort(key=lambda x: x[1].get("cuando", ""))
    hechos_n, nuevas, leidos = 0, [], {}
    for tid, e in pendientes:
        if hechos_n >= MAX_APRENDER or (JUEZ == "api" and llm.presupuesto_restante() <= 5):
            break
        try:
            desde = datetime.datetime.fromisoformat(e.get("cuando", ""))
            hasta = datetime.datetime.fromisoformat(e["hasta"]) if e.get("hasta") else None
        except Exception:
            e["aprendido"] = "sin_fecha"
            continue
        enviado = None
        env = ultimo_envio.get(tid)
        # desaparecido de Gmail: se lee el hilo una vez para saber si lo envio o lo borro
        fuera = (registro.get(e.get("draft_id")) or {}).get("estado") == "desaparecido"
        if fuera or (env and env > desde.astimezone()):
            if tid not in leidos:
                try:
                    leidos[tid] = ejecutar(svc.users().threads().get(userId="me", id=tid, format="full"), "mail_triage")
                except Exception as ex:
                    log("mail_triage aprender: no pude leer %s (%s)" % (tid, ex))
                    continue
            for m in leidos[tid].get("messages", []):
                if "DRAFT" in (m.get("labelIds") or []):
                    continue
                hh = m.get("payload", {}).get("headers", [])
                if mi.lower() not in _header(hh, "From").lower():
                    continue
                cuando = datetime.datetime.fromtimestamp(int(m.get("internalDate", 0)) / 1000)
                if cuando > desde and (hasta is None or cuando < hasta):
                    enviado = (cuando, _texto_enviado(m))
                    break
        if not enviado:
            if fuera:
                e["tid"] = tid
                _apuntar_descarte(e)
                e.pop("tid", None)
                estado[tid].setdefault("descartado", e["descartado"])
            elif hasta is not None or (hoy - desde.date()).days > DIAS_APRENDER:
                e["aprendido"] = "sin_envio"
                e.pop("texto", None)
            continue
        if JUEZ == "scan":
            dato = APRENDIDOS.get(tid)
            if dato is None:
                if tid in COLA["aprender"]:
                    continue
                COLA["aprender"][tid] = {"thread_id": tid, "ws": ws,
                                         "borrador_cos": e.get("texto"), "faltaban": e.get("faltan") or [],
                                         "enviado_por_benjamin": enviado[1][:4000],
                                         "interlocutor": e.get("de"), "asunto": e.get("asunto")}
                continue
            motivo = None
        else:
          dato, motivo = llm.preguntar_json(
            SISTEMA_APRENDER,
            json.dumps({"borrador_cos": e.get("texto"), "faltaban": e.get("faltan") or [],
                        "enviado_por_benjamin": enviado[1][:4000],
                        "interlocutor": e.get("de"), "asunto": e.get("asunto")},
                       ensure_ascii=False),
            max_tokens=900, esquema_pista=ESQUEMA_APRENDER,
            proposito="correo_aprender")
        if dato is None:
            log("mail_triage aprender: sin respuesta del modelo (%s)" % motivo)
            continue
        fuente = "correo enviado %s a %s" % (enviado[0].strftime("%d/%m/%Y"), _nombre_de(e.get("de")))
        base = {"fecha": hoy.isoformat(), "ws": ws, "thread_id": tid,
                "interlocutor": _correo_de(e.get("de") or ""), "asunto": e.get("asunto"),
                "fuente": fuente}
        if e.get("texto"):
            par = _parecido(e["texto"], enviado[1])
            nuevas.append(dict(base, tipo="medida", texto="parecido %.2f" % par, parecido=par,
                               con_huecos=bool(e.get("faltan"))))
        for h in dato.get("hechos") or []:
            if isinstance(h, dict) and str(h.get("hecho", "")).strip():
                nuevas.append(dict(base, tipo="hecho", texto=str(h["hecho"]).strip(),
                                   sobre=str(h.get("sobre") or "")))
        for h in dato.get("huecos") or []:
            if isinstance(h, dict) and str(h.get("relleno", "")).strip():
                nuevas.append(dict(base, tipo="hueco",
                                   texto="%s -> %s" % (h.get("falta"), h.get("relleno"))))
        for r in dato.get("estilo") or []:
            if str(r).strip():
                nuevas.append(dict(base, tipo="estilo", texto=str(r).strip()))
        e["aprendido"] = hoy.isoformat()
        e.pop("texto", None)                 # ya no hace falta: el fichero no crece
        hechos_n += 1
    for e in estado.values():            # lo ya comparado no se guarda dos veces
        if e.get("previos"):
            e["previos"] = [x for x in e["previos"] if not x.get("aprendido")]
            if not e["previos"]:
                e.pop("previos")
    _guardar_aprendido(nuevas)
    return hechos_n, len(nuevas)


# ------------------------------------------------------------------ el juicio
SISTEMA = """Eres el Chief of Staff de Benjamin Bartsch. Tu tarea aqui es decidir si
un correo le toca contestarlo a EL y, solo entonces, proponerle la respuesta. Benjamin
revisa SIEMPRE antes de enviar.

1) PRIMERO decide "a_quien_toca", mirando "papel_de_benjamin", el Para y el Cc de cada
   mensaje, a quien saluda el texto y quien ha llevado el hilo hasta ahora:
   - "benjamin": le preguntan, le piden o le esperan algo a el (por su nombre, o es el
     unico destinatario, o es quien lleva el tema en el hilo).
   - "otro": la peticion va para otra persona (se dirige a ella, o es ella quien ha
     contestado en el hilo y sigue el asunto), aunque Benjamin este en Para o en Cc. Estar
     en el correo no lo convierte en suyo. Si va en Cc, es "otro" salvo que el ultimo
     mensaje le pida algo a el por su nombre.
   - "nadie": recibos, notificaciones, avisos automaticos, boletines, felicitaciones o
     agradecimientos que cierran el tema, informacion que nadie espera que conteste. Un
     correo largo de un companero que informa y no pregunta nada concreto es "nadie".
   Si el correo pregunta a Benjamin y a otro a la vez, y no hay senal de que el otro lo
   lleve, es "benjamin". En "por_que" di en que te basas.
   Con "otro" o "nadie": "requiere_respuesta": false y no redactes nada.
2) Si le toca a Benjamin y hace falta respuesta, redacta el borrador, tengas o no todo el
   material.
- "borrador_que_descarto" es un borrador tuyo anterior en este hilo que Benjamin borro sin
  enviar: no quiso mandar eso. No lo repitas ni lo reformules. Solo redacta si el ultimo
  mensaje le pide a Benjamin algo nuevo; si no, "nadie".
- "borradores_que_descarto_con_esta_persona" son asuntos de otros borradores que borro. Es
  una pista de que con esa persona suele contestar por otra via, no una prohibicion.

Reglas innegociables:
- No inventes NADA. Ni cifras, ni nombres, ni compromisos, ni fechas, ni
  horas. Todo dato que haga falta y no este en el material va en el texto como
  [FALTA: que dato] en el sitio exacto donde iria, y ademas en "faltan".
- Todo lo que afirmes tiene que poder senalarse en el material. En "fuentes"
  nombras los ficheros o mensajes concretos de donde sale.
- "suficiente" es true solo si el borrador no tiene ningun [FALTA: ...].
- Si lo acordado en una reunion contradice lo que parece logico, manda la reunion.
- "whatsapp_con_interlocutor" es lo ultimo hablado por WhatsApp con esa persona o su
  empresa. Puede ser mas reciente que el correo: si ya se acordo algo alli, no lo
  vuelvas a preguntar ni lo contradigas.
- Si el correo pide una reunion o fechas: la reunion dura 60 min por defecto, o
  30 si el correo lo sugiere (llamada corta, presentacion rapida). Propon 3-4
  VENTANAS de "disponibilidad" en dias distintos y ofrece cada una ENTERA para
  que el otro elija dentro ("el lunes 28/09 entre las 9:30 y las 13:00"), no
  un hueco de una hora recortado. Solo ventanas con al menos la duracion de la
  reunion. Si "disponibilidad" esta vacia: [FALTA: huecos]. Cita
  "availability.json" en fuentes.
- Si el dossier trae "zona_horaria_contacto", el contacto NO esta en hora de
  Madrid y "disponibilidad" ya viene en SU hora. Escribe las horas en su hora
  y nombra la zona una vez ("hora de Londres", "horario de Melbourne"). Nunca
  pongas en el correo la hora de Madrid sin decir que es de Madrid. Si la zona
  sale de un "desfase ... (estimado)", anadelo a "faltan" como [REVISAR: zona
  horaria de <nombre>] para que Benjamin la confirme.
- "como_escribe_benjamin" trae su guia de estilo, sus tendencias y correos que
  escribio el a mano. Imita su tono, su largo, su saludo y su despedida. Las
  tendencias son orientacion y no prohibiciones: si una formula que el no suele
  usar encaja en este correo, vale.
- "correcciones_para_esta_persona", si viene, es lo que Benjamin cambio en borradores tuyos
  anteriores a esta misma persona. Aplicalo si encaja en este correo.
- "hechos_aprendidos" son hechos y decisiones que Benjamin puso en correos que
  ya envio. Usalos (rellenan huecos que antes eran [FALTA]) y citalos en
  fuentes como "correo enviado <fecha>". Si contradicen el hilo actual, manda
  lo mas reciente y marcalo con [REVISAR: ...].
- Un acuse de recibo vacio ("lo miro y te digo") no es una respuesta: si no
  puedes contestar al fondo, redacta la respuesta de fondo con [FALTA: ...].
- Escribe como Benjamin con el movil entre dos reuniones: al grano, frases
  normales unidas con "y", "ya que", "ademas", parrafos de largo distinto. Correo
  normal de tres a seis lineas; una confirmacion, una o dos frases. Sin "espero que
  este correo te encuentre bien". Responde en el idioma del correo entrante.
- Lo que mas delata un borrador automatico (evitalo como habito, sin obsesionarte
  con una frase suelta): abrir devolviendo lo recibido con otra palabra ("Gracias
  por el detalle", "Thanks for the rundown") cuando no hay nada concreto que
  agradecer; dos puntos que anuncian una explicacion ("El compromiso es corto:
  cuatro meses"); frases sueltas de estilo post ("Y otra.", "Gruesa vale.");
  explicar por que dices algo ("te cuento por que", "to be clear", "por cierto");
  "Hola, Nombre:" en vez de "Hola Nombre,".
- Reglas fijas de Benjamin, estas si siempre: nada de "con calma" ni equivalentes
  ("in Ruhe", "take your time"); nada de rayas en medio de frase (usa comas,
  puntos o parentesis); nada de "no es X, sino Y"; nada de cierres de poster.
"""

ESQUEMA = """{
 "a_quien_toca": "benjamin|otro|nadie",
 "requiere_respuesta": true|false,
 "suficiente": true|false,
 "por_que": "una frase",
 "faltan": ["dato concreto que falta", "..."],
 "idioma": "es|de|en|pt",
 "asunto": "asunto de la respuesta",
 "borrador": "texto completo del correo",
 "fuentes": ["20260914_..._Endesa.md", "mensaje del hilo del 18/09", "EPH-20260921-B1"],
 "confianza": 0.0
}"""


def _juzgar(dossier):
    return llm.preguntar_json(SISTEMA, json.dumps(dossier, ensure_ascii=False),
                              max_tokens=2000, esquema_pista=ESQUEMA,
                              proposito="correo")


# ------------------------------------------------------------------ salidas
# 09/12/2026 (Medico): «ayer», «el martes» o «la semana que viene» dejan de ser verdad si el
# borrador espera (Mexico, Zenobe, Espacio Arquitectura, Boardy). No se cambia el texto:
# se avisa en el bloque de arriba. Un dia de la semana con su fecha detras no cuenta.
_RE_RELATIVAS = re.compile(
    r"(?<!\w)(?:hoy|ayer|anteayer|(?<!por la )(?<!la )mañana(?! a?l? ?\d)|esta semana|"
    r"(?:la )?(?:semana que viene|próxima semana|semana pasada)|"
    r"(?:el|este) (?:lunes|martes|miércoles|jueves|viernes|sábado|domingo)(?! \d)(?! pasado)|"
    r"today|yesterday|tomorrow|(?:this|next|last) week|"
    r"(?:on )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?!,? \d)|"
    r"heute|gestern|(?:diese|nächste|letzte) woche|"
    r"hoje|ontem|amanhã|(?:próxima|esta) semana)(?!\w)", re.I)


def _relativas(cuerpo):
    vistas = []
    for m in _RE_RELATIVAS.finditer(cuerpo or ""):
        t = " ".join(m.group(0).lower().split())
        if t not in vistas:
            vistas.append(t)
    return vistas


def _crear_borrador(svc, thread_id, para, asunto, cuerpo, fuentes, in_reply_to, references,
                    faltan=None):
    # 02/11/2026: todo lo que no es correo va en UN bloque arriba (aviso, faltas,
    # fuentes) cerrado por una raya. Sin pie: se borra de un tiron.
    aviso = AVISO_HUECOS if faltan else AVISO
    cabeza = aviso
    if faltan:
        cabeza += "\nFalta: " + "; ".join(faltan)
    cabeza += "\nFuentes usadas: " + ("; ".join(fuentes) or "—")
    # 15/12/2026 (Benjamin): responder a todos. Sustituye al aviso «Va solo a X».
    para_l, cc_l = borrador_mime.responder_a_todos(
        _CAB_ENTRANTE.get(thread_id) or [], borrador_mime.mis_direcciones(svc), to=[para] if para else [])
    # 21/12/2026: aviso de estilo SOLO si se acumulan varias senales (estilo_correo.revisar).
    # Nunca bloquea ni cambia el texto: Benjamin decide.
    _p, _h, aviso_estilo = estilo_correo.revisar(cuerpo, AJ_ESTILO or None)
    if aviso_estilo:
        cabeza += "\n" + aviso_estilo
    rel = _relativas(cuerpo)
    if rel:
        cabeza += "\nEscrito el %s. Si lo envías otro día, revisa: %s" % (
            datetime.date.today().strftime("%d/%m"), ", ".join("«%s»" % r for r in rel[:6]))
    cabeza += "\n" + RAYA
    # 24/09: HTML + firma de la cuenta. En text/plain Gmail cortaba las lineas
    # a ~70 caracteres al enviar (ver borrador_mime.py).
    raw = borrador_mime.construir(cabeza + "\n\n" + cuerpo.strip(), para=para_l or para,
                                  cc=cc_l, asunto=asunto, in_reply_to=in_reply_to,
                                  references=references,
                                  firma=borrador_mime.firma_html(svc))
    return ejecutar(svc.users().drafts().create(
        userId="me", body={"message": {"raw": raw, "threadId": thread_id}}), "mail_triage")


# 23/09/2026: _tarea_por_falta retirada por decision de Benjamin. mail_triage ya
# no escribe master_todo.json (sale de la lista de escritores de la ley 1).


# ------------------------------------------------------------------ una cuenta
def _procesar_cuenta(cfg, key, acct, estado, entidades, informe, simulacro):
    import mail_digest
    ws = WS_DE_CARPETA.get(acct["ws_folder"])
    if not ws:
        raise PuenteError("no se de que workspace es %s" % acct["ws_folder"])
    mi = acct["email"]
    digest = leer_json_estricto(os.path.join(AICOS_ROOT, acct["ws_folder"], "inbox_digest.json"),
                                por_defecto_si_no_existe={"messages": []})
    # 24/09/2026 — BUG CORREGIDO: antes bastaba con que Benjamin hubiera escrito
    # ALGUNA VEZ en el hilo (45 dias) para saltarlo entero. Asi se perdio la
    # respuesta de Carlos (Tesla): Benjamin abrio el hilo, Carlos contesto y el
    # triaje no lo miro. Ahora solo se salta si lo ultimo que envio Benjamin es
    # POSTERIOR al correo entrante.
    ultimo_envio = {}
    for e in digest.get("enviados", []):
        t = _momento(e.get("date"))
        tid = e.get("thread_id")
        if tid and t and (tid not in ultimo_envio or t > ultimo_envio[tid]):
            ultimo_envio[tid] = t

    # --- prefiltro barato: ni una llamada al modelo hasta aqui
    elegibles = {}      # 29/12/2026: un solo mensaje por hilo, el mas reciente
    for m in digest.get("messages", []):
        if NO_RESPONDER.search(m.get("from", "")):
            continue
        if ASUNTO_NO_ES_CORREO.search(m.get("subject", "") or ""):
            continue
        if _dias(m.get("date")) > DIAS_VENTANA:
            continue
        if mi.lower() in (m.get("from", "")).lower():
            continue
        _txt = ((m.get("body_excerpt") or "") + " " + (m.get("snippet") or "")).strip()
        if not _txt:
            continue                                   # vacio: nada que contestar
        if (m.get("to") and mi.lower() not in str(m.get("to")).lower()
                and "benjamin" not in _txt.lower()):
            continue                                   # en copia y nadie le pide nada
        env = ultimo_envio.get(m.get("thread_id"))
        rec = _momento(m.get("date"))
        if env and rec and env >= rec:                # ya respondio el mismo, despues
            continue
        otro = elegibles.get(m.get("thread_id"))
        if otro and (_momento(otro.get("date")) or _EPOCA) >= (rec or _EPOCA):
            continue
        elegibles[m.get("thread_id")] = m
    candidatos = []
    for m in elegibles.values():
        prev = estado.get(m.get("thread_id"))
        if (prev and prev.get("ultimo_msg") == m.get("id")
                and prev.get("resultado") == "en_cola_scan"):
            if (m.get("thread_id"), m.get("id")) not in VEREDICTOS and COLA_PREVIA.get(m["thread_id"]):
                COLA["juicios"][m["thread_id"]] = COLA_PREVIA[m["thread_id"]]
                continue                               # sigue esperando al Scan
            candidatos.append(m)                       # con veredicto, o dossier perdido: se rehace
            continue
        if _ya_juzgado(prev, m):
            # Ya juzgado y nada nuevo en el hilo. EXCEPCION: si se juzgo en
            # simulacro y ya estamos en real, hay que volver a juzgarlo — si no,
            # el dia que Benjamin active la etapa, los correos que el simulacro
            # ya habia visto no generarian nunca ni borrador ni tarea.
            if simulacro or not str(prev.get("resultado", "")).startswith("simulacro"):
                continue
        candidatos.append(m)
    candidatos.sort(key=lambda m: _dias(m.get("date")), reverse=True)  # el mas viejo primero

    svc = mail_digest.get_service(key, mi)
    todos = leer_json_estricto(TODO)
    tareas = todos["tasks"]
    hechos = 0
    huecos = _disponibilidad()

    # Primero aprender de lo que Benjamin ya envio (antes de juzgar nada nuevo,
    # para que lo aprendido sirva ya en esta misma pasada).
    try:
        # 02/12/2026: aprender relee hilos enteros en Gmail; solo en las pasadas completas.
        n_hilos, n_lineas = (0, 0) if os.environ.get("AICOS_PASADA") == "ligera" else \
            _aprender_de_enviados(svc, ws, mi, estado, ultimo_envio)
        if n_hilos:
            informe.append({"ws": ws, "asunto": "%d hilo(s) enviados comparados" % n_hilos,
                            "de": "", "resultado": "aprendido",
                            "detalle": "%d linea(s) nuevas en correo_aprendizaje.jsonl" % n_lineas})
    except Exception as e:
        log("mail_triage aprender %s ERROR: %s" % (ws, e))
    aprendido = _leer_aprendizaje()
    cache_enviados = {}
    global AJ_ESTILO
    AJ_ESTILO = estilo_correo.cargar()

    for m in candidatos:
        if hechos >= MAX_POR_PASE or (JUEZ == "api" and llm.presupuesto_restante() <= 5):
            informe.append({"ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                            "resultado": "aplazado", "detalle": "tope de la pasada"})
            break
        try:
            mensajes, ultimo_mio, mid, refs = _hilo(svc, m["thread_id"], mi)
        except Exception as e:
            log("mail_triage: no pude leer el hilo %s (%s)" % (m.get("thread_id"), e))
            continue
        prev = estado.get(m["thread_id"]) or {}
        if ultimo_mio:                                  # el ultimo que hablo fue el
            if prev.get("resultado") in RES_BORRADOR:
                # 29/12/2026: no pisar la entrada con borrador, o se pierde lo que hay que aprender
                prev["ultimo_msg"] = m["id"]
                _marcar_vistos(prev, m["thread_id"])
            else:
                _sellar(estado, m["thread_id"],
                        {"ultimo_msg": m["id"], "resultado": "ya respondido",
                         "ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                         "cuando": _ahora_iso()})
            continue
        if not simulacro:
            prev["tid"] = m["thread_id"]
            _mirar_descarte(svc, prev, mensajes)
            prev.pop("tid", None)

        veredicto = VEREDICTOS.get((m["thread_id"], m["id"])) if JUEZ == "scan" else None
        ent = _entidad_del_correo(m.get("from", ""), m.get("subject", ""), entidades, ws)
        terminos = [_nombre_de(m.get("from", ""))]
        if ent:
            terminos.append(ent.get("nombre"))
        dossier = {
            "hoy": datetime.date.today().isoformat(),
            "cuenta": mi, "workspace": ws,
            "interlocutor": m.get("from"),
            "asunto": m.get("subject"),
            "hilo": mensajes,
            "entidad_conocida": (ent or {}).get("nombre"),
            "reuniones": _reuniones_relevantes(terminos),
            "tareas_abiertas": _tareas_abiertas(tareas, ws, terminos),
            "correos_previos": _correos_previos(_correo_de(m.get("from", "")), m["thread_id"]),
            "whatsapp_con_interlocutor": _whatsapp_con(ws, terminos),
            "disponibilidad": huecos,
            "papel_de_benjamin": _papel(_CAB_ENTRANTE.get(m["thread_id"]),
                                        borrador_mime.mis_direcciones(svc, extra=[mi])),
        }
        desc = prev.get("descartado")
        if desc and not _escribio_despues(mensajes, desc.get("borrador_de")):
            dossier["borrador_que_descarto"] = {"fecha": str(desc.get("borrador_de"))[:10], "texto": desc.get("texto")}
        otros_desc = _descartes_con(aprendido, ws, _correo_de(m.get("from", "")))
        if otros_desc:
            dossier["borradores_que_descarto_con_esta_persona"] = otros_desc
        zona = _zona_contacto(m.get("from", ""), m.get("date", ""))
        if zona and not zona.get("misma_hora_que_madrid", True):
            dossier["zona_horaria_contacto"] = zona
            dossier["disponibilidad"] = _disponibilidad(zona)
        estilo, hechos_ap = _aprendizaje_para(aprendido, ws, _correo_de(m.get("from", "")), terminos)
        # 21/12/2026: guia fija y ejemplos escritos a mano (2_Ajustes/estilo_correo.json) en
        # vez de las 12 reglas aprendidas mas recientes, que se contradecian entre si. El
        # aprendizaje sigue guardandose; de el solo entran los hechos.
        dossier["como_escribe_benjamin"] = dict(
            estilo_correo.para_dossier(aj=AJ_ESTILO),
            correos_que_envio=_ejemplos_enviados(svc, _correo_de(m.get("from", "")), cache_enviados))
        if estilo:
            dossier["como_escribe_benjamin"]["correcciones_para_esta_persona"] = estilo
        dossier["hechos_aprendidos"] = hechos_ap
        if JUEZ == "scan":
            if veredicto is None:
                COLA["juicios"][m["thread_id"]] = {"thread_id": m["thread_id"], "msg_id": m["id"],
                                                   "cuenta": key, "ws": ws, "dossier": dossier}
                _sellar(estado, m["thread_id"],
                        {"ultimo_msg": m["id"], "resultado": "en_cola_scan",
                         "ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                         "cuando": _ahora_iso()}, visto=False)
                informe.append({"ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                                "resultado": "en cola scan", "detalle": "lo juzga el próximo Scan (09/13/17)"})
                hechos += 1
                continue
            dato, motivo = veredicto, None
        else:
            dato, motivo = _juzgar(dossier)
        hechos += 1
        if dato is None:
            informe.append({"ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                            "resultado": "no juzgado", "detalle": motivo})
            continue

        fuentes = [str(x) for x in (dato.get("fuentes") or []) if str(x).strip()]
        faltan = [str(x) for x in (dato.get("faltan") or []) if str(x).strip()]
        try:
            conf = float(dato.get("confianza") or 0)
        except Exception:
            conf = 0.0
        borrador = (dato.get("borrador") or "").strip()
        ahora = datetime.datetime.now().isoformat(timespec="seconds")
        base = {"ultimo_msg": m["id"], "cuando": ahora, "ws": ws,
                "asunto": m.get("subject"), "de": m.get("from")}

        # Correos que no piden nada: ni borrador ni tarea. Solo queda anotado.
        toca = str(dato.get("a_quien_toca") or "").strip().lower()
        if dato.get("requiere_respuesta") is False or toca in ("otro", "nadie"):
            res = ("simulacro " if simulacro else "") + (
                "le toca a otro" if toca == "otro" else "no requiere respuesta")
            _sellar(estado, m["thread_id"], dict(base, resultado=res.replace(" ", "_"),
                                                 detalle=(dato.get("por_que") or "")[:200]))
            continue
        if not borrador:
            # El modelo no ha redactado pese a la instruccion. No se abre tarea
            # (decision 23/09): se anota y se reintenta solo si llega algo nuevo.
            _sellar(estado, m["thread_id"], dict(base, resultado="sin_borrador",
                                                 detalle=(dato.get("por_que") or motivo or "")[:200]))
            continue

        # La regla de Endesa, en codigo: el borrador solo va "limpio" si el
        # modelo dice que basta, nombra fuentes, supera el umbral y no quedan
        # [FALTA]. En cualquier otro caso va CON HUECOS, con la lista arriba.
        completo = (bool(dato.get("suficiente")) and bool(fuentes) and conf >= UMBRAL
                    and "[FALTA" not in borrador.upper())
        if not completo:
            if not faltan:
                faltan = ["el CoS no pudo nombrar de donde sale todo: revisa cada dato"]
            if not fuentes:
                faltan.append("sin fuentes citadas")
        huecos_txt = [] if completo else faltan
        tipo = "borrador" if completo else "borrador con huecos"

        if simulacro:
            _sellar(estado, m["thread_id"], dict(base, resultado="simulacro_" + tipo.replace(" ", "_"),
                                          confianza=conf,
                                          detalle=("falta: %s · " % "; ".join(huecos_txt) if huecos_txt else "")
                                          + "fuentes: %s" % ("; ".join(fuentes)[:200] or "—")))
            informe.append({"ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                            "thread_id": m["thread_id"],
                            "resultado": "simulacro " + tipo, "confianza": conf,
                            "detalle": "%sfuentes: %s\n\n%s" % (
                                ("falta: %s · " % "; ".join(huecos_txt)[:200]) if huecos_txt else "",
                                "; ".join(fuentes)[:200] or "—", borrador[:1200])})
            continue

        try:
            d = _crear_borrador(svc, m["thread_id"], _correo_de(m.get("from", "")),
                                dato.get("asunto") or ("Re: " + (m.get("subject") or "")),
                                borrador, fuentes, mid, refs, faltan=huecos_txt)
        except Exception as e:
            detalle = str(e)
            if "insufficient" in detalle.lower() or "403" in detalle:
                detalle += (" — el token de Gmail de esta cuenta no tiene permiso de "
                            "redaccion: borra ~/.aicos/tokens/%s.json y vuelve a autorizar" % key)
            informe.append({"ws": ws, "asunto": m.get("subject"), "de": m.get("from"),
                            "resultado": "borrador fallido", "detalle": detalle[:300]})
            continue
        # 13/11/2026: huella para la limpieza nocturna de borradores (borradores_cos.py)
        __import__("borradores_cos").registrar(svc, key, d, "mail_triage", None)
        _sellar(estado, m["thread_id"], dict(base, resultado=tipo.replace(" ", "_"),
                                      draft_id=d.get("id"), confianza=conf,
                                      texto=borrador[:3000], faltan=huecos_txt,
                                      detalle=("falta: %s · " % "; ".join(huecos_txt)[:200] if huecos_txt else "")
                                      + "fuentes: %s" % ("; ".join(fuentes)[:200] or "—")))
    return hechos


# ------------------------------------------------------------------ informe
QUE_SIGNIFICA = {
    "borrador": "Hay borrador en Gmail. Revisa, borra la linea de aviso y envia.",
    "borrador con huecos": "Hay borrador en Gmail con [FALTA: ...]. Completa, borra el aviso y envia.",
    "sin borrador": "El modelo no redacto. Se reintenta si llega algo nuevo al hilo.",
    "no requiere respuesta": "No pide nada de Benjamin. Ni borrador ni tarea.",
    "le toca a otro": "La peticion es para otra persona del correo. Sin borrador. Si no estas de acuerdo, dilo en el chat.",
    "ya respondido": "El ultimo mensaje del hilo (o un borrador) es tuyo.",
    "aprendido": "Comparado lo que enviaste con el borrador del CoS; lo aprendido se usa desde ya.",
    "no juzgado": "No se pudo consultar al modelo. Se reintenta en la siguiente pasada.",
    "borrador fallido": "El juicio salio bien pero Gmail rechazo el borrador.",
    "aplazado": "Tope de la pasada. Entra en la siguiente.",
    "en cola scan": "Dossier listo; lo juzga el próximo Scan (09/13/17) y el borrador aparece en la pasada siguiente.",
    "simulacro borrador": "SIMULACRO: esto es lo que habria puesto en tus borradores. No se ha creado nada.",
    "simulacro borrador con huecos": "SIMULACRO: borrador con huecos que habria creado. No se ha creado nada.",
    "simulacro no requiere respuesta": "SIMULACRO: no pide respuesta.",
    "simulacro tarea": "SIMULACRO (regla antigua, antes del 23/09): habria abierto tarea.",
}
ORDEN = ["borrador", "borrador con huecos", "en cola scan", "simulacro borrador", "simulacro borrador con huecos",
         "borrador fallido", "sin borrador", "no juzgado", "aplazado", "simulacro tarea",
         "le toca a otro", "no requiere respuesta", "simulacro no requiere respuesta", "ya respondido", "aprendido"]


def _filas_del_dia(informe, estado):
    """23/09: el informe ACUMULA el dia. Antes cada pasada (30 min) pisaba la
    anterior y un correo juzgado a las 09:24 ya no se veia a las 09:56. Fuente:
    las entradas de hoy en mail_triage_estado.json (mismo escritor) mas lo que
    esta pasada trae y el estado no guarda (texto del simulacro, fallos)."""
    hoy = datetime.date.today().isoformat()
    vistos = {f.get("thread_id") for f in informe if f.get("thread_id")}
    filas = list(informe)
    for tid, e in estado.items():
        if tid in vistos or not str(e.get("cuando", "")).startswith(hoy):
            continue
        filas.append({"ws": e.get("ws", "?"), "asunto": e.get("asunto"), "de": e.get("de"),
                      "resultado": str(e.get("resultado", "")).replace("_", " "),
                      "detalle": e.get("detalle") or "", "cuando": e.get("cuando", "")})
    return filas


def _escribir_informe(filas, simulacro=False):
    hoy = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    lineas = ["# Correo — que ha hecho el CoS hoy", "", "_Actualizado %s · acumula todo el dia_" % hoy, "",
              "Los borradores NO se envian solos. Cada uno empieza con una linea de",
              "aviso que hay que borrar a mano: borrarla es la revision.", ""]
    if simulacro:
        lineas += ["> **MODO SIMULACRO**: no se ha creado ningun borrador.",
                   "> Es lo que HARIA. Para activarlo de verdad:",
                   "> `scripts/config.json` -> `mail_triage.simulacro: false`.", ""]
    if not filas:
        lineas.append("Nada juzgado hoy todavia.")
    for res in ORDEN + sorted({f["resultado"] for f in filas} - set(ORDEN)):
        grupo = [f for f in filas if f["resultado"] == res]
        if not grupo:
            continue
        lineas += ["## %s (%d)" % (res.capitalize(), len(grupo)), "",
                   "_%s_" % QUE_SIGNIFICA.get(res, ""), ""]
        for f in grupo:
            hora = (" · %s" % f["cuando"][11:16]) if f.get("cuando") else ""
            lineas.append("- **%s** · %s · de %s%s" % (f["ws"], f.get("asunto") or "(sin asunto)",
                                                       _nombre_de(f.get("de")), hora))
            if f.get("detalle"):
                lineas.append("  - %s" % f["detalle"])
        lineas.append("")
    with open(INFORME, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")


# ------------------------------------------------------------------ juez = Scan
COLA_PREVIA = {}


def _cargar_veredictos():
    """Lee los veredictos del Scan de los ultimos 7 dias. No hace falta marcar
    ficheros como leidos: un juicio ya aplicado deja el hilo fuera de la cola
    (estado != en_cola_scan) y un aprendizaje aplicado marca e['aprendido']."""
    global COLA_PREVIA
    VEREDICTOS.clear(); APRENDIDOS.clear()
    COLA["juicios"] = {}; COLA["aprender"] = {}
    try:
        COLA_PREVIA = (json.load(open(COLA_SCAN, encoding="utf-8")).get("juicios") or {})
        if isinstance(COLA_PREVIA, list):
            COLA_PREVIA = {j.get("thread_id"): j for j in COLA_PREVIA if isinstance(j, dict)}
    except Exception:
        COLA_PREVIA = {}
    lim = datetime.datetime.now() - datetime.timedelta(days=7)
    import glob as _g
    for f in sorted(_g.glob(os.path.join(SCANS_DIR, "*mail_veredictos*.json"))):
        try:
            if datetime.datetime.fromtimestamp(os.path.getmtime(f)) < lim:
                continue
            d = json.load(open(f, encoding="utf-8"))
        except Exception as e:
            log("mail_triage: veredicto ilegible %s (%s)" % (os.path.basename(f), e))
            continue
        for j in d.get("juicios") or []:
            if isinstance(j, dict) and j.get("thread_id") and j.get("msg_id"):
                VEREDICTOS[(j["thread_id"], j["msg_id"])] = j
        for a in d.get("aprender") or []:
            if isinstance(a, dict) and a.get("thread_id"):
                APRENDIDOS[a["thread_id"]] = a


def _escribir_cola():
    juicios = [v for v in COLA["juicios"].values() if v]
    cola = {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "_para": "El Scan: juzga cada elemento de 'juicios' y 'aprender' con las instrucciones de abajo y crea "
                 "00_Global/scans/YYYYMMDD_HHMM_mail_veredictos.json = "
                 "{\"juicios\": [{\"thread_id\", \"msg_id\", ...campos de esquema_juicio}], "
                 "\"aprender\": [{\"thread_id\", ...campos de esquema_aprender}]}. "
                 "thread_id y msg_id se copian TAL CUAL. El Mac lo aplica en la pasada siguiente (<=30 min).",
        "instrucciones_juicio": SISTEMA, "esquema_juicio": ESQUEMA,
        "instrucciones_aprender": SISTEMA_APRENDER, "esquema_aprender": ESQUEMA_APRENDER,
        "juicios": juicios,
        "aprender": list(COLA["aprender"].values()),
    }
    escribir_json(COLA_SCAN, cola)


# ------------------------------------------------------------------ entrada
def run():
    cfg = load_config()
    _aplicar_config(cfg)
    if JUEZ == "api" and not llm.disponible():
        log("mail_triage: sin clave de modelo, no juzgo nada (no invento respuestas)")
        return {"ok": True, "motivo": "sin clave de modelo", "juzgados": 0}
    if JUEZ == "scan":
        _cargar_veredictos()
    try:
        with Cerrojo("mail_triage"):
            estado, aviso = leer_estado(ESTADO)
            if aviso:
                log("mail_triage: %s" % aviso)
            entidades = (leer_json_estricto(ENTIDADES, por_defecto_si_no_existe={"entidades": []})
                         .get("entidades") or [])
            sim = _simulacro(cfg)
            _aplicar_config(cfg)
            informe, total, errores = [], 0, []
            import mail_digest as _md
            for key, acct in cfg["mail_accounts"].items():
                if not _md.token_listo(key):
                    continue                     # cuenta pendiente de autorizar
                try:
                    total += _procesar_cuenta(cfg, key, acct, estado, entidades, informe, sim)
                except Exception as e:
                    errores.append("%s: %s" % (key, e))
                    log("mail_triage %s ERROR: %s" % (key, e))
            escribir_json(ESTADO, estado)
            _escribir_cola()   # 02/12: tambien en modo api (vacia), para que el Scan no juzgue en balde
            filas = _filas_del_dia(informe, estado)
            _escribir_informe(filas, sim)
            nb = len([f for f in filas if f["resultado"] in ("borrador", "borrador con huecos")])
            log("mail_triage OK: %d juzgados en esta pasada, %d borradores hoy" % (total, nb))
            if errores:
                return {"ok": False, "motivo": "; ".join(errores)[:300], "juzgados": total}
            return {"ok": True, "juzgados": total, "borradores_hoy": nb,
                    "en_cola_scan": len(COLA["juicios"]), "aprender_en_cola": len(COLA["aprender"])}
    except PuenteError as e:
        log("mail_triage no corre: %s" % e)
        return {"ok": False, "motivo": str(e)}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
