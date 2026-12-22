#!/usr/bin/env python3
"""whatsapp_triage.py — WhatsApp como entrada del CoS (22/10/2026).

Mismo circuito que mail_triage desde el 02/10: el rail reune, el Scan juzga,
la pasada siguiente aplica. Nunca envia nada (S1): el resultado es un
BORRADOR de respuesta en WHATSAPP_TRIAGE.md y una linea en "Hoy" para
copiarlo a WhatsApp a mano.
05/11/2026 (Benjamin, COS-20261103-S1): un ENCARGO a Benjamin en un chat
(trabajo que no se resuelve contestando) se convierte en tarea, igual que en
el correo. El Scan lo lista en "encargos" de su veredicto; este script lo
aplica en la pasada siguiente con un delta add <WS>-YYYYMMDD-W<n>, con la cita
literal en la nota. El Scan sigue sin crear tareas. Solo encargos PARA
Benjamin (L79).

Lista blanca (decision de Benjamin, 22/10/2026): 2_Ajustes/WhatsApp_Chats.xlsx (D9).
Escritor: Benjamin. Aqui solo se lee. Un chat entra si incluir = si Y ws es
EPH, WM o NEX. Lo que no esta en la lista no existe: sus mensajes no se leen
nunca (la consulta filtra por Z_PK de sesion antes de tocar ZTEXT).
EPH = todo Ephemerall Group (Energy, Fanzone, Padel; Benjamin 22/10/2026).

Fuente: la base local de WhatsApp Desktop (ChatStorage.sqlite). Se copia con
su -wal/-shm a una carpeta temporal y se abre la copia en solo lectura; la
original no se toca. Requiere Acceso total al disco para el python del venv.

Ficheros (un escritor, ley 1):
  WHATSAPP_COLA_SCAN.json        este script  (dossiers para el Scan)
  WHATSAPP_TRIAGE.md             este script  (borradores del dia, legibles)
  whatsapp_triage_estado.json    este script  (sellos)
  scans/*_whatsapp_veredictos.json   el Scan (solo crear)
"""
import glob, json, os, re, shutil, sqlite3, tempfile, unicodedata
from datetime import datetime, timedelta, timezone

from config import AICOS_ROOT, load_config, log
from puente_util import Cerrojo, PuenteError, leer_estado, escribir_json, leer_json_estricto

GLOBAL     = os.path.join(AICOS_ROOT, "00_Global")
LISTA      = os.path.join(AICOS_ROOT, "2_Ajustes", "WhatsApp_Chats.xlsx")  # D9
ESTADO     = os.path.join(GLOBAL, "whatsapp_triage_estado.json")
COLA_SCAN  = os.path.join(GLOBAL, "WHATSAPP_COLA_SCAN.json")
INFORME    = os.path.join(AICOS_ROOT, "1_Hoy", "WHATSAPP_TRIAGE.md")  # D9
SCANS_DIR  = os.path.join(GLOBAL, "scans")
TODO       = os.path.join(GLOBAL, "master_todo.json")

APPLE_EPOCH  = datetime(2001, 1, 1, tzinfo=timezone.utc)
WS_VALIDOS   = ("EPH", "WM", "NEX")
DIAS_VENTANA = 7      # 02/11/2026: 7 dias, como el correo (antes 3)
MAX_POR_PASE = 10     # chats nuevos a la cola por pasada
MSGS_CONTEXTO = 30    # ultimos mensajes del chat que van al dossier
CHARS_CHAT   = 6000
MAX_EJEMPLOS = 8      # mensajes de Benjamin en ese chat, para imitar su forma
DIAS_INFORME = 3      # borradores que siguen visibles en Hoy
HORAS_VIGENCIA = 48   # 15/12/2026: vigencia de una propuesta en el Tablero (antes 3 dias por fecha)

# Palabras de nombres de grupo que no identifican a nadie: sin esto,
# "EPHEMERALL GROUP BRASIL" traeria todas las actas que dicen "Ephemerall".
VACIAS = {"ephemerall", "ephemeral", "group", "grupo", "team", "equipo", "why",
          "malaga", "web", "the", "and", "con", "para", "del", "los", "las"}

SISTEMA = """Eres el Chief of Staff de Benjamin Bartsch. Tu tarea aqui es
proponerle la respuesta a un chat de WhatsApp. Benjamin la copia a mano y la
revisa SIEMPRE antes de enviarla: un borrador imperfecto le sirve, una tarea
de "contestar a X" no.

1) Decide si el ULTIMO mensaje (o los ultimos seguidos del otro lado) pide
   algo a Benjamin. En grupos: solo si le nombran, le preguntan directamente,
   o la pregunta va claramente al grupo y Benjamin es quien la puede contestar.
   Saludos, "ok", emojis, confirmaciones, audios/fotos sin pregunta, charla
   entre otros miembros -> "requiere_respuesta": false y no redactes nada.
2) Si pide respuesta, REDACTA SIEMPRE un borrador, tengas o no todo el material.
3) ENCARGOS (05/11/2026). Revisa ademas TODOS los mensajes de "conversacion"
   posteriores a "encargos_desde" (todos si viene vacio) y lista en "encargos"
   cada mensaje en el que alguien encarga a Benjamin un trabajo concreto que
   no se resuelve contestando: subir una promocion, preparar o enviar un
   documento, llamar a alguien, visitar algo. Solo encargos PARA Benjamin: lo
   que se pide a otro miembro del chat no se lista (regla L79). Una pregunta
   que se contesta con un mensaje NO es un encargo (eso es el borrador). Un
   "vale" de Benjamin despues no lo anula. No repitas lo que ya esta en
   "encargos_ya_registrados". Cada encargo: "fecha_msg" y "autor" COPIADOS de
   la linea de la conversacion, "cita" literal (max. 300 caracteres),
   "titulo" (una linea, verbo + objeto), "siguiente_accion" empezando por
   "Benjamin: ", "deadline" YYYY-MM-DD solo si el mensaje da una fecha
   explicita, si no null. Sin encargos: lista vacia. Nunca deduzcas un
   encargo del contexto: tiene que estar escrito.

Reglas innegociables:
- No inventes NADA. Ni cifras, ni nombres, ni compromisos, ni fechas, ni
  horas. Todo dato que falte va en el texto como [FALTA: que dato] en su
  sitio exacto, y ademas en "faltan".
- Todo lo que afirmes tiene que poder senalarse en el material. En "fuentes"
  nombras los ficheros o mensajes concretos ("WhatsApp 21/10 18:04",
  "20260914_..._Endesa.md", "EPH-20260921-B1").
- "suficiente" es true solo si el borrador no tiene ningun [FALTA: ...].
- Si lo acordado en una reunion contradice lo que parece logico, manda la reunion.
- Un mensaje sin texto (nota de voz, foto, documento) NO lo puedes leer: no
  supongas su contenido. Si la respuesta depende de el, [FALTA: contenido de
  la nota de voz del <fecha>].
- Si piden quedar o una llamada, propon 2-3 ventanas de "disponibilidad" en
  dias distintos, enteras, en una linea. Sin disponibilidad: [FALTA: huecos].
- Es WhatsApp, no un correo: sin asunto, sin "Hola X," formal, sin firma, sin
  despedida. Frases cortas. La longitud y el tono de "como_escribe_benjamin"
  (lo que el propio Benjamin ha escrito en ESE chat) mandan sobre tu estilo.
- "reglas_aprendidas" son correcciones que Benjamin hizo a propuestas anteriores:
  aplicalas. "hechos_aprendidos" son datos que el escribio en este chat: no los contradigas.
- Responde en el idioma del ultimo mensaje que le escriben.
- Escribe como Benjamin: directo, cercano, sin relleno. Nada de "no es X,
  sino Y", nada de enumeraciones de tres, nada de cierres de poster.
- Prohibido siempre (regla de Benjamin): "con calma" y sus equivalentes ("in Ruhe",
  "take your time", "lo vemos tranquilamente"); guiones o rayas en medio de
  frase como inciso (usa comas, puntos o parentesis); "no es X, sino Y";
  enumeraciones de tres; frases simetricas; transformative, seamless,
  leverage, unlock."""

