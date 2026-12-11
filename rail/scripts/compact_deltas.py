#!/usr/bin/env python3
"""AI-CoS F2 — Compacta 00_Global/todo_deltas/*.json en master_todo.json.
El conector Drive de las sesiones cloud solo puede CREAR ficheros; este script,
corriendo en el Mac (fs local), consolida el estado. Nunca borra tareas (regla S3):
las ops 'update' fusionan campos; los deltas aplicados se mueven a todo_deltas/applied/."""
import json, os, re, shutil, datetime, difflib

from config import AICOS_ROOT, log

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
MASTER = os.path.join(GLOBAL, "master_todo.json")
DELTAS = os.path.join(GLOBAL, "todo_deltas")
APPLIED = os.path.join(DELTAS, "applied")
RECHAZADOS = os.path.join(DELTAS, "rechazados")
BACKUPS = os.path.join(AICOS_ROOT, "9_Archivo", "raiz__archiv", "master_backups")  # D9

WS_CONOCIDOS = {"EPH", "WM", "NEX", "NEXUS", "COS", "TRD", "TRADING", "PERSONAL"}
ESTADOS_CONOCIDOS = {"inbox", "next", "in_progress", "waiting", "review", "done",
                     "later", "cancelled", "postponed"}
# P17 (06/08/2026): el master quedo normalizado (NEX/TRD, sin "todo", prioridades
# en enum). Para que no se re-fragmente, las ops entrantes se normalizan aqui.
NORMALIZA_WS = {"NEXUS": "NEX", "TRADING": "TRD"}
NORMALIZA_PRI = {"alta": "High", "Alta": "High", "baja": "Low", "media": "Normal",
                 # 22/10/2026 (Medico): el delta de estrategia del 20/10 trajo "Medium",
                 # fuera del enum de sesion_delta (Critical/High/Normal/Low).
                 "Medium": "Normal", "medium": "Normal"}
# 22/10/2026 (Medico, limitaciones del Executor 21/10 07:16 y 22:15): el delta de
# estrategia del 20/10 creo 6 tareas EPH en estado "open", que no es de catalogo y que
# la regla P2 del Executor no ve. Mismos sinonimos que ya usa clickup_sync.py
# (ESTADO_CU -> "next"): "open", "nuevo", "new", "abierto", "pendiente", "to do"...
NORMALIZA_ESTADO = {"todo": "next", "open": "next", "abierto": "next", "abierta": "next",
                    "nuevo": "next", "nueva": "next", "new": "next", "pendiente": "next",
                    "to do": "next", "por hacer": "next"}


def _norm_estado(est):
    if isinstance(est, str) and est not in ESTADOS_CONOCIDOS:
        return NORMALIZA_ESTADO.get(est.strip().lower(), est)
    return est


def normalizar_task(task):
    if task.get("ws") in NORMALIZA_WS:
        task["ws"] = NORMALIZA_WS[task["ws"]]
    if "estado" in task:
        task["estado"] = _norm_estado(task["estado"])
    if task.get("prioridad") in NORMALIZA_PRI:
        task["prioridad"] = NORMALIZA_PRI[task["prioridad"]]
    return task


def validar_estructura(delta):
    """Fallos que invalidan el fichero ENTERO (no hay ops que salvar)."""
    if not isinstance(delta, dict):
        return "el fichero no es un objeto JSON"
    ops = delta.get("ops")
    if not isinstance(ops, list) or not ops:
        claves = ", ".join(sorted(k for k in delta.keys() if k not in ("generado", "source", "origen")))
        return f"sin clave raiz 'ops' usable (claves presentes: {claves or 'ninguna'}) — contrato L11"
    return None


_RE_ID_SESION_REUNION = re.compile(r"-[RS]\d+$")   # 09/11/2026
FRIST_AUTO_DIAS = 7


def _frist_auto(task, tid):
    """09/11/2026 (Benjamin): una tarea de sesion (-S) o de reunion (-R) sin fecha
    no se rechaza (se perderia solo porque en el termin nadie dijo "hasta cuando")
    ni se pregunta (cuesta tiempo): recibe una frist de 7 dias, en dia laborable,
    marcada como automatica para que se vea y se pueda corregir."""
    if not _RE_ID_SESION_REUNION.search(tid) or str(task.get("deadline") or "").strip():
        return
    if _norm_estado(task.get("estado")) in ("done", "cancelled"):
        return
    try:
        base = datetime.date.fromisoformat(str(task.get("creada") or "")[:10])
    except ValueError:
        base = datetime.date.today()
    d = base + datetime.timedelta(days=FRIST_AUTO_DIAS)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    task["deadline"] = d.isoformat()
    task["frist_auto"] = True
    marca = "[%s] Frist automatica (%d dias): en el origen no habia fecha." % (datetime.date.today().strftime("%d/%m"), FRIST_AUTO_DIAS)
    task["nota_cos"] = marca + ((" || " + task["nota_cos"]) if task.get("nota_cos") else "")


