#!/usr/bin/env python3
"""AI-CoS F2 — Puente de entrega: mueve binarios desde 00_Global/deliver_queue/
al Drive del proyecto (EPH / WM / NEXUS) usando deliver_map + deliver_path.

Motivo: el Executor corre en la nube y solo tiene el conector Drive de
benjamin@iberian-nexus.com. No puede escribir en los Drives de EPH ni WM.
El Mac sí los tiene montados. El Executor deja el binario + un sidecar aquí,
y este script (dentro de run_pipeline, cada 30 min) lo coloca donde toca.

Contrato del sidecar  <nombre_exacto_del_binario>.deliver.json:
{
  "ws": "eph",                       # eph | wm | nexus
  "destino": "decks",                # clave de deliver_map[ws]['destinos']
  "task_id": "EPH-20260731-2",       # opcional; si está, se escribe delta de confirmación
  "archivar_previa": false           # false  -> no archiva nada
                                     # ["fichero.pptx", ...] -> mueve esos a _archiv/
}

Reglas duras:
  D1  El destino se resuelve SIEMPRE con deliver_path(). Nunca a mano.
  D2  Solo binarios. Un .gdoc/.gsheet/.gslides es un puntero JSON, no un
      documento: moverlo no cambia el propietario y produce exactamente el
      fallo silencioso que este puente existe para evitar. Se rechaza.
  D5  Destino no mapeado -> excepción -> el fichero va a error/, no se adivina.
  S3  Nunca se borra nada. Lo que falla se mueve a error/ con un .motivo.txt.
  S6  crear=False: si la carpeta destino no existe, es una pregunta para
      Benjamin, no un mkdir.
"""
import json, os, re, shutil, datetime, zipfile, errno, time, unicodedata

from config import AICOS_ROOT, deliver_path, log

QUEUE_DIR = os.path.join(AICOS_ROOT, "00_Global", "deliver_queue")
ERROR_DIR = os.path.join(QUEUE_DIR, "error")
RETENIDOS_DIR = os.path.join(QUEUE_DIR, "retenidos")
ENTIDADES = os.path.join(AICOS_ROOT, "00_Global", "entidades.json")
OVERRIDES = os.path.join(AICOS_ROOT, "2_Ajustes", "entidades_overrides.jsonl")  # D9

# P08 (06/08/2026) — filtro de confidencialidad S4 antes de entregar.
# Dos redes: (1) patron de IDs de tarea ajenos al destino (cero mantenimiento;
# habria cazado la fuga real de MakeOrBuy: "NEX-20260721-1/2/3" en el Drive EPH);
# (2) entidades exclusivas de otro workspace segun entidades.json (cosecha
# automatica de entidades_harvest.py; habria cazado "Mila"). Un hit retiene la
# entrega en retenidos/ y el pipeline avisa. Override: "override_confidencialidad":
# true en el sidecar -> se entrega igualmente y las entidades del hit pasan a
# "compartidas" (se aprende del override, no se repite el falso positivo).
WS_FILTRO = {"eph": "EPH", "wm": "WM", "nexus": "NEXUS"}
RE_ID_TAREA = re.compile(r"\b(EPH|WM|NEX|NEXUS|COS|TRD)-(?:CU-)?\d{6,8}\b")
LITERALES_WS = {"NEXUS": "NEXUS", "IBERIAN NEXUS": "NEXUS", "WHYMALAGA": "WM",
                "EPHEMERALL": "EPH", "AI-COS": "COS"}
ID2WS = {"EPH": "EPH", "WM": "WM", "NEX": "NEXUS", "NEXUS": "NEXUS", "COS": "COS", "TRD": "TRD"}

# COS-20261014-S6 — errores TRANSITORIOS de Google Drive para escritorio. Un fichero
# que Drive esta sincronizando devuelve EIO/EAGAIN/EDEADLK/ECONNRESET/ETIMEDOUT
# durante segundos o minutos. Antes eso se trataba como rechazo definitivo y la
# entrega iba a error/ (mismo fallo que compact_deltas arreglo el 04/09). Ahora:
# 3 intentos con espera corta; si sigue, se DEJA en la cola y se cuenta la pasada.
# Solo tras PASADAS_MAX pasadas seguidas fallando (6 x 30 min = 3 h) va a error/.
REINTENTOS_FICHERO = os.path.join(AICOS_ROOT, "00_Global", "deliver_reintentos.json")
INTENTOS = 3
ESPERA_S = 2.0            # 2 s, 4 s entre intentos
PASADAS_MAX = 6
ERRNO_TRANSITORIOS = {errno.EIO, errno.EAGAIN, errno.EDEADLK, errno.ECONNRESET,
                      errno.ETIMEDOUT, errno.EBUSY, errno.EINTR,
                      5, 11, 16, 35, 54, 60}     # numeros macOS (35 EAGAIN, 54 ECONNRESET, 60 ETIMEDOUT)
RE_TRANSITORIO = re.compile(r"resource temporarily unavailable|connection reset|timed out|"
                            r"input/output error|deadlock|resource busy|interrupted system call", re.I)


class LecturaTransitoria(Exception):
    """Lectura fallida por un error de E/S que probablemente se cura solo."""


def _es_transitorio(e):
    if not isinstance(e, OSError):
        return False
    if isinstance(e, (FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError)):
        return False
    return e.errno in ERRNO_TRANSITORIOS or bool(RE_TRANSITORIO.search(str(e)))


def _con_reintentos(fn, que):
    """Ejecuta fn() hasta INTENTOS veces si falla con un error transitorio.
    Si sigue fallando, lanza LecturaTransitoria. Otros errores pasan tal cual."""
    ultimo = None
    for k in range(1, INTENTOS + 1):
        try:
            r = fn()
            if ultimo is not None:
                log("deliver_queue: %s — leido al intento %d/%d tras error transitorio (%s)"
                    % (que, k, INTENTOS, ultimo))
            return r
        except OSError as e:
            if not _es_transitorio(e):
                raise
            ultimo = e
            if k < INTENTOS:
                time.sleep(ESPERA_S * k)
    raise LecturaTransitoria("%s: %s" % (que, ultimo))


def _leer_reintentos():
    try:
        with open(REINTENTOS_FICHERO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _guardar_reintentos(d):
    try:
        tmp = REINTENTOS_FICHERO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, REINTENTOS_FICHERO)
    except Exception as e:
        log("deliver_queue: no pude guardar contador de reintentos (%s)" % e)


