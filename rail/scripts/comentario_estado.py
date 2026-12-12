#!/usr/bin/env python3
"""AI-CoS — estado de los comentarios de Benjamin (02/09/2026).

PROBLEMA QUE CIERRA. El Brief del 01/09 19:12 escribio "EPH-20260814-3 — sigo
sin tu OK ... la tarea no avanza" cuatro horas DESPUES de que el Executor
rehiciera el trabajo y entregara el v2. No mintio a proposito: leyo
`comentario_benjamin`, vio una queja, y no tenia forma de saber si ya estaba
atendida. Ausencia de evidencia se convirtio en evidencia de ausencia.

SOLUCION (Ley 2). No se le pide al modelo que "tenga cuidado": se le da el
hecho. Este script calcula, de forma determinista, si el comentario que lleva
la tarea ya fue atendido despues de escribirse, y lo publica en un campo
propio, `comentario_estado`. El campo es una frase en claro para que cualquier
lector — humano o LLM — no pueda equivocarse leyendola.

NO reescribe `comentario_benjamin`: el texto literal de Benjamin es suyo y no
se toca (Ley 1 sobre quien escribe que). Solo anade el veredicto al lado.

EVIDENCIA que cuenta como "atendido": un delta APLICADO, posterior al sello de
hora del comentario, que toca esa tarea cambiando algo sustantivo
(siguiente_accion, entregable, enlace o estado). Un delta que solo repite el
comentario NO cuenta — si no, el propio transporte del comentario se
certificaria a si mismo.
"""
import os, re, json, datetime

from config import AICOS_ROOT, log

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
MASTER = os.path.join(GLOBAL, "master_todo.json")
APLICADOS = os.path.join(GLOBAL, "todo_deltas", "applied")

SELLO = re.compile(r"^\s*\[(\d{2})/(\d{2})(?:\s+(\d{2}):(\d{2}))?\]")
FECHA_FICHERO = re.compile(r"^(\d{8})_(\d{4})")
# Cambiar uno de estos campos es trabajo real sobre la tarea. Cambiar
# comentario_benjamin o actualizada, no: eso es el propio transporte.
SUSTANTIVOS = ("siguiente_accion", "entregable", "enlace", "estado", "nota")
DIAS_ATRAS = 21


def _ts_comentario(txt, hoy):
    """Sello '[dd/mm HH:MM]' -> datetime. El anio no se guarda: se asume el
    actual, y si eso cae en el futuro (comentario de diciembre leido en enero)
    se retrocede un anio."""
    m = SELLO.match(txt or "")
    if not m:
        return None
    d, mes = int(m.group(1)), int(m.group(2))
    hh = int(m.group(3) or 0); mm = int(m.group(4) or 0)
    try:
        ts = datetime.datetime(hoy.year, mes, d, hh, mm)
    except ValueError:
        return None
    if ts > hoy + datetime.timedelta(days=1):
        ts = ts.replace(year=hoy.year - 1)
    return ts


def _deltas_recientes(desde):
    """[(datetime, nombre, contenido)] de los deltas aplicados desde `desde`."""
    out = []
    if not os.path.isdir(APLICADOS):
        return out
    for fn in sorted(os.listdir(APLICADOS)):
        m = FECHA_FICHERO.match(fn)
        if not m or not fn.endswith(".json"):
            continue
        try:
            ts = datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M")
        except ValueError:
            continue
        if ts < desde:
            continue
        try:
            with open(os.path.join(APLICADOS, fn)) as f:
                out.append((ts, fn, json.load(f)))
        except Exception:
            continue
    return out


def _origen(nombre):
    n = nombre.lower()
    for clave, etiqueta in (("executor", "el Executor"), ("build", "el raíl de build"),
                            ("scan", "el Scan"), ("brief", "el Brief"),
                            ("entrada", "Entrada_CoS"), ("tablero", "el Tablero")):
        if clave in n:
            return etiqueta
    return nombre


