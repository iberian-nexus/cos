"""El núcleo (fase 3): la base del CoS pasa a mandar sobre las tareas.

Qué sustituye y qué no, el día del relevo:
  - Sustituye a compact_deltas.py: los deltas de todo_deltas/ se aplican en la base, con
    una línea de historial por campo, y se mueven a applied/ o rechazados/ igual que antes.
    La validación es la del sistema viejo, importada tal cual (absorción, D1).
  - master_todo.json pasa a ser una EXPORTACIÓN de la base. Los 22 scripts que lo leen
    siguen igual. Lo cerrado y archivado sale como muñón, igual que hacía compactar_todo.
  - Fase 4 (12/12/2026): compactar_todo, clickup_ingress, clickup_sync y comentario_estado
    ya no escriben master_todo.json. Entregan sus tareas a `guardar()`, que las apunta en
    la base con su propio actor («rail:sync», «rail:ingress»…) y exporta el fichero.
  - `absorber` se queda como red: si alguien escribe el fichero a mano, la pasada lo
    recoge como «legado:master» y lo cuenta en `legado_campos`. En marcha normal es 0.
    Nunca borra un campo ni una tarea por no verlos en el fichero.

Orden de cada pasada: absorber -> aplicar deltas -> scoring -> exportar.
En modo espejo el núcleo no escribe nada en el sistema viejo (se niega).
Compatible con Python 3.9.
"""
import datetime
import json
import os
import shutil
import sys

from cos import db, rutas

ACTOR_LEGADO = "legado:master"
OBLIGATORIOS = ("id", "ws", "titulo", "estado")
COPIAS_MASTER = 10


# ------------------------------------------------------------------ legado
def legado(carpeta_scripts=None):
    """Módulos del sistema viejo que se reutilizan: (compact_deltas, scoring)."""
    carpeta = carpeta_scripts or rutas.drive(rutas.LEGADO["scripts"])
    if carpeta not in sys.path:
        sys.path.insert(0, carpeta)
    import compact_deltas
    import scoring
    return compact_deltas, scoring


# ------------------------------------------------------------------ forma de exportación
def forma_master(t):
    """Una tarea de la base tal como la espera master_todo.json.

    Solo salen las claves con valor; 'archivada_en' vuelve a llamarse 'archivado_en'.
    El muñón de una tarea archivada lo hace compactar_todo y la base lo absorbe (ver
    absorber), así que aquí no se recorta nada.
    """
    out = {}
    for k, v in t.items():
        if v is None:
            continue
        if k == "ws_sin_confirmar":
            if v:
                out[k] = True
            continue
        out["archivado_en" if k == "archivada_en" else k] = v
    return out