def _aplazar(reint, clave, binario, sidecar, err):
    """Cuenta una pasada fallida por E/S transitoria. True = sigue en cola;
    False = agoto PASADAS_MAX y se ha movido a error/."""
    ahora = datetime.datetime.now().isoformat(timespec="minutes")
    r = reint.get(clave) or {"n": 0, "primero": ahora}
    r.update({"n": int(r.get("n", 0)) + 1, "ultimo": ahora, "error": str(err)[:300]})
    reint[clave] = r
    if r["n"] >= PASADAS_MAX:
        reint.pop(clave, None)
        _a_error(binario, sidecar,
                 "error de lectura transitorio que no se cura: %d pasadas seguidas fallando desde %s "
                 "(Google Drive no suelta el fichero). Ultimo error: %s. "
                 "Si el fichero abre bien en Finder, devuelvelo a deliver_queue/ con su sidecar."
                 % (r["n"], r.get("primero"), err))
        return False
    log("deliver_queue APLAZADO %s: pasada %d/%d con error transitorio, se reintenta en la proxima (%s)"
        % (clave, r["n"], PASADAS_MAX, err))
    return True


def _texto_entregable(path, estricto=False):
    """Texto plano best-effort: ficheros de texto directos; zip de Office
    (xlsx/docx/pptx) -> XML interno sin etiquetas.
    estricto=True (lo usa run()): un error TRANSITORIO de E/S se propaga en vez de
    devolver "" — un texto vacio por un fallo de lectura dejaba pasar la entrega
    SIN filtro S4."""
    try:
        if zipfile.is_zipfile(path):
            partes = []
            with zipfile.ZipFile(path) as z:
                for n in z.namelist():
                    if n.endswith((".xml", ".rels")) and ("sharedStrings" in n or "document" in n
                                                          or "slide" in n or "sheet" in n):
                        try:
                            partes.append(re.sub(rb"<[^>]+>", b" ", z.read(n)).decode("utf-8", "ignore"))
                        except Exception:
                            continue
            return "\n".join(partes)
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "ignore")
    except Exception as e:
        if estricto and _es_transitorio(e):
            raise
        log("deliver_queue AVISO: no se pudo leer %s para el filtro (%s)" % (path, e))
        return ""


# COS-20261014-S9 — coincidencia por PALABRA COMPLETA y dominios exactos.
# Antes: r"\b" + clave + r"\b" sobre el texto. \b trata "-", "." y "@" como frontera,
# asi que el literal NEXUS saltaba dentro de "benjamin@iberian-nexus.com" (retencion
# Madridejos 23/09). Ahora:
#  - palabra/frase: frontera de palabra, pero se IGNORA la coincidencia si cae en la
#    parte de DOMINIO de un email o de un host (x.tld). La parte local de un email
#    (jvgarig@...) sigue contando: es un contacto. Los dominios ajenos los caza su
#    propia entidad-dominio (abajo), no la palabra suelta.
#  - dominio (clave tipo x.tld): dominio exacto o subdominio (sub.x.tld, @x.tld);
#    no "mi-x.tld" ni "x.tld.mx".
#  - texto y clave sin acentos y en minusculas (Malaga == Málaga).
RE_DOMINIO = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
RE_HOST = re.compile(r"^[\w-]+(\.[\w-]+)*\.[a-z]{2,}$")
_PAT_CACHE = {}


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _en_dominio(bajo, ini, fin):
    """True si [ini, fin) cae dentro del dominio de un email o de un host."""
    a, b = ini, fin
    while a > 0 and (bajo[a - 1].isalnum() or bajo[a - 1] in "_.-@"):
        a -= 1
    while b < len(bajo) and (bajo[b].isalnum() or bajo[b] in "_.-@"):
        b += 1
    tok = bajo[a:b].strip(".-")
    a = bajo.find(tok, a)
    if "@" in tok:
        return ini >= a + tok.rindex("@") + 1
    return bool(RE_HOST.match(tok))


def _aparece(clave, bajo):
    """clave y bajo ya normalizados (_norm)."""
    c = clave.strip()
    pat = _PAT_CACHE.get(c)
    if pat is None:
        if RE_DOMINIO.match(c):
            pat = re.compile(r"(?<![\w-])" + re.escape(c) + r"(?![\w-]|\.[a-z0-9])")
        else:
            pat = re.compile(r"(?<!\w)" + re.escape(c) + r"(?!\w)")
        _PAT_CACHE[c] = pat
    for m in pat.finditer(bajo):
        if RE_DOMINIO.match(c) or not _en_dominio(bajo, m.start(), m.end()):
            return True
    return False


_OVR_CACHE = {"mtime": None, "data": (set(), {})}


def _overrides():
    """(compartidas, ws_extra{clave: set(ws)}) leidos de entidades_overrides.jsonl en
    caliente (cache por mtime). Antes solo llegaban al filtro via entidades_harvest
    -> entidades.json; un override nuevo no actuaba hasta la siguiente cosecha."""
    try:
        mt = os.path.getmtime(OVERRIDES)
    except OSError:
        return set(), {}
    if _OVR_CACHE["mtime"] == mt:
        return _OVR_CACHE["data"]
    comp, extra = set(), {}
    try:
        for line in open(OVERRIDES, encoding="utf-8"):
            try:
                o = json.loads(line)
            except Exception:
                continue
            k = _norm(o.get("entidad_clave", "")).strip()
            if not k:
                continue
            if o.get("accion") == "ws_extra":
                extra.setdefault(k, set()).update(str(w).upper() for w in o.get("ws", []))
            else:   # misma semantica que entidades_harvest: lo que no es ws_extra = compartida
                comp.add(k)
    except Exception as e:
        log("deliver_queue AVISO: overrides ilegibles (%s)" % e)
    _OVR_CACHE.update({"mtime": mt, "data": (comp, extra)})
    return comp, extra


def remedio_override(clave, ws_destino, ts=None):
    """Linea EXACTA a anadir a entidades_overrides.jsonl para que `clave` deje de
    bloquear entregas a ws_destino (membresia, no barra libre: igual que un override)."""
    destino = WS_FILTRO.get(str(ws_destino).lower(), str(ws_destino).upper())
    # clave en minusculas pero CON acentos: entidades_harvest compara la clave en crudo.
    return json.dumps({"ts": ts or datetime.datetime.now().isoformat(timespec="seconds"),
                       "entidad_clave": str(clave).strip().lower(), "accion": "ws_extra",
                       "ws": [destino], "origen": "benjamin_remedio_S4"}, ensure_ascii=False)


