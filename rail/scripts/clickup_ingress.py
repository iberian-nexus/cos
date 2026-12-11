#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_ingress.py — la direccion que faltaba: ClickUp -> Tablero. 20/09/2026.

EL CASO REAL: Xavier crea una tarea en ClickUp y se la asigna a Benjamin. Hasta
hoy el CoS no se enteraba. Si ademas esa tarea ya existia en el Tablero con otro
titulo, acababan viviendo dos veces, cada una con su estado, y ninguna de las dos
verdadera.

QUE HACE, EN ORDEN:
  1. Pregunta a ClickUp por las tareas del workspace EPH asignadas a Benjamin y
     modificadas desde la ultima pasada. Nada mas: ni otros workspaces, ni tareas
     de otros.
  2. Las que ya estan enlazadas en el Tablero se sellan y se dejan en paz.
  3. Para las demas arma una lista corta de candidatas del Tablero (prefiltro
     barato por solape de palabras) y le pide al modelo UNA decision:
     vincular / nueva / ignorar, con su confianza.
  4. Por encima del umbral se aplica. Por debajo, o sin modelo disponible, se
     deja el caso escrito en clickup_ingress/revisar/. Nunca se adivina.

POR QUE UN MODELO Y NO UNA FUNCION DE PARECIDO (medido, no opinado):
  El 20/09/2026 compare las 233 tareas del Tablero con las 7.542 de ClickUp.
  Mejor parecido de todas: 0,66 — y era un falso positivo. A umbral 0,80 el
  emparejamiento por cadenas enlazaba CERO tareas; bajandolo aparecia
  'Charge Safe' -> 'Casa Padel'. El parecido de letras no es parecido de
  significado, y aqui el error no es silencioso a medias: escribe en el tablero
  que ve Xavier.

DECISIONES DE BENJAMIN (20/09/2026), aqui como codigo y no como prompt:
  · En conflicto manda ClickUp  -> lo aplica clickup_sync.py.
  · Las tareas nuevas de ClickUp entran automaticamente en el Tablero, PERO
    solo despues del abgleich: si ya existe la tarea, se enlaza y no se duplica.

LO QUE CAMBIO EN v2, TRAS LA REVISION ADVERSARIAL DEL 20/09 POR LA TARDE:
  a) Leer master_todo.json con `except: return {}` podia dejar `tareas=[]`, y
     entonces este script REESCRIBIA el fichero con las tareas que acababa de
     inventar. 234 tareas perdidas devolviendo ok:true. Ahora se lee estricto y
     se guarda con guardas (nunca menos tareas de las que hay en disco).
  b) MAX_POR_PASE recortaba a 25 y luego el sello avanzaba la marca de agua por
     encima de TODAS las consultadas: las descartadas no volvian nunca. Ahora la
     marca solo avanza hasta lo realmente procesado.
  c) La comprobacion de workspace de _altas era un no-op (GET /list no devuelve
     team_id), asi que una lista mal configurada creaba tareas FUERA del
     workspace permitido. Ahora se comprueba contra los espacios reales.
  d) _altas creaba la tarjeta SIN asignar a nadie, asi que la consulta de este
     mismo modulo (assignees[]=Benjamin) no podia verla nunca: el abgleich no
     aplicaba a lo que el propio script creaba, y un corte entre el alta y el
     guardado duplicaba la tarjeta en cada pasada.
  e) Un 429 o un timeout del modelo se sellaba como "revisar" definitivo y esa
     tarjeta salia del circuito para siempre.
  f) La confianza no se validaba: un modelo que responda 85 en vez de 0.85
     pasaba cualquier umbral.
