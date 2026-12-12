#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""latidos.py — mide si cada sesion programada del CoS esta latiendo.

Por que existe (COS-20261113-L2): el Medico no puede auditar el roster.
`list_triggers` es herramienta de conector (no hay API para un script del Mac)
y devuelve el prompt completo de cada tarea, asi que no sirve de chequeo barato.
Seis tareas del CoS traen `last_fired_at` pero ningun bloque `last_run`, asi que
tampoco hay estado ni duracion que leer. Opcion B del 20/11: medir por SALIDA.

Que hace
--------
1. Lee la tabla de latidos (seccion cuya cabecera contiene «Tabla de latidos»)
   de 3_Sistema/COS_Arquitectura.md (relevo del 12/12/2026). Si ese fichero no
   existe, cae al inventario antiguo: el unico `*_CoS_Inventario_Contratos_v*.md`.
2. Para cada sesion ENCENDIDA y medible, busca el fichero huella mas reciente
   que casa con sus patrones y calcula las horas desde entonces.
3. Compara con `periodo_max_h` de la propia tabla (el equivalente local a un
   `next_run_at` vencido: el hueco mas largo que la cadencia admite, con margen).
4. Escribe 00_Global/latidos.json. Escritor unico de ese fichero (ley 1).

No toca nada mas. No llama a ningun conector. No crea tareas. No avisa:
el Medico lee latidos.json y decide.

Uso
---
    python3 latidos.py            # pasada normal (etapa del pipeline)
    python3 latidos.py --print    # ademas imprime el resumen por pantalla

Salida (00_Global/latidos.json)
-------------------------------
    {
      "generado": "2026-11-27T02:40:11",
      "fuente_tabla": "20261126_CoS_Inventario_Contratos_v7.md",
      "base": "/.../AI-CoS",
      "n": 18,
      "resumen": {"ok": 9, "vencido": 1, "sin_huella": 0,
                  "apagada": 6, "no_medible": 1, "sin_resolver": 1},
      "vencidos": ["trig_0137FzCzNo22dLuT9poxvyWu"],
      "latidos": [
        {"id": "trig_01KCFHUnB8BqSMThP9DX3UWH",
         "nombre": "Executor",
         "esperado": "encendida",
         "periodo_max_h": 60,
         "patrones": ["todo_deltas/*_delta_executor.json"],
         "ultima_huella": "todo_deltas/20261126_2210_delta_executor.json",
         "ultima_huella_iso": "2026-11-26T22:12:03",
         "horas_desde": 4.5,
         "estado": "ok"}
      ]
    }

Estados
-------
    ok           hay huella dentro del periodo
    vencido      la huella mas reciente es mas vieja que periodo_max_h
    sin_huella   encendida y medible, pero no hay ningun fichero que case
    apagada      esperado = apagada (por decision registrada): no se mide
    no_medible   la tabla lo marca asi (p. ej. huella compartida con otra sesion)
    sin_resolver ninguna raiz del patron existe en este Mac (no es fallo)
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------- rutas

def base_dir() -> Path:
    """Raiz de AI-CoS: el padre de scripts/ (este fichero vive en scripts/)."""
    return Path(__file__).resolve().parent.parent


# Prefijo usado en la tabla  ->  carpeta real bajo la raiz de AI-CoS.
RAICES = {
    "00_Global": "00_Global",
    "3_Sistema": "3_Sistema",   # D9 (11/12/2026): partes del Medico y auditorias
    "1_Hoy": "1_Hoy",
    "WS_WhyMalaga": "WS_WhyMalaga",
    # 04/12/2026 (instalacion): todo_deltas, scans y Briefs viven dentro de 00_Global,
    #     no en la raiz de AI-CoS. Con la ruta del parche el Executor salia sin_resolver.
    "todo_deltas": "00_Global/todo_deltas",
    "jobs": "scripts/jobs",
    "scans": "00_Global/scans",
    "Briefs": "00_Global/Briefs",
    "deliver_queue": "00_Global/deliver_queue",
    "contable_jobs": "00_Global/contable_jobs",
}