def validar_op(i, op, ids):
    """Valida UNA op contra el conjunto de IDs `ids`. Devuelve (motivo | None, aviso | None).
    El texto del motivo es el mismo de siempre ("ops[i]: ..."), para que los
    .motivo.txt y el Tablero sigan leyendose igual."""
    if not isinstance(op, dict):
        return f"ops[{i}] no es un objeto", None
    tipo = op.get("op")
    if tipo not in ("add", "update"):
        return f"ops[{i}]: op {tipo!r} desconocida (solo add/update)", None
    task = op.get("task")
    if not isinstance(task, dict) or not isinstance(task.get("id"), str) or not task.get("id").strip():
        return f"ops[{i}]: falta task.id", None
    tid = task["id"].strip()
    if tipo == "update" and tid not in ids:
        cerca = difflib.get_close_matches(tid, list(ids), n=1)
        pista = f" — ¿querias decir {cerca[0]}?" if cerca else ""
        return f"ops[{i}]: update sobre ID inexistente {tid}{pista}", None
    if tipo == "add":
        if tid in ids:
            return f"ops[{i}]: add sobre ID ya existente {tid} (colision — usa update)", None
        if task.get("ws") not in WS_CONOCIDOS:
            return f"ops[{i}]: add sin ws valido ({task.get('ws')!r}) — la tarea saldria sin agrupar", None
        if not str(task.get("titulo", "")).strip():
            return f"ops[{i}]: add sin titulo", None
    est = _norm_estado(task.get("estado"))
    if est is not None and est not in ESTADOS_CONOCIDOS:
        return None, f"ops[{i}]: estado {est!r} fuera de catalogo (se aplica igual; pendiente P17)"
    return None, None


def validar_delta(delta, tasks):
    """P14 (06/08/2026): devuelve (motivo_rechazo | None, avisos).

    Contrato ESTRICTO (todo o nada) que siguen usando sesion_delta.py y
    remotos.py para validar ANTES de escribir: devuelve el primer motivo.
    compact() ya no lo usa para decidir: desde COS-20261014-S6 aplica las ops
    validas de un delta y rechaza solo las invalidas (ver compact)."""
    avisos = []
    motivo = validar_estructura(delta)
    if motivo:
        return motivo, avisos
    for i, op in enumerate(delta["ops"]):
        motivo, aviso = validar_op(i, op, tasks)
        if aviso:
            avisos.append(aviso)
        if motivo:
            return motivo, avisos
    return None, avisos


def separar_ops(delta, tasks):
    """COS-20261014-S6: valida op a op. Devuelve (validas, malas, avisos);
    malas = [(indice_original, op, motivo)]. Los IDs que crea un 'add' valido
    cuentan para las ops siguientes del mismo delta (add + update en un fichero)."""
    ids = set(tasks)
    validas, malas, avisos = [], [], []
    for i, op in enumerate(delta["ops"]):
        motivo, aviso = validar_op(i, op, ids)
        if aviso:
            avisos.append(aviso)
        if motivo:
            malas.append((i, op, motivo))
            continue
        validas.append(op)
        if op["op"] == "add":
            ids.add(op["task"]["id"].strip())
    return validas, malas, avisos


_RE_COLA_HERRAMIENTA = re.compile(r"^(?:\s*</?[A-Za-z_][\w:.-]*>\s*)*$")


def _cargar_delta(texto, fname=""):
    """json.loads tolerante a UNA cosa: la cola de marcado de la herramienta de
    escritura del LLM. El 27/10/2026 07:15 un delta del Executor llego con
    '</textContent>\n</invoke>' detras del JSON valido y acabo en rechazados/
    ("Extra data"); su trabajo solo se salvo porque el Executor lo repitio a las
    22:16. Si detras del objeto solo hay etiquetas XML de cierre/apertura y
    espacios, se acepta el objeto y se registra. Cualquier otra basura sigue
    rechazandose igual que antes."""
    try:
        return json.loads(texto)
    except json.JSONDecodeError as e:
        if not e.msg.startswith("Extra data"):
            raise
        obj, fin = json.JSONDecoder().raw_decode(texto.lstrip())
        cola = texto.lstrip()[fin:]
        if not _RE_COLA_HERRAMIENTA.match(cola):
            raise
        log("compact_deltas: %s traia cola de marcado tras el JSON (%r); se ignora la cola"
            % (fname, cola.strip()[:80]))
        return obj


