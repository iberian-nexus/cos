#!/usr/bin/env python3
"""AI-CoS F2 — Config compartida. Código y outputs viven en Drive (AI-CoS);
credenciales y venv viven SOLO en ~/.aicos (nunca sincronizado)."""
import json, os, datetime

HOME = os.path.expanduser("~")
AICOS_LOCAL = os.path.join(HOME, ".aicos")           # secretos + venv + logs
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
AICOS_ROOT = os.path.dirname(SCRIPTS_DIR)             # .../Meine Ablage/AI-CoS
CONFIG_PATH = os.path.join(SCRIPTS_DIR, "config.json")
LOG_PATH = os.path.join(AICOS_LOCAL, "pipeline.log")

DEFAULT_CONFIG = {
    "calendar_map": {
        "benjamin@iberian-nexus.com": "NEXUS",
        "b.bartsch@ephemerallgroup.com": "EPH",
        "benjamin@whymalaga.com": "WM",
    },
    "mail_accounts": {
        "eph": {"email": "b.bartsch@ephemerallgroup.com", "ws_folder": "WS_Ephemerall"},
        "wm": {"email": "benjamin@whymalaga.com", "ws_folder": "WS_WhyMalaga"},
    },
    "mail_lookback_days": 2,
    "mail_max_messages": 40,
    "snippet_chars": 300,
    "body_excerpt_chars": 1500,
}

def load_config():
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        return dict(DEFAULT_CONFIG)
    with open(CONFIG_PATH) as f:
        return json.load(f)

def log(msg):
    os.makedirs(AICOS_LOCAL, exist_ok=True)
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    with open(LOG_PATH, "a") as f:
        f.write(f"{stamp} {msg}\n")
    print(msg)


# ---------------------------------------------------------------------------
# ENTREGABLES — raíl correcto: sistema de ficheros del Mac (Google Drive Desktop).
# El conector Drive de la nube solo habla con benjamin@iberian-nexus.com; usarlo
# para entregables de EPH/WM deja el documento en propiedad de la cuenta de Nexus.
# Los entregables se crean como fichero NATIVO (.docx/.pptx/.xlsx/.pdf) dentro de
# deliver_path(ws, destino). AI-CoS/WS_* es espacio de trabajo, NO almacén de entregables.
# ---------------------------------------------------------------------------

# --- resolucion de destinos: ID de Drive primero ---------------------------
#
# Drive para escritorio guarda en cada carpeta un atributo extendido con su ID —
# el mismo que aparece en drive.google.com/drive/folders/<ID>. Ese ID no cambia
# cuando renombran la carpeta, la mueven o le quitan el numero. Es la unica
# referencia estable que tenemos, y se lee del disco: no hace falta API ni
# credenciales de la cuenta de Ephemerall.
#
# Orden de resolucion, de mas a menos estable:
#   1. id     -> se busca el ID por el arbol (profundidad 3)
#   2. ruta   -> codigo con comodin: '02_*' casa con la unica que empiece por 02_
#   3. nombre -> nombre literal completo
# Si ninguno resuelve, se lanza excepcion. Nunca se adivina ni se entrega en la raiz.

XATTR_ID = "com.google.drivefs.item-id#S"
PROFUNDIDAD_MAX = 3


def drive_id(path):
    """ID de Drive de una carpeta, o None si el atributo no esta disponible."""
    try:
        return os.getxattr(path, XATTR_ID).decode("utf-8", "replace").strip()
    except Exception:
        return None


def buscar_por_id(base, item_id, profundidad=PROFUNDIDAD_MAX):
    """Primera carpeta bajo `base` cuyo ID de Drive coincida. Anchura primero."""
    nivel = [base]
    for _ in range(max(1, profundidad)):
        siguiente = []
        for d in nivel:
            try:
                hijos = sorted(os.listdir(d))
            except OSError:
                continue
            for n in hijos:
                p = os.path.join(d, n)
                if not os.path.isdir(p):
                    continue
                if drive_id(p) == item_id:
                    return p
                siguiente.append(p)
        if not siguiente:
            break
        nivel = siguiente
    return None


