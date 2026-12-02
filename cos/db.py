"""Base de datos del CoS (D2): ~/.aicos/cos.sqlite. Un solo escritor, este programa.

Qué garantiza, en código:
  - El estado solo se escribe en el Mac (L39). Desde otra máquina, `conectar()` se niega
    salvo que le pasen una ruta a propósito (tests, copias de lectura).
  - Todo cambio de una tarea deja su línea en `historial` dentro de la misma transacción:
    qué campo, qué había, qué hay, quién y con qué prueba. Sin historial no hay cambio.
  - `historial` solo crece. Un UPDATE o un DELETE sobre él aborta (D4: el historial no
    se borra).
  - El esquema lleva versión (PRAGMA user_version) y sube con MIGRACIONES, en orden.
Compatible con Python 3.9.
"""
import datetime
import json
import os
import sqlite3

from cos import rutas
from cos.config import ESTADOS, ESTADOS_ABIERTOS, PRIORIDADES, WS

COLUMNAS = ("id", "ws", "ws_sin_confirmar", "titulo", "estado", "prioridad", "score",
            "deadline", "duracion_min", "siguiente_accion", "origen", "clickup_id",
            "creada", "actualizada", "archivada_en")
_SOLO_SISTEMA = ("id", "extra")
# Campos que se recalculan solos a partir de otros (scoring, comentario_estado). Cambian
# sin línea de historial: no son decisiones de nadie y se pueden volver a calcular.
DERIVADOS = ("score", "factores", "comentario_estado")


def _lista(valores):
    return ", ".join("'%s'" % v for v in valores)


MIGRACIONES = [
    # 1 — fase 1 (01/12/2026): tareas, historial, uso del modelo, WhatsApp, importación
    """
    CREATE TABLE meta (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);

    CREATE TABLE tareas (
        id               TEXT PRIMARY KEY,
        ws               TEXT NOT NULL CHECK (ws IN (%(ws)s)),
        ws_sin_confirmar INTEGER NOT NULL DEFAULT 0 CHECK (ws_sin_confirmar IN (0, 1)),
        titulo           TEXT NOT NULL CHECK (length(trim(titulo)) > 0),
        estado           TEXT NOT NULL CHECK (estado IN (%(estados)s)),
        prioridad        TEXT CHECK (prioridad IS NULL OR prioridad IN (%(prios)s)),
        score            INTEGER,
        deadline         TEXT CHECK (deadline IS NULL OR deadline GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
        duracion_min     INTEGER,
        siguiente_accion TEXT,
        origen           TEXT,
        clickup_id       TEXT,
        creada           TEXT,
        actualizada      TEXT,
        archivada_en     TEXT,
        extra            TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX tareas_estado ON tareas (estado);
    CREATE INDEX tareas_ws ON tareas (ws);
    CREATE INDEX tareas_clickup ON tareas (clickup_id) WHERE clickup_id IS NOT NULL;

    CREATE TABLE historial (
        n        INTEGER PRIMARY KEY AUTOINCREMENT,
        tarea_id TEXT NOT NULL,
        ts       TEXT NOT NULL,
        op       TEXT NOT NULL CHECK (op IN ('alta', 'cambio')),
        campo    TEXT,
        antes    TEXT,
        despues  TEXT,
        actor    TEXT NOT NULL CHECK (length(trim(actor)) > 0),
        prueba   TEXT,
        lote     TEXT
    );
    CREATE INDEX historial_tarea ON historial (tarea_id, ts);
    CREATE INDEX historial_lote ON historial (lote);
    CREATE TRIGGER historial_no_se_cambia BEFORE UPDATE ON historial
        BEGIN SELECT RAISE(ABORT, 'el historial no se modifica'); END;
    CREATE TRIGGER historial_no_se_borra BEFORE DELETE ON historial
        BEGIN SELECT RAISE(ABORT, 'el historial no se borra'); END;

    CREATE TABLE importados (
        lote  TEXT PRIMARY KEY,
        ts    TEXT NOT NULL,
        ops   INTEGER NOT NULL,
        nota  TEXT
    );

    CREATE TABLE llm_uso (
        n               INTEGER PRIMARY KEY AUTOINCREMENT,
        ts              TEXT NOT NULL,
        proposito       TEXT NOT NULL,
        modelo          TEXT,
        auth            TEXT,
        perfil          TEXT,
        ok              INTEGER NOT NULL,
        coste_usd       REAL NOT NULL DEFAULT 0,
        tokens_entrada  INTEGER,
        tokens_cache_escritura INTEGER,
        tokens_cache_lectura   INTEGER,
        tokens_salida   INTEGER,
        duracion_ms     INTEGER,
        turnos          INTEGER,
        tipo_error      TEXT,
        error           TEXT,
        sesion          TEXT
    );
    CREATE INDEX llm_uso_ts ON llm_uso (ts);

    CREATE TABLE wa_chats (
        jid      TEXT PRIMARY KEY,
        chat_id  TEXT NOT NULL,
        nombre   TEXT,
        ws       TEXT NOT NULL CHECK (ws IN ('EPH', 'WM', 'NEX')),
        tipo     TEXT
    );
    CREATE TABLE wa_mensajes (
        n           INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id     TEXT NOT NULL,
        jid         TEXT NOT NULL,
        pk          INTEGER NOT NULL,
        fecha       TEXT NOT NULL,
        de_benjamin INTEGER NOT NULL CHECK (de_benjamin IN (0, 1)),
        autor       TEXT,
        texto       TEXT,
        sin_texto   INTEGER NOT NULL DEFAULT 0,
        guardado    TEXT NOT NULL,
        UNIQUE (jid, pk)
    );
    CREATE INDEX wa_mensajes_chat ON wa_mensajes (chat_id, fecha);
    """ % {"ws": _lista(WS), "estados": _lista(ESTADOS), "prios": _lista(PRIORIDADES)},
    # 2 — 01/12/2026 (S9, caso Robin): 3 de sus 8 mensajes eran adjuntos y la base solo
    # decía "sin texto". Se guarda el tipo de mensaje y el título del adjunto.
    """
    ALTER TABLE wa_mensajes ADD COLUMN tipo INTEGER;
    ALTER TABLE wa_mensajes ADD COLUMN adjunto TEXT;
    """,
]