def resolver(patron: str, base: Path):
    """'todo_deltas/*_delta_executor.json' -> (Path raiz, 'glob') o (None, None)."""
    if "/" not in patron:
        return None, None
    prefijo, resto = patron.split("/", 1)
    rel = RAICES.get(prefijo)
    if rel is None:
        return None, None
    raiz = base / rel
    if not raiz.is_dir():
        return None, None
    return raiz, resto


def huella_mas_reciente(patrones, base: Path):
    """Devuelve (ruta relativa, mtime) del fichero mas nuevo que casa, o (None, None).

    Busca en el arbol de la raiz (rglob) para que una huella ya movida a
    done/ o archiv/ siga contando: la pasada se hizo igual.
    """
    mejor_ruta, mejor_mtime = None, None
    alguna_raiz = False
    for patron in patrones:
        raiz, glob = resolver(patron, base)
        if raiz is None:
            continue
        alguna_raiz = True
        for ruta in raiz.rglob(glob):
            try:
                if not ruta.is_file():
                    continue
                mtime = ruta.stat().st_mtime
            except OSError:
                continue
            if mejor_mtime is None or mtime > mejor_mtime:
                mejor_ruta, mejor_mtime = ruta, mtime
    if not alguna_raiz:
        return "SIN_RAIZ", None
    if mejor_ruta is None:
        return None, None
    try:
        rel = mejor_ruta.relative_to(base).as_posix()
    except ValueError:
        rel = mejor_ruta.as_posix()
    return rel, mejor_mtime


# ------------------------------------------------- lectura de la tabla F2

RE_TRIG = re.compile(r"`(trig_[A-Za-z0-9]+)`")
RE_CODIGO = re.compile(r"`([^`]+)`")
PAT_INVENTARIO = "_CoS_Inventario_Contratos_v*.md"
ARQUITECTURA = "COS_Arquitectura.md"  # 12/12/2026: sustituye al inventario (sin fecha, decision 5)
CABECERA_F2 = "Tabla de latidos"


def inventario_vigente(base: Path):
    """3_Sistema/COS_Arquitectura.md; si falta, el unico *_CoS_Inventario_Contratos_v*.md
    de 3_Sistema (D9; nunca 9_Archivo). Copia previa: 9_Archivo/scripts__archiv/latidos_261212_ANTES_arquitectura.py"""
    carpeta = base / "3_Sistema"
    arq = carpeta / ARQUITECTURA
    if arq.is_file():
        return arq
    cand = sorted(
        p for p in carpeta.glob("*" + PAT_INVENTARIO) if p.is_file()
    )
    if not cand:
        return None
    # Si hubiera mas de uno (version nueva aun sin archivar la anterior),
    # gana el de nombre mas alto: los nombres empiezan por YYYYMMDD.
    return cand[-1]


def celdas(linea: str):
    linea = linea.strip()
    if not linea.startswith("|"):
        return None
    partes = [c.strip() for c in linea.strip("|").split("|")]
    return partes


def leer_tabla(ruta: Path):
    """Filas de la tabla F2: dict con id, nombre, esperado, periodo_max_h, patrones."""
    filas = []
    dentro_seccion = False
    texto = ruta.read_text(encoding="utf-8", errors="replace")
    for linea in texto.splitlines():
        if linea.startswith("#") and CABECERA_F2 in linea:
            dentro_seccion = True
            continue
        if dentro_seccion and linea.startswith("#"):
            break  # empezo otra seccion
        if not dentro_seccion:
            continue
        cols = celdas(linea)
        if not cols or len(cols) < 6:
            continue
        m = RE_TRIG.search(cols[0])
        if not m:
            continue  # cabecera, separador o fila de texto
        periodo = None
        mp = re.search(r"\d+", cols[4])
        if mp:
            periodo = int(mp.group(0))
        patrones = RE_CODIGO.findall(cols[5])
        filas.append(
            {
                "id": m.group(1),
                "nombre": cols[1].replace("**", "").strip(),
                "esperado": cols[3].lower(),
                "periodo_max_h": periodo,
                "patrones": patrones,
            }
        )
    return filas