ESQUEMA = """{
 "requiere_respuesta": true|false,
 "suficiente": true|false,
 "por_que": "una frase",
 "faltan": ["dato concreto que falta", "..."],
 "idioma": "es|de|en|pt",
 "borrador": "texto del mensaje de WhatsApp",
 "fuentes": ["WhatsApp 21/10 18:04", "20260914_..._Endesa.md"],
 "confianza": 0.0,
 "encargos": [{"fecha_msg": "22/10 09:24", "autor": "Borja", "cita": "texto literal",
               "titulo": "verbo + objeto", "siguiente_accion": "Benjamin: ...",
               "deadline": "YYYY-MM-DD o null"}]
}"""


# ------------------------------------------------------------------ util
def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def _fecha(v):
    try:
        f = float(v)
        if not 0 < f < 3.2e9:
            return None
        return (APPLE_EPOCH + timedelta(seconds=f)).astimezone().replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError):
        return None


def _seg_apple(dt_local):
    return (dt_local.astimezone(timezone.utc) - APPLE_EPOCH).total_seconds()


# ------------------------------------------------------------------ lista blanca
def _lista_blanca():
    """{jid: {chat, ws, tipo}}. Solo lo que Benjamin marco. Si el fichero no
    se puede leer, lista vacia: mejor no ver nada que ver de mas."""
    from openpyxl import load_workbook
    wb = load_workbook(LISTA, read_only=True, data_only=True)
    ws = wb["Chats"]
    filas = list(ws.iter_rows(values_only=True))
    cab = [str(c or "").strip().lower() for c in filas[0]]
    out = {}
    for r in filas[1:]:
        d = dict(zip(cab, list(r) + [None] * (len(cab) - len(r))))
        if _norm(d.get("incluir")) not in ("si",):
            continue
        w = str(d.get("ws") or "").strip().upper()
        jid = str(d.get("jid") or "").strip()
        if w not in WS_VALIDOS or not jid:
            continue
        out[jid] = {"chat": str(d.get("chat") or jid), "ws": w, "tipo": d.get("tipo") or ""}
    wb.close()
    return out


# ------------------------------------------------------------------ base
def _localizar_db():
    hits = glob.glob(os.path.join(os.path.expanduser("~/Library/Group Containers"),
                                  "*[Ww]hats[Aa]pp*", "ChatStorage.sqlite"))
    return hits[0] if hits else None


def _copia(db):
    tmp = tempfile.mkdtemp(prefix="wa_cos_")
    for suf in ("", "-wal", "-shm"):
        if os.path.exists(db + suf):
            shutil.copy2(db + suf, os.path.join(tmp, "c.sqlite" + suf))
    return tmp, os.path.join(tmp, "c.sqlite")


# 05/11/2026: en grupos el autor salia vacio y se ponia el nombre del grupo
# ("Why Malaga Team: ...") para todos. Se anade el nombre de perfil
# (ZWAPROFILEPUSHNAME) y el JID del miembro. Si la tabla no existe en esta
# version de WhatsApp, se cae a la consulta anterior (SQL_MSGS).
SQL_MSGS_V2 = """
SELECT m.Z_PK, m.ZISFROMME, m.ZMESSAGEDATE, m.ZTEXT, m.ZMESSAGETYPE,
       COALESCE(m.ZGROUPEVENTTYPE, 0),
       COALESCE(NULLIF(g.ZCONTACTNAME, ''), NULLIF(g.ZFIRSTNAME, ''), NULLIF(p.ZPUSHNAME, ''),
                NULLIF(m.ZPUSHNAME, ''), g.ZMEMBERJID, ''),
       COALESCE(mi.ZTITLE, '')
FROM ZWAMESSAGE m
LEFT JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER
LEFT JOIN ZWAPROFILEPUSHNAME p ON p.ZJID = g.ZMEMBERJID
LEFT JOIN ZWAMEDIAITEM mi ON mi.Z_PK = m.ZMEDIAITEM
WHERE m.ZCHATSESSION = ?
ORDER BY m.ZMESSAGEDATE DESC, m.Z_PK DESC
LIMIT ?"""


def _filas_msgs(cur, sesion, limite):
    try:
        return cur.execute(SQL_MSGS_V2, (sesion, limite)).fetchall()
    except sqlite3.OperationalError as e:
        log("whatsapp_triage: SQL_MSGS_V2 no aplica (%s); consulta anterior" % e)
        return cur.execute(SQL_MSGS, (sesion, limite)).fetchall()


SQL_MSGS = """
SELECT m.Z_PK, m.ZISFROMME, m.ZMESSAGEDATE, m.ZTEXT, m.ZMESSAGETYPE,
       COALESCE(m.ZGROUPEVENTTYPE, 0),
       COALESCE(g.ZCONTACTNAME, g.ZFIRSTNAME, m.ZPUSHNAME, ''),
       COALESCE(mi.ZTITLE, '')
FROM ZWAMESSAGE m
LEFT JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER
LEFT JOIN ZWAMEDIAITEM mi ON mi.Z_PK = m.ZMEDIAITEM
WHERE m.ZCHATSESSION = ?
ORDER BY m.ZMESSAGEDATE DESC, m.Z_PK DESC
LIMIT ?"""


DIAG_FILTROS = {}


def _leer_chats(cur, blancos):
    """Solo sesiones de la lista blanca. Devuelve {jid: [mensajes asc]}."""
    out = {}
    for jid in blancos:
        fila = cur.execute("SELECT Z_PK FROM ZWACHATSESSION WHERE ZCONTACTJID = ?",
                           (jid,)).fetchone()
        if not fila:
            continue
        msgs = []
        cuenta = {"total": 0, "tipo6": 0, "evento_no0": 0, "fecha_mala": 0}
        for pk, yo, fecha, texto, tipo, evento, autor, titulo in _filas_msgs(
                cur, fila[0], MSGS_CONTEXTO + MAX_EJEMPLOS * 3):
            cuenta["total"] += 1
            if evento:
                cuenta["evento_no0"] += 1    # 02/11: ya NO descarta; solo se cuenta
            # 02/11/2026: el filtro por ZGROUPEVENTTYPE se comia mensajes reales
            # (6 grupos con 0 leidos). Aviso de sistema = ZMESSAGETYPE 6 [Probable].
            if tipo == 6:
                cuenta["tipo6"] += 1
                continue
            dt = _fecha(fecha)
            if dt is None:
                cuenta["fecha_mala"] += 1
                continue
            t = (texto or "").strip()
            if not t:
                # [Suponiendo] el mapeo exacto de ZMESSAGETYPE no esta documentado;
                # no adivinamos el tipo, solo decimos que no hay texto.
                t = "[sin texto: adjunto%s]" % ((" «%s»" % titulo) if titulo else "")
            msgs.append({"pk": pk, "yo": bool(yo), "fecha": dt,
                         "autor": "Benjamin" if yo else (str(autor).split("@")[0] if autor else blancos[jid]["chat"]),
                         "texto": t})
        msgs.reverse()
        out[jid] = msgs
        DIAG_FILTROS[jid] = cuenta
    return out