"""
import json, os, re, unicodedata, datetime, urllib.request, urllib.error

import llm
from puente_util import (Cerrojo, PuenteError, leer_json_estricto, leer_estado,
                         escribir_json, guardar_todo, clickup_ids_duplicados,
                         es_transitorio, no_es_tarea)

AICOS_ROOT = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

GLOBAL   = os.path.join(AICOS_ROOT, "00_Global")
TODO     = os.path.join(GLOBAL, "master_todo.json")
ARCHIV   = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global__archiv")  # D9
BASE     = os.path.join(GLOBAL, "clickup_ingress")
REVISAR  = os.path.join(BASE, "revisar")
ESTADO   = os.path.join(BASE, "estado.json")
INFORME  = os.path.join(GLOBAL, "clickup_ingress_ultimo.json")

API = "https://api.clickup.com/api/v2"

# ---- La frontera, igual que en clickup_push: un solo workspace. ----
WORKSPACE   = "9015492016"          # EPHEMERALL GROUP
BENJAMIN    = "106653698"           # su id de usuario en ese workspace
WS_DESTINO  = "EPH"                 # en el Tablero, todo lo de ClickUp es EPH

# --- Alta automatica en ClickUp (el "egress al nacer") ---
# Lista destino de las tareas EPH que nacen en el CoS. Se usa 00.01.01 · INBOX
# ACCIONES porque YA EXISTE y es literalmente el buzon de acciones; no invento
# ninguna estructura nueva. Si Xavier prefiere otra, se cambia aqui o en
# config.json (clave clickup.lista_altas) y no hay que tocar codigo.
LISTA_ALTAS = os.environ.get("AICOS_CLICKUP_LISTA_ALTAS", "901525788972")
# Solo nacen en ClickUp las tareas creadas a partir de esta fecha. Sin este
# corte, la primera pasada crearia las 107 tareas EPH historicas (63 de ellas ya
# cerradas) y le llenaria el tablero de basura a Xavier.
ALTAS_DESDE  = os.environ.get("AICOS_CLICKUP_ALTAS_DESDE", "2026-09-22")
MAX_ALTAS    = 10                   # por pasada, por si algo se desboca

UMBRAL       = float(os.environ.get("AICOS_INGRESS_UMBRAL", "0.75"))
# 19/10/2026 (Benjamin): una tarea nueva que sobra se ve y se cierra en segundos;
# una que falta no la ve nadie. 'nueva' crea con poca confianza; 'vincular' e
# 'ignorar' siguen pidiendo UMBRAL. Medido: 17 de 20 casos atascados eran 'nueva'
# con 0,35-0,40 y el motivo era correcto en todos.
UMBRAL_NUEVA = float(os.environ.get("AICOS_INGRESS_UMBRAL_NUEVA", "0.3"))
DECISIONES   = os.path.join(BASE, "decisiones")   # las escribe sesion_delta.py --clickup
MAX_REVISION = 40                  # tarjetas en 'revisar' que se re-miran por pasada

# config.json manda sobre los valores de arriba (salvo que haya variable de
# entorno). Asi Benjamin cambia la lista destino o el umbral sin tocar codigo.
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "config.json")) as _f:
        _cu = (json.load(_f).get("clickup") or {})
    WORKSPACE   = str(_cu.get("workspace") or WORKSPACE)
    BENJAMIN    = str(_cu.get("usuario_benjamin") or BENJAMIN)
    if not os.environ.get("AICOS_CLICKUP_LISTA_ALTAS"):
        LISTA_ALTAS = str(_cu.get("lista_altas") or LISTA_ALTAS)
    if not os.environ.get("AICOS_CLICKUP_ALTAS_DESDE"):
        ALTAS_DESDE = str(_cu.get("altas_desde") or ALTAS_DESDE)
    if not os.environ.get("AICOS_INGRESS_UMBRAL"):
        UMBRAL = float(_cu.get("umbral_confianza") or UMBRAL)
    if not os.environ.get("AICOS_INGRESS_UMBRAL_NUEVA") and _cu.get("umbral_nueva") is not None:
        UMBRAL_NUEVA = float(_cu["umbral_nueva"])
    JUEZ = str(_cu.get("juez") or "scan").lower()
    # 11/12/2026 (D3 activo, decision de Benjamin): con "espejo": "activo" ClickUp es el
    # registro de EPH. Las tarjetas nuevas ya no las juzga ningun modelo: nacen como tarea
    # salvo que parezcan duplicado de otra tarea viva (eso va a revisar y sale en Hoy).
    ESPEJO = str(_cu.get("espejo") or "sombra").lower()
    if _cu.get("modelo") and not os.environ.get("AICOS_LLM_MODELO"):
        llm.MODELO = str(_cu["modelo"])
    if _cu.get("tope_llamadas_dia") and not os.environ.get("AICOS_LLM_TOPE_DIA"):
        llm.TOPE_DIA = int(_cu["tope_llamadas_dia"])
except Exception:
    pass
try:
    ESPEJO
except NameError:
    ESPEJO = "sombra"
MAX_CAND     = 12                   # candidatas que ve el modelo por tarea
MAX_POR_PASE = 25                   # tareas nuevas tratadas por pasada
VENTANA_DIAS = 14                   # primera pasada: cuanto mirar hacia atras

# Estados de ClickUp -> estado del CoS, para la tarea que nace aqui.
ENTRANTE = {
    "complete": "done", "completado": "done", "completed": "done",
    "done": "done", "cerrado": "done", "closed": "done",
    "discard": "cancelled", "archived": "cancelled",
    "in progress": "in_progress", "en progreso": "in_progress", "en curso": "in_progress",
    "en espera": "waiting", "waiting": "waiting", "on hold": "waiting",
}


# ---------------------------------------------------------------- utilidades
def _token():
    t = os.environ.get("CLICKUP_TOKEN")
    if t:
        return t.strip()
    p = os.path.expanduser("~/.aicos/clickup_token")
    if os.path.exists(p):
        with open(p) as f:
            return f.read().strip()
    return None


def _post(path, token, cuerpo):
    req = urllib.request.Request(API + path, method="POST")
    req.add_header("Authorization", token)
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, json.dumps(cuerpo).encode("utf-8"), timeout=30) as r:
        txt = r.read().decode("utf-8")
    return json.loads(txt) if txt.strip() else {}


def _estados_de_la_lista(list_id, token, cache):
    if list_id in cache:
        return cache[list_id]
    try:
        d = _get("/list/%s" % list_id, token)
        nombres = [x.get("status", "") for x in (d.get("statuses") or [])]
    except Exception:
        nombres = []
    cache[list_id] = nombres
    return nombres


def _get(path, token):
    req = urllib.request.Request(API + path, headers={"Authorization": token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _leer(ruta, por_defecto):
    try:
        with open(ruta) as f:
            return json.load(f)
    except Exception:
        return por_defecto


def _escribir(ruta, obj):
    escribir_json(ruta, obj)


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"\[[^\]]*\]", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_RE_ID_EN_TEXTO = re.compile(r'"id"\s*:\s*"([A-Z]{2,5}-\d{8}-[A-Za-z0-9]+)"')


def _ids_en_deltas_pendientes():
    """IDs que ya viajan en deltas aun sin compactar (todo_deltas/ y remotos/).
    Un add de un chat (EPH-AAAAMMDD-C1, sesion_delta) que todavia no esta en el
    master tambien ocupa su numero."""
    usados = set()
    for sub in ("todo_deltas", os.path.join("todo_deltas", "remotos")):
        d = os.path.join(GLOBAL, sub)
        try:
            nombres = os.listdir(d)
        except Exception:
            continue
        for n in nombres:
            if not n.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, n), encoding="utf-8", errors="ignore") as f:
                    usados.update(_RE_ID_EN_TEXTO.findall(f.read()))
            except Exception:
                pass
    return usados


def _nuevo_id(tareas, reservados, ws=None):
    """COS-20261014-S10: <WS>-AAAAMMDD-C<n>. Antes era <WS>-AAAAMMDD-<n>, el mismo
    espacio numerico que asigna entrada_reader (NUEVA-<WS>) y que el reader
    reserva en su estado local SIN que el master lo vea todavia: dos altas el
    mismo dia podian llevarse el mismo ID. La C es el sufijo que ya usan los
    chats para tareas nacidas de ClickUp (EPH-20261008-C1..C5); por eso tambien
    se miran los deltas pendientes, no solo el master."""
    hoy = datetime.date.today().strftime("%Y%m%d")
    pref = "%s-%s-C" % (ws or WS_DESTINO, hoy)
    usados = {t.get("id", "") for t in tareas} | set(reservados) | _ids_en_deltas_pendientes()
    n = 1
    while pref + str(n) in usados:
        n += 1
    return pref + str(n)


# COS-20261014-S10: la siguiente_accion inicial sale de la tarjeta, no de una
# plantilla. "Entrada automatica desde ClickUp... Benjamin define la siguiente
# accion" no la podia ejecutar nadie: ni el Executor (no es una accion) ni
# Benjamin desde el Tablero (no dice que hacer).
_SECC_TARJETA = re.compile(r"\*{0,2}\s*(ACCI[OÓ]N PROPUESTA|QU[EÉ] SE PIDE)\s*:?\s*\*{0,2}\s*:?", re.I)
_SECC_CUALQUIERA = re.compile(r"\n\s*\*{0,2}\s*[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ ]{3,40}\s*:\s*\*{0,2}")
ACCION_MAX = 300


def _limpia(txt):
    txt = re.sub(r"[*_`#>]+", " ", str(txt or ""))
    return " ".join(txt.split())


def _accion_de_texto(txt):
    """De una descripcion: la seccion ACCION PROPUESTA, si no QUE SE PIDE (formato
    de las tarjetas [ACTA]/[MAIL] de Xavi), si no el principio del texto."""
    txt = str(txt or "")
    if not txt.strip():
        return ""
    for etiqueta in ("ACCI", "QU"):
        for m in _SECC_TARJETA.finditer(txt):
            if not m.group(1).upper().startswith(etiqueta):
                continue
            resto = txt[m.end():]
            fin = _SECC_CUALQUIERA.search("\n" + resto)
            trozo = _limpia(resto[:max(0, fin.start() - 1)] if fin else resto)
            if trozo:
                return trozo[:ACCION_MAX]
    return _limpia(txt)[:ACCION_MAX]


def _accion_inicial(tc, token):
    """(texto, fuente). fuente: 'descripcion' | 'comentario' | 'plantilla'."""
    a = _accion_de_texto(tc.get("text_content") or tc.get("description"))
    if a:
        return "Segun la tarjeta de ClickUp: %s" % a, "descripcion"
    try:
        cs = (_get("/task/%s/comment" % tc.get("id"), token) or {}).get("comments") or []
        cs = sorted(cs, key=lambda c: int(c.get("date") or 0))
        for c in cs:
            a = _accion_de_texto(c.get("comment_text"))
            if a:
                return "Segun el primer comentario en ClickUp: %s" % a, "comentario"
    except Exception:
        pass
    # Empieza por "Benjamin:" a proposito: sale en Hoy (👤) y el Executor la excluye.
    return ("Benjamin: definir la siguiente accion (tarjeta de ClickUp en la lista '%s', "
            "sin descripcion ni comentarios)."
            % ((tc.get("list") or {}).get("name") or "?")), "plantilla"


# ------------------------------------------------------------------ candidatas
def _candidatas(tarea_cu, tareas):
    """Prefiltro barato. No decide nada: solo acorta la lista para el modelo."""
    n = _norm(tarea_cu.get("name", ""))
    tk = set(n.split())
    if not tk:
        return []
    _hace_14 = (datetime.date.today() - datetime.timedelta(days=14)).isoformat()
    puntuadas = []
    for t in tareas:
        if t.get("ws") != WS_DESTINO or t.get("archivado"):
            continue
        if t.get("estado") in ("done", "cancelled") and \
           str(t.get("actualizada") or "")[:10] < _hace_14:
            continue
        ct = set(_norm(t.get("titulo", "")).split())
        if not ct:
            continue
        comun = tk & ct
        if not comun:
            continue
        # Jaccard como orden, no como decision. El corte lo pone el modelo.
        puntuadas.append((len(comun) / len(tk | ct), t))
    puntuadas.sort(key=lambda x: -x[0])
    return [t for _, t in puntuadas[:MAX_CAND]]


SISTEMA = (
    "Eres el archivero del AI-CoS de Benjamin Bartsch (EPHEMERALL Energy). "
    "Recibes una tarea recien creada o modificada en ClickUp por su socio Xavier, "
    "y una lista de tareas que ya existen en el Tablero interno del CoS. "
    "Decides si la tarea de ClickUp YA ESTA en esa lista o si es nueva.\n"
    "Reglas:\n"
    "- Dos tareas son la misma solo si se refieren al mismo trabajo concreto sobre "
    "el mismo cliente, proyecto o emplazamiento. Palabras parecidas no bastan: "
    "'Charge Safe' y 'Casa Padel' son clientes distintos.\n"
    "- Distinto nivel de detalle sobre el mismo entregable SI es la misma tarea.\n"
    "- El mismo tipo de trabajo para clientes o sedes distintas NO es la misma tarea.\n"
    "- 'confianza' mide lo segura que es TU decision. Si ninguna candidata es el "
    "mismo trabajo y la tarjeta es trabajo real, contesta 'nueva' con confianza alta: "
    "una tarea nueva que sobra se cierra en segundos, una que falta no la ve nadie.\n"
    "- Para 'vincular' hace falta que sea claramente el mismo trabajo. Si dudas entre "
    "una candidata y 'nueva', contesta 'vincular' con confianza baja: lo confirma Benjamin.\n"
    "- Una candidata cerrada solo sirve si la tarjeta describe ese mismo trabajo ya hecho.\n"
    "- 'ignorar' es para ruido: plantillas, tarjetas de seccion, encabezados sin trabajo.\n"
    "- 'ajena' (regla de Benjamin, 14/10/2026): una tarjeta [ACTA], [MAIL] o [WHATSAPP] "
    "asignada a Benjamin solo es suya si en la conversacion de origen se le menciona "
    "EXPRESAMENTE como quien tiene que hacerlo. Lee la descripcion (ORIGEN, QUE SE PIDE) y, "
    "si la reunion esta en 5_Reuniones/, el pasaje de la transcripcion. Si la "
    "accion la pidio o la asumio otra persona, o nadie se la encargo a Benjamin, la "
    "'ACCION PROPUESTA' de la tarjeta no basta: accion 'ajena', 'responsable' = quien "
    "debe hacerla segun la transcripcion (o null), y en 'motivo' la cita literal."
)

ESQUEMA = ('{"accion": "vincular" | "nueva" | "ignorar" | "ajena", '
           '"tarea_cos": "<id del Tablero, o null>", '
           '"responsable": "<solo si ajena: nombre, o null>", '
           '"confianza": <numero 0..1>, "motivo": "<una frase>"}')


def _tokens_espejo(titulo):
    s = unicodedata.normalize("NFKD", str(titulo or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^\s*(\[[^\]]{1,20}\]\s*)+", "", s)          # [ACTA], [MAIL]...
    return set(re.findall(r"[a-z0-9]{4,}", s))


def parecido_espejo(a, b):
    """Solape de palabras (>=4 letras) sobre la mas corta. Si los dos titulos comparten
    el prefijo de proyecto ('Iberdrola bp pulse · ...'), se compara lo que va detras:
    mismo proyecto con pasos distintos no es duplicado."""
    a, b = str(a or ""), str(b or "")
    for sep in (" · ", " — ", " - "):
        if sep in a and sep in b:
            pa, pb = a.split(sep, 1), b.split(sep, 1)
            if _tokens_espejo(pa[0]) == _tokens_espejo(pb[0]) and _tokens_espejo(pa[0]):
                a, b = pa[1], pb[1]
            break
    A, B = _tokens_espejo(a), _tokens_espejo(b)
    if len(A) < 2 or len(B) < 2:
        return 0.0
    return len(A & B) / min(len(A), len(B))


UMBRAL_DUP_ESPEJO = 0.7


def _decidir_espejo(tarea_cu, tareas):
    """D3 activo (11/12/2026). Sin modelo. Devuelve una decision con el mismo formato que
    el juez: nueva, vincular (tarea EPH viva SIN tarjeta y muy parecida), duplicado (tarea
    EPH viva CON otra tarjeta y muy parecida: no se crea nada, va a revisar y a Hoy) o
    cerrada (tarjeta ya cerrada que nunca estuvo en el CoS)."""
    cid = str(tarea_cu.get("id"))
    _st = str((tarea_cu.get("status") or {}).get("status") or "").lower()
    # "stand by" es de tipo done en INBOX ACCIONES pero significa en espera (03/12/2026)
    if _st not in ("stand by", "on hold", "en espera", "waiting") and _cerrada_en_cu(tarea_cu):
        return {"accion": "cerrada", "confianza": 1.0,
                "motivo": "tarjeta cerrada en ClickUp que nunca estuvo en el CoS"}
    nombre = tarea_cu.get("name") or ""
    mejor_libre, mejor_ocupada = (0.0, None), (0.0, None)
    for t in tareas:
        if t.get("ws") != WS_DESTINO or t.get("archivado") or \
           t.get("estado") in ("done", "cancelled", "archived"):
            continue
        p = parecido_espejo(nombre, t.get("titulo"))
        if p < UMBRAL_DUP_ESPEJO:
            continue
        ya = str(t.get("clickup_id") or "").strip()
        if ya and ya != cid:
            if p > mejor_ocupada[0]:
                mejor_ocupada = (p, t)
        elif not ya and p > mejor_libre[0]:
            mejor_libre = (p, t)
    if mejor_libre[1] is not None and mejor_libre[0] >= mejor_ocupada[0]:
        t = mejor_libre[1]
        return {"accion": "vincular", "tarea_cos": t.get("id"), "confianza": 1.0,
                "motivo": "espejo: misma tarea EPH sin tarjeta (parecido %.2f)" % mejor_libre[0]}
    if mejor_ocupada[1] is not None:
        t = mejor_ocupada[1]
        return {"accion": "duplicado", "tarea_cos": t.get("id"), "confianza": 1.0,
                "tarjeta_existente": str(t.get("clickup_id")),
                "motivo": "parece duplicado de %s «%s» (tarjeta %s, parecido %.2f)"
                          % (t.get("id"), (t.get("titulo") or "")[:90], t.get("clickup_id"),
                             mejor_ocupada[0])}
    return {"accion": "nueva", "confianza": 1.0,
            "motivo": "espejo D3: tarjeta EPH asignada a Benjamin sin tarea en el CoS"}


def _preguntar(tarea_cu, cands, tareas=None):
    lineas = ["TAREA DE CLICKUP:",
              "  titulo: %s" % tarea_cu.get("name", ""),
              "  lista:  %s" % ((tarea_cu.get("list") or {}).get("name") or "?"),
              "  estado: %s" % ((tarea_cu.get("status") or {}).get("status") or "?"),
              "  descripcion: %s" % " ".join(str(tarea_cu.get("text_content")
                                                 or tarea_cu.get("description") or "").split())[:900],
              "", "TAREAS DEL TABLERO (candidatas):"]
    if not cands:
        lineas.append("  (ninguna candidata con palabras en comun)")
    for t in cands:
        lineas.append("  - %s [%s] %s" % (t.get("id"), t.get("estado"),
                                          (t.get("titulo") or "")[:180]))
        sa = (t.get("siguiente_accion") or "").strip()
        if sa:
            lineas.append("      siguiente accion: %s" % sa[:160])
    texto = "\n".join(lineas)
    if str(tarea_cu.get("id")) in DECIS_MANUAL:
        return DECIS_MANUAL[str(tarea_cu.get("id"))], None
    if JUEZ == "espejo":
        return _decidir_espejo(tarea_cu, tareas or []), None
    if JUEZ == "scan":
        # 02/10/2026: sin API. Decide el Scan (suscripcion). Mientras no haya
        # veredicto, la tarjeta espera en la cola y se reintenta: NO se sella.
        cid = str(tarea_cu.get("id"))
        if cid in VEREDICTOS_CU:
            return VEREDICTOS_CU[cid], None
        COLA_CU[cid] = {"clickup_id": cid, "pregunta": texto,
                        "candidatas": [t.get("id") for t in cands]}
        return None, EN_COLA
    return llm.preguntar_json(SISTEMA, texto, esquema_pista=ESQUEMA,
                             proposito="clickup", clasificar=True)


# ---------------------------------------------------------------- juez = Scan
EN_COLA = "en cola del Scan"
JUEZ = globals().get("JUEZ", "scan")
COLA_CU, VEREDICTOS_CU = {}, {}
DECIS_MANUAL = {}   # clickup_id -> decision de Benjamin (confianza 1.0)


def _cargar_decisiones():
    """19/10/2026. Lo que Benjamin decide en el chat (sesion_delta.py --clickup)."""
    DECIS_MANUAL.clear()
    if not os.path.isdir(DECISIONES):
        return
    for n in sorted(os.listdir(DECISIONES)):
        if not n.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(DECISIONES, n), encoding="utf-8"))
            d["confianza"] = 1.0
            d["_fichero"] = n
            d.setdefault("motivo", "decision de Benjamin")
            DECIS_MANUAL[str(d["clickup_id"])] = d
        except Exception as e:
            print("clickup_ingress: decision ilegible %s (%s)" % (n, e))


def _archivar(carpeta, nombre):
    """S3: nada se borra. Se mueve a <carpeta>/archiv/."""
    try:
        os.makedirs(os.path.join(carpeta, "archiv"), exist_ok=True)
        os.replace(os.path.join(carpeta, nombre), os.path.join(carpeta, "archiv", nombre))
    except Exception as e:
        print("clickup_ingress: no pude archivar %s (%s)" % (nombre, e))


def _cerrada_en_cu(tc):
    st = tc.get("status") or {}
    _nom = str(st.get("status") or "").lower()
    if _nom in ("stand by", "on hold", "en espera", "waiting"):
        return False        # stand by es de tipo done en INBOX ACCIONES, pero es espera
    # 11/12/2026: discard, archived y Closed son de tipo "done" (no "closed") en INBOX
    # ACCIONES. Sin esto el espejo dio de alta la tarjeta descartada 124ebdj6x81.
    if str(st.get("type") or "").lower() == "done":
        return True
    return str(st.get("type") or "").lower() == "closed" or \
        ENTRANTE.get(str(st.get("status") or "").lower()) in ("done", "cancelled") or \
        bool(tc.get("date_closed"))


def _limpiar_revisar(vistos):
    """Un caso resuelto (enlazado, creado, ignorado, cerrado en ClickUp) sale de
    revisar/. De los que siguen abiertos solo queda el fichero mas reciente."""
    if not os.path.isdir(REVISAR):
        return
    por_cid = {}
    for n in sorted(os.listdir(REVISAR)):
        if not n.endswith(".json") or n.startswith("SIN_CLAVE") or "duplicados" in n:
            continue
        cid = n[:-5].split("_")[-1]
        por_cid.setdefault(cid, []).append(n)
    for cid, ns in por_cid.items():
        v = vistos.get(cid)
        if v is None:
            continue
        if v not in ("revisar", "ajena"):
            for n in ns:
                _archivar(REVISAR, n)
        else:
            for n in ns[:-1]:
                _archivar(REVISAR, n)
COLA_CU_F = os.path.join(GLOBAL, "CLICKUP_COLA_SCAN.json")


def _cargar_veredictos_cu():
    import glob as _g
    VEREDICTOS_CU.clear(); COLA_CU.clear()
    lim = datetime.datetime.now() - datetime.timedelta(days=7)
    for f in sorted(_g.glob(os.path.join(GLOBAL, "scans", "*clickup_veredictos*.json"))):
        try:
            if datetime.datetime.fromtimestamp(os.path.getmtime(f)) < lim:
                continue
            for d in (json.load(open(f, encoding="utf-8")).get("decisiones") or []):
                if isinstance(d, dict) and d.get("clickup_id"):
                    VEREDICTOS_CU[str(d["clickup_id"])] = d
        except Exception as e:
            print("clickup_ingress: veredicto ilegible %s (%s)" % (f, e))


def _escribir_cola_cu():
    _escribir(COLA_CU_F, {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "_para": ("El Scan: para cada elemento de 'pendientes' decide con las instrucciones de abajo y crea "
                  "00_Global/scans/YYYYMMDD_HHMM_clickup_veredictos.json = {\"decisiones\": [{\"clickup_id\", "
                  "...campos del esquema}]}. clickup_id se copia TAL CUAL. El Mac lo aplica en la pasada siguiente."),
        "instrucciones": SISTEMA, "esquema": ESQUEMA,
        "pendientes": list(COLA_CU.values())})


# ------------------------------------------------------------------------ run
def run():
    global JUEZ
    # 02/12/2026 (D7): al tope del juez, o sin clave, el juicio vuelve solo al Scan.
    if ESPEJO == "activo":
        JUEZ = "espejo"
    elif JUEZ == "api" and not llm.disponible():
        JUEZ = "scan"
    try:
        with Cerrojo("clickup_puente"):
            if JUEZ == "scan":
                _cargar_veredictos_cu()
            _cargar_decisiones()
            r = _run()
            _escribir_cola_cu()   # 02/12: tambien en modo api (vacia), para que el Scan no juzgue en balde
            if JUEZ == "scan":
                if isinstance(r, dict):
                    r["en_cola_scan"] = len(COLA_CU)
            return r
    except PuenteError as e:
        return {"ok": False, "motivo": str(e)}


def _run():
    os.makedirs(REVISAR, exist_ok=True)
    datos  = leer_json_estricto(TODO)        # explota antes que vaciar el Tablero
    tareas = datos.get("tasks") or []
    if not tareas:
        return {"ok": False, "motivo": "master_todo.json sin tareas: no toco nada"}
    estado, aviso_estado = leer_estado(ESTADO)
    vistos = estado.get("vistos") or {}
    if ESPEJO == "activo":
        # 11/12/2026: autocuracion. Tres tarjetas (124ebdj7rgh, 6x81, 6x86) quedaron en
        # vistos apuntando a una tarea que no existe en el CoS: el alta se perdio por el
        # camino y la tarjeta ya no volvia a mirarse. Si el destino no existe, se rejuzga.
        _ids = {t.get("id") for t in tareas}
        for _c, _v in list(vistos.items()):
            if re.match(r"^(EPH|COS|WM|NEX)-", str(_v)) and _v not in _ids:
                vistos[_c] = "rejuzgar"

    informe = {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
               "consultadas": 0, "ya_enlazadas": 0, "vinculadas": 0,
               "nuevas": 0, "ignoradas": 0, "no_tareas": 0, "revisar": 0,
               "descartadas_por_tope": 0,
               "duplicados": 0, "detalle": []}
    if aviso_estado:
        informe["aviso"] = aviso_estado
    sello_ini = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    informe["_datos"] = datos          # lo usa _altas para guardar tras cada alta
    informe["_sello"] = sello_ini

    # Dos tareas sobre la misma tarjeta: no se toca ninguna (igual que en sync).
    dup = clickup_ids_duplicados(tareas)
    if dup:
        informe["duplicados"] = len(dup)
        escribir_json(os.path.join(REVISAR, "%s_duplicados.json" % sello_ini),
                      {"motivo": "varias tareas del Tablero apuntan a la misma tarjeta",
                       "duplicados": dup})

    token = _token()
    if not token:
        informe["error"] = "sin_token"
        _escribir(INFORME, informe)
        return {"ok": False, "motivo": "sin token de ClickUp"}

    desde = estado.get("ultimo_ms")
    if not desde:
        desde = int((datetime.datetime.now()
                     - datetime.timedelta(days=VENTANA_DIAS)).timestamp() * 1000)

    # --- 1. traer lo asignado a Benjamin y modificado desde la ultima pasada
    entrantes, pagina = [], 0
    while pagina < 10:
        q = ("/team/%s/task?assignees[]=%s&date_updated_gt=%d&include_closed=true"
             "&subtasks=true&order_by=updated&page=%d"
             % (WORKSPACE, BENJAMIN, desde, pagina))
        try:
            d = _get(q, token)
        except Exception as e:
            informe["error"] = "no se pudo consultar ClickUp: %s" % e
            _escribir(INFORME, informe)
            return {"ok": False, "motivo": informe["error"]}
        lote = d.get("tasks") or []
        entrantes.extend(lote)
        if len(lote) < 100:
            break
        pagina += 1
    informe["consultadas"] = len(entrantes)

    # --- 2. descartar lo que ya esta enlazado
    enlazadas = {(t.get("clickup_id") or "").strip() for t in tareas if t.get("clickup_id")}
    pendientes = []
    for tc in entrantes:
        cid = str(tc.get("id"))
        if cid in enlazadas or cid in vistos:
            informe["ya_enlazadas"] += 1
            continue
        pendientes.append(tc)
    # El tope existe para que una pasada no se eternice, pero la marca de agua
    # NO puede saltarse lo que el tope descarta: la consulta viene ordenada por
    # fecha de modificacion, asi que lo descartado es lo mas ANTIGUO y no volveria
    # a aparecer jamas. Se procesa lo mas antiguo primero y la marca solo avanza
    # hasta ahi.
    # 2b. 19/10/2026: 'revisar' ya no es para siempre. Cada pasada se mira el estado
    #     real de esas tarjetas: si se cerraron en ClickUp, el caso se archiva; si
    #     Benjamin decidio en el chat, o es la primera pasada con las reglas nuevas,
    #     la tarjeta vuelve a juzgarse.
    _ya = {str(tc.get("id")) for tc in pendientes}
    _rev = [c for c, v in vistos.items() if v in ("revisar", "rejuzgar") and c not in _ya]
    _rejuzgados = []
    _primera = not estado.get("revision_v2")
    informe["revision_cerradas"] = 0
    for cid in _rev[:MAX_REVISION]:
        try:
            tc = _get("/task/%s" % cid, token)
        except Exception as e:
            if "404" in str(e):
                vistos[cid] = "no_existe_en_cu"
            continue
        if _cerrada_en_cu(tc):
            vistos[cid] = "cerrada_en_cu"
            informe["revision_cerradas"] += 1
        elif _primera or cid in DECIS_MANUAL or vistos.get(cid) == "rejuzgar":
            del vistos[cid]
            pendientes.append(tc)
            _rejuzgados.append(cid)
    if _primera:
        estado["revision_v2"] = datetime.date.today().isoformat()
    for cid in list(DECIS_MANUAL):
        if cid not in _ya and cid not in vistos and \
           cid not in {str(t.get("id")) for t in pendientes}:
            try:
                pendientes.append(_get("/task/%s" % cid, token))
                _rejuzgados.append(cid)
            except Exception:
                pass
    pendientes.sort(key=lambda x: int(x.get("date_updated") or 0))
    descartadas = pendientes[MAX_POR_PASE:]
    pendientes  = pendientes[:MAX_POR_PASE]
    informe["descartadas_por_tope"] = len(descartadas)
    tope_ms = None
    if descartadas:
        # no sellar nada por encima de la mas antigua que no hemos mirado
        tope_ms = min(int(t.get("date_updated") or 0) for t in descartadas) - 1

    sello = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    _reintentar_ms = []

    if pendientes and JUEZ == "api" and not llm.disponible():
        for tc in pendientes:
            # nombre FIJO por tarjeta: mientras falte la clave el aviso se
            # sobrescribe en vez de acumular uno nuevo cada media hora.
            _escribir(os.path.join(REVISAR, "SIN_CLAVE_%s.json" % tc.get("id")),
                      {"clickup_id": tc.get("id"), "titulo": tc.get("name"),
                       "lista": (tc.get("list") or {}).get("name"),
                       "motivo": "no hay clave de modelo: no se adivina el enlace. "
                                 "Pon la clave en ~/.aicos/anthropic_key.",
                       "candidatas": [c.get("id") for c in _candidatas(tc, tareas)]})
        informe["revisar"] = len(pendientes)
        informe.pop("_datos", None); informe.pop("_sello", None)
        _escribir(INFORME, informe)
        # NO se sella nada. Sin clave no hemos procesado nada, y avanzar la marca
        # de agua aqui fue exactamente lo que paso el 20/09: la pasada automatica
        # corrio antes de que existiera la clave, quemo la ventana de 14 dias y
        # dejo 25 tarjetas fuera del circuito para siempre. Se reintentan enteras
        # en cuanto haya clave.
        _escribir(ESTADO, estado)
        return {"ok": False, "motivo": "sin clave de modelo",
                "revisar": informe["revisar"]}

    # --- 3. decidir una por una
    cambios, reservados = False, []
    por_id = {t.get("id"): t for t in tareas}
    cache_listas = {}
    for tc in pendientes:
        cid = str(tc.get("id"))

        # Un expediente (O26xxx_...) o una tarjeta de cuenta (lista con estados
        # de embudo: contacted, development, new lead) NO es una tarea. El
        # 21/09/2026 el puente creo 12 aparejamientos de este tipo y acabo
        # cerrando un expediente en ClickUp. Se descarta aqui, antes de gastar
        # una llamada al modelo: el modelo no puede acertar si la pregunta ya
        # esta mal planteada.
        _lid = (tc.get("list") or {}).get("id")
        _no, _motivo = no_es_tarea(tc.get("name"),
                                   _estados_de_la_lista(_lid, token, cache_listas)
                                   if _lid else [])
        if _no:
            vistos[cid] = "no_es_tarea"
            informe["no_tareas"] = informe.get("no_tareas", 0) + 1
            informe["detalle"].append({"clickup_id": cid, "accion": "no_es_tarea",
                                       "titulo": tc.get("name"), "motivo": _motivo})
            continue

        cands = _candidatas(tc, tareas)
        dec, motivo = _preguntar(tc, cands, tareas)
        if dec is None:
            if es_transitorio(motivo) or motivo == EN_COLA:
                # 02/10/2026: la marca de agua NO puede pasar por encima de una
                # tarjeta que espera reintento o veredicto del Scan: si no, no
                # vuelve a listarse nunca (fallo latente tambien para los 429).
                _reintentar_ms.append(int(tc.get("date_updated") or 0))
                # 429, 500, timeout o tope diario agotado. Sellarlo como
                # definitivo sacaria la tarjeta del circuito para siempre por un
                # pico de cinco segundos. Se reintenta en la pasada siguiente.
                informe["detalle"].append({"clickup_id": cid, "accion": "reintentar",
                                           "motivo": str(motivo)[:140]})
                continue
            _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                      {"clickup_id": cid, "titulo": tc.get("name"),
                       "motivo": "el modelo no pudo decidir: %s" % motivo,
                       "candidatas": [c.get("id") for c in cands]})
            vistos[cid] = "revisar"
            informe["revisar"] += 1
            continue

        accion = str(dec.get("accion") or "").lower().strip()
        try:
            conf = float(dec.get("confianza") or 0)
        except Exception:
            conf = 0.0
        # Un modelo que conteste en escala 0-100 ("confianza": 85) pasaria
        # cualquier umbral sin haberlo dicho. Fuera de rango = no me fio.
        if not (0.0 <= conf <= 1.0):
            _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                      {"clickup_id": cid, "titulo": tc.get("name"), "propuesta": dec,
                       "motivo": "confianza fuera de rango (%r): no la interpreto"
                                 % dec.get("confianza")})
            vistos[cid] = "revisar"
            informe["revisar"] += 1
            continue

        if accion == "ajena":
            # 14/10/2026: asignada a Benjamin sin que nadie se la encargara. No entra
            # en el Tablero; sale en revision para reasignarla en ClickUp.
            _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                      {"clickup_id": cid, "titulo": tc.get("name"), "propuesta": dec,
                       "motivo": "asignada a Benjamin sin mencion expresa en la conversacion "
                                 "de origen; reasignar a %s en ClickUp. %s"
                                 % (dec.get("responsable") or "quien corresponda",
                                    str(dec.get("motivo") or "")[:200])})
            vistos[cid] = "ajena"
            informe["revisar"] += 1
            continue

        if accion == "cerrada":
            vistos[cid] = "cerrada_en_cu"
            informe["detalle"].append({"clickup_id": cid, "accion": "cerrada",
                                       "motivo": dec.get("motivo")})
            continue

        if accion == "duplicado":
            _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                      {"clickup_id": cid, "titulo": tc.get("name"), "url": tc.get("url"),
                       "propuesta": dec, "tarea_cos": dec.get("tarea_cos"),
                       "motivo": "posible tarjeta duplicada: %s. No se crea tarea. Si es la "
                                 "misma, descartar esta tarjeta en ClickUp; si es otra, "
                                 "pon 'nueva' en decisiones/." % dec.get("motivo")})
            vistos[cid] = "revisar"
            informe["revisar"] += 1
            informe["duplicados_espejo"] = informe.get("duplicados_espejo", 0) + 1
            continue

        if accion == "ignorar" and conf >= UMBRAL:
            vistos[cid] = "ignorada"
            informe["ignoradas"] += 1
            informe["detalle"].append({"clickup_id": cid, "accion": "ignorar",
                                       "confianza": conf, "motivo": dec.get("motivo")})
            continue

        if accion == "vincular" and conf >= UMBRAL:
            destino = por_id.get(str(dec.get("tarea_cos") or "").strip())
            if destino is not None and destino.get("ws") != WS_DESTINO:
                # El prefiltro ya solo le enseña tareas EPH, pero el modelo puede
                # devolver cualquier cadena. Enlazar una tarea WM o NEX con una
                # tarjeta significaría empujar despues su estado a ClickUp, que es
                # justo lo que Benjamin prohibio el 11/09. Un `if`, no un prompt.
                _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                          {"clickup_id": cid, "titulo": tc.get("name"),
                           "tarea_cos": destino.get("id"),
                           "motivo": "el modelo propuso una tarea del workspace %s; "
                                     "en ClickUp solo entra EPH" % destino.get("ws")})
                vistos[cid] = "revisar"
                informe["revisar"] += 1
                continue
            if not destino:
                _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                          {"clickup_id": cid, "titulo": tc.get("name"),
                           "motivo": "el modelo propuso la tarea %r, que no existe en "
                                     "el Tablero" % dec.get("tarea_cos")})
                vistos[cid] = "revisar"
                informe["revisar"] += 1
                continue
            ya = (destino.get("clickup_id") or "").strip()
            if ya and ya != cid:
                # Caso observado el 21/09/2026: cinco tarjetas distintas sobre
                # Madridejos (plano, calendario, modelo de colaboracion...)
                # apuntaban todas a la UNICA tarea gruesa del Tablero, que ya
                # estaba enlazada. No es un fallo: ClickUp esta mas desglosado
                # que el Tablero. Antes esto acababa en revisar/ y las cinco se
                # quedaban fuera. Ahora se vuelve a preguntar UNA vez, quitando
                # de la lista la candidata ya ocupada: si sigue siendo trabajo
                # real, nace como tarea propia.
                cands2 = [c for c in cands if c.get("id") != destino.get("id")
                          and not (c.get("clickup_id") or "").strip()]
                dec2, motivo2 = _preguntar(tc, cands2)
                if dec2 is None and es_transitorio(motivo2):
                    continue
                try:
                    conf2 = float((dec2 or {}).get("confianza") or 0)
                except Exception:
                    conf2 = 0.0
                if dec2 and str(dec2.get("accion") or "").lower() == "nueva" \
                   and 0.0 <= conf2 <= 1.0 and conf2 >= UMBRAL_NUEVA:
                    dec, accion, conf = dec2, "nueva", conf2
                    dec["motivo"] = ("la candidata propuesta ya estaba enlazada con %s; "
                                     "segunda lectura: %s" % (ya, dec2.get("motivo") or ""))
                else:
                    _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                              {"clickup_id": cid, "titulo": tc.get("name"),
                               "tarea_cos": destino.get("id"),
                               "segunda_lectura": dec2,
                               "motivo": "esa tarea del Tablero ya apunta a %s, y al "
                                         "preguntar de nuevo sin ella tampoco salio una "
                                         "tarea nueva clara" % ya})
                    vistos[cid] = "revisar"
                    informe["revisar"] += 1
                    continue
            destino["clickup_id"] = cid
            destino["clickup_url"] = tc.get("url")
            destino["actualizada"] = datetime.date.today().isoformat()
            destino.setdefault("nota_cos", "")
            destino["nota_cos"] = (destino["nota_cos"] + " | " if destino["nota_cos"] else "") + \
                "Enlazada con ClickUp %s el %s por clickup_ingress (confianza %.2f): %s" % (
                    cid, datetime.date.today().isoformat(), conf, dec.get("motivo") or "")
            vistos[cid] = destino.get("id")
            cambios = True
            informe["vinculadas"] += 1
            informe["detalle"].append({"clickup_id": cid, "accion": "vincular",
                                       "tarea_cos": destino.get("id"),
                                       "confianza": conf, "motivo": dec.get("motivo")})
            continue

        if accion == "nueva" and conf >= UMBRAL_NUEVA:
            nid = _nuevo_id(tareas, reservados)
            reservados.append(nid)
            _accion, _fuente_accion = _accion_inicial(tc, token)
            est_cu = str((tc.get("status") or {}).get("status") or "").lower()
            _est_nueva = ENTRANTE.get(est_cu, "inbox")
            if est_cu in ("stand by",):
                _est_nueva = "waiting"
            nueva = {
                "id": nid, "ws": WS_DESTINO,
                "titulo": tc.get("name") or "(sin titulo en ClickUp)",
                "estado": _est_nueva,
                # 11/12/2026 (D9, pasada de control): ClickUp da la prioridad en minusculas
                # (urgent/high/normal/low) y la base solo admite Critical/High/Normal/Low. Con el
                # valor crudo el nucleo rechazaba el alta (CHECK de prioridad) y la tarea se perdia
                # en la pasada siguiente: es la causa de las altas "perdidas por el camino".
                "prioridad": {"urgent": "Critical", "high": "High", "normal": "Normal", "low": "Low"}.get(
                    str((tc.get("priority") or {}).get("priority") or "normal").strip().lower(), "Normal"),
                "origen": "clickup",
                "clickup_id": cid,
                "clickup_url": tc.get("url"),
                "creada": datetime.date.today().isoformat(),
                "actualizada": datetime.date.today().isoformat(),
                "dependencias": [],
                "siguiente_accion": _accion,
                "nota_cos": "Creada por clickup_ingress el %s desde ClickUp %s "
                            "(confianza %.2f): %s"
                            % (datetime.date.today().isoformat(), cid, conf,
                               dec.get("motivo") or ""),
            }
            if tc.get("due_date"):
                try:
                    nueva["deadline"] = datetime.datetime.fromtimestamp(
                        int(tc["due_date"]) / 1000).date().isoformat()
                except Exception:
                    pass
            tareas.append(nueva)
            por_id[nid] = nueva
            vistos[cid] = nid
            cambios = True
            informe["nuevas"] += 1
            informe["detalle"].append({"clickup_id": cid, "accion": "nueva",
                                       "tarea_cos": nid, "confianza": conf,
                                       "siguiente_accion_de": _fuente_accion,
                                       "motivo": dec.get("motivo")})
            continue

        # por debajo del umbral, o accion que no reconozco
        _escribir(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                  {"clickup_id": cid, "titulo": tc.get("name"),
                   "lista": (tc.get("list") or {}).get("name"),
                   "propuesta": dec,
                   "umbral": UMBRAL_NUEVA if accion == "nueva" else UMBRAL,
                   "motivo": "confianza %.2f por debajo del umbral %.2f"
                             % (conf, UMBRAL_NUEVA if accion == "nueva" else UMBRAL) if accion in
                             ("vincular", "nueva", "ignorar")
                             else "accion no reconocida: %r" % accion,
                   "candidatas": [c.get("id") for c in cands]})
        # Sellado: el caso queda escrito en revisar/ para Benjamin y no se le
        # vuelve a preguntar al modelo cada media hora.
        vistos[cid] = "revisar"
        informe["revisar"] += 1

    # --- 4. el otro sentido: lo que nacio en el CoS y aun no existe en ClickUp
    informe["altas"] = 0
    try:
        if _altas(tareas, token, informe):
            cambios = True
    except Exception as e:
        informe["altas_error"] = str(e)[:200]

    # --- 5. escribir, con copia de seguridad previa
    if cambios:
        datos["tasks"] = tareas
        # guardar_todo se niega a escribir menos tareas de las que hay en disco
        # y exige archivar antes. Si no puede, no escribe: mejor una etapa rota
        # que un Tablero vaciado en silencio.
        guardar_todo(TODO, datos, ARCHIV, sello, "ingress")

    if _reintentar_ms:
        _t = min(_reintentar_ms) - 1
        tope_ms = _t if tope_ms is None else min(tope_ms, _t)
    # Lo que se volvio a juzgar y sigue sin veredicto (en cola del Scan, tope de
    # pasada) no vuelve a llegar por la marca de agua: su fecha es vieja. Queda
    # como 'rejuzgar' y se trae por id en la pasada siguiente.
    for cid in _rejuzgados:
        if cid not in vistos:
            vistos[cid] = "rejuzgar"
    _sellar(estado, entrantes, vistos, tope_ms)
    for cid, d in list(DECIS_MANUAL.items()):
        if vistos.get(cid) not in (None, "revisar"):
            _archivar(DECISIONES, d["_fichero"])
    _limpiar_revisar(vistos)
    informe.pop("_datos", None); informe.pop("_sello", None)
    _escribir(INFORME, informe)
    return {"ok": True, "consultadas": informe["consultadas"],
            "vinculadas": informe["vinculadas"], "nuevas": informe["nuevas"],
            "ignoradas": informe["ignoradas"], "no_tareas": informe.get("no_tareas", 0),
            "revisar": informe["revisar"],
            "altas": informe.get("altas", 0)}


def _altas(tareas, token, informe):
    """CoS -> ClickUp al nacer. Devuelve True si toco master_todo.

    Esto es lo que hace que el emparejamiento deje de hacer falta: si cada tarea
    EPH nace ya con su tarjeta, nunca hay que adivinar cual es. El 20/09/2026 la
    medicion fue tajante — 233 contra 7.542, mejor parecido 0,66 y falso. La
    unica cura de verdad es no crear el problema.
    """
    # LA FRONTERA. La v1 comprobaba lst["team_id"], que GET /list NO devuelve:
    # la comprobacion era un no-op y cualquier lista mal puesta en config.json
    # habria creado tareas fuera del workspace permitido. Ahora se resuelve el
    # espacio de la lista y se exige que ese espacio pertenezca al workspace.
    # Falla CERRADO: si no se puede demostrar, no se crea nada.
    try:
        lst = _get("/list/%s" % LISTA_ALTAS, token)
        espacio = str((lst.get("space") or {}).get("id") or "")
        espacios = {str(e.get("id")) for e in
                    (_get("/team/%s/space?archived=false" % WORKSPACE, token).get("spaces") or [])}
    except Exception as e:
        informe["altas_error"] = ("no se pudo comprobar que la lista destino %s este en "
                                  "el workspace %s (%s); no se crea nada"
                                  % (LISTA_ALTAS, WORKSPACE, e))
        return False
    if not espacio or espacio not in espacios:
        informe["altas_error"] = ("la lista destino %s vive en el espacio %r, que NO "
                                  "pertenece al workspace %s. No se crea nada."
                                  % (LISTA_ALTAS, espacio or "?", WORKSPACE))
        return False

    candidatas = []
    _retenidas = []
    for t in tareas:
        if t.get("ws") != WS_DESTINO or t.get("archivado"):
            continue
        if (t.get("clickup_id") or "").strip():
            continue
        if (t.get("estado") or "") in ("done", "cancelled"):
            continue
        # 22/10/2026 (Benjamin): una tarea desvinculada porque la tarjeta es de otro
        # no vuelve a ClickUp con una tarjeta nueva a su nombre.
        if t.get("clickup_id_desvinculado"):
            continue
        # 04/11/2026 (Benjamin): el CoS no crea tareas para otros. Una tarea que
        # nace en waiting suele ser un compromiso de un tercero: no recibe tarjeta
        # a nombre de Benjamin. Si pasa a next o in_progress, entra en esa pasada.
        if (t.get("estado") or "") == "waiting":
            continue
        # 05/11/2026 (Benjamin): una tarea nacida de una reunion (ID ...-R<n>) espera
        # 48 h antes de recibir tarjeta. En ese tiempo suele llegar la tarjeta ACTA
        # de Xavi (notas de Gemini) y clickup_ingress la enlaza; asi no nacen dos
        # tarjetas para la misma accion (Albacete 26/10, Brasil RQ 04/11).
        if re.search(r"-R\d+$", t.get("id") or ""):
            try:
                _cr = datetime.date.fromisoformat((t.get("creada") or "")[:10])
                if (datetime.date.today() - _cr).days < 2:
                    continue
            except ValueError:
                pass
        if (t.get("creada") or "") < ALTAS_DESDE:
            continue
        # 11/12/2026 (D6 conectado, Benjamin): empresa sin confirmar = sin tarjeta, y la
        # regla de ~/cos/cos/reglas/frontera.py (origen + nombres exclusivos de NEX y WM).
        if t.get("ws_sin_confirmar"):
            continue
        try:
            import sys as _sys
            _c = os.path.expanduser("~/cos")
            if _c not in _sys.path:
                _sys.path.insert(0, _c)
            from cos.reglas import frontera as _fr
            from cos import config as _cfgcos
            _okd6, _motd6 = _fr.puede_crear_tarjeta(t, _cfgcos.frontera())
        except Exception as _e:
            _okd6, _motd6 = False, "frontera D6 no disponible (%s): no se crea tarjeta" % _e
        if not _okd6:
            _retenidas.append({"id": t.get("id"), "titulo": (t.get("titulo") or "")[:120],
                               "motivo": "D6: " + _motd6})
            continue
        # 19/11/2026 (Benjamin, COS-20261119-S1): segunda llave. El ws lo puede
        # haber puesto un modelo; ws_frontera mira el texto y el origen.
        try:
            import ws_frontera as _wf
            _acc, _mot = _wf.revisar_alta(t)
        except Exception as _e:
            _acc, _mot = "retener", "ws_frontera fallo (%s): no se crea nada" % _e
        if _acc == "no":
            continue
        if _acc == "retener":
            _retenidas.append({"id": t.get("id"), "titulo": t.get("titulo"),
                               "motivo": _mot, "creada": t.get("creada")})
            continue
        candidatas.append(t)

    # Retenidas: se reescriben en cada pasada (escritor unico: este modulo).
    # Salen en «Hoy» y en sesion_delta --siguiente; Benjamin decide con --alta.
    try:
        _ruta_ret = os.path.join(BASE, "altas_retenidas.json")
        _antes = {x.get("id") for x in (_leer(_ruta_ret, {}).get("retenidas") or [])}
        import ws_frontera as _wf2
        for _x in _retenidas:
            if _x["id"] not in _antes:
                _wf2.registrar(_x["id"], "clickup_ingress._altas", [("retenida", _x["motivo"])], _x["titulo"])
        _escribir(_ruta_ret, {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
                              "retenidas": _retenidas})
        informe["altas_retenidas"] = len(_retenidas)
    except Exception as _e:
        informe["altas_retenidas_error"] = str(_e)[:200]
    creadas = 0
    for t in candidatas[:MAX_ALTAS]:
        cuerpo = {"name": (t.get("titulo") or "")[:255],
                  # Sin assignees la tarjeta es invisible para la consulta de
                  # este mismo modulo (assignees[]=Benjamin): se crearia otra en
                  # cada pasada y el abgleich no aplicaria jamas a lo propio.
                  "assignees": [int(BENJAMIN)],
                  "description": "Creada por el AI-CoS (%s). Siguiente accion: %s"
                                 % (t.get("id"), t.get("siguiente_accion") or "sin registrar")}
        if t.get("deadline"):
            try:
                d = datetime.date.fromisoformat(t["deadline"])
                cuerpo["due_date"] = int(datetime.datetime(d.year, d.month, d.day,
                                                           18, 0).timestamp() * 1000)
            except Exception:
                pass
        try:
            nueva = _post("/list/%s/task" % LISTA_ALTAS, token, cuerpo)
        except Exception as e:
            informe["detalle"].append({"tarea_cos": t.get("id"), "accion": "alta_fallida",
                                       "motivo": str(e)[:200]})
            continue
        t["clickup_id"]  = str(nueva.get("id"))
        t["clickup_url"] = nueva.get("url")
        t["actualizada"] = datetime.date.today().isoformat()
        creadas += 1
        # Se guarda AQUI, no al final. Entre el POST y el guardado puede morir la
        # pasada (el portatil se duerme, launchd la mata) y entonces la tarjeta
        # existe en ClickUp sin que el Tablero lo sepa: la pasada siguiente la
        # volveria a crear, diez por pasada, indefinidamente.
        try:
            guardar_todo(TODO, informe["_datos"], ARCHIV, informe["_sello"], "alta")
        except PuenteError as e:
            informe["detalle"].append({"tarea_cos": t.get("id"), "accion": "alta_sin_guardar",
                                       "clickup_id": t["clickup_id"], "motivo": str(e)})
            return True
        informe["detalle"].append({"tarea_cos": t.get("id"), "accion": "alta",
                                   "clickup_id": t["clickup_id"]})
    informe["altas"] = creadas
    informe["altas_pendientes"] = max(0, len(candidatas) - creadas)
    return creadas > 0


def _sellar(estado, entrantes, vistos, tope_ms=None):
    ms = [int(t.get("date_updated") or 0) for t in entrantes if t.get("date_updated")]
    if ms:
        # date_updated_gt de ClickUp se comporta como >=, no como >. Observado el
        # 21/09/2026: la tarjeta mas reciente (86c9fb0f5) volvia en CADA pasada,
        # 27 avisos identicos en 14 horas. Por eso la marca avanza un milisegundo.
        nuevo = max(ms) + 1
        if tope_ms is not None:
            nuevo = min(nuevo, tope_ms)
        # la marca nunca retrocede
        estado["ultimo_ms"] = max(int(estado.get("ultimo_ms") or 0), nuevo)
    estado["vistos"] = vistos
    estado["sellado"] = datetime.datetime.now().isoformat(timespec="seconds")
    _escribir(ESTADO, estado)


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