def _filtro_confidencialidad(binario, ws_destino, estricto=False):
    """Devuelve lista de hits [{tipo, valor, ws_origen}]. Vacia = limpio."""
    destino = WS_FILTRO.get(ws_destino, str(ws_destino).upper())
    texto = _texto_entregable(binario, estricto=estricto)
    if not texto:
        return []
    hits, vistos = [], set()

    for m in RE_ID_TAREA.finditer(texto):
        ws_id = ID2WS.get(m.group(1))
        if ws_id and ws_id != destino and m.group(0) not in vistos:
            vistos.add(m.group(0))
            hits.append({"tipo": "id_tarea", "valor": m.group(0), "ws_origen": ws_id})

    bajo = _norm(texto)
    compartidas, ws_extra = _overrides()
    for lit, ws_lit in LITERALES_WS.items():
        k = _norm(lit)
        # Literales de workspace: solo los suelta un ws_extra para ESTE destino; un
        # "compartida" global (p.ej. LIBERAR-S4 "ephemerall" del 09/09) no basta.
        if ws_lit == destino or destino in ws_extra.get(k, ()):
            continue
        if lit not in vistos and _aparece(k, bajo):
            vistos.add(lit)
            hits.append({"tipo": "literal_ws", "valor": lit, "ws_origen": ws_lit, "clave": k})

    try:
        with open(ENTIDADES) as f:
            entidades = json.load(f).get("entidades", [])
    except Exception:
        entidades = []   # sin lista no se bloquea por entidades; las otras dos redes siguen
    for e in entidades:
        if e.get("compartida") or destino in e.get("ws", []):
            continue
        k = _norm(e.get("clave", "")).strip()
        if k in compartidas or destino in ws_extra.get(k, ()):
            continue   # override aun no cosechado en entidades.json
        if "COS" in e.get("ws", []):
            continue   # el propio sistema no es una entidad de cliente
        clave = e.get("clave", "")
        if len(clave) < 4 and " " not in clave:
            continue   # palabras cortas sueltas: demasiado falso positivo
        if clave not in vistos and _aparece(k, bajo):
            vistos.add(clave)
            hits.append({"tipo": "entidad", "valor": e.get("nombre", clave),
                         "ws_origen": "/".join(e.get("ws", [])), "clave": k})
    return hits


def _ensamblar(binario, sidecar, spec):
    """P-ensamblar (10/08/2026): binarios grandes llegan TROCEADOS como ficheros de
    texto base64 (<nombre>.parteNN.b64) porque una sesion cloud no puede re-emitir
    mas de ~33K caracteres de base64 sin perder trozos EN SILENCIO (techo medido:
    24 KB por llamada; asi se corrompio el Oriteral del 06/08). Este ensamblador
    junta, decodifica y verifica hash; el fichero resultante sigue el camino
    normal de la cola (filtro S4 incluido).
    Devuelve True si el binario quedo listo; False si hay que saltar esta pasada."""
    import base64, hashlib
    ens = spec.get("ensamblar") or {}
    n = int(ens.get("partes") or 0)
    if n < 1 or not ens.get("sha256") or not ens.get("bytes"):
        _a_error(None, sidecar, "sidecar con 'ensamblar' invalido: faltan partes/sha256/bytes")
        return False
    partes = ["%s.parte%02d.b64" % (binario, i) for i in range(1, n + 1)]
    ausentes = [os.path.basename(pp) for pp in partes if not os.path.isfile(pp)]
    if ausentes:
        # partes aun sincronizando: se salta esta pasada. Con >2h, fallo ruidoso.
        edad_h = (datetime.datetime.now().timestamp() - os.path.getmtime(sidecar)) / 3600
        if edad_h > 2:
            _a_error(None, sidecar,
                     "ensamblaje incompleto tras %.1f h: faltan %s. El productor debe resubir las partes."
                     % (edad_h, ", ".join(ausentes)))
            for pp in partes:
                if os.path.isfile(pp):
                    shutil.move(pp, os.path.join(ERROR_DIR, os.path.basename(pp)))
        return False
    try:
        b64 = "".join("".join(open(pp).read().split()) for pp in partes)
        datos = base64.b64decode(b64, validate=True)
    except Exception as e:
        _a_error(None, sidecar, "ensamblaje: base64 ilegible (%s)" % e)
        for pp in partes:
            if os.path.isfile(pp):
                shutil.move(pp, os.path.join(ERROR_DIR, os.path.basename(pp)))
        return False
    sha = hashlib.sha256(datos).hexdigest()
    if len(datos) != int(ens["bytes"]) or sha != str(ens["sha256"]).lower():
        _a_error(None, sidecar,
                 "ensamblaje: verificacion fallida (bytes %d vs %s esperados; sha %s vs %s). "
                 "Alguna parte llego corrupta: resubir todas." % (len(datos), ens["bytes"], sha[:12], str(ens["sha256"])[:12]))
        for pp in partes:
            if os.path.isfile(pp):
                shutil.move(pp, os.path.join(ERROR_DIR, os.path.basename(pp)))
        return False
    tmp = binario + ".tmp"
    with open(tmp, "wb") as f:
        f.write(datos)
    os.replace(tmp, binario)
    os.makedirs(DONE_DIR, exist_ok=True)
    for pp in partes:
        shutil.move(pp, os.path.join(DONE_DIR, os.path.basename(pp)))
    log("deliver_queue ENSAMBLADO %s: %d partes -> %d bytes, sha OK" % (os.path.basename(binario), n, len(datos)))
    return True


def _retener(binario, sidecar, hits):
    os.makedirs(RETENIDOS_DIR, exist_ok=True)
    sidecar_dst = os.path.join(RETENIDOS_DIR, os.path.basename(sidecar)) if sidecar else None
    for pth in (binario, sidecar):
        if pth and os.path.exists(pth):
            shutil.move(pth, os.path.join(RETENIDOS_DIR, os.path.basename(pth)))
    nombre = os.path.basename(binario)
    with open(os.path.join(RETENIDOS_DIR, nombre + ".motivo.txt"), "w") as f:
        f.write("%s\nRETENIDO por filtro de confidencialidad S4 (P08). Hits:\n"
                % datetime.datetime.now().isoformat(timespec="seconds"))
        for h in hits:
            f.write(" - [%s] %s (workspace de origen: %s)\n" % (h["tipo"], h["valor"], h["ws_origen"]))
        ws = None
        try:
            ws = json.load(open(sidecar_dst)).get("ws") if sidecar_dst else None
        except Exception:
            pass
        f.write("Si es un falso positivo, anade a 2_Ajustes/entidades_overrides.jsonl estas lineas\n"
                "(una por termino; la siguiente pasada re-evalua retenidos/ y lo suelta si ya sale limpio):\n")
        for h in hits:
            if h["tipo"] == "id_tarea":
                f.write("   %s -> ID de tarea ajeno: no hay override; pide una version sin ese ID.\n" % h["valor"])
            elif ws:
                f.write("   %s\n" % remedio_override(h["valor"], ws))
    log("deliver_queue RETENIDO %s: %d hit(s) de confidencialidad" % (nombre, len(hits)))