def _rechazar(path, fname, motivo):
    os.makedirs(RECHAZADOS, exist_ok=True)
    shutil.move(path, os.path.join(RECHAZADOS, fname))
    with open(os.path.join(RECHAZADOS, fname + ".motivo.txt"), "w") as f:
        f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}\n{motivo}\n"
                "Corrige el fichero y devuelvelo a todo_deltas/, o descartalo moviendolo a _to_delete/.\n")
    log(f"compact_deltas RECHAZADO {fname}: {motivo}")


def _rechazar_parcial(fname, delta, malas, n_aplicadas):
    """Rechazo PARCIAL (COS-20261014-S6): el delta original ya se aplico (sus ops
    validas) y va a applied/. Aqui queda un fichero con SOLO las ops rechazadas,
    para que devolverlo a todo_deltas/ tras corregirlo no reaplique las buenas.
    Mismo formato de .motivo.txt: linea 1 fecha, linea 2 motivo(s)."""
    os.makedirs(RECHAZADOS, exist_ok=True)
    destino = fname
    if os.path.exists(os.path.join(RECHAZADOS, destino)):
        destino = fname[:-5] + datetime.datetime.now().strftime("_%H%M%S") + ".json"
    resto = {k: v for k, v in delta.items() if k != "ops"}
    resto["ops"] = [op for _, op, _ in malas]
    resto["rechazo_parcial"] = {"origen": fname, "ops_aplicadas": n_aplicadas,
                                "indices_originales": [i for i, _, _ in malas]}
    with open(os.path.join(RECHAZADOS, destino), "w") as f:
        json.dump(resto, f, ensure_ascii=False, indent=1)
    motivo = " | ".join(m for _, _, m in malas)
    with open(os.path.join(RECHAZADOS, destino + ".motivo.txt"), "w") as f:
        f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}\n{motivo}\n"
                f"Rechazo PARCIAL: {n_aplicadas} op(s) de {fname} SI se aplicaron (original en applied/). "
                f"Este fichero solo contiene las {len(malas)} rechazada(s); los indices ops[i] del motivo son los del original.\n"
                "Corrige el fichero y devuelvelo a todo_deltas/, o descartalo moviendolo a _to_delete/.\n")
    log(f"compact_deltas RECHAZO PARCIAL {fname}: {len(malas)} op(s) a rechazados/{destino}, "
        f"{n_aplicadas} aplicada(s): {motivo}")
    return destino