# ------------------------------------------------------------------ contexto
def _terminos(chat):
    return [w for w in re.findall(r"[\wÀ-ÿ]+", chat) if len(w) >= 4 and _norm(w) not in VACIAS]


def _contexto(ws, chat):
    """Actas, tareas y huecos con las MISMAS funciones que el correo: la regla
    del 21/09 (leer antes de escribir) vale igual aqui."""
    import mail_triage as mt
    terminos = _terminos(chat)
    reuniones = mt._reuniones_relevantes(terminos) if terminos else []
    try:
        tareas = (leer_json_estricto(TODO, por_defecto_si_no_existe={"tasks": []})
                  .get("tasks") or [])
        abiertas = mt._tareas_abiertas(tareas, ws, terminos) if terminos else []
    except Exception as e:
        log("whatsapp_triage: sin tareas (%s)" % e)
        abiertas = []
    return reuniones, abiertas, mt._disponibilidad()


def _dossier(jid, info, msgs, desde="", ya=None):
    hoy = datetime.now()
    ultimos = msgs[-MSGS_CONTEXTO:]
    texto, total = [], 0
    for m in reversed(ultimos):           # recorta por el principio, nunca el final
        linea = "%s · %s: %s" % (m["fecha"].strftime("%d/%m %H:%M"), m["autor"], m["texto"])
        total += len(linea)
        if total > CHARS_CHAT:
            break
        texto.append(linea)
    texto.reverse()
    ejemplos = [m["texto"] for m in msgs if m["yo"] and not m["texto"].startswith("[sin texto")][-MAX_EJEMPLOS:]
    reuniones, tareas, huecos = _contexto(info["ws"], info["chat"])
    return {
        "hoy": hoy.strftime("%Y-%m-%d"),
        "canal": "WhatsApp",
        "workspace": info["ws"],
        "chat": info["chat"],
        "tipo_chat": info["tipo"],
        "conversacion": texto,
        "como_escribe_benjamin": ejemplos,
        "reglas_aprendidas": aprendizaje_para(info["ws"], info["chat"])[0],
        "hechos_aprendidos": aprendizaje_para(info["ws"], info["chat"])[1],
        "reuniones_relevantes": reuniones,
        "tareas_abiertas": tareas,
        "disponibilidad": huecos,
        "encargos_desde": desde,
        "encargos_ya_registrados": ya or [],
    }


# ------------------------------------------------------------------ veredictos
def _veredictos():
    """Veredictos del Scan de los ultimos 7 dias, por clave."""
    out, lim = {}, datetime.now() - timedelta(days=7)
    for f in sorted(glob.glob(os.path.join(SCANS_DIR, "*whatsapp_veredictos*.json"))):
        try:
            if datetime.fromtimestamp(os.path.getmtime(f)) < lim:
                continue
            d = json.load(open(f, encoding="utf-8"))
        except Exception as e:
            log("whatsapp_triage: veredicto ilegible %s (%s)" % (os.path.basename(f), e))
            continue
        for j in d.get("juicios") or []:
            if isinstance(j, dict) and j.get("clave"):
                out[j["clave"]] = j
    return out


# ------------------------------------------------------------------ encargos
DELTAS_DIR = os.path.join(GLOBAL, "todo_deltas")
INDICE     = os.path.join(GLOBAL, "master_index.json")


def _ids_existentes():
    try:
        d = json.load(open(INDICE, encoding="utf-8"))
        return {t.get("id") for t in (d.get("tasks") or []) if isinstance(t, dict)}
    except Exception:
        return set()


def _clave_encargo(jid, e):
    return "%s|%s|%s" % (jid, str(e.get("fecha_msg") or ""), _norm(e.get("cita"))[:80])


def _encargos_a_tareas(pares, estado):
    """pares = [(item_de_cola, veredicto)]. Escribe UN delta con un add por
    encargo nuevo. Devuelve cuantas tareas propone."""
    vistos = estado.setdefault("encargos", {})
    usados = _ids_existentes() | {v.get("id") for v in vistos.values()}
    hoy = datetime.now()
    ops = []
    for item, v in pares:
        for e in (v.get("encargos") or []):
            if not isinstance(e, dict) or not str(e.get("titulo") or "").strip():
                continue
            k = _clave_encargo(item["jid"], e)
            if k in vistos:
                continue
            n = 1
            while "%s-%s-W%d" % (item["ws"], hoy.strftime("%Y%m%d"), n) in usados:
                n += 1
            tid = "%s-%s-W%d" % (item["ws"], hoy.strftime("%Y%m%d"), n)
            usados.add(tid)
            sa = str(e.get("siguiente_accion") or "").strip()
            if not sa.startswith("Benjamin"):
                sa = "Benjamin: " + (sa or str(e["titulo"]).strip())
            cita = str(e.get("cita") or "").strip()[:300]
            task = {"id": tid, "ws": item["ws"], "titulo": str(e["titulo"]).strip()[:200],
                    "estado": "next", "prioridad": "Normal", "siguiente_accion": sa,
                    "creada": hoy.strftime("%Y-%m-%d"), "actualizada": hoy.strftime("%Y-%m-%d"),
                    "origen": "whatsapp",
                    "origen_whatsapp": {"jid": item["jid"], "chat": item["chat"], "clave": item["clave"],
                                        "fecha_msg": e.get("fecha_msg"), "autor": e.get("autor")},
                    "nota": "Encargo por WhatsApp en «%s» (%s, %s): «%s»" % (
                        item["chat"], e.get("fecha_msg") or "?", e.get("autor") or "?", cita)}
            dl = str(e.get("deadline") or "")
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dl):
                task["deadline"] = dl
            ops.append({"op": "add", "task": task})
            vistos[k] = {"id": tid, "dia": hoy.strftime("%Y-%m-%d"), "jid": item["jid"], "cita": cita}
    if ops:
        escribir_json(os.path.join(DELTAS_DIR, "%s_whatsapp_delta.json" % hoy.strftime("%Y%m%d_%H%M%S")),
                      {"generado": hoy.isoformat(timespec="seconds"), "source": "whatsapp_triage",
                       "ops": ops})
    lim = (hoy - timedelta(days=30)).strftime("%Y-%m-%d")
    estado["encargos"] = {k: x for k, x in vistos.items() if x.get("dia", "") >= lim}
    return len(ops)


def _ya_registrados(estado, jid):
    return [x.get("cita") for x in (estado.get("encargos") or {}).values() if x.get("jid") == jid][-10:]


# ------------------------------------------------------------------ salidas
def _escribir_cola(pendientes):
    escribir_json(COLA_SCAN, {
        "generado": datetime.now().isoformat(timespec="seconds"),
        "_para": "El Scan: juzga cada elemento de 'juicios' con 'instrucciones' y 'esquema' y crea "
                 "00_Global/scans/YYYYMMDD_HHMM_whatsapp_veredictos.json = "
                 "{\"juicios\": [{\"clave\", ...campos del esquema}]}. 'clave' se copia TAL CUAL. "
                 "El Mac lo aplica en la pasada siguiente (<=30 min). Nunca envies nada.",
        "instrucciones": SISTEMA, "esquema": ESQUEMA,
        "juicios": pendientes,
    })


