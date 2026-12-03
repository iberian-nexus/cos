#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_push.py — el CoS mueve fases en ClickUp. SOLO EPHEMERALL GROUP.

Regla de Benjamin (11/09/2026): "En ClickUp no puede aparecer nada que no sea EPH.
NUNCA." Esa garantia no puede ser una instruccion en un prompt — un LLM se equivoca,
un `if` no. Reparto:

  · La sesion (Scan / Brief / Executor / chat) NO escribe en ClickUp. Solo deja un
    fichero de trabajo en 00_Global/clickup_jobs/.
  · Este script lo ejecuta, y ANTES de cada escritura comprueba contra la API que
    la tarea vive en el workspace permitido. Lo que no pase el filtro se queda en
    clickup_jobs/rechazados/ con el motivo escrito.

Lo que este script NO hace, nunca: crear tareas, borrar, reasignar, cambiar
descripciones. Solo estado, comentario y fecha de vencimiento — todo reversible.

Token: ~/.aicos/clickup_token (FUERA del Drive: un token no debe sincronizarse) o
la variable de entorno CLICKUP_TOKEN.
"""
import json, os, sys, datetime, urllib.request, urllib.error, shutil

AICOS_ROOT = os.path.expanduser("~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

JOBS      = os.path.join(AICOS_ROOT, "00_Global", "clickup_jobs")
APLICADOS = os.path.join(JOBS, "applied")
RECHAZOS  = os.path.join(JOBS, "rechazados")
LOG_MD    = os.path.join(AICOS_ROOT, "00_Global", "clickup_push_log.md")
RESUMEN   = os.path.join(AICOS_ROOT, "00_Global", "clickup_push_ultimo.json")

# ---- LA FRONTERA. Un solo workspace, el de EPHEMERALL GROUP. ----
WORKSPACE_PERMITIDO = "9015492016"
WS_ORIGEN_PERMITIDO = {"EPH"}          # de que workspace del CoS puede venir un job
CAMPOS_PERMITIDOS   = {"estado", "comentario", "due_date"}

API = "https://api.clickup.com/api/v2"


def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = "[%s] clickup_push: %s" % (ts, msg)
    print(line)
    try:
        with open(os.path.expanduser("~/.aicos/pipeline.log"), "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _token():
    t = os.environ.get("CLICKUP_TOKEN")
    if t: return t.strip()
    p = os.path.expanduser("~/.aicos/clickup_token")
    if os.path.exists(p):
        with open(p) as f:
            return f.read().strip()
    return None


def _api(tok, path, metodo="GET", cuerpo=None):
    req = urllib.request.Request(API + path, method=metodo)
    req.add_header("Authorization", tok)
    req.add_header("Content-Type", "application/json")
    data = json.dumps(cuerpo).encode() if cuerpo is not None else None
    with urllib.request.urlopen(req, data, timeout=30) as r:
        txt = r.read().decode()
    return json.loads(txt) if txt.strip() else {}


def _verificar(tok, task_id):
    """Lee la tarea y decide si se puede tocar. Devuelve (tarea, None) o (None, motivo)."""
    try:
        t = _api(tok, "/task/%s" % task_id)
    except urllib.error.HTTPError as e:
        return None, "la API responde %s al leer la tarea" % e.code
    except Exception as e:
        return None, "no pude leer la tarea (%s)" % e
    team = str(t.get("team_id") or "")
    if team != WORKSPACE_PERMITIDO:
        return None, ("la tarea vive en el workspace %s y solo esta permitido %s "
                      "(regla: en ClickUp no entra nada que no sea EPH)" % (team or "?", WORKSPACE_PERMITIDO))
    return t, None


def _estados_validos(tok, list_id):
    try:
        l = _api(tok, "/list/%s" % list_id)
        return {str(s.get("status", "")).lower(): str(s.get("status", "")) for s in (l.get("statuses") or [])}
    except Exception:
        return {}


def _aplicar(tok, op, resumen):
    tid = str(op.get("task_id") or "").strip()
    if not tid:
        return "op sin task_id"
    sobra = set(op) - CAMPOS_PERMITIDOS - {"task_id", "evidencia"}
    if sobra:
        return "campos no permitidos: %s (solo estado, comentario, due_date)" % ", ".join(sorted(sobra))
    tarea, motivo = _verificar(tok, tid)
    if motivo:
        return motivo
    nombre  = tarea.get("name")
    antes   = (tarea.get("status") or {}).get("status")
    lista   = (tarea.get("list") or {}).get("id")
    nuevo   = op.get("estado")

    # 1) estado
    if nuevo:
        validos = _estados_validos(tok, lista)
        if validos and nuevo.lower() not in validos:
            return "estado '%s' no existe en la lista '%s' (validos: %s)" % (
                nuevo, (tarea.get("list") or {}).get("name"), ", ".join(sorted(validos.values())))
        real = validos.get(nuevo.lower(), nuevo)
        if real.lower() == str(antes or "").lower():
            log("  %s ya estaba en '%s', no toco el estado" % (tid, antes))
        else:
            try:
                _api(tok, "/task/%s" % tid, "PUT", {"status": real})
            except Exception as e:
                return "no pude cambiar el estado (%s)" % e
            log("  %s  %s -> %s   (%s)" % (tid, antes, real, str(nombre)[:50]))

    # 2) comentario — OBLIGATORIO si se ha movido algo. Un cambio sin rastro en la
    #    propia tarea es invisible para Xavi, que es quien la puso.
    if nuevo or op.get("due_date"):
        txt = op.get("comentario") or ""
        ev  = op.get("evidencia") or ""
        cuerpo = "CoS · automático · %s\nEstado: %s → %s%s%s" % (
            datetime.datetime.now().strftime("%d/%m %H:%M"), antes, nuevo or antes,
            ("\nMotivo: " + ev) if ev else "", ("\n" + txt) if txt else "")
        try:
            _api(tok, "/task/%s/comment" % tid, "POST", {"comment_text": cuerpo, "notify_all": False})
        except Exception as e:
            # revertir: mejor no haber tocado nada que dejar un cambio sin explicar
            if nuevo and antes:
                try: _api(tok, "/task/%s" % tid, "PUT", {"status": antes})
                except Exception: pass
            return "el comentario fallo (%s) — estado revertido a '%s'" % (e, antes)

    # 3) fecha
    if op.get("due_date"):
        try:
            d = datetime.datetime.strptime(op["due_date"][:10], "%Y-%m-%d")
            _api(tok, "/task/%s" % tid, "PUT", {"due_date": int(d.timestamp() * 1000)})
        except Exception as e:
            return "no pude cambiar la fecha (%s)" % e

    resumen.append({"task_id": tid, "nombre": nombre, "antes": antes, "despues": nuevo,
                    "lista": (tarea.get("list") or {}).get("name")})
    return None


def run():
    os.makedirs(JOBS, exist_ok=True)
    os.makedirs(APLICADOS, exist_ok=True)
    os.makedirs(RECHAZOS, exist_ok=True)
    # 19/10/2026 (Medico): clickup_jobs/ tambien guarda el sello de clickup_sync
    # (migracion_*.json). No es un job: se rechazaba en cada pasada (151 veces desde el 13/10)
    # y tapaba los rechazos reales en pipeline_status.
    pend = sorted(f for f in os.listdir(JOBS)
                  if f.endswith(".json") and not f.startswith("migracion_"))
    if not pend:
        return {"jobs": 0}
    tok = _token()
    if not tok:
        log("SIN TOKEN: pon el token de ClickUp en ~/.aicos/clickup_token. "
            "%d job(s) esperando, no se toca nada." % len(pend))
        return {"jobs": len(pend), "error": "sin_token"}

    hechos, fallos = [], []
    for fn in pend:
        ruta = os.path.join(JOBS, fn)
        try:
            with open(ruta) as f: job = json.load(f)
        except Exception as e:
            fallos.append((fn, "json ilegible (%s)" % e)); continue
        ws = str(job.get("ws") or "").upper()
        if ws not in WS_ORIGEN_PERMITIDO:
            motivo = "job con ws='%s'; solo se aceptan jobs de %s" % (ws, "/".join(WS_ORIGEN_PERMITIDO))
            fallos.append((fn, motivo))
            # 20/10/2026 (Medico): antes se quedaba en clickup_jobs/ y se re-rechazaba cada 30 min
            # sin llegar nunca a rechazados/. Ahora se aparta (no se aplica nada en ClickUp).
            try:
                shutil.move(ruta, os.path.join(RECHAZOS, fn))
                with open(os.path.join(RECHAZOS, fn + ".motivo.txt"), "w") as f:
                    f.write(motivo)
            except Exception as e:
                log("no pude apartar %s (%s)" % (fn, e))
            continue
        ops = job.get("ops") or []
        errores = []
        for op in ops:
            err = _aplicar(tok, op, hechos)
            if err:
                errores.append("%s: %s" % (op.get("task_id"), err))
                log("  RECHAZADO %s — %s" % (op.get("task_id"), err))
        destino = RECHAZOS if errores else APLICADOS
        try:
            shutil.move(ruta, os.path.join(destino, fn))
            if errores:
                with open(os.path.join(RECHAZOS, fn + ".motivo.txt"), "w") as f:
                    f.write("\n".join(errores))
        except Exception as e:
            log("no pude archivar %s (%s)" % (fn, e))
        if errores: fallos.append((fn, "; ".join(errores)))

    ts = datetime.datetime.now()
    try:
        with open(LOG_MD, "a") as f:
            f.write("\n## %s\n" % ts.isoformat(timespec="seconds"))
            for h in hechos:
                f.write("- %s · %s: %s -> %s (lista %s)\n" % (h["task_id"], str(h["nombre"])[:60],
                                                              h["antes"], h["despues"], h["lista"]))
            for fn, m in fallos:
                f.write("- RECHAZADO %s — %s\n" % (fn, m))
    except Exception as e:
        log("no pude escribir el log (%s)" % e)
    try:
        with open(RESUMEN, "w") as f:
            json.dump({"generado": ts.isoformat(timespec="seconds"),
                       "aplicados": hechos, "rechazados": [{"job": a, "motivo": b} for a, b in fallos]},
                      f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    log("%d cambio(s) aplicados, %d job(s) rechazados" % (len(hechos), len(fallos)))
    return {"aplicados": len(hechos), "rechazados": len(fallos)}


if __name__ == "__main__":
    run()