def _igual(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


# ------------------------------------------------------------------ absorber
def absorber(con, master, lote=None, actor=ACTOR_LEGADO):
    """Mete en la base lo que otro haya escrito en master_todo.json. Devuelve recuento.

    Solo compara las claves que trae el fichero. Lo que falta en el fichero no se borra.
    `actor` es quien firma el cambio en el historial: «legado:master» cuando se recoge
    del fichero, el nombre de la etapa cuando llega por `guardar()`.
    """
    lote = lote or "absorber:" + db.ahora()
    r = {"altas": 0, "cambios": 0, "campos": 0, "errores": []}
    for t in master.get("tasks") or []:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        tid = t["id"]
        actual = db.tarea(con, tid)
        try:
            if actual is None:
                db.alta(con, dict(t), actor=actor, lote=lote, completar=False)
                r["altas"] += 1
                continue
            actual_m = forma_master(actual)
            cambios = {k: v for k, v in t.items() if k != "id" and not _igual(actual_m.get(k), v)}
            if t.get("archivado_en") and not actual_m.get("archivado_en"):
                # compactar_todo acaba de archivarla: en el fichero queda el muñón y la
                # ficha completa se va al archivo trimestral. La base hace lo mismo; lo
                # que sale queda en el historial (cambio a vacío), no se pierde.
                for k in actual_m:
                    if k not in t and k not in OBLIGATORIOS:
                        cambios[k] = None
            if cambios:
                hechos = db.cambiar(con, tid, cambios, actor=actor, lote=lote, sellar=False)
                if hechos:
                    r["cambios"] += 1
                    r["campos"] += len(hechos)
        except db.ErrorDeDatos as e:
            r["errores"].append("%s: %s" % (tid, e))
    return r


# ------------------------------------------------------------------ guardar (fase 4)
COPIAS_REL = os.path.join("9_Archivo", "raiz__archiv", "master_backups")   # D9


def guardar_en(con, raiz, tareas, actor, lote=None, permitir_espejo=False):
    """Fase 4: la puerta por la que una etapa del raíl cambia tareas. Devuelve recuento.

    `tareas` son fichas completas o parciales (siempre con 'id'). Cada campo que cambia
    queda en el historial con `actor`; las fichas nuevas entran como alta. Después se
    exporta master_todo.json. Igual que `absorber`: nunca borra una tarea ni un campo que
    la etapa no traiga, salvo el muñón de una tarea recién archivada.
    Si la base rechaza algo (estado o prioridad fuera de catálogo, alta sin ws), el resto
    entra igual, se exporta y el rechazo vuelve en 'errores' con ok=False.
    """
    if not actor or not str(actor).strip():
        raise db.ErrorDeDatos("guardar necesita actor")
    if db.meta(con, "modo", "espejo") != "registro" and not permitir_espejo:
        return {"ok": False, "motivo": "la base está en modo espejo: el núcleo no escribe"}
    if not isinstance(tareas, list) or not tareas:
        return {"ok": False, "motivo": "guardar sin tareas: no se toca nada"}
    ruta_master = os.path.join(raiz, rutas.LEGADO["master"])
    try:
        with open(ruta_master, encoding="utf-8") as f:
            cabecera = json.load(f)
    except Exception:
        cabecera = {}
    r = absorber(con, {"tasks": tareas}, lote=lote or "%s:%s" % (actor, db.ahora()), actor=actor)
    r["exportado"] = exportar(con, ruta_master, cabecera, copias=os.path.join(raiz, COPIAS_REL))
    r["ok"] = not r["errores"]
    if r["errores"]:
        r["motivo"] = "la base rechaza %d ficha(s): %s" % (len(r["errores"]), "; ".join(r["errores"])[:400])
    return r


def guardar(tareas, actor, lote=None):
    """`guardar_en` sobre la base y la carpeta de verdad. Nunca lanza."""
    try:
        con = db.conectar()
        try:
            return guardar_en(con, rutas.DRIVE_AICOS, tareas, actor, lote)
        finally:
            con.close()
    except Exception as e:
        return {"ok": False, "motivo": "%s: %s" % (type(e).__name__, e)}


# ------------------------------------------------------------------ aplicar deltas
def aplicar(con, carpeta_deltas, cd):
    """Lo que hacía compact_deltas.compact(), sobre la base. Devuelve recuento.

    Mismo contrato: ficheros en orden de nombre; JSON ilegible o sin 'ops' a rechazados;
    ops válidas aplicadas y malas a un rechazo parcial; un fichero que Drive tiene
    bloqueado se reintenta en la pasada siguiente. Diferencia, a propósito: una op que
    la base no acepta (estado fuera de catálogo, fecha mal escrita) también va al rechazo
    parcial con su motivo, en vez de entrar torcida.
    """
    aplicados_dir = os.path.join(carpeta_deltas, "applied")
    os.makedirs(aplicados_dir, exist_ok=True)
    cd.RECHAZADOS = os.path.join(carpeta_deltas, "rechazados")
    r = {"ficheros": 0, "ops": 0, "rechazados": [], "saltados": []}
    ficheros = sorted(f for f in os.listdir(carpeta_deltas)
                      if f.endswith(".json") and os.path.isfile(os.path.join(carpeta_deltas, f)))
    for fname in ficheros:
        ruta = os.path.join(carpeta_deltas, fname)
        try:
            with open(ruta, encoding="utf-8") as f:
                delta = cd._cargar_delta(f.read(), fname)
        except OSError as e:
            r["saltados"].append("%s: %s" % (fname, e))
            continue
        except Exception as e:
            cd._rechazar(ruta, fname, "JSON ilegible: %s" % e)
            r["rechazados"].append(fname)
            continue
        motivo = cd.validar_estructura(delta)
        if motivo:
            cd._rechazar(ruta, fname, motivo)
            r["rechazados"].append(fname)
            continue
        ids = {f[0] for f in con.execute("SELECT id FROM tareas")}
        validas, malas, _avisos = cd.separar_ops(delta, ids)
        actor = str(delta.get("origen") or delta.get("source") or "delta")[:120]
        lote = "delta:" + fname
        indices = [i for i, op in enumerate(delta["ops"]) if any(op is v for v in validas)]
        aplicadas = 0
        for i, op in zip(indices, validas):
            task = cd.normalizar_task(dict(op["task"]))
            tid = task["id"].strip()
            task["id"] = tid
            try:
                if op["op"] == "add":
                    cd._frist_auto(task, tid)
                    db.alta(con, task, actor=actor, lote=lote, completar=False)
                else:
                    campos = {k: v for k, v in task.items() if k != "id"}
                    db.cambiar(con, tid, campos, actor=actor, lote=lote, sellar=False)
                aplicadas += 1
            except db.ErrorDeDatos as e:
                malas.append((i, op, "ops[%d]: la base no lo acepta (%s)" % (i, e)))
        r["ops"] += aplicadas
        r["ficheros"] += 1
        if not aplicadas:
            cd._rechazar(ruta, fname, " | ".join(m for _, _, m in malas))
            r["rechazados"].append(fname)
            continue
        if malas:
            malas.sort(key=lambda x: x[0])
            cd._rechazar_parcial(fname, delta, malas, aplicadas)
            r["rechazados"].append("%s (parcial: %d de %d ops)" % (fname, len(malas), len(delta["ops"])))
        shutil.move(ruta, os.path.join(aplicados_dir, fname))
    return r


# ------------------------------------------------------------------ scoring
def puntuar(con, scoring, hoy=None):
    """El scoring determinista de siempre, sobre las tareas abiertas de la base."""
    tareas = [forma_master(t) for t in db.abiertas(con)]
    antes = {t["id"]: (t.get("score"), t.get("prioridad")) for t in tareas}
    scoring.recalcular(tareas, hoy)
    n = 0
    for t in tareas:
        s, p = antes[t["id"]]
        cambios = {}
        if t.get("score") != s:
            cambios["score"] = t.get("score")
        if t.get("prioridad") != p:
            cambios["prioridad"] = t.get("prioridad")
        if cambios:
            db.cambiar(con, t["id"], cambios, actor="scoring", sellar=False)
            n += 1
    return n


# ------------------------------------------------------------------ exportar
def exportar(con, ruta_master, cabecera, copias=None):
    """Escribe master_todo.json desde la base si cambió algo. Devuelve True si escribió.

    Antes de escribir guarda la versión anterior en copias/ (las 10 últimas), como hacía
    compact_deltas.
    """
    tareas = [forma_master(t) for t in db.todas(con)]
    try:
        with open(ruta_master, encoding="utf-8") as f:
            previo = json.load(f)
    except Exception:
        previo = {}
    if _igual(previo.get("tasks"), tareas):
        return False
    if copias and os.path.exists(ruta_master):
        os.makedirs(copias, exist_ok=True)
        sello = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(ruta_master, os.path.join(copias, "master_todo_%s.json" % sello))
        for viejo in sorted(n for n in os.listdir(copias) if n.startswith("master_todo_"))[:-COPIAS_MASTER]:
            try:
                os.remove(os.path.join(copias, viejo))
            except OSError:
                pass
    datos = {k: v for k, v in (cabecera or {}).items() if k != "tasks"}
    datos["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    datos["tasks"] = tareas
    tmp = ruta_master + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta_master)
    db.poner_meta(con, "master_exportado", datos["updated"])
    return True


# ------------------------------------------------------------------ pasada
def pasada_en(con, raiz, carpeta_scripts=None, hoy=None, permitir_espejo=False):
    """Una pasada completa sobre una base ya abierta y una carpeta AI-CoS.

    `permitir_espejo` solo lo usan las pruebas y el ensayo en seco sobre copias.
    """
    if db.meta(con, "modo", "espejo") != "registro" and not permitir_espejo:
        return {"ok": False, "motivo": "la base está en modo espejo: el núcleo no escribe hasta el relevo"}
    cd, scoring = legado(carpeta_scripts)
    g = os.path.join(raiz, rutas.LEGADO["global"])
    ruta_master = os.path.join(g, "master_todo.json")
    with open(ruta_master, encoding="utf-8") as f:
        master = json.load(f)
    r = {"ok": True}
    r["absorbido"] = absorber(con, master)
    # Fase 4: nadie debería escribir ya el fichero a mano. Si este número no es 0, alguien
    # lo hizo; va en plano para que se vea en pipeline_status.json.
    r["legado_campos"] = r["absorbido"]["campos"] + r["absorbido"]["altas"]
    r["deltas"] = aplicar(con, os.path.join(g, "todo_deltas"), cd)
    r["puntuadas"] = puntuar(con, scoring, hoy)
    r["exportado"] = exportar(con, ruta_master, master,
                              copias=os.path.join(raiz, COPIAS_REL))
    r["copia"] = copia_diaria(con, raiz)
    problemas = r["absorbido"]["errores"] + r["deltas"]["rechazados"]
    if problemas:
        r["ok"] = False
        r["motivo"] = "%d problema(s): %s" % (len(problemas), "; ".join(problemas)[:500])
    return r


def copia_diaria(con, raiz, hoy=None):
    """D2: una copia de la base al día en 00_Global/copia_base (las 14 últimas; D9)."""
    hoy = hoy or datetime.date.today().isoformat()
    if db.meta(con, "copia_dia") == hoy:
        return None
    carpeta = os.path.join(raiz, rutas.CARPETAS["maquina"])
    if not os.path.isdir(carpeta):
        return "sin copia: falta la carpeta %s" % rutas.CARPETAS["maquina"]
    destino = db.copia(con, os.path.join(carpeta, "copia_base"), 14, hoy=hoy.replace("-", ""))
    db.poner_meta(con, "copia_dia", hoy)
    return os.path.basename(destino)


def modo(ruta=None):
    """'registro', 'espejo' o None si la base no existe. Solo lectura: lo usa el pipeline."""
    ruta = ruta or rutas.BASE_DATOS
    if not os.path.exists(ruta):
        return None
    con = db.conectar(ruta)       # sin solo_lectura: una base en WAL sin -shm no se abriría
    try:
        return db.meta(con, "modo", "espejo")
    finally:
        con.close()


def pasada():
    """La etapa del pipeline. Nunca lanza: devuelve {"ok": False, "motivo"} si algo falla."""
    try:
        con = db.conectar()
        try:
            return pasada_en(con, rutas.DRIVE_AICOS)
        finally:
            con.close()
    except Exception as e:
        return {"ok": False, "motivo": "%s: %s" % (type(e).__name__, e)}


def volver(con):
    """Vuelta atrás: la base deja de mandar y el pipeline viejo vuelve a aplicar los deltas.

    master_todo.json se queda como lo dejó la última exportación, que es justo lo que el
    sistema viejo sabe leer. Nada se borra.
    """
    with db.transaccion(con):
        db.poner_meta(con, "modo", "espejo")
        db.poner_meta(con, "vuelta_atras", db.ahora())
    return {"ok": True, "modo": "espejo"}


def relevo(con, raiz):
    """El paso del viernes: última importación, comparación y la base pasa a mandar."""
    from cos import importar
    r = importar.importar_todo(con, raiz)
    if r["diferencias_con_master"] or r["tareas"]["rechazadas"]:
        return {"ok": False, "motivo": "la importación no cuadra; no se hace el relevo", "detalle": r}
    with db.transaccion(con):
        db.poner_meta(con, "modo", "registro")
        db.poner_meta(con, "relevo", db.ahora())
    return {"ok": True, "tareas": r["recuento"]["tareas"], "historial": r["recuento"]["historial"]}