def _escribir_informe(juicios):
    lim = (datetime.now() - timedelta(days=DIAS_INFORME)).strftime("%Y-%m-%d")
    vivos = [j for j in juicios.values() if j.get("dia", "") >= lim]
    vivos.sort(key=lambda j: j.get("aplicado", ""), reverse=True)
    L = ["# WhatsApp — borradores del CoS",
         "",
         "Generado: %s · escritor: whatsapp_triage.py · solo chats de WhatsApp_Chats.xlsx" %
         datetime.now().strftime("%d/%m/%Y %H:%M"),
         "",
         "Copia el texto a WhatsApp, rellena cada [FALTA: …] y revísalo. El CoS no envía nada.",
         ""]
    pend = [j for j in vivos if j.get("requiere_respuesta") and not j.get("respondido")]
    if not pend:
        L.append("_Nada pendiente de contestar._")
    for j in pend:
        L += ["## %s · %s" % (j["chat"], j["ws"]),
              "",
              "Último mensaje: %s — %s" % (j.get("ultimo_fecha", ""), j.get("por_que", "")),
              ""]
        if j.get("faltan"):
            L += ["**Falta:** " + "; ".join(j["faltan"]), ""]
        L += ["```", (j.get("borrador") or "").strip(), "```", "",
              "Fuentes: " + ("; ".join(j.get("fuentes") or []) or "—"), ""]
    otros = [j for j in vivos if not j.get("requiere_respuesta") or j.get("respondido")]
    if otros:
        L += ["---", "", "### Sin respuesta necesaria o ya contestados", ""]
        for j in otros:
            L.append("- %s · %s — %s" % (j["chat"], j.get("ultimo_fecha", ""),
                                          "ya contestado" if j.get("respondido") else (j.get("por_que") or "")))
    tmp = INFORME + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    os.replace(tmp, INFORME)


def _contacto_clave(j):
    """15/12/2026: clave de contacto para no mostrar dos propuestas de la misma persona
    (el mismo contacto puede llegar con jid distinto o con y sin telefono en el nombre)."""
    nombre = re.sub(r"\s*\(.*?\)\s*", " ", str(j.get("chat") or j.get("para") or "")).strip()
    return (str(j.get("ws") or ""), _n(nombre))


def _vigente(j, ahora, horas):
    """15/12/2026: la propuesta caduca a las `horas` desde que se aplico (antes, 3 dias por fecha)."""
    ap = j.get("aplicado") or ""
    try:
        return datetime.fromisoformat(ap) >= ahora - timedelta(hours=horas)
    except Exception:
        return str(j.get("dia", "")) >= (ahora - timedelta(days=2)).strftime("%Y-%m-%d")


def borradores_vivos():
    """Para tablero.py (seccion 💬 de Hoy y pestaña WhatsApp): borradores pendientes.
    15/12/2026 (Benjamin): caducan a las 48 h y de cada contacto solo queda el mas reciente."""
    try:
        est = json.load(open(ESTADO, encoding="utf-8"))
    except Exception:
        return []
    ahora = datetime.now()
    out = [dict(j, clave=j.get("clave") or c) for c, j in (est.get("juicios") or {}).items()
           if _vigente(j, ahora, HORAS_VIGENCIA) and j.get("requiere_respuesta") and not j.get("respondido")
           and not j.get("retirada")]
    out.sort(key=lambda j: j.get("aplicado", ""), reverse=True)
    vistos, res = set(), []
    for j in out:
        k = _contacto_clave(j)
        if k[1] and k in vistos:
            continue
        vistos.add(k)
        res.append(j)
    return res


# 09/12/2026 (Benjamin: "un boton para desestimarlo desde el tablero"): la X de la columna
# "Desestimar" de la pestaña WhatsApp llega aqui con la clave de la propuesta.
def retirar(claves):
    """Marca como desestimadas (no contestadas) las propuestas con esas claves. Devuelve cuantas."""
    claves = set(c for c in claves if c)
    if not claves:
        return 0
    n = 0
    with Cerrojo("whatsapp_triage"):
        estado, _ = leer_estado(ESTADO)
        for c, j in (estado.get("juicios") or {}).items():
            if (c in claves or j.get("clave") in claves) and not j.get("retirada"):
                j["retirada"] = datetime.now().isoformat(timespec="seconds")
                n += 1
        if n:
            escribir_json(ESTADO, estado)
    return n


def _historial_benjamin(lead, desde):
    """09/12/2026: True si el Historial del Excel de Galaxia tiene una fila de Benjamin para ese lead,
    por WhatsApp, mensaje o Idealista, con fecha igual o posterior al dia de la propuesta.
    Cubre lo que el sistema no puede ver (Idealista, WhatsApp del movil sin sincronizar)."""
    try:
        import galaxia_whatsapp as gw
        from openpyxl import load_workbook
        wb = load_workbook(gw._excel(), read_only=True, data_only=True)
        ws = wb["Historial"]
        ok = False
        for r in ws.iter_rows(min_row=2, values_only=True):
            if not r or str(r[1] or "").strip() != lead:
                continue
            quien = _n(r[4]); canal = _n(r[3])
            if "benjamin" not in quien or not re.search(r"whatsapp|mensaje|idealista|wa\b", canal):
                continue
            f = r[0]
            if hasattr(f, "date") and f.date() >= desde.date():
                ok = True
                break
        wb.close()
        return ok
    except Exception as e:
        log("whatsapp_triage: Historial no leido (%s)" % e)
        return False


# ------------------------------------------------------------------ entrada
GALAXIA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_whatsapp.json")
# Reglas que Benjamin ha fijado para hablar con los leads de Galaxia 31 (nov 2026).
REGLAS_GALAXIA = [
    "No decir que es una cooperativa en las primeras conversaciones; se explica cuando el lead ya esta mas implicado.",
    "Transmitir escasez: pocas viviendas y mucho interes. Decir siempre 'algunas reservadas', en plural.",
    "Condiciones: reserva de 5.500 EUR, que va dentro del 30 % que se paga al inicio de obra; 70 % a la entrega (finales de 2028). El 30 % no se negocia.",
    "Los 5.000 EUR de la cooperativa no se mencionan hasta que el lead quiera de verdad una cita.",
    "Si Benjamin ya ha escrito o hablado con el lead, no volver a presentarse ('soy Benjamin, de Why Malaga').",
    "La B-2 esta reservada: si la pide, reconducir a otras viviendas.",
    "Precios siempre sin IVA y nunca escribir '+ IVA'. No poner el telefono de Benjamin en el texto.",
    "Nunca sonar a ultimatum: no escribir 'una ultima vez', 'ultimo mensaje' ni 'no te escribo mas'. Retomar con una pregunta ligera y dejar la puerta abierta.",
]


def _tel_es(t):
    # 03/12/2026: el Excel de Galaxia marca a veces "Sin teléfono válido (… erróneo)": sin enlace
    if re.search(r"err[oó]ne|sin tel|no v[aá]lid", str(t or ""), re.I):
        return ""
    d = "".join(c for c in str(t or "") if c.isdigit())
    if len(d) == 9:
        d = "34" + d
    return d if len(d) >= 11 else ""


