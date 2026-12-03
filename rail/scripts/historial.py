#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""historial.py — recuperar la ficha completa de una tarea archivada.

Desde el 21/09/2026 las tareas cerradas hace mas de dos semanas viven en
master_todo_archivo_<AAAA>Q<N>.json y en el Tablero solo queda el muñon. Esto
las devuelve enteras.

    python3 historial.py EPH-20260721-1 WM-20260805-3
    python3 historial.py --buscar "Olympia"
"""
import json, os, sys, glob

from config import AICOS_ROOT

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")


def _todas():
    # Los archivos primero: la ficha completa gana al muñon del master.
    for ruta in sorted(glob.glob(os.path.join(GLOBAL, "master_todo_archivo_*.json"))) + \
            [os.path.join(GLOBAL, "master_todo.json")]:
        try:
            with open(ruta) as f:
                for t in (json.load(f).get("tasks") or []):
                    yield os.path.basename(ruta), t
        except Exception:
            continue


def buscar(ids=(), texto=None):
    ids = {i.strip().upper() for i in ids}
    fuera, vistos = [], set()
    for fich, t in _todas():
        tid = (t.get("id") or "").upper()
        if tid in vistos:
            continue
        ok = tid in ids if ids else False
        if texto and not ok:
            ok = texto.lower() in json.dumps(t, ensure_ascii=False).lower()
        if ok:
            vistos.add(tid)
            fuera.append({"fichero": fich, "tarea": t})
    return fuera


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)
    if args[0] == "--buscar":
        res = buscar(texto=" ".join(args[1:]))
    else:
        res = buscar(ids=args)
    if not res:
        print("nada encontrado")
    print(json.dumps(res, ensure_ascii=False, indent=1))