def calcular():
    if not os.path.exists(MASTER):
        return {"estado": "sin_master"}
    hoy = datetime.datetime.now()
    with open(MASTER) as f:
        master = json.load(f)
    tareas = master.get("tasks", [])

    con_comentario = [t for t in tareas
                      if (t.get("comentario_benjamin") or "").strip()
                      and t.get("estado") not in ("done", "cancelled")]
    if not con_comentario:
        return {"tareas_con_comentario": 0, "atendidos": 0, "pendientes": 0, "cambios": 0}

    ventana = hoy - datetime.timedelta(days=DIAS_ATRAS)
    deltas = _deltas_recientes(ventana)
    atendidos = pendientes = sin_sello = sin_verificar = cambios = 0
    tocadas = []

    for t in con_comentario:
        ts = _ts_comentario(t.get("comentario_benjamin"), hoy)
        if ts is None:
            # Comentario antiguo sin sello: no se puede fechar, no se afirma nada.
            nuevo = ("Comentario sin sello de fecha: no se puede saber si ya está "
                     "atendido. NO deduzcas de él que la tarea está parada.")
            sin_sello += 1
        else:
            prueba = None
            for dts, fn, cont in deltas:
                if dts <= ts:
                    continue
                for op in (cont.get("ops") or []):
                    tk = op.get("task") or {}
                    if tk.get("id") != t.get("id"):
                        continue
                    if any(k in tk for k in SUSTANTIVOS):
                        prueba = (dts, fn)
                        break
                if prueba:
                    break
            if prueba:
                nuevo = ("ATENDIDO: %s trabajó esta tarea el %s, después del comentario "
                         "(%s). NO afirmes que sigue esperando respuesta." % (
                             _origen(prueba[1]), prueba[0].strftime("%d/%m %H:%M"),
                             prueba[1]))
                atendidos += 1
            elif ts < ventana:
                # El comentario es mas viejo que la ventana de deltas que miro:
                # "no encuentro pruebas" aqui significa "no he mirado", no
                # "no ha pasado nada". Decirlo, en vez de fingir un veredicto.
                nuevo = ("SIN VERIFICAR: el comentario es del %s, anterior a la ventana "
                         "de %d días de deltas que se revisa. NO deduzcas de él que la "
                         "tarea está parada." % (ts.strftime("%d/%m"), DIAS_ATRAS))
                sin_verificar += 1
            else:
                nuevo = ("PENDIENTE: no consta trabajo sobre esta tarea posterior al "
                         "comentario del %s." % ts.strftime("%d/%m %H:%M"))
                pendientes += 1
        if t.get("comentario_estado") != nuevo:
            t["comentario_estado"] = nuevo
            tocadas.append({"id": t.get("id"), "comentario_estado": nuevo})
            cambios += 1

    if cambios:
        # Fase 4 (12/12/2026): con la base de ~/cos en modo registro el veredicto se
        # entrega al nucleo (solo id y comentario_estado) y el nucleo exporta el fichero.
        # En modo espejo se escribe el fichero como antes.
        import puente_util
        try:
            por_nucleo = puente_util.guardar_por_nucleo(tocadas, "comentarios")
        except puente_util.PuenteError as e:
            return {"ok": False, "motivo": str(e)}
        if not por_nucleo:
            tmp = MASTER + ".tmp"
            with open(tmp, "w") as f:
                json.dump(master, f, ensure_ascii=False, indent=1)
            os.replace(tmp, MASTER)
    log("comentarios: %d con comentario · %d atendidos · %d pendientes · %d sin sello · %d sin verificar · %d campos actualizados"
        % (len(con_comentario), atendidos, pendientes, sin_sello, sin_verificar, cambios))
    return {"tareas_con_comentario": len(con_comentario), "atendidos": atendidos,
            "pendientes": pendientes, "sin_sello": sin_sello,
            "sin_verificar": sin_verificar, "cambios": cambios}


if __name__ == "__main__":
    print(json.dumps(calcular(), ensure_ascii=False, indent=1))