class ErrorDeDatos(Exception):
    pass


def ahora():
    return datetime.datetime.now().isoformat(timespec="seconds")


def conectar(ruta=None, solo_lectura=False):
    """Abre la base y la deja en la última versión del esquema.

    Sin `ruta` abre la de verdad (~/.aicos/cos.sqlite) y solo en el Mac.
    """
    if ruta is None:
        if not rutas.es_el_mac():
            raise ErrorDeDatos("La base del CoS solo se abre en el Mac (L39). "
                               "Desde otra máquina, pasa una ruta de prueba.")
        ruta = rutas.BASE_DATOS
    if solo_lectura:
        con = sqlite3.connect("file:%s?mode=ro" % ruta, uri=True, timeout=10)
    else:
        if ruta != ":memory:":
            carpeta = os.path.dirname(os.path.abspath(ruta))
            os.makedirs(carpeta, mode=0o700, exist_ok=True)
        con = sqlite3.connect(ruta, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    if not solo_lectura:
        if ruta != ":memory:":
            con.execute("PRAGMA journal_mode = WAL")
            con.execute("PRAGMA synchronous = NORMAL")
            try:
                os.chmod(ruta, 0o600)
            except OSError:
                pass
        migrar(con)
    return con


def version(con):
    return con.execute("PRAGMA user_version").fetchone()[0]


def migrar(con):
    """Aplica las migraciones que falten, cada una en su transacción."""
    v = version(con)
    if v > len(MIGRACIONES):
        raise ErrorDeDatos("La base es de una versión más nueva (%d) que este código (%d)"
                           % (v, len(MIGRACIONES)))
    for n in range(v, len(MIGRACIONES)):
        con.execute("BEGIN IMMEDIATE")
        try:
            for sentencia in _sentencias(MIGRACIONES[n]):
                con.execute(sentencia)
            con.execute("PRAGMA user_version = %d" % (n + 1))
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return version(con)


def _sentencias(sql):
    """Parte un bloque SQL en sentencias, respetando los BEGIN ... END de los triggers."""
    out, actual, dentro = [], [], False
    for trozo in sql.split(";"):
        actual.append(trozo)
        junto = ";".join(actual)
        if "CREATE TRIGGER" in junto.upper() and not junto.rstrip().upper().endswith("END"):
            continue
        if junto.strip():
            out.append(junto.strip())
        actual = []
    return out


class transaccion:
    """`with transaccion(con):` todo o nada."""

    def __init__(self, con):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, tipo, valor, tb):
        self.con.execute("COMMIT" if tipo is None else "ROLLBACK")
        return False