# ---------------------------------------------------------------- medida

def medir(fila, base: Path, ahora: float):
    out = {
        "id": fila["id"],
        "nombre": fila["nombre"],
        "esperado": fila["esperado"],
        "periodo_max_h": fila["periodo_max_h"],
        "patrones": fila["patrones"],
        "ultima_huella": None,
        "ultima_huella_iso": None,
        "horas_desde": None,
        "estado": "ok",
    }
    esperado = fila["esperado"]
    if "no medible" in esperado or "no_medible" in esperado:
        out["estado"] = "no_medible"
        return out
    if esperado.startswith("apagada") or "apagada" in esperado:
        out["estado"] = "apagada"
        return out
    if not fila["patrones"] or fila["periodo_max_h"] is None:
        out["estado"] = "no_medible"
        return out

    ruta, mtime = huella_mas_reciente(fila["patrones"], base)
    if ruta == "SIN_RAIZ":
        out["estado"] = "sin_resolver"
        return out
    if ruta is None:
        out["estado"] = "sin_huella"
        return out
    horas = (ahora - mtime) / 3600.0
    out["ultima_huella"] = ruta
    out["ultima_huella_iso"] = datetime.fromtimestamp(mtime).replace(microsecond=0).isoformat()
    out["horas_desde"] = round(horas, 1)
    out["estado"] = "vencido" if horas > fila["periodo_max_h"] else "ok"
    return out


def escribir_json(destino: Path, datos: dict):
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(destino.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(datos, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    base = base_dir()
    destino = base / "00_Global" / "latidos.json"
    ahora = datetime.now().timestamp()

    datos = {
        "generado": datetime.now().replace(microsecond=0).isoformat(),
        "fuente_tabla": None,
        "base": str(base),
        "n": 0,
        "resumen": {},
        "vencidos": [],
        "latidos": [],
        "aviso": None,
    }

    try:
        inv = inventario_vigente(base)
        if inv is None:
            datos["aviso"] = (
                "No hay COS_Arquitectura.md ni *_CoS_Inventario_Contratos_v*.md en 3_Sistema: "
                "sin tabla de latidos no se puede medir."
            )
        else:
            datos["fuente_tabla"] = inv.name
            filas = leer_tabla(inv)
            if not filas:
                datos["aviso"] = (
                    "%s no tiene tabla de latidos legible (seccion «%s»): "
                    "ninguna fila con `trig_...`." % (inv.name, CABECERA_F2)
                )
            for fila in filas:
                datos["latidos"].append(medir(fila, base, ahora))
    except Exception as exc:  # nunca tumbar la etapa por esto
        datos["aviso"] = "latidos.py fallo: %s: %s" % (type(exc).__name__, exc)

    datos["n"] = len(datos["latidos"])
    resumen = {}
    for lat in datos["latidos"]:
        resumen[lat["estado"]] = resumen.get(lat["estado"], 0) + 1
    datos["resumen"] = resumen
    datos["vencidos"] = [
        l["id"] for l in datos["latidos"] if l["estado"] in ("vencido", "sin_huella")
    ]

    try:
        escribir_json(destino, datos)
    except OSError as exc:
        print("latidos.py: no se pudo escribir %s: %s" % (destino, exc), file=sys.stderr)
        return 1

    if "--print" in argv:
        print("latidos.json · %s · %s" % (datos["generado"], datos["resumen"]))
        for lat in datos["latidos"]:
            print(
                "  %-11s %-34s %s" % (
                    lat["estado"],
                    lat["nombre"][:34],
                    lat["ultima_huella"] or "-",
                )
            )
        if datos["aviso"]:
            print("  aviso: " + datos["aviso"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