def _resolver_segmento(base, patron):
    """Un segmento de ruta. Si acaba en '*', casa por codigo. Nunca adivina."""
    exacto = os.path.join(base, patron)
    if os.path.isdir(exacto):
        return exacto
    if not patron.endswith("*"):
        raise FileNotFoundError("No existe: %s" % exacto)
    prefijo = patron[:-1].lower()
    try:
        candidatos = sorted(n for n in os.listdir(base)
                            if n.lower().startswith(prefijo)
                            and os.path.isdir(os.path.join(base, n)))
    except OSError as e:
        raise FileNotFoundError("No se puede listar %s: %s" % (base, e))
    if len(candidatos) == 1:
        return os.path.join(base, candidatos[0])
    if not candidatos:
        raise FileNotFoundError("Ninguna carpeta empieza por '%s' en %s" % (patron[:-1], base))
    raise ValueError("El codigo '%s' casa con %d carpetas en %s: %s — hay codigos "
                     "duplicados, hay que arreglarlo en Drive" % (patron[:-1], len(candidatos), base, candidatos))


def _por_ruta(root, rel):
    p = root
    for seg in str(rel).split("/"):
        if seg:
            p = _resolver_segmento(p, seg)
    return p


def resolver_destino(root, spec):
    """spec = str (ruta literal o con comodin) o dict {id, ruta, nombre}.

    Devuelve (path, como_se_resolvio).
    """
    if not isinstance(spec, dict):
        return _por_ruta(root, spec), "ruta"

    fallos = []
    item_id = spec.get("id")
    if item_id:
        if drive_id(root) is None:
            fallos.append("los IDs de Drive no son legibles en este montaje")
        else:
            p = buscar_por_id(root, item_id)
            if p:
                return p, "id de Drive"
            fallos.append("el ID %s no aparece bajo la raiz (¿carpeta movida fuera "
                          "o borrada?)" % item_id)

    for clave, etiqueta in (("ruta", "codigo"), ("nombre", "nombre literal")):
        rel = spec.get(clave)
        if not rel:
            continue
        try:
            return _por_ruta(root, rel), etiqueta
        except Exception as e:
            fallos.append("%s '%s': %s" % (etiqueta, rel, e))

    raise FileNotFoundError("no resuelve — " + " | ".join(fallos))


def resolver_root(ws_cfg):
    """Raiz de la unidad. Si la ruta ya no existe, se busca por root_id entre las
    unidades compartidas hermanas: cubre el caso de que renombren la unidad."""
    root = ws_cfg["root"]
    if os.path.isdir(root):
        return root
    rid = ws_cfg.get("root_id")
    if rid:
        padre = os.path.dirname(root)
        if os.path.isdir(padre):
            p = buscar_por_id(padre, rid, profundidad=1)
            if p:
                return p
    raise FileNotFoundError(
        "root no accesible y root_id no encontrado — ¿Drive Desktop montado?: %s" % root)