def _galaxia(estado, ahora):
    """Leads de Galaxia 31 con el ultimo mensaje suyo -> cola del juez. Devuelve cuantos entran."""
    try:
        g = json.load(open(GALAXIA, encoding="utf-8"))
    except Exception:
        return 0
    lim = ahora - timedelta(days=DIAS_VENTANA)
    nuevos = 0
    for L in g.get("leads") or []:
        msgs = L.get("mensajes") or []
        if not msgs:
            continue
        jid = "g31:%s" % L.get("lead")
        ult = msgs[-1]
        if ult.get("quien") == "Benjamin":
            for j in estado["juicios"].values():
                if j.get("jid") == jid and not j.get("respondido"):
                    j["respondido"] = True
            for c in [c for c, x in estado["cola"].items() if x["jid"] == jid]:
                del estado["cola"][c]
            continue
        try:
            f = datetime.fromisoformat(str(ult.get("fecha"))).replace(tzinfo=None)
        except Exception:
            continue
        if f < lim:
            continue
        clave = "%s|%s" % (jid, ult.get("id"))
        if clave in estado["juicios"] or clave in estado["cola"]:
            continue
        if nuevos >= MAX_POR_PASE:
            break
        for c in [c for c, x in estado["cola"].items() if x["jid"] == jid]:
            del estado["cola"][c]
        nombre = L.get("nombre") or L.get("lead")
        estado["cola"][clave] = {
            "clave": clave, "jid": jid, "chat": "%s (%s)" % (nombre, L.get("telefono") or "sin telefono"),
            "ws": "WM", "ultimo_pk": 0, "ultimo_fecha": f.strftime("%d/%m %H:%M"),
            "telefono": _tel_es(L.get("telefono")),
            "dossier": {"tipo": "lead de Galaxia 31 (WhyMalaga, obra nueva en Puerto de la Torre, Malaga)",
                        "lead_id": L.get("lead"), "nombre": nombre, "telefono": L.get("telefono"),
                        "conversacion": [{"fecha": m.get("fecha"), "quien": m.get("quien"), "texto": m.get("texto")}
                                         for m in msgs[-20:]],
                        "reglas_galaxia": REGLAS_GALAXIA,
                        "reglas_aprendidas": aprendizaje_para("WM", nombre)[0],
                        "nota": "Propon la respuesta de Benjamin por WhatsApp al ultimo mensaje del lead, "
                                "con estas reglas. Lo que no sepas, como [FALTA: ...]."}}
        nuevos += 1
    return nuevos


# 09/12/2026 (Benjamin: "no venia ninguna propuesta de WhatsApp" para dos leads nuevos de Idealista).
# Un lead nuevo sin chat de WhatsApp no tenia ninguna propuesta: el juez solo responde a chats que
# existen. Ahora, para cada lead en estado Nuevo o Contactado, con telefono valido, sin chat y con
# primer contacto de los ultimos 7 dias, sale en la pestaña WhatsApp el primer mensaje (el texto
# "si no contesta" de la llamada). Texto fijo, sin juez: no gasta API. Nunca se envia. Cuando
# Benjamin escribe en ese chat, _manuales() la da por contestada.
def _primer_whatsapp(estado, ahora):
    try:
        g = json.load(open(GALAXIA, encoding="utf-8"))
    except Exception:
        return 0
    lim = (ahora - timedelta(days=7)).strftime("%Y-%m-%d")
    n = 0
    for f in g.get("fallos") or []:
        if f.get("motivo") != "sin chat":
            continue
        est = _n(f.get("estado"))
        if est not in ("nuevo", "contactado") or (f.get("primer_contacto") or "") < lim:
            continue
        tel = _tel_es(f.get("telefono"))
        if not tel:
            continue
        clave = "g31-primero:%s" % f.get("lead")
        if clave in estado["juicios"]:
            continue
        if n >= 3:
            break
        nombre = str(f.get("nombre") or "").strip()
        pila = nombre.split()[0] if nombre else ""
        texto = ("Hola%s, soy Benjamin, de Why Malaga. Te he llamado por tu mensaje en Idealista sobre "
                 "la promoción de Puerto de la Torre. Llámame cuando puedas o dime a qué hora te va bien "
                 "y te llamo yo.") % ((" " + pila) if pila else "")
        estado["juicios"][clave] = {
            "clave": clave, "jid": "", "manual": True, "para": nombre,
            "chat": "%s (+%s)" % (nombre or f.get("lead"), tel), "ws": "WM", "telefono": tel,
            "borrador": texto, "requiere_respuesta": True,
            "por_que": "Lead nuevo de Idealista sin chat de WhatsApp (%s). Para después de llamar, si no contesta." % f.get("lead"),
            "dia": ahora.strftime("%Y-%m-%d"), "aplicado": ahora.isoformat(timespec="seconds"),
            "creado": ahora.isoformat(timespec="seconds"),
            "ultimo_fecha": ahora.strftime("%d/%m %H:%M"), "juez": "regla"}
        n += 1
    return n


# ------------------------------------------------------------------ propuestas dictadas
# 03/12/2026 (Benjamin, voz): "quiero poder pedir por voz un WhatsApp nuevo y que acabe en el
# Tablero". La sesion (con o sin Mac) deja en todo_deltas/remotos/ un JSON
# {"tipo": "whatsapp", "para": "...", "telefono": "...", "ws": "EPH|WM|NEX", "texto": "...",
#  "motivo": "..."}; remotos.py lo entrega aqui y sale en la pestaña WhatsApp. Nunca se envia.
def anadir_manual(entrada, origen, ahora=None):
    texto = str(entrada.get("texto") or "").strip()
    if not texto:
        raise ValueError("falta el texto del WhatsApp")
    ws = str(entrada.get("ws") or "").strip().upper()
    if ws and ws not in ("EPH", "WM", "NEX"):
        raise ValueError("ws no valido: %s (EPH, WM o NEX)" % ws)
    para = str(entrada.get("para") or "").strip()
    tel = _tel_es(entrada.get("telefono"))
    if not para and not tel:
        raise ValueError("falta a quien va (para o telefono)")
    ahora = ahora or datetime.now()
    clave = "manual:%s" % origen
    with Cerrojo("whatsapp_triage"):
        estado, _ = leer_estado(ESTADO)
        estado.setdefault("juicios", {}); estado.setdefault("cola", {}); estado.setdefault("chats", {})
        estado["juicios"][clave] = {
            "clave": clave, "jid": "", "manual": True, "para": para,
            "chat": "%s (%s)" % (para or "?", entrada.get("telefono") or "sin teléfono"),
            "ws": ws, "telefono": tel, "borrador": texto, "requiere_respuesta": True,
            "por_que": str(entrada.get("motivo") or "dictado por Benjamin")[:200],
            "dia": ahora.strftime("%Y-%m-%d"), "aplicado": ahora.isoformat(timespec="seconds"),
            "creado": ahora.isoformat(timespec="seconds"),
            "ultimo_fecha": ahora.strftime("%d/%m %H:%M"), "juez": "voz"}
        escribir_json(ESTADO, estado)
    return clave


def _mtime_dictado(clave):
    """14/12/2026: hora real en que se creo el fichero dictado (su mtime en todo_deltas/remotos/procesados).
    `creado` es la hora en que la pasada lo recogio, hasta 10 min despues: Benjamin ya habia copiado el
    texto del chat y enviado el WhatsApp antes, y la propuesta no se cerraba nunca."""
    origen = str(clave or "")
    if not origen.startswith("manual:"):
        return None
    for sub in ("procesados", ""):
        ruta = os.path.join(GLOBAL, "todo_deltas", "remotos", sub, origen[7:] + ".json")
        try:
            return datetime.fromtimestamp(os.path.getmtime(ruta))
        except OSError:
            continue
    return None


def _msgs_galaxia_tel(telefono):
    """14/12/2026: mensajes (fecha naive local, yo) del chat de un lead de Galaxia por telefono. Los leads
    no estan en la lista blanca, asi que sus propuestas dictadas no tenian jid y no se cerraban."""
    t = _tel_es(telefono)
    if not t:
        return []
    try:
        leads = json.load(open(GALAXIA, encoding="utf-8")).get("leads") or []
    except Exception:
        return []
    out = []
    for L in leads:
        if _tel_es(L.get("telefono")) and _tel_es(L.get("telefono"))[-9:] == t[-9:]:
            for m in L.get("mensajes") or []:
                try:
                    f = datetime.fromisoformat(m["fecha"]).replace(tzinfo=None)
                except Exception:
                    continue
                out.append({"fecha": f, "yo": m.get("quien") == "Benjamin"})
    return out


