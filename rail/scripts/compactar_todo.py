#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compactar_todo.py — las tareas cerradas dejan de viajar en cada pasada.
21/09/2026.

POR QUE EXISTE:
  master_todo.json lo leen ENTERO unas 51 pasadas programadas por semana
  (executor 20, scan 25, brief 5, weekly 1). El 21/09 se midio: el 51 % de su
  contenido eran tareas ya cerradas — notas largas, comentarios, enlaces de
  entregables que no se volveran a consultar. Se pagaban 51 veces por semana.

  Una limpieza a mano arregla el sintoma seis semanas. Esta etapa lo mantiene:
  cada dia, lo cerrado hace mas de DIAS_GRACIA sale del fichero caliente.

QUE HACE EXACTAMENTE:
  · La ficha COMPLETA se copia a master_todo_archivo_<AAAA>Q<N>.json. Integra.
  · En el master queda un munon: id, ws, titulo, estado, deadline, fechas, el
    enlace con ClickUp y `archivado_en`. La tarea sigue existiendo y sigue
    teniendo su id: no se pierde ninguna referencia.
  · Nunca borra. Nunca toca una tarea viva. Nunca reduce el numero de tareas
    (por eso pasa la guarda de guardar_todo sin excepciones).

DIAS_GRACIA:
  10. El weekly mira los ultimos 7 dias para contar lo hecho; con 10 hay margen
  para que una tarea cerrada el lunes siga entera cuando el weekly la lea el
  domingo. Con 14 se quedaba dentro casi todo un mes de trabajo intenso (medido
  el 21/09: 45 de las 165 cerradas eran de las ultimas dos semanas).

PARA RECUPERAR una ficha archivada: `python3 historial.py EPH-20260721-1`.
"""
import json, os, datetime

from config import AICOS_ROOT, log
from puente_util import (Cerrojo, PuenteError, leer_json_estricto, leer_estado,
                         escribir_json, guardar_todo)

GLOBAL   = os.path.join(AICOS_ROOT, "00_Global")
TODO     = os.path.join(GLOBAL, "master_todo.json")
ARCHIV   = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global_archiv")  # D9
SELLO    = os.path.join(GLOBAL, "compactar_todo_estado.json")

DIAS_GRACIA = 10
CERRADAS    = ("done", "cancelled")
# Lo que se queda en el fichero caliente. Todo lo demas vive en el archivo.
CLAVE = ("id", "ws", "titulo", "estado", "deadline", "creada", "actualizada",
         "clickup_id", "clickup_url", "archivado", "dependencias")


def _trimestre(fecha):
    try:
        d = datetime.date.fromisoformat((fecha or "")[:10])
    except Exception:
        d = datetime.date.today()
    return "%dQ%d" % (d.year, (d.month - 1) // 3 + 1)


def _dias_desde(fecha):
    try:
        d = datetime.date.fromisoformat((fecha or "")[:10])
    except Exception:
        return 0          # sin fecha fiable no se archiva: ante la duda, no tocar
    return (datetime.date.today() - d).days


def _munon(t, archivo):
    s = {k: t[k] for k in CLAVE if k in t}
    s["archivado_en"] = archivo
    return s


def _guardar_archivo(ruta, fichas):
    """Anexa al archivo del trimestre sin duplicar ni perder lo que ya hubiera."""
    previo = leer_json_estricto(ruta, por_defecto_si_no_existe={"tasks": []})
    por_id = {t.get("id"): t for t in previo.get("tasks", []) if t.get("id")}
    for t in fichas:
        por_id[t.get("id")] = t          # la version mas reciente manda
    escribir_json(ruta, {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "origen": "master_todo.json",
        "motivo": "compactacion automatica: lo cerrado sale del payload que leen "
                  "~51 pasadas/semana. Las fichas aqui estan COMPLETAS.",
        "n": len(por_id),
        "tasks": sorted(por_id.values(), key=lambda t: t.get("id") or ""),
    })


def run():
    try:
        with Cerrojo("compactar_todo"):
            estado, aviso = leer_estado(SELLO)
            if aviso:
                log("compactar_todo: %s" % aviso)
            hoy = datetime.date.today().isoformat()
            if estado.get("dia") == hoy:
                return {"ok": True, "motivo": "ya compactado hoy", "archivadas": 0}

            datos = leer_json_estricto(TODO)
            tareas = datos["tasks"]
            por_trimestre, n = {}, 0
            nuevas = []
            for t in tareas:
                if (t.get("estado") in CERRADAS and not t.get("archivado_en")
                        and _dias_desde(t.get("actualizada") or t.get("creada")) > DIAS_GRACIA):
                    tri = _trimestre(t.get("actualizada") or t.get("creada"))
                    fich = "master_todo_archivo_%s.json" % tri
                    por_trimestre.setdefault(fich, []).append(t)
                    nuevas.append(_munon(t, fich))
                    n += 1
                else:
                    nuevas.append(t)

            if not n:
                estado["dia"] = hoy
                escribir_json(SELLO, estado)
                return {"ok": True, "archivadas": 0}

            # Primero el archivo. Si esto falla, el master no se toca y no se
            # pierde nada: el orden importa.
            for fich, fichas in por_trimestre.items():
                _guardar_archivo(os.path.join(GLOBAL, fich), fichas)

            antes = len(json.dumps(datos, ensure_ascii=False))
            datos["tasks"] = nuevas
            despues = len(json.dumps(datos, ensure_ascii=False))
            guardar_todo(TODO, datos, ARCHIV,
                         datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), "compactar")
            estado["dia"] = hoy
            estado["ultima"] = {"archivadas": n, "antes": antes, "despues": despues,
                                "ficheros": sorted(por_trimestre)}
            escribir_json(SELLO, estado)
            log("compactar_todo: %d tareas archivadas, %d -> %d caracteres (-%.0f%%)"
                % (n, antes, despues, 100 - despues * 100.0 / max(antes, 1)))
            return {"ok": True, "archivadas": n, "antes": antes, "despues": despues}
    except PuenteError as e:
        log("compactar_todo no corre: %s" % e)
        return {"ok": False, "motivo": str(e)}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