def _registrar_overrides(hits, ws_destino):
    """Un override de Benjamin ensena MEMBRESIA, no barra libre: la entidad pasa a
    ser tambien legitima en el ws de ESTA entrega (ws_extra), no compartida global."""
    ts = datetime.datetime.now().isoformat(timespec="seconds")
    destino = WS_FILTRO.get(ws_destino, str(ws_destino).upper())
    with open(OVERRIDES, "a") as f:
        for h in hits:
            if h["tipo"] == "entidad":
                f.write(json.dumps({"ts": ts, "entidad_clave": h["valor"].lower(),
                                    "accion": "ws_extra", "ws": [destino]}, ensure_ascii=False) + "\n")


def _delta_retencion(retenciones):
    """El hit tambien se comenta en la tarea (peticion Benjamin 06/08): un delta
    update deja la retencion visible en el Tablero. Solo para task_id existentes
    (compact_deltas rechazaria esa op: desde COS-20261014-S6 solo esa, no el delta entero)."""
    try:
        with open(os.path.join(AICOS_ROOT, "00_Global", "master_todo.json")) as f:
            ids = {t.get("id") for t in json.load(f).get("tasks", [])}
    except Exception:
        ids = set()
    ts = datetime.datetime.now()
    ops = []
    for r in retenciones:
        tid = r.get("task_id")
        if not tid or tid not in ids:
            continue
        resumen = "; ".join("%s: %s" % (h["tipo"], h["valor"]) for h in r["hits"][:5])
        ops.append({"op": "update", "task": {
            "id": tid,
            "actualizada": ts.date().isoformat(),
            "siguiente_accion": "Benjamin: entrega '%s' RETENIDA por filtro de confidencialidad S4 (%s). "
                                "Ver deliver_queue/retenidos/%s.motivo.txt — falso positivo: devolver a la cola "
                                "con override_confidencialidad=true; fuga real: pedir version limpia."
                                % (r["fichero"], resumen, r["fichero"]),
        }})
    if not ops:
        return
    ruta = os.path.join(DELTAS_DIR, ts.strftime("%Y%m%d_%H%M%S") + "_retencion_delta.json")
    with open(ruta, "w") as f:
        json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "deliver_queue_retencion",
                   "ops": ops}, f, ensure_ascii=False, indent=1)
DONE_DIR = os.path.join(QUEUE_DIR, "done")
DELTAS_DIR = os.path.join(AICOS_ROOT, "00_Global", "todo_deltas")

# Punteros de Drive: JSON con doc_id, no ficheros reales.
PUNTEROS = (".gdoc", ".gsheet", ".gslides", ".gdraw", ".gform", ".gmap", ".gsite")
SIDECAR_SUF = ".deliver.json"


def _es_puntero(path):
    """True si el fichero es un stub de Google Drive en vez de un binario."""
    if path.lower().endswith(PUNTEROS):
        return True
    # Defensa extra: stub renombrado a .pptx. Son siempre < 2 KB y JSON con doc_id.
    try:
        if os.path.getsize(path) < 2048:
            with open(path, "rb") as f:
                cabeza = f.read(512)
            if b'"doc_id"' in cabeza:
                return True
    except OSError:
        pass
    return False


def _a_error(binario, sidecar, motivo):
    os.makedirs(ERROR_DIR, exist_ok=True)
    for p in (binario, sidecar):
        if p and os.path.exists(p):
            try:
                shutil.move(p, os.path.join(ERROR_DIR, os.path.basename(p)))
            except Exception as e:
                log("deliver_queue: no se pudo mover a error/ %s: %s" % (p, e))
    nombre = os.path.basename(binario or sidecar or "desconocido")
    with open(os.path.join(ERROR_DIR, nombre + ".motivo.txt"), "w") as f:
        f.write("%s\n%s\n" % (datetime.datetime.now().isoformat(timespec="seconds"), motivo))
    log("deliver_queue RECHAZADO %s: %s" % (nombre, motivo))


def _archivar(destino_dir, nombres):
    """Mueve versiones previas a <destino>/_archiv/. Solo nombres explícitos."""
    if not nombres:
        return []
    arch = os.path.join(destino_dir, "_archiv")
    os.makedirs(arch, exist_ok=True)
    movidos = []
    for n in nombres:
        src = os.path.join(destino_dir, os.path.basename(n))
        if os.path.isfile(src):
            shutil.move(src, os.path.join(arch, os.path.basename(n)))
            movidos.append(os.path.basename(n))
    return movidos


_VER_RE = re.compile(r"^(?:\d{8}(?:_\d{4})?_)?(?P<base>.+)_v(?P<n>\d+)(?P<ext>\.[^.]+)$", re.I)
ARCHIV_AUTO = "archiv"     # COS-20261014-S5/S13: solo si YA existe (S6: no se crea)


def _archivar_version_previa(destino_dir, nombre):
    """Tras colocar <...>_vN.ext: mueve <...>_v(N-1).ext del MISMO nombre base
    (ignorando el prefijo de fecha YYYYMMDD[_HHMM]_ y la anchura del numero) a
    <destino>/<carpeta de archivo existente> (archiv/Archive/archivo); si no hay, crea archiv/.
    Nunca sobrescribe dentro de archiv/ (S3). Devuelve los nombres movidos."""
    m = _VER_RE.match(nombre)
    if not m or int(m.group("n")) < 2:
        return []
    base, ext, prev = m.group("base").lower(), m.group("ext").lower(), int(m.group("n")) - 1
    previas = []
    for f in sorted(os.listdir(destino_dir)):
        mf = _VER_RE.match(f)
        if (mf and f != nombre and mf.group("base").lower() == base
                and mf.group("ext").lower() == ext and int(mf.group("n")) == prev
                and os.path.isfile(os.path.join(destino_dir, f))):
            previas.append(f)
    if not previas:
        return []
    # 14/10/2026 (Benjamin): vale cualquier carpeta de archivo existente; si no hay
    # ninguna, se crea archiv/ la primera vez que se archiva algo ahi.
    arch = None
    for d in (ARCHIV_AUTO, "Archive", "archivo", "_archiv", "Archiv"):
        if os.path.isdir(os.path.join(destino_dir, d)):
            arch = os.path.join(destino_dir, d)
            break
    if arch is None:
        arch = os.path.join(destino_dir, ARCHIV_AUTO)
        os.makedirs(arch, exist_ok=True)
        log("deliver_queue: creada %s (primera version archivada ahi)" % arch)
    movidos = []
    for f in previas:
        dst = os.path.join(arch, f)
        if os.path.exists(dst):
            log("deliver_queue: %s ya esta en archiv/; no se sobrescribe (S3)" % f)
            continue
        shutil.move(os.path.join(destino_dir, f), dst)
        movidos.append(f)
        log("deliver_queue: version previa %s -> archiv/" % f)
    return movidos