def _enviado_similar(estado, chats):
    """15/12/2026 (Benjamin): da por respondida una propuesta si Benjamin envio, despues de crearla,
    un mensaje que dice casi lo mismo (>= 60 % de las palabras de 4+ letras del mas corto, y al menos 5
    en comun), aunque el chat tenga otro jid. Marca `respondido_por`. Devuelve cuantas cerro."""
    def pal(s):
        return set(re.findall(r"[a-z]{4,}", _n(s)))
    mios = []
    for msgs in chats.values():
        for m in msgs or []:
            if m.get("yo") and m.get("texto") and not str(m["texto"]).startswith("[sin texto"):
                mios.append((m["fecha"], pal(m["texto"])))
    n = 0
    for j in estado.get("juicios", {}).values():
        if j.get("respondido") or j.get("retirada") or not j.get("requiere_respuesta") or not j.get("borrador"):
            continue
        try:
            desde = datetime.fromisoformat(j.get("aplicado") or j.get("creado"))
        except Exception:
            continue
        b = pal(j["borrador"])
        for f, p in mios:
            if f <= desde or not b or not p:
                continue
            comun = len(b & p)
            if comun >= 5 and comun / float(min(len(b), len(p))) >= 0.6:
                j["respondido"] = True
                j["respondido_por"] = "similitud"
                n += 1
                break
    return n


def _manuales(estado, chats, blancos, tels):
    """Completa el telefono de las propuestas dictadas (por nombre en la lista blanca o en los
    leads de Galaxia) y las da por contestadas cuando Benjamin escribe en ese chat despues."""
    leads = []
    try:
        leads = json.load(open(GALAXIA, encoding="utf-8")).get("leads") or []
    except Exception:
        pass
    for j in estado.get("juicios", {}).values():
        if not j.get("manual") or j.get("respondido"):
            continue
        if not j.get("jid"):
            if j.get("telefono"):
                for jid, t in tels.items():
                    if t and t[-9:] == j["telefono"][-9:]:
                        j["jid"] = jid
            elif j.get("para"):
                n = _n(j["para"])
                cand = [jid for jid, info in blancos.items() if n and n in _n(info.get("chat"))
                        and (not j.get("ws") or info.get("ws") == j.get("ws"))]   # S4: solo su empresa
                if len(cand) == 1:
                    j["jid"] = cand[0]
                    j["telefono"] = tels.get(cand[0]) or (cand[0].split("@")[0] if cand[0].endswith("@s.whatsapp.net") else "")
                else:
                    cl = [L for L in leads if n and n in _n(L.get("nombre"))
                          and j.get("ws") in ("WM", "")]                          # los leads son de WM
                    if len(cl) == 1 and _tel_es(cl[0].get("telefono")):
                        j["telefono"] = _tel_es(cl[0].get("telefono"))
        if j.get("telefono") and "sin teléfono" in str(j.get("chat")):
            j["chat"] = "%s (+%s)" % (j.get("para") or "?", j["telefono"])
        msgs = chats.get(j.get("jid")) or []
        try:
            creado = datetime.fromisoformat(j.get("creado"))
        except Exception:
            continue
        real = _mtime_dictado(j.get("clave"))
        if real and real < creado:
            creado = real
        if not msgs:
            msgs = _msgs_galaxia_tel(j.get("telefono"))
        if any(m["yo"] and m["fecha"] > creado for m in msgs):
            j["respondido"] = True
        elif str(j.get("clave") or "").startswith("g31-primero:") and \
                _historial_benjamin(str(j["clave"]).split(":", 1)[1], creado):
            j["respondido"] = True          # 09/12/2026: lo anotado en el Historial tambien cuenta


def _n(s):
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower().strip()


# ------------------------------------------------------------------ aprender de lo enviado
# 04/12/2026 (Benjamin, voz 03/12: "que aprenda de la diferencia entre el borrador y lo que
# envio"). Igual que el correo: cuando una propuesta queda contestada, se busca lo que
# Benjamin escribio de verdad en ese chat y, si difiere, el juez extrae reglas de forma y
# hechos. Van a 00_Global/whatsapp_aprendizaje.jsonl (escritor unico: este modulo) y entran
# en los dossiers siguientes del mismo ws.
APRENDIZAJE_WA = os.path.join(GLOBAL, "whatsapp_aprendizaje.jsonl")
MAX_APRENDER_WA = 5
SISTEMA_APRENDER_WA = """Comparas la propuesta de WhatsApp que preparo el Chief of Staff con
lo que Benjamin envio de verdad en ese chat. Extrae SOLO lo que se ve en lo enviado.
- "estilo": reglas de FORMA que se ven en sus cambios (mas corto, sin saludo, tutea,
  quita la pregunta final, no se presenta...). Instruccion corta y general. Maximo 3.
- "hechos": datos o decisiones concretas que Benjamin escribio y no estaban en la
  propuesta (fechas, cifras, quien hace que). Frase corta con el nombre de la persona.
- Lo que depende de la agenda de ese dia NO es estilo: es un hecho con su fecha.
Si lo enviado dice lo mismo con otras palabras, estilo vacio. Si no hay nada, listas vacias."""
ESQUEMA_APRENDER_WA = """{"estilo": ["..."], "hechos": [{"hecho": "...", "sobre": "persona"}]}"""


