"""Importa el estado del sistema viejo a la base (fase 1: MODO ESPEJO).

Mientras el pipeline viejo siga vivo, master_todo.json es quien manda y esta base es su
espejo: se puede reimportar las veces que haga falta y el resultado es el mismo. Aquí
solo se LEE del legado; nunca se escribe en él. El día del relevo (fase 3) el modo pasa
a 'registro' y este módulo deja de poder pisar tareas.

  - Tareas: master_todo.json más los archivos trimestrales. Si un id está en los dos,
    gana el master. Campos que no son columna van a `extra`, no se pierde ninguno.
  - Historial: cada delta de todo_deltas/applied/ entra una sola vez (tabla `importados`).
    El legado no guardó el valor anterior de cada campo: `antes` queda vacío. No se inventa.
  - Lo que no se entiende se cuenta y se nombra en el resultado. Nunca se adivina.
Compatible con Python 3.9.
"""
import glob
import json
import os
import re

from cos import db
from cos.config import ESTADOS, PRIORIDADES, WS

_RE_TS = re.compile(r"^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})?")
_NO_HISTORIAR = ("id", "actualizada")


def _ts_de(nombre, contenido):
    m = _RE_TS.match(nombre)
    if m:
        a, me, d, h, mi, s = m.groups()
        return "%s-%s-%sT%s:%s:%s" % (a, me, d, h, mi, s or "00")
    for k in ("generado", "generated", "scan"):
        if isinstance(contenido, dict) and contenido.get(k):
            return str(contenido[k])
    return None


def _leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def _problemas(t):
    """Por qué una tarea del legado no cabe en la base tal cual. Lista vacía = cabe."""
    p = []
    if not t.get("id"):
        p.append("sin id")
    if t.get("ws") not in WS:
        p.append("ws desconocido %r" % t.get("ws"))
    if t.get("estado") not in ESTADOS:
        p.append("estado desconocido %r" % t.get("estado"))
    if not str(t.get("titulo") or "").strip():
        p.append("sin título")
    if t.get("prioridad") is not None and t.get("prioridad") not in PRIORIDADES:
        p.append("prioridad desconocida %r" % t.get("prioridad"))
    dl = t.get("deadline")
    if dl is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(dl)):
        p.append("deadline ilegible %r" % dl)
    return p


def importar_tareas(con, ruta_master, rutas_archivo=()):
    """Espejo de las tareas. Devuelve {'tareas', 'del_master', 'del_archivo', 'rechazadas'}."""
    if db.meta(con, "modo", "espejo") != "espejo":
        raise db.ErrorDeDatos("La base ya es el registro: no se reimporta encima (fase 3).")
    master = _leer(ruta_master)
    tareas, origen = {}, {}
    for ruta in rutas_archivo:
        for t in (_leer(ruta).get("tasks") or []):
            if isinstance(t, dict) and t.get("id"):
                tareas[t["id"]] = t
                origen[t["id"]] = "archivo"
    for t in (master.get("tasks") or []):
        if isinstance(t, dict) and t.get("id"):
            tareas[t["id"]] = t
            origen[t["id"]] = "master"
    rechazadas = []
    with db.transaccion(con):
        con.execute("DELETE FROM tareas")
        for tid, t in tareas.items():
            p = _problemas(t)
            if p:
                rechazadas.append({"id": tid, "motivo": "; ".join(p)})
                continue
            cols, extra = db._partir(t)
            campos = list(cols) + ["extra"]
            con.execute("INSERT INTO tareas (%s) VALUES (%s)"
                        % (", ".join(campos), ", ".join("?" * len(campos))),
                        [cols[k] for k in cols] + [json.dumps(extra, ensure_ascii=False, sort_keys=True)])
        db.poner_meta(con, "modo", "espejo")
        db.poner_meta(con, "espejo_de", str(master.get("updated") or ""))
        db.poner_meta(con, "espejo_importado", db.ahora())
    return {"tareas": len(tareas) - len(rechazadas),
            "del_master": sum(1 for v in origen.values() if v == "master"),
            "del_archivo": sum(1 for v in origen.values() if v == "archivo"),
            "rechazadas": rechazadas}