def compact():
    os.makedirs(APPLIED, exist_ok=True)
    os.makedirs(BACKUPS, exist_ok=True)

    with open(MASTER) as f:
        master = json.load(f)
    tasks = {t["id"]: t for t in master.get("tasks", [])}

    delta_files = sorted(
        f for f in os.listdir(DELTAS)
        if f.endswith(".json") and os.path.isfile(os.path.join(DELTAS, f))
    )
    if not delta_files:
        # Sin deltas que aplicar, pero el SCORING puede haber cambiado igualmente:
        # f(deadline) depende del DIA, asi que una tarea cruza de tramo sola (p.ej.
        # "<=3d" -> "manana") sin que nadie escriba nada. Por eso el recalculo NO puede
        # colgar de que haya deltas. Solo se escribe el master si algo cambio de verdad.
        # No se hace backup aqui: `score` es un campo DERIVADO, recomputable en cualquier
        # momento a partir de deadline + factores.
        try:
            import scoring
            _n, _ = scoring.recalcular(master.get("tasks", []))
            if _n:
                master["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
                _tmp = MASTER + ".tmp"
                with open(_tmp, "w") as f:
                    json.dump(master, f, ensure_ascii=False, indent=1)
                os.replace(_tmp, MASTER)
                log("compact: sin deltas; scoring recalculado en %d tarea(s) abiertas" % _n)
                return
        except Exception as _e:
            log("compact: scoring no critico (%s)" % _e)
        log("compact_deltas: nada que aplicar")
        return

    applied, skipped, rechazados = 0, [], []
    for fname in delta_files:
        path = os.path.join(DELTAS, fname)
        try:
            with open(path) as f:
                delta = _cargar_delta(f.read(), fname)
        except OSError as e:
            # NO es un delta malo: es un delta que AHORA MISMO no se puede leer.
            # Google Drive bloquea el fichero mientras lo sincroniza y devuelve
            # errno 11 (Resource deadlock avoided). El 04/09/2026 un delta del
            # Executor perfectamente valido acabo en rechazados/ por esto y su
            # trabajo se perdio hasta que alguien lo miro a mano. Un error de E/S
            # transitorio se reintenta en la pasada siguiente; no se condena.
            log(f"compact_deltas: {fname} no legible ahora ({e}) — se reintenta en la proxima pasada")
            skipped.append(fname)
            continue
        except Exception as e:
            _rechazar(path, fname, f"JSON ilegible: {e}")
            rechazados.append(fname)
            continue
        motivo = validar_estructura(delta)
        if motivo:
            _rechazar(path, fname, motivo)
            rechazados.append(fname)
            continue
        # COS-20261014-S6: antes una sola op invalida tiraba el delta ENTERO a
        # rechazados/ y las buenas se perdian en silencio hasta que alguien lo
        # miraba. Ahora se aplican las validas y solo las malas van a rechazados/.
        validas, malas, avisos = separar_ops(delta, tasks)
        for a in avisos:
            log(f"compact_deltas AVISO {fname}: {a}")
        if not validas:
            # nada que salvar: como siempre, el fichero entero a rechazados/
            _rechazar(path, fname, " | ".join(m for _, _, m in malas))
            rechazados.append(fname)
            continue
        try:
            for op in validas:
                task = normalizar_task(dict(op["task"]))
                tid = task["id"].strip()
                if op["op"] == "add":
                    _frist_auto(task, tid)
                    tasks[tid] = task          # validado: no existia
                else:
                    tasks[tid].update(task)    # validado: existe
                applied += 1
        except Exception as e:
            skipped.append(f"{fname}: {e}")
            continue
        if malas:
            _rechazar_parcial(fname, delta, malas, len(validas))
            rechazados.append(f"{fname} (parcial: {len(malas)} de {len(delta['ops'])} ops)")
        shutil.move(path, os.path.join(APPLIED, fname))

    # 1) snapshot del master ACTUAL (pre-cambios) como red de seguridad — best-effort.
    try:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(MASTER, os.path.join(BACKUPS, f"master_todo_{stamp}.json"))
    except Exception as e:
        log("compact: backup no critico fallo: %s" % e)

    # 2) GUARDAR el master con los deltas aplicados. Esto va ANTES de la poda: un
    #    fallo de borrado (p.ej. rm no permitido) NUNCA debe abortar el guardado tras
    #    haber consumido los deltas a applied/ (bug 13/08: dejaba delta aplicado en
    #    applied/ pero el cambio sin persistir en master).
    master["tasks"] = list(tasks.values())

    # 2b) SCORING DETERMINISTA (governance v1.4 §6, implementado 17/08/2026).
    #     El score deja de ser un numero que escribe un LLM a mano: se recalcula aqui,
    #     en cada pasada, sobre las tareas abiertas. Asi un cambio de deadline reordena
    #     el Tablero en <=30 min en vez de esperar al Weekly del viernes. Nunca aborta
    #     la compactacion: si fallara, el master se guarda igual con los scores previos.
    try:
        import scoring
        _n, _det = scoring.recalcular(master["tasks"])
        if _n:
            log("compact: scoring recalculado en %d tarea(s) abiertas" % _n)
    except Exception as _e:
        log("compact: scoring no critico (%s)" % _e)

    master["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    tmp = MASTER + ".tmp"
    with open(tmp, "w") as f:
        json.dump(master, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MASTER)

    # 3) poda de backups viejos — best-effort, nunca aborta la compactacion ya aplicada.
    try:
        for old in sorted(os.listdir(BACKUPS))[:-10]:
            try:
                os.remove(os.path.join(BACKUPS, old))
            except OSError:
                pass
    except Exception as e:
        log("compact: poda de backups no critica fallo: %s" % e)

    msg = f"compact_deltas OK: {applied} ops de {len(delta_files)} ficheros"
    if skipped:
        msg += f" | SALTADOS: {skipped}"
    log(msg)
    if rechazados:
        # Fallo RUIDOSO a proposito: run_pipeline marca el componente "deltas"
        # en error y el Scan/Brief abren con "pipeline degradado". El trabajo
        # valido de esta pasada YA esta aplicado y guardado.
        raise RuntimeError(f"{len(rechazados)} delta(s) rechazado(s) en todo_deltas/rechazados/: "
                           + ", ".join(rechazados))

if __name__ == "__main__":
    compact()