def _delta_confirmacion(entregas):
    """Escribe un delta con la ruta final de cada entrega. Esquema: raíz 'ops'."""
    if not entregas:
        return None
    os.makedirs(DELTAS_DIR, exist_ok=True)
    ts = datetime.datetime.now()
    ops = []
    for e in entregas:
        if not e.get("task_id"):
            continue
        ops.append({
            "op": "update",
            "task": {
                "id": e["task_id"],
                "entregable": "%s — entregado en Drive %s por deliver_queue el %s"
                              % (e["fichero"], e["ws"].upper(), ts.strftime("%d/%m %H:%M")),
                "nota": "Ruta final: %s (verificado en destino: %s bytes)%s" % (
                    e["ruta"], e.get("bytes"),
                    (" | versiones archivadas: " + ", ".join(e["archivadas"])) if e["archivadas"] else ""),
                "enlace": "Drive %s: %s" % (e["ws"].upper(), e["ruta"]),
            },
        })
    if not ops:
        return None
    nombre = ts.strftime("%Y%m%d_%H%M") + "_deliver_queue_delta.json"
    ruta = os.path.join(DELTAS_DIR, nombre)
    with open(ruta, "w") as f:
        json.dump({"generado": ts.isoformat(timespec="seconds"),
                   "source": "deliver_queue.py",
                   "ops": ops}, f, ensure_ascii=False, indent=1)
    return ruta


def _palabras_liberadas():
    """Palabras que Benjamin marco compartidas via LIBERAR-S4 en Entrada_CoS."""
    libs = set()
    if os.path.exists(OVERRIDES):
        try:
            for line in open(OVERRIDES, encoding="utf-8"):
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("accion") == "compartida" and str(d.get("origen", "")).startswith("Entrada_CoS"):
                    if d.get("entidad_clave"):
                        libs.add(d["entidad_clave"].lower())
        except Exception:
            pass
    return libs


S4_ESTADO = os.path.join(AICOS_ROOT, "00_Global", "deliver_s4_estado.json")
DIAS_REEVAL = 14   # retenidos mas viejos no se sueltan solos (doc probablemente superado)


def _reevaluar_por_overrides():
    """COS-20261014-S9 (2): si entidades_overrides.jsonl cambio (mtime) desde la ultima
    pasada, re-evalua TODO lo retenido (primer nivel de retenidos/, <=DIAS_REEVAL dias)
    y suelta lo que ya sale limpio. Anadir una linea al fichero ES el acto de intencion
    que antes exigia LIBERAR-S4 sobre la palabra exacta. Primera pasada: solo memoriza
    el mtime (no suelta nada sin un cambio posterior)."""
    try:
        mt = os.path.getmtime(OVERRIDES)
    except OSError:
        return 0
    try:
        est = json.load(open(S4_ESTADO, encoding="utf-8"))
    except Exception:
        est = {}
    previo = est.get("overrides_mtime")
    est["overrides_mtime"] = mt
    sueltos = []
    if previo is not None and mt != previo and os.path.isdir(RETENIDOS_DIR):
        ahora = time.time()
        for fn in sorted(os.listdir(RETENIDOS_DIR)):
            if not fn.endswith(SIDECAR_SUF):
                continue
            sidecar = os.path.join(RETENIDOS_DIR, fn)
            binario = sidecar[:-len(SIDECAR_SUF)]
            motivo = binario + ".motivo.txt"
            if not os.path.isfile(binario):
                continue
            try:
                edad_d = (ahora - os.path.getmtime(motivo if os.path.exists(motivo) else binario)) / 86400.0
                ws = json.load(open(sidecar)).get("ws")
            except Exception:
                continue
            if not ws or edad_d > DIAS_REEVAL:
                continue
            try:
                hits = _con_reintentos(lambda: _filtro_confidencialidad(binario, ws, estricto=True),
                                       "rechequeo S4 %s" % fn)
            except Exception as e:
                log("deliver rechequeo %s error: %s" % (fn, e)); continue
            if hits:
                continue
            try:
                shutil.move(binario, os.path.join(QUEUE_DIR, os.path.basename(binario)))
                shutil.move(sidecar, os.path.join(QUEUE_DIR, fn))
                if os.path.exists(motivo):
                    apl = os.path.join(RETENIDOS_DIR, "_aplicados")
                    os.makedirs(apl, exist_ok=True)
                    shutil.move(motivo, os.path.join(apl, os.path.basename(motivo)))
                sueltos.append(os.path.basename(binario))
                log("deliver rechequeo: LIBERADO %s (overrides cambiados + S4 limpio)" % os.path.basename(binario))
            except Exception as e:
                log("deliver rechequeo mover %s error: %s" % (fn, e))
    if sueltos:
        est["liberados"] = (est.get("liberados") or [])[-19:] + [
            {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "fichero": f} for f in sueltos]
    try:
        with open(S4_ESTADO + ".tmp", "w", encoding="utf-8") as f:
            json.dump(est, f, ensure_ascii=False, indent=1)
        os.replace(S4_ESTADO + ".tmp", S4_ESTADO)
    except Exception as e:
        log("deliver_queue: no pude guardar %s (%s)" % (S4_ESTADO, e))
    return len(sueltos)