def deliver_path(ws, destino=None, crear=False):
    """Devuelve la ruta absoluta de entrega en el Drive del proyecto.

    ws      : 'eph' | 'wm' | 'nexus'
    destino : clave de deliver_map[ws]['destinos'] (None -> la raíz del proyecto)
    crear   : crear la carpeta si falta. Por defecto False — la regla S6 obliga a
              proponer destino y esperar OK de Benjamin antes de crear carpetas.

    Lanza excepción en vez de adivinar: un destino no mapeado es una pregunta
    para Benjamin, no una carpeta nueva.
    """
    cfg = load_config()
    dm = cfg.get("deliver_map", {})
    if ws not in dm:
        raise ValueError(
            f"deliver_map: workspace desconocido '{ws}'. Definidos: {sorted(dm)}")
    root = resolver_root(dm[ws])
    if destino is None:
        return root
    destinos = dm[ws].get("destinos", {})
    if destino not in destinos:
        raise ValueError(
            f"deliver_map[{ws}]: destino '{destino}' no mapeado. "
            f"Definidos: {sorted(destinos)}. Regla S6: proponer a Benjamin y esperar OK.")
    spec = destinos[destino]
    try:
        path, _como = resolver_destino(root, spec)
        return path
    except Exception as e:
        if not crear:
            raise FileNotFoundError(
                f"deliver_map[{ws}].destinos['{destino}'] no resuelve bajo {root}: {e}. "
                f"usar crear=True solo con OK de Benjamin (S6).")
    # crear=True: solo se crea un nombre literal; un ID o un codigo no se inventan
    literal = spec.get("nombre") if isinstance(spec, dict) else spec
    if not literal or "*" in str(literal):
        raise ValueError(
            f"No se puede CREAR el destino '{destino}': se identifica por ID o por codigo "
            f"y crearlo inventaria el nombre de una carpeta ajena. Crear a mano en Drive.")
    path = os.path.join(root, literal)
    os.makedirs(path, exist_ok=True)
    return path


def deliver_check():
    """Diagnóstico: estado de cada raíz y destino del deliver_map."""
    cfg = load_config()
    out = []
    for ws, d in cfg.get("deliver_map", {}).items():
        try:
            root = resolver_root(d)
            ok_root = True
        except Exception as e:
            root, ok_root = d["root"], False
            out.append((ws, "root", "%s -> %s" % (root, e), False, False))
        if ok_root:
            out.append((ws, "root", root, True, os.access(root, os.W_OK)))
        for k, sub in d.get("destinos", {}).items():
            if not ok_root:
                out.append((ws, k, "(root caido)", False, False)); continue
            try:
                p, como = resolver_destino(root, sub)
                ok = os.path.isdir(p)
                out.append((ws, k, "%s  [%s]" % (p, como), ok,
                            os.access(p, os.W_OK) if ok else False))
            except Exception as e:
                out.append((ws, k, str(e), False, False))
    return out

# ---------------------------------------------------------------------------
# JORNADA DE BENJAMIN (27/10/2026). Fuente unica del horario: config.json ->
# "jornada". timebox.py y mail_triage.py la leen por aqui; no hay otra franja
# valida escrita en codigo. El viernes tiene dos variantes: por defecto corto
# (Paloma trabaja); largo solo si ese viernes hay un evento de dia completo en
# availability.json (all_day_events) cuyo titulo casa con jornada.viernes_largo
# .clave (p.ej. "Paloma libre"). Nunca se adivina: sin evento, viernes corto.
# ---------------------------------------------------------------------------
import re as _re

def jornada(fecha, cfg=None, all_day_events=None):
    """(ini, fin) como 'HH:MM' para esa fecha (date, datetime o 'YYYY-MM-DD').
    None = sin jornada (fin de semana o dia sin entrada en config)."""
    if isinstance(fecha, str):
        fecha = datetime.date.fromisoformat(fecha[:10])
    elif isinstance(fecha, datetime.datetime):
        fecha = fecha.date()
    if cfg is None:
        cfg = load_config()
    j = cfg.get("jornada") or {}
    base = (j.get("dias") or {}).get(str(fecha.weekday()))
    if not base:
        return None
    if fecha.weekday() == 4:
        vl = j.get("viernes_largo") or {}
        clave, ventana = vl.get("clave"), vl.get("ventana")
        if clave and ventana:
            pat = _re.compile(clave, _re.I)
            f = fecha.isoformat()
            for ev in all_day_events or []:
                if str(ev.get("start", ""))[:10] == f and pat.search(str(ev.get("titulo") or "")):
                    return tuple(ventana)
    return tuple(base)


def almuerzo(cfg=None):
    """('14:00','15:00') o None si en config.jornada.almuerzo hay null."""
    if cfg is None:
        cfg = load_config()
    a = (cfg.get("jornada") or {}).get("almuerzo", ["14:00", "15:00"])
    return tuple(a) if a else None