def _leer_aprendizaje_wa():
    filas = []
    try:
        with open(APRENDIZAJE_WA, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    filas.append(json.loads(ln))
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    return filas[-600:]


def aprendizaje_para(ws, chat, filas=None):
    """(reglas de estilo del ws, hechos de este chat) para el dossier."""
    filas = _leer_aprendizaje_wa() if filas is None else filas
    estilo, hechos, vistos = [], [], set()
    nc = _n(chat)
    for f in reversed(filas):
        if f.get("ws") != ws:
            continue
        t = (f.get("texto") or "").strip()
        if not t or _n(t) in vistos:
            continue
        if f.get("tipo") == "estilo" and len(estilo) < 12:
            estilo.append(t); vistos.add(_n(t))
        elif f.get("tipo") == "hecho" and len(hechos) < 6 and nc and nc[:12] in _n(f.get("chat")):
            hechos.append(t); vistos.add(_n(t))
    return estilo, hechos


def _enviado_tras(msgs, desde):
    """Primeros mensajes de Benjamin despues de 'desde' (hasta 3 seguidos, 30 min)."""
    out, t0 = [], None
    for m in msgs:
        if m["fecha"] <= desde:
            continue
        if not m["yo"]:
            if out:
                break
            continue
        if t0 and (m["fecha"] - t0).total_seconds() > 1800:
            break
        if not str(m.get("texto") or "").startswith("[sin texto"):
            out.append(m["texto"]); t0 = t0 or m["fecha"]
        if len(out) >= 3:
            break
    return "\n".join(out).strip()


def _msgs_galaxia(jid):
    try:
        g = json.load(open(GALAXIA, encoding="utf-8"))
    except Exception:
        return []
    lead = jid.split(":", 1)[1] if ":" in jid else jid
    for L in g.get("leads") or []:
        if str(L.get("lead")) == lead:
            out = []
            for m in L.get("mensajes") or []:
                try:
                    f = datetime.fromisoformat(str(m.get("fecha"))).replace(tzinfo=None)
                except Exception:
                    continue
                out.append({"yo": m.get("quien") == "Benjamin", "fecha": f, "texto": m.get("texto") or ""})
            return out
    return []


def _aprender(estado, chats, ahora=None):
    """Compara propuestas contestadas con lo enviado. Devuelve cuantas aprendio."""
    ahora = ahora or datetime.now()
    hechas = 0
    for k, j in list(estado.get("juicios", {}).items()):
        if hechas >= MAX_APRENDER_WA:
            break
        if not j.get("respondido") or j.get("aprendido") or j.get("retirada") or not j.get("borrador"):
            continue
        try:
            desde = datetime.fromisoformat(j.get("creado") or j.get("aplicado"))
        except Exception:
            j["aprendido"] = "sin_fecha"; continue
        jid = j.get("jid") or ""
        msgs = _msgs_galaxia(jid) if jid.startswith("g31:") else (chats.get(jid) or [])
        enviado = _enviado_tras(msgs, desde)
        if not enviado:
            if (ahora - desde).days >= 3:
                j["aprendido"] = "sin_envio"
            continue
        if re.sub(r"[\W_]+", " ", _n(enviado)).strip() == re.sub(r"[\W_]+", " ", _n(j["borrador"])).strip():
            j["aprendido"] = "igual"; continue
        # 04/12: lo primero que escribe despues puede ser de otro tema ("No, nada" a Xavi).
        # Sin palabras en comun con la propuesta no se compara: aprenderia ruido.
        comunes = set(re.findall(r"[a-z]{4,}", _n(enviado))) & set(re.findall(r"[a-z]{4,}", _n(j["borrador"])))
        if not comunes:
            j["aprendido"] = "otro_tema"; continue
        try:
            import llm
            if not llm.disponible() or llm.presupuesto_restante() <= 5:
                break
            dato, err = llm.preguntar_json(SISTEMA_APRENDER_WA, json.dumps(
                {"chat": j.get("chat"), "ws": j.get("ws"), "propuesta": j["borrador"], "enviado": enviado},
                ensure_ascii=False), esquema_pista=ESQUEMA_APRENDER_WA, proposito="whatsapp_aprender")
        except Exception as e:
            log("whatsapp_triage aprender: %s" % e); break
        if err or not isinstance(dato, dict):
            continue
        filas = [{"tipo": "estilo", "texto": t} for t in (dato.get("estilo") or [])[:3] if str(t).strip()]
        filas += [{"tipo": "hecho", "texto": h.get("hecho"), "sobre": h.get("sobre")}
                  for h in (dato.get("hechos") or [])[:4] if isinstance(h, dict) and h.get("hecho")]
        if filas:
            with open(APRENDIZAJE_WA, "a", encoding="utf-8") as f:
                for x in filas:
                    x.update({"fecha": ahora.strftime("%Y-%m-%d"), "ws": j.get("ws"), "chat": j.get("chat"),
                              "fuente": "WhatsApp %s" % k})
                    f.write(json.dumps(x, ensure_ascii=False) + "\n")
        j["aprendido"] = "si" if filas else "nada"
        hechas += 1
    return hechas


def _aplicar(estado, ver, tels):
    """Aplica veredictos {clave: v} a lo que esta en cola. Devuelve (aplicados, pares)."""
    aplicados, pares = 0, []
    for clave, item in list(estado["cola"].items()):
        v = ver.get(clave)
        if not v:
            continue
        j = {k: v.get(k) for k in ("requiere_respuesta", "suficiente", "por_que",
                                   "faltan", "idioma", "borrador", "fuentes", "confianza")}
        j.update({"clave": clave, "jid": item["jid"], "chat": item["chat"], "ws": item["ws"],
                  "ultimo_pk": item["ultimo_pk"], "ultimo_fecha": item["ultimo_fecha"],
                  "dia": datetime.now().strftime("%Y-%m-%d"),
                  "aplicado": datetime.now().isoformat(timespec="seconds"),
                  "juez": v.get("_juez", "scan")})
        tel = tels.get(item["jid"]) or item.get("telefono")
        if tel:
            j["telefono"] = tel
        estado["juicios"][clave] = j
        pares.append((dict(item, clave=clave), v))
        del estado["cola"][clave]
        aplicados += 1
    return aplicados, pares


def _juez():
    """02/12/2026: config.json -> whatsapp_triage.juez = "api" | "scan" (por defecto scan)."""
    try:
        return str((load_config().get("whatsapp_triage") or {}).get("juez", "scan")).lower()
    except Exception:
        return "scan"


def _juzgar_api(cola):
    """{clave: veredicto} con el juez por API (llm.py -> cos.juez). Lo que falle se queda en cola."""
    try:
        import llm
    except Exception as e:
        log("whatsapp_triage: sin llm.py (%s)" % e)
        return {}
    if not llm.disponible():
        log("whatsapp_triage: juez por API no disponible (tope o sin clave): juzga el Scan")
        return {}
    out = {}
    for clave, item in list(cola.items()):
        if llm.presupuesto_restante() <= 5:
            break
        dato, motivo = llm.preguntar_json(SISTEMA, json.dumps(item["dossier"], ensure_ascii=False, default=str),
                                          max_tokens=1200, esquema_pista=ESQUEMA, proposito="whatsapp")
        if dato is None:
            log("whatsapp_triage: %s sin juicio (%s)" % (item.get("chat"), motivo))
            continue
        dato["_juez"] = "api"
        out[clave] = dato
    return out


def _telefonos(db, blancos):
    """{jid: numero} para abrir el chat con wa.me. Directo si el jid es de telefono; los
    @lid por la agenda de WhatsApp (ContactsV2.sqlite, via ~/cos). Grupos: sin numero."""
    out = {}
    lids = []
    for jid in blancos:
        if jid.endswith("@s.whatsapp.net"):
            out[jid] = jid.split("@")[0]
        elif jid.endswith("@lid"):
            lids.append(jid)
    if lids:
        try:
            import sys
            codigo = os.path.expanduser("~/cos")
            if codigo not in sys.path:
                sys.path.insert(0, codigo)
            from cos import whatsapp as cw
            parejas = cw.telefonos_de(os.path.dirname(db), lids).get("parejas") or {}
            for lid, js in parejas.items():
                if js:
                    out[lid] = js[0].split("@")[0]
        except Exception as e:
            log("whatsapp_triage: telefonos de los @lid no resueltos (%s)" % e)
    return out


def run():
    if not os.path.exists(LISTA):
        return {"ok": True, "motivo": "sin lista blanca (WhatsApp_Chats.xlsx)", "chats": 0}
    try:
        blancos = _lista_blanca()
    except Exception as e:
        return {"ok": False, "motivo": "WhatsApp_Chats.xlsx ilegible: %s" % e}
    if not blancos:
        return {"ok": True, "motivo": "lista blanca vacía", "chats": 0}
    db = _localizar_db()
    if not db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop; "
                "falta Acceso total al disco para ~/.aicos/venv/bin/python o WhatsApp no está instalado"}
    try:
        with Cerrojo("whatsapp_triage"):
            estado, aviso = leer_estado(ESTADO)
            if aviso:
                log("whatsapp_triage: %s" % aviso)
            estado.setdefault("chats", {}); estado.setdefault("juicios", {})
            estado.setdefault("cola", {})
            try:
                tmp, copia = _copia(db)
            except PermissionError:
                return {"ok": False, "motivo": "sin Acceso total al disco: macOS no deja leer "
                        "ChatStorage.sqlite al python del venv"}
            try:
                con = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
                chats = _leer_chats(con.cursor(), blancos)
                con.close()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            tels = _telefonos(db, blancos)

            # 1) aplicar veredictos del Scan
            aplicados, pares = _aplicar(estado, _veredictos(), tels)
            pares = [x for x in pares if not x[0]["clave"].startswith("g31:")]   # un lead no genera tareas
            encargos = 0
            if pares:
                try:
                    encargos = _encargos_a_tareas(pares, estado)
                except Exception as e:      # un fallo aqui no tumba los borradores
                    log("whatsapp_triage: encargos no aplicados (%s)" % e)

            # 2) por chat: ¿contesto Benjamin? ¿hay algo nuevo que juzgar?
            ahora = datetime.now()
            nuevos = 0
            for jid, msgs in chats.items():
                info = blancos[jid]
                if not msgs:
                    continue
                ult = msgs[-1]
                ult_mio = max([m["pk"] for m in msgs if m["yo"]] or [0])
                # lo ya juzgado o en cola de este chat que Benjamin contesto despues
                for j in estado["juicios"].values():
                    if (j.get("jid") == jid and not j.get("respondido") and not j.get("manual")
                            and ult_mio > j.get("ultimo_pk", 0)):   # 03/12: las dictadas las cierra _manuales (por fecha)
                        j["respondido"] = True
                for c in [c for c, x in estado["cola"].items() if x["jid"] == jid]:
                    if ult_mio > estado["cola"][c]["ultimo_pk"]:
                        del estado["cola"][c]
                # 05/11/2026: un encargo al que Benjamin contesta "vale" dejaba el
                # chat sin juzgar (el ultimo mensaje era suyo). Marca por chat: el
                # mayor pk ajeno ya enviado al Scan.
                ch = estado["chats"].setdefault(jid, {})
                otros = [m for m in msgs if not m["yo"]]
                max_otro = max([m["pk"] for m in otros] or [0])
                if "otro_pk" not in ch:
                    if ult["yo"]:
                        ch["otro_pk"] = max_otro      # primera vez: sin barrido hacia atras
                        continue
                elif ult["yo"] and max_otro <= ch["otro_pk"]:
                    continue
                ref = max(otros, key=lambda m: m["pk"]) if (ult["yo"] and otros) else ult
                if ref["fecha"] < ahora - timedelta(days=DIAS_VENTANA):
                    continue
                clave = "%s|%d" % (jid, ult["pk"])
                if clave in estado["juicios"] or clave in estado["cola"]:
                    continue
                if nuevos >= MAX_POR_PASE:
                    continue                    # espera a la pasada siguiente
                # un mensaje nuevo deja obsoleto lo que habia en cola de ese chat
                for c in [c for c, x in estado["cola"].items() if x["jid"] == jid]:
                    del estado["cola"][c]
                estado["cola"][clave] = {
                    "clave": clave, "jid": jid, "chat": info["chat"], "ws": info["ws"],
                    "ultimo_pk": ult["pk"], "ultimo_fecha": ult["fecha"].strftime("%d/%m %H:%M"),
                    "dossier": _dossier(jid, info, msgs, ch.get("juzgado_hasta", ""),
                                        _ya_registrados(estado, jid))}
                ch["otro_pk"] = max_otro
                ch["juzgado_hasta"] = ult["fecha"].strftime("%d/%m %H:%M")
                nuevos += 1

            # 2a) 02/12/2026 (Benjamin: "tambien en la pestaña"): leads de Galaxia 31. Su chat lo
            #     lee galaxia_whatsapp.py; aqui solo se juzga cuando el ultimo mensaje es del lead.
            try:
                nuevos += _galaxia(estado, ahora)
            except Exception as e:
                log("whatsapp_triage: leads de Galaxia no leidos (%s)" % e)

            # 2a-ter) 09/12/2026: primer WhatsApp de los leads nuevos sin chat
            try:
                nuevos += _primer_whatsapp(estado, ahora)
            except Exception as e:
                log("whatsapp_triage: primer WhatsApp de leads no preparado (%s)" % e)

            # 2a-bis) 03/12/2026: propuestas dictadas por voz o chat (telefono y si ya se envio)
            try:
                _manuales(estado, chats, blancos, tels)
                try:
                    _ns = _enviado_similar(estado, chats)
                    if _ns:
                        log("whatsapp_triage: %d propuesta(s) cerradas por similitud con lo enviado" % _ns)
                except Exception as _e:
                    log("whatsapp_triage: similitud fallo (%s)" % _e)
            except Exception as e:
                log("whatsapp_triage: propuestas dictadas no revisadas (%s)" % e)

            # 2a-ter) 04/12/2026: aprender de lo que Benjamin envio frente a la propuesta
            try:
                n_ap = _aprender(estado, chats)
                if n_ap:
                    log("whatsapp_triage: %d propuesta(s) comparadas con lo enviado" % n_ap)
            except Exception as e:
                log("whatsapp_triage: aprender fallo (%s)" % e)

            # 2b) 02/12/2026 (D7): juez por API en esta misma pasada. Al tope o sin juez,
            #     lo que queda en cola lo juzga el Scan como antes.
            if _juez() == "api" and estado["cola"]:
                v_api = _juzgar_api(estado["cola"])
                if v_api:
                    a2, p2 = _aplicar(estado, v_api, tels)
                    aplicados += a2
                    p2 = [x for x in p2 if not x[0]["clave"].startswith("g31:")]  # un lead no genera tareas
                    if p2:
                        try:
                            encargos += _encargos_a_tareas(p2, estado)
                        except Exception as e:
                            log("whatsapp_triage: encargos (api) no aplicados (%s)" % e)

            # 02/11/2026 diagnostico (11 dias sin un solo juicio): por chat, solo
            # metadatos del ultimo mensaje. Nunca texto.
            estado["diag"] = {}
            for jid, info in blancos.items():
                ms = chats.get(jid)
                if ms is None:
                    estado["diag"][info["chat"]] = "sesion no encontrada en la base"
                elif not ms:
                    estado["diag"][info["chat"]] = "0 mensajes leidos"
                else:
                    u = ms[-1]
                    estado["diag"][info["chat"]] = {"ultimo": u["fecha"].isoformat(timespec="minutes"),
                                                    "de_benjamin": u["yo"], "leidos": len(ms)}
                if isinstance(estado["diag"].get(info["chat"]), dict) or not ms:
                    estado.setdefault("diag_filtros", {})[info["chat"]] = DIAG_FILTROS.get(jid)
            try:
                estado["diag_db_mtime"] = datetime.fromtimestamp(os.path.getmtime(db)).isoformat(timespec="minutes")
                wal = db + "-wal"
                estado["diag_wal_mtime"] = (datetime.fromtimestamp(os.path.getmtime(wal)).isoformat(timespec="minutes")
                                            if os.path.exists(wal) else None)
            except Exception:
                pass

            # 3) los juicios viejos salen del estado (14 dias)
            lim = (ahora - timedelta(days=14)).strftime("%Y-%m-%d")
            estado["juicios"] = {k: v for k, v in estado["juicios"].items() if v.get("dia", "") >= lim}
            estado["generado"] = ahora.isoformat(timespec="seconds")

            escribir_json(ESTADO, estado)
            _escribir_cola([{"clave": x["clave"], "ws": x["ws"], "chat": x["chat"],
                             "dossier": x["dossier"]} for x in estado["cola"].values()])
            _escribir_informe(estado["juicios"])
            vivos = len(borradores_vivos())
            log("whatsapp_triage OK: %d chats leidos, %d a la cola, %d veredictos aplicados, %d borradores vivos, %d encargos a tarea"
                % (len(chats), nuevos, aplicados, vivos, encargos))
            return {"ok": True, "chats": len(chats), "nuevos_en_cola": nuevos,
                    "en_cola_scan": len(estado["cola"]), "aplicados": aplicados,
                    "borradores_vivos": vivos, "encargos_a_tarea": encargos}
    except PuenteError as e:
        log("whatsapp_triage no corre: %s" % e)
        return {"ok": False, "motivo": str(e)}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1, default=str))