# ------------------------------------------------------------------ meta
def meta(con, clave, por_defecto=None):
    f = con.execute("SELECT valor FROM meta WHERE clave = ?", (clave,)).fetchone()
    return f[0] if f else por_defecto


def poner_meta(con, clave, valor):
    con.execute("INSERT INTO meta (clave, valor) VALUES (?, ?) "
                "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (clave, str(valor)))


# ------------------------------------------------------------------ tareas
def _texto(v):
    if v is None or isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def _partir(datos):
    """Separa columnas de `extra`. Lo que no es columna no se pierde: va a extra."""
    cols, extra = {}, {}
    for k, v in datos.items():
        if k in COLUMNAS:
            cols[k] = v
        elif k == "archivado_en":
            cols["archivada_en"] = v          # nombre del legado
        elif k != "extra":
            extra[k] = v
    if "ws_sin_confirmar" in cols:
        cols["ws_sin_confirmar"] = 1 if cols["ws_sin_confirmar"] else 0
    return cols, extra


def _fila_a_tarea(f):
    t = {k: f[k] for k in COLUMNAS}
    t["ws_sin_confirmar"] = bool(t["ws_sin_confirmar"])
    t.update(json.loads(f["extra"] or "{}"))
    return t


def tarea(con, tid):
    f = con.execute("SELECT * FROM tareas WHERE id = ?", (tid,)).fetchone()
    return _fila_a_tarea(f) if f else None


def todas(con):
    """Todas las tareas, en el orden en que entraron en la base."""
    return [_fila_a_tarea(f) for f in con.execute("SELECT * FROM tareas ORDER BY rowid")]


def abiertas(con, ws=None):
    sql = "SELECT * FROM tareas WHERE estado IN (%s)" % _lista(ESTADOS_ABIERTOS)
    args = ()
    if ws:
        sql += " AND ws = ?"
        args = (ws,)
    sql += " ORDER BY COALESCE(score, 0) DESC, COALESCE(deadline, '9999') ASC, id"
    return [_fila_a_tarea(f) for f in con.execute(sql, args)]


def historia(con, tid):
    return [dict(f) for f in con.execute(
        "SELECT * FROM historial WHERE tarea_id = ? ORDER BY ts, n", (tid,))]


def _apuntar(con, tid, ts, op, campo, antes, despues, actor, prueba, lote):
    con.execute("INSERT INTO historial (tarea_id, ts, op, campo, antes, despues, actor, prueba, lote) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, ts, op, campo, _texto(antes), _texto(despues), actor, prueba, lote))


def alta(con, datos, actor, prueba=None, lote=None, ts=None, completar=True):
    """Crea una tarea y su línea de historial. Devuelve el id.

    completar=False (el núcleo aplicando deltas del sistema viejo): no inventa fechas de
    creación ni de actualización; solo pone estado 'next' si falta, porque la base lo exige.
    """
    if not actor:
        raise ErrorDeDatos("un alta necesita actor")
    cols, extra = _partir(datos)
    for k in ("id", "ws", "titulo"):
        if not cols.get(k):
            raise ErrorDeDatos("alta sin '%s'" % k)
    ts = ts or ahora()
    cols.setdefault("estado", "next")
    if completar:
        cols.setdefault("creada", ts[:10])
        cols.setdefault("actualizada", ts[:10])
    campos = list(cols) + ["extra"]
    valores = [cols[k] for k in cols] + [json.dumps(extra, ensure_ascii=False, sort_keys=True)]
    try:
        with transaccion(con):
            con.execute("INSERT INTO tareas (%s) VALUES (%s)"
                        % (", ".join(campos), ", ".join("?" * len(campos))), valores)
            _apuntar(con, cols["id"], ts, "alta", None, None, dict(cols, **extra), actor, prueba, lote)
    except sqlite3.IntegrityError as e:
        raise ErrorDeDatos("alta de %s rechazada: %s" % (cols["id"], e))
    return cols["id"]


def cambiar(con, tid, cambios, actor, prueba=None, lote=None, ts=None, sellar=True):
    """Cambia campos de una tarea. Una línea de historial por campo que cambia de verdad.

    Devuelve la lista de campos cambiados. Un valor igual al que hay no es un cambio.
    Los DERIVADOS cambian sin historial. sellar=True pone 'actualizada' = hoy si algo
    cambió; el núcleo pasa False para hacer exactamente lo que diga el delta.
    """
    if not actor:
        raise ErrorDeDatos("un cambio necesita actor")
    if any(k in cambios for k in _SOLO_SISTEMA):
        raise ErrorDeDatos("'id' y 'extra' no se cambian a mano")
    ts = ts or ahora()
    cambiados = []
    try:
        with transaccion(con):
            f = con.execute("SELECT * FROM tareas WHERE id = ?", (tid,)).fetchone()
            if not f:
                raise ErrorDeDatos("no existe la tarea %s" % tid)
            cols, extra_nuevo = _partir(cambios)
            extra = json.loads(f["extra"] or "{}")
            for k, v in cols.items():
                antes = f[k]
                if k == "ws_sin_confirmar":
                    antes = int(antes)
                if antes != v:
                    con.execute("UPDATE tareas SET %s = ? WHERE id = ?" % k, (v, tid))
                    if k not in DERIVADOS:
                        _apuntar(con, tid, ts, "cambio", k, antes, v, actor, prueba, lote)
                    cambiados.append(k)
            toca_extra = False
            for k, v in extra_nuevo.items():
                if extra.get(k) != v:
                    if k not in DERIVADOS:
                        _apuntar(con, tid, ts, "cambio", k, extra.get(k), v, actor, prueba, lote)
                    if v is None:
                        extra.pop(k, None)
                    else:
                        extra[k] = v
                    cambiados.append(k)
                    toca_extra = True
            if toca_extra:
                con.execute("UPDATE tareas SET extra = ? WHERE id = ?",
                            (json.dumps(extra, ensure_ascii=False, sort_keys=True), tid))
            if sellar and cambiados and "actualizada" not in cols:
                con.execute("UPDATE tareas SET actualizada = ? WHERE id = ?", (ts[:10], tid))
    except sqlite3.IntegrityError as e:
        raise ErrorDeDatos("cambio de %s rechazado: %s" % (tid, e))
    return cambiados


def recuento(con):
    """Números para `cos estado` y para comparar con el sistema viejo."""
    r = {"version": version(con),
         "tareas": con.execute("SELECT COUNT(*) FROM tareas").fetchone()[0],
         "historial": con.execute("SELECT COUNT(*) FROM historial").fetchone()[0],
         "por_estado": {f[0]: f[1] for f in con.execute(
             "SELECT estado, COUNT(*) FROM tareas GROUP BY estado ORDER BY estado")},
         "por_ws": {f[0]: f[1] for f in con.execute(
             "SELECT ws, COUNT(*) FROM tareas GROUP BY ws ORDER BY ws")},
         "modo": meta(con, "modo", "sin importar")}
    r["abiertas"] = sum(n for e, n in r["por_estado"].items() if e in ESTADOS_ABIERTOS)
    return r


# ------------------------------------------------------------------ copia (D2)
def copia(con, carpeta, conservar=14, hoy=None):
    """Copia nocturna: instantánea coherente con la API de copia de SQLite.

    Comprueba la integridad de la copia antes de darla por buena y retira las copias
    viejas (son copias de trabajo de la máquina, D4). Devuelve la ruta de la copia.
    """
    os.makedirs(carpeta, exist_ok=True)
    hoy = hoy or datetime.date.today().strftime("%Y%m%d")
    destino = os.path.join(carpeta, "cos_%s.sqlite" % hoy)
    tmp = destino + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    dst = sqlite3.connect(tmp)
    try:
        con.backup(dst)
        # La copia hereda el modo WAL del original. Una copia en Drive tiene que ser un
        # solo fichero: sin esto quedaban -wal y -shm sueltos al lado (02/12/2026).
        dst.execute("PRAGMA journal_mode = DELETE")
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
    for suf in ("-wal", "-shm"):
        if os.path.exists(tmp + suf):
            os.remove(tmp + suf)
    if ok != "ok":
        os.remove(tmp)
        raise ErrorDeDatos("la copia no pasa el control de integridad: %s" % ok)
    os.replace(tmp, destino)
    copias = sorted(n for n in os.listdir(carpeta)
                    if n.startswith("cos_") and n.endswith(".sqlite"))
    for viejo in copias[:-conservar]:
        os.remove(os.path.join(carpeta, viejo))
    return destino
