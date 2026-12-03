#!/usr/bin/env python3
"""regla_cierre.py: puente a la regla de cierre del programa nuevo (01/12/2026, rediseño fase 1, L87).

La regla vive en ~/cos/cos/reglas/cierre.py (repositorio git del Mac, con sus pruebas en
~/cos/tests). Este fichero solo la importa para que tablero.py la use en el autocierre.
Si ~/cos no está, la importación falla y tablero.py no cierra nada: deja la tarea en waiting.
"""
import os
import sys

for _r in (os.path.expanduser("~/cos"), os.path.expanduser("~/mnt/cos")):
    if os.path.isdir(os.path.join(_r, "cos")) and _r not in sys.path:
        sys.path.insert(0, _r)
        break

from cos.reglas.cierre import DONE, WAITING, decidir  # noqa: E402,F401