def _ops_de(contenido):
    """Normaliza las formas de delta que ha tenido el sistema. (ops, nota).

    ops = [(op, id, campos)] con op 'alta' o 'cambio'. Una forma que no se reconoce
    devuelve ([], motivo): queda apuntada en `importados`, sin historial inventado.
    """
    if not isinstance(contenido, dict):
        return [], "no es un objeto JSON"
    out = []
    if isinstance(contenido.get("ops"), list):
        for o in contenido["ops"]:
            if not isinstance(o, dict):
                continue
            t = o.get("task") if isinstance(o.get("task"), dict) else {k: v for k, v in o.items() if k != "op"}
            tid = t.get("id") or o.get("id")
            if not tid:
                continue
            op = "alta" if o.get("op") in ("add", "create") else "cambio"
            out.append((op, tid, t))
        return out, None
    if isinstance(contenido.get("updates"), list):      # forma de julio de 2026
        for u in contenido["updates"]:
            if isinstance(u, dict) and u.get("id"):
                out.append(("cambio", u["id"], u))
        return out, "forma antigua 'updates'"
    return [], "forma antigua no reconocida: %s" % ", ".join(sorted(contenido.keys()))


def importar_historial(con, carpeta_aplicados):
    """Cada delta aplicado entra una vez. Devuelve recuentos y los que no se entendieron."""
    ya = {f[0] for f in con.execute("SELECT lote FROM importados")}
    res = {"deltas_nuevos": 0, "deltas_ya_importados": 0, "lineas": 0, "sin_entender": []}
    for ruta in sorted(glob.glob(os.path.join(carpeta_aplicados, "*.json"))):
        nombre = os.path.basename(ruta)
        lote = "legado:" + nombre
        if lote in ya:
            res["deltas_ya_importados"] += 1
            continue
        try:
            contenido = _leer(ruta)
        except Exception as e:
            contenido, ops, nota = None, [], "ilegible: %s" % e
        else:
            ops, nota = _ops_de(contenido)
        ts = _ts_de(nombre, contenido) or db.ahora()
        actor = "legado"
        if isinstance(contenido, dict):
            actor = str(contenido.get("source") or contenido.get("origen") or "legado")[:120]
        lineas = 0
        with db.transaccion(con):
            for op, tid, campos in ops:
                if op == "alta":
                    db._apuntar(con, tid, ts, "alta", None, None, campos, actor, None, lote)
                    lineas += 1
                    continue
                for k, v in campos.items():
                    if k in _NO_HISTORIAR:
                        continue
                    db._apuntar(con, tid, ts, "cambio", k, None, v, actor, None, lote)
                    lineas += 1
            con.execute("INSERT INTO importados (lote, ts, ops, nota) VALUES (?, ?, ?, ?)",
                        (lote, db.ahora(), len(ops), nota))
        res["deltas_nuevos"] += 1
        res["lineas"] += lineas
        if not ops:
            res["sin_entender"].append({"fichero": nombre, "motivo": nota})
    return res


def comparar(con, ruta_master):
    """Recuento de la base contra el master, por estado. Diferencias = lista no vacía."""
    master = _leer(ruta_master)
    ids_master = {t["id"]: t for t in (master.get("tasks") or []) if isinstance(t, dict) and t.get("id")}
    dif = []
    for tid, t in ids_master.items():
        b = db.tarea(con, tid)
        if b is None:
            dif.append("%s está en el master y no en la base" % tid)
            continue
        for k in ("estado", "ws", "titulo", "deadline", "siguiente_accion", "clickup_id"):
            if (t.get(k) or None) != (b.get(k) or None):
                dif.append("%s: %s distinto" % (tid, k))
    return dif


def importar_todo(con, raiz_drive):
    """Importación completa desde la carpeta AI-CoS. Devuelve el informe."""
    glob_ = os.path.join(raiz_drive, "00_Global")
    master = os.path.join(glob_, "master_todo.json")
    archivos = sorted(glob.glob(os.path.join(glob_, "master_todo_archivo_*.json")))
    r = {"tareas": importar_tareas(con, master, archivos),
         "historial": importar_historial(con, os.path.join(glob_, "todo_deltas", "applied"))}
    r["diferencias_con_master"] = comparar(con, master)
    r["recuento"] = db.recuento(con)
    return r