def rechequear_retenidos():
    """Determinista (sin LLM). Suelta un retenido SOLO si (a) el filtro S4 ya sale limpio
    Y (b) al menos una de las palabras que lo bloquearon fue liberada EXPLICITAMENTE por
    Benjamin (LIBERAR-S4 en Entrada_CoS). El doble candado evita auto-entregar un doc
    obsoleto que quedo retenido y se olvido: hace falta intencion. Un hit real sigue
    reteniendo -- la integridad S4 no se toca."""
    if not os.path.isdir(RETENIDOS_DIR):
        return 0
    liberadas = _palabras_liberadas()
    if not liberadas:
        return 0
    liberados = 0
    for fn in sorted(os.listdir(RETENIDOS_DIR)):
        if not fn.endswith(SIDECAR_SUF):
            continue
        sidecar = os.path.join(RETENIDOS_DIR, fn)
        binario = os.path.join(RETENIDOS_DIR, fn[:-len(SIDECAR_SUF)])
        if not os.path.isfile(binario):
            continue
        motivo = binario + ".motivo.txt"
        bloqueo = set()
        if os.path.exists(motivo):
            try:
                # Dos formatos historicos de motivo: "(workspace de origen: X)"
                # y el antiguo "(origen: X)". Exigir solo el primero dejaba
                # colgado para siempre lo retenido antes del cambio.
                for m in re.finditer(r"-\s*\[[^\]]+\]\s*(.+?)\s*\((?:workspace de )?origen:",
                                     open(motivo, encoding="utf-8", errors="replace").read()):
                    bloqueo.add(m.group(1).strip().lower())
            except Exception:
                pass
        if not (bloqueo & liberadas):
            continue  # ninguna palabra liberada afecta a este fichero -> no tocar
        try:
            with open(sidecar) as f:
                spec = json.load(f)
        except Exception:
            continue
        ws = spec.get("ws")
        if not ws:
            continue
        try:
            hits = _filtro_confidencialidad(binario, ws)
        except Exception as e:
            log("deliver rechequeo %s error: %s" % (fn, e)); continue
        if hits:
            continue
        try:
            shutil.move(binario, os.path.join(QUEUE_DIR, os.path.basename(binario)))
            shutil.move(sidecar, os.path.join(QUEUE_DIR, os.path.basename(sidecar)))
            if os.path.exists(motivo):
                apl = os.path.join(RETENIDOS_DIR, "_aplicados")
                os.makedirs(apl, exist_ok=True)
                shutil.move(motivo, os.path.join(apl, os.path.basename(motivo)))
            liberados += 1
            log("deliver rechequeo: LIBERADO %s (LIBERAR-S4 + S4 limpio)" % os.path.basename(binario))
        except Exception as e:
            log("deliver rechequeo mover %s error: %s" % (fn, e))
    if liberados:
        log("deliver: %d retenido(s) liberado(s) por LIBERAR-S4" % liberados)
    return liberados


# P6 (09/11/2026, auditoria de octubre, L84): "entregado" tiene que significar "llego".
# 1) Justo despues de copiar se LEE el destino (existe, >0, mismo tamano); si no, a error/
#    y el original se queda. 2) Cada entrega queda pendiente de una segunda lectura >=2 h
#    despues (sigue en su ruta con el mismo tamano y, si el indice de Drive se regenero
#    despues, aparece en drive_files_index.json). A las 24 h sin confirmar: nota en la tarea
#    y la etapa devuelve ok:false (sale como 🔧). Limite conocido: es el disco montado por
#    Drive para escritorio; no prueba la subida a la nube (eso pediria la API de Drive).
VERIF_FICHERO = os.path.join(QUEUE_DIR, "done", "_verificacion_entregas.json")
IDX_DRIVE = os.path.join(AICOS_ROOT, "00_Global", "drive_files_index.json")


def _entrega_verificada(final, src_bytes):
    for intento in (0, 1):
        try:
            sz = os.path.getsize(final)
            if sz > 0 and (src_bytes is None or sz == src_bytes):
                return sz
        except OSError:
            pass
        if intento == 0:
            time.sleep(2)
    return None


def _leer_verif():
    try:
        with open(VERIF_FICHERO) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _guardar_verif(d):
    os.makedirs(os.path.dirname(VERIF_FICHERO), exist_ok=True)
    tmp = VERIF_FICHERO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, VERIF_FICHERO)


def _verificar_pendientes(ahora=None):
    """Segunda lectura de las entregas. Devuelve la lista de no confirmadas a 24 h."""
    ahora = ahora or datetime.datetime.now()
    d = _leer_verif()
    pend = d.get("pendientes", {})
    if not pend:
        return []
    try:
        idx_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(IDX_DRIVE))
        with open(IDX_DRIVE) as f:
            idx = json.load(f)
    except Exception:
        idx_mtime, idx = None, {}
    fallidas = []
    for clave, e in list(pend.items()):
        try:
            ts = datetime.datetime.fromisoformat(e["ts"])
        except Exception:
            ts = ahora
        edad_h = (ahora - ts).total_seconds() / 3600.0
        if edad_h < 2:
            continue
        en_ruta = False
        try:
            en_ruta = os.path.getsize(e["ruta"]) == e.get("bytes") and e.get("bytes", 0) > 0
        except OSError:
            en_ruta = False
        idx_fresco = idx_mtime is not None and idx_mtime > ts
        en_idx = os.path.basename(e["ruta"]).lower() in idx if idx_fresco else None
        if en_ruta and (en_idx is True or (en_idx is None and edad_h >= 24)):
            pend.pop(clave, None)
            continue
        if edad_h >= 24:
            fallidas.append(dict(e, motivo=("no esta en su ruta o cambio de tamano" if not en_ruta
                                            else "no aparece en drive_files_index.json")))
            pend.pop(clave, None)
            d.setdefault("no_confirmadas", []).append(dict(e, detectado=ahora.isoformat(timespec="seconds")))
    d["pendientes"] = pend
    _guardar_verif(d)
    if fallidas:
        ops = [{"op": "update", "task": {"id": f["task_id"], "nota":
                "[deliver_queue %s] Entrega NO confirmada 24 h despues: %s (%s). Ruta: %s. Revisar si llego al Drive."
                % (ahora.strftime("%d/%m %H:%M"), os.path.basename(f["ruta"]), f["motivo"], f["ruta"])}}
               for f in fallidas if f.get("task_id")]
        if ops:
            os.makedirs(DELTAS_DIR, exist_ok=True)
            with open(os.path.join(DELTAS_DIR, ahora.strftime("%Y%m%d_%H%M%S") + "_entrega_no_confirmada.json"), "w") as f:
                json.dump({"generado": ahora.isoformat(timespec="seconds"), "source": "deliver_queue.py",
                           "ops": ops}, f, ensure_ascii=False, indent=1)
        log("deliver_queue AVISO: %d entrega(s) NO confirmadas a 24 h: %s"
            % (len(fallidas), ", ".join(os.path.basename(f["ruta"]) for f in fallidas)))
    return fallidas


