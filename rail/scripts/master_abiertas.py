#!/usr/bin/env python3
"""master_abiertas.json — foto ligera de las tareas ABIERTAS para sesiones LLM en la nube
(COS-20261014-S4, 14/10/2026).

Por que: master_todo.json (~450 KB) llega escapado/truncado por el conector Drive.
Aqui solo van las tareas que no estan done/cancelled, cuerpo completo, ordenadas por
score (desc). Objetivo < LIMITE bytes. Si no cabe, empezando por la de MENOR score cada
tarea pasa a "ficha" (id, ws, estado, prioridad, score, deadline, titulo... +
siguiente_accion a 200 car.); los campos omitidos se listan en "_recortado" de la tarea
y la cabecera dice cuantas van completas y cuantas en ficha ("aviso"). El original intacto sigue en master_todo.json.

Lo escribe SOLO tablero.write_board (misma etapa que master_index.json). Nunca a mano.
"""
import json, os, datetime

CERRADOS = {"done", "cancelled"}
LIMITE = 100_000                     # bytes (objetivo del encargo)
# campos que nunca se recortan: identifican la tarea y la hacen actuable
INTOCABLES = {"id", "ws", "estado", "prioridad", "score", "deadline", "titulo",
              "clickup_id", "creada", "actualizada", "dependencias",
              # 30/10/2026 (Medico): el Executor filtra sus P1 por needs_impl; recortado en
              # las fichas, una tarea autorizada fuera del top se ignoraba (WM-20261029-S1).
              "needs_impl"}
MARCA = "…[✂]"   # corto a proposito: la lista de campos recortados va en "_recortado"
HOLGURA = 600                       # bytes reservados para el aviso de cabecera
FICHA_SA = 200                      # ultima pasada: la tarea queda en ficha (intocables + siguiente_accion)


def _score(t):
    s = t.get("score")
    return s if isinstance(s, (int, float)) else float("-inf")


def _serializar(cab, tareas):
    # una tarea por linea: legible por el conector y sin indent que infle el tamano
    cuerpo = ",\n".join(json.dumps(t, ensure_ascii=False, separators=(",", ":")) for t in tareas)
    c = json.dumps(cab, ensure_ascii=False, separators=(",", ":"))
    return c[:-1] + ',"tasks":[\n' + cuerpo + "\n]}\n"


def _ficha(t):
    """Ficha minima: lo que identifica la tarea + siguiente_accion (recortada)."""
    f = {k: v for k, v in t.items() if k in INTOCABLES}
    sa = t.get("siguiente_accion")
    if isinstance(sa, str):
        f["siguiente_accion"] = sa if len(sa) <= FICHA_SA else sa[:FICHA_SA].rstrip() + MARCA
    otros = sorted(k for k in t if k not in f)
    if otros:
        f["_recortado"] = otros          # campos omitidos: estan integros en master_todo.json
    return f


def construir(tasks, limite=LIMITE, generado=None):
    abiertas = [dict(t) for t in tasks if t.get("estado") not in CERRADOS]
    abiertas.sort(key=lambda t: (0 if _score(t) != float("-inf") else 1, -_score(t)
                                 if _score(t) != float("-inf") else 0,
                                 t.get("deadline") or "9999", t.get("id") or ""))
    cab = {"generado": generado or datetime.datetime.now().isoformat(timespec="seconds"),
           "fuente": "master_todo.json",
           "criterio": "estado no en done/cancelled; orden score desc",
           "n": len(abiertas), "completas": len(abiertas), "fichas": 0,
           "limite_bytes": limite, "aviso": None}
    util = limite - HOLGURA                 # la cabecera crece al poner el aviso
    texto = _serializar(cab, abiertas)
    # Si no cabe: de MENOR a mayor score, cada tarea pasa a ficha hasta que quepa.
    # Las de score alto van siempre completas (son las que el Executor trabaja).
    i = len(abiertas)
    while len(texto.encode()) > util and i > 0:
        i -= 1
        abiertas[i] = _ficha(abiertas[i])
        texto = _serializar(cab, abiertas)
    if i < len(abiertas):
        corte = abiertas[i - 1].get("score") if i > 0 else None
        cab.update(completas=i, fichas=len(abiertas) - i)
        cab["aviso"] = ("No cabe completo en %d bytes: las %d de mayor score van completas; "
                        "las %d restantes (score <= %s) van en ficha (campos omitidos en "
                        "'_recortado'). Texto integro: master_todo.json."
                        % (limite, i, len(abiertas) - i, abiertas[i].get("score")))
        if len(texto.encode()) > util:
            cab["aviso"] += " AUN ASI supera el limite."
    texto = _serializar(cab, abiertas)
    return texto, cab


def escribir(tasks, destino):
    texto, cab = construir(tasks)
    tmp = destino + ".tmp"
    with open(tmp, "w") as f:
        f.write(texto)
    os.replace(tmp, destino)
    return {"ok": True, "n": cab["n"], "bytes": len(texto.encode()),
            "completas": cab["completas"], "fichas": cab["fichas"], "aviso": cab["aviso"]}


if __name__ == "__main__":
    import sys
    src = sys.argv[1]; dst = sys.argv[2]
    with open(src) as f:
        print(escribir(json.load(f).get("tasks", []), dst))