def _registrar_para_verificar(entregas):
    if not entregas:
        return
    d = _leer_verif()
    pend = d.setdefault("pendientes", {})
    for e in entregas:
        pend[e["ruta"]] = {"ruta": e["ruta"], "task_id": e.get("task_id"), "ws": e.get("ws"),
                           "bytes": e.get("bytes"), "ts": datetime.datetime.now().isoformat(timespec="seconds")}
    _guardar_verif(d)


def run():
    if not os.path.isdir(QUEUE_DIR):
        os.makedirs(QUEUE_DIR, exist_ok=True)
        return {"entregados": 0, "errores": 0}

    entregas, errores, retenidos, aplazados = [], 0, [], []
    rechequear_retenidos()
    try:
        _reevaluar_por_overrides()
    except Exception as e:
        log("deliver_queue: re-evaluacion por overrides fallo (%s)" % e)
    reint = _leer_reintentos()
    reint_antes = json.dumps(reint, sort_keys=True)

    def _leer_sidecar(p):
        with open(p) as f:
            return json.load(f)

    def _existe(p):
        # os.path.isfile() devuelve False ante CUALQUIER OSError: un stat que Drive
        # tiene bloqueado se leia como "no existe el binario" -> error/.
        try:
            os.stat(p)
            return True
        except FileNotFoundError:
            return False

    def _leer_entero(p):
        with open(p, "rb") as f:
            while f.read(1 << 20):
                pass

    cola = sorted(fn for fn in os.listdir(QUEUE_DIR) if fn.endswith(SIDECAR_SUF))
    for fn in cola:
        sidecar = os.path.join(QUEUE_DIR, fn)
        binario = os.path.join(QUEUE_DIR, fn[: -len(SIDECAR_SUF)])

        try:
            spec = _con_reintentos(lambda: _leer_sidecar(sidecar), "leer sidecar %s" % fn)
        except LecturaTransitoria as e:
            if _aplazar(reint, fn, binario, sidecar, e):
                aplazados.append(fn)
            else:
                errores += 1
            continue
        except Exception as e:
            errores += 1
            reint.pop(fn, None)
            _a_error(None, sidecar, "sidecar ilegible: %s" % e)
            continue

        try:
            hay_binario = _con_reintentos(lambda: _existe(binario), "stat %s" % os.path.basename(binario))
        except LecturaTransitoria as e:
            if _aplazar(reint, fn, binario, sidecar, e):
                aplazados.append(fn)
            else:
                errores += 1
            continue
        except Exception:
            hay_binario = os.path.isfile(binario)     # comportamiento anterior

        if spec.get("ensamblar") and not hay_binario:
            if not _ensamblar(binario, sidecar, spec):
                if os.path.exists(sidecar):   # sigue en cola: partes pendientes de sync
                    continue
                errores += 1                  # se movio a error/ con motivo
                continue

        if not (hay_binario or os.path.isfile(binario)):
            errores += 1
            reint.pop(fn, None)
            _a_error(None, sidecar, "no existe el binario '%s' junto al sidecar" % os.path.basename(binario))
            continue

        if _es_puntero(binario):
            errores += 1
            _a_error(binario, sidecar,
                     "es un puntero de Drive (.gdoc/.gslides/.gsheet), no un binario. "
                     "Regla D2: exportar a .pptx/.xlsx/.docx real, o crear con "
                     "disableConversionToGoogleType=true. Mover el puntero no cambia el propietario.")
            continue

        ws = spec.get("ws")
        destino = spec.get("destino")
        if not ws:
            errores += 1
            _a_error(binario, sidecar, "sidecar sin 'ws'")
            continue

        # P10 (06/08/2026) — dos contratos que antes fallaban en silencio:
        # (1) destino EXPLICITO: antes un destino null/ausente entregaba a la RAIZ
        #     del Drive del cliente sin preguntar (paso 2 veces). Ahora: o una clave
        #     de deliver_map, o la palabra exacta "raiz". Vacio = rechazo.
        # ROUTER DE DESTINO (21/08/2026, decision de Benjamin). "raiz"/None ya NO
        # significan PRIMER NIVEL del Drive del cliente: se infiere la subcarpeta del
        # nombre del fichero y, si no hay senal clara, va al Inbox (00.00_Inbox).
        # Medido el 21/08: 9 de 12 sidecars traian "raiz" -> todo aterrizaba arriba.
        # Una clave INVENTADA sigue yendo a error/ (S7): un contrato roto debe verse.
        _destino_pedido = destino
        try:
            import destino_router
            from config import load_config as _load_cfg
            _validos = list((_load_cfg().get("deliver_map", {}).get(ws, {}).get("destinos") or {}).keys())
            destino, _motivo = destino_router.resolver(ws, destino, os.path.basename(binario), _validos)
            log("cola destino: %r -> %r (%s)" % (_destino_pedido, destino, _motivo))
        except Exception as _e:
            log("cola: router de destino no critico (%s)" % _e)
            if destino in (None, "", "null", "raiz"):
                destino = None
        # (2) coherencia tarea<->workspace: un entregable de una tarea WM no puede ir
        #     al Drive de EPH (y las tareas COS/TRD no entregan a Drives de cliente).
        tid_spec = spec.get("task_id") or ""
        prefijo = tid_spec.split("-")[0].upper() if tid_spec else ""
        WS_DE_PREFIJO = {"EPH": "eph", "WM": "wm", "NEX": "nexus", "NEXUS": "nexus"}
        if prefijo:
            esperado = WS_DE_PREFIJO.get(prefijo)
            if esperado is None:
                errores += 1
                _a_error(binario, sidecar,
                         "task_id %s es de %s: ese workspace no entrega por la cola a un Drive de cliente (P10)."
                         % (tid_spec, prefijo))
                continue
            if esperado != ws:
                errores += 1
                _a_error(binario, sidecar,
                         "incoherencia tarea<->workspace: task_id %s (prefijo %s) con ws '%s' (P10). "
                         "Corrige el sidecar." % (tid_spec, prefijo, ws))
                continue

        try:
            destino_dir = deliver_path(ws, destino)  # crear=False a propósito (S6)
        except Exception as e:
            # Si el INBOX aun no existe en ese Drive (p.ej. WM sin 00.00_Inbox creado),
            # no se pierde la entrega: cae a la raiz y queda avisado en el log.
            if destino == "inbox":
                try:
                    destino_dir = deliver_path(ws, None)
                    log("cola: Inbox de %s no disponible (%s) -> entrego en la RAIZ. "
                        "Crea la carpeta 00.00_Inbox en ese Drive." % (ws, e))
                except Exception as e2:
                    errores += 1
                    _a_error(binario, sidecar, "deliver_path falló (inbox y raiz): %s / %s" % (e, e2))
                    continue
            else:
                errores += 1
                _a_error(binario, sidecar, "deliver_path falló: %s" % e)
                continue

        # Lectura completa del entregable + filtro S4 en modo estricto: un fallo
        # transitorio aplaza la entrega en vez de mandarla a error/ (o, peor, de
        # entregarla sin filtro porque el texto salio vacio).
        if str(ws).lower() in ("eph", "wm"):
            # 18/11/2026 (COS-20261109-S1): redaccion neutra aprendida, antes del filtro S4.
            try:
                __import__("s4_redaccion").aplicar_fichero_texto(binario, str(ws).lower())
            except Exception as _e:
                log("cola: s4_redaccion no aplicada (%s)" % _e)
        try:
            _con_reintentos(lambda: _leer_entero(binario), "leer %s" % os.path.basename(binario))
            hits = _con_reintentos(lambda: _filtro_confidencialidad(binario, ws, estricto=True),
                                   "filtro S4 %s" % os.path.basename(binario))
        except LecturaTransitoria as e:
            if _aplazar(reint, fn, binario, sidecar, e):
                aplazados.append(fn)
            else:
                errores += 1
            continue
        except Exception as e:
            errores += 1
            reint.pop(fn, None)
            _a_error(binario, sidecar, "entregable ilegible: %s" % e)
            continue
        if hits:
            if spec.get("override_confidencialidad") is True:
                _registrar_overrides(hits, ws)
                log("deliver_queue OVERRIDE confidencialidad %s: %d hit(s) aceptados por Benjamin"
                    % (os.path.basename(binario), len(hits)))
            else:
                retenidos.append({"fichero": os.path.basename(binario),
                                  "task_id": spec.get("task_id"), "hits": hits})
                _retener(binario, sidecar, hits)
                continue

        try:
            archivadas = _archivar(destino_dir, spec.get("archivar_previa") or [])
            final = os.path.join(destino_dir, os.path.basename(binario))
            if os.path.exists(final):
                errores += 1
                _a_error(binario, sidecar,
                         "ya existe '%s' en el destino y no está en archivar_previa. "
                         "No se sobrescribe (S3)." % os.path.basename(binario))
                continue
            # Cross-device: AI-CoS y el Drive del proyecto son montajes distintos.
            # shutil.move = copy + unlink; si el unlink falla el fichero YA está
            # entregado. Copiar explícito y tratar el borrado como best-effort.
            try:
                _src_bytes = os.path.getsize(binario)
            except OSError:
                _src_bytes = None
            try:
                _con_reintentos(lambda: shutil.copy2(binario, final), "copiar %s" % os.path.basename(binario))
            except LecturaTransitoria as e:
                # Solo se aplaza si NO quedo un fichero a medias en el destino; si
                # quedo, la pasada siguiente diria "ya existe": mejor error/ ahora.
                if not os.path.exists(final):
                    if _aplazar(reint, fn, binario, sidecar, e):
                        aplazados.append(fn)
                    else:
                        errores += 1
                    continue
                raise
            _bytes = _entrega_verificada(final, _src_bytes)
            if not _bytes:
                errores += 1
                _a_error(binario, sidecar,
                         "copiado pero NO verificado en destino (%s): falta o tamano distinto. "
                         "El original se queda en error/." % final)
                continue
            try:
                os.remove(binario)
            except OSError as e:
                log("deliver_queue AVISO: entregado pero no se pudo limpiar la cola: %s (%s)"
                    % (binario, e))
        except Exception as e:
            errores += 1
            _a_error(binario, sidecar, "fallo al mover: %s" % e)
            continue

        # COS-20261014-S5/S13: la entrega ya esta hecha; archivar la _v(N-1) no
        # puede tumbarla. Cualquier fallo aqui solo se anota.
        try:
            archivadas = list(archivadas) + _archivar_version_previa(destino_dir, os.path.basename(final))
        except Exception as e:
            log("deliver_queue AVISO: no se pudo archivar la version previa de %s (%s)"
                % (os.path.basename(final), e))
        reint.pop(fn, None)
        os.makedirs(DONE_DIR, exist_ok=True)
        shutil.move(sidecar, os.path.join(DONE_DIR, fn))
        entregas.append({"fichero": os.path.basename(final), "ws": ws,
                         "destino": destino, "ruta": final,
                         "task_id": spec.get("task_id"), "archivadas": archivadas,
                         "bytes": _bytes})
        log("deliver_queue OK %s -> %s" % (os.path.basename(final), final))

    # contador: fuera las claves cuyo sidecar ya no esta en la cola (lo movio alguien)
    for k in list(reint):
        if not os.path.exists(os.path.join(QUEUE_DIR, k)):
            reint.pop(k, None)
    if json.dumps(reint, sort_keys=True) != reint_antes:
        _guardar_reintentos(reint)

    delta = _delta_confirmacion(entregas)
    try:
        _registrar_para_verificar(entregas)
        no_confirmadas = _verificar_pendientes()
    except Exception as e:
        log("deliver_queue AVISO: verificacion de entregas fallo (%s)" % e)
        no_confirmadas = []
    if entregas or errores or retenidos or aplazados:
        log("deliver_queue fin: %d entregados, %d errores, %d retenidos, %d aplazados%s"
            % (len(entregas), errores, len(retenidos), len(aplazados),
               (" delta=" + os.path.basename(delta)) if delta else ""))
    if retenidos:
        _delta_retencion(retenidos)
        # Ruidoso a proposito (como compact_deltas): el componente "deliver" queda
        # en error y el Scan/Brief lo reportan. Las entregas validas YA salieron.
        raise RuntimeError("%d entrega(s) RETENIDAS por confidencialidad en deliver_queue/retenidos/: %s"
                           % (len(retenidos), ", ".join(r["fichero"] for r in retenidos)))
    res = {"entregados": len(entregas), "errores": errores, "aplazados": len(aplazados), "delta": delta}
    if no_confirmadas:
        res["ok"] = False
        res["motivo"] = ("%d entrega(s) no confirmadas en Drive 24 h despues: %s (detalle en la nota de cada tarea)"
                         % (len(no_confirmadas), ", ".join(os.path.basename(f["ruta"]) for f in no_confirmadas)))
    return res


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
