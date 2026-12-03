#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_pendientes.py — 19/10/2026, regla de Benjamin.

Toda tarjeta de ClickUp que no acaba enlazada ni creada como tarea del CoS tiene
que llegarle a Benjamin por dos sitios: la hoja «Hoy» (tablero.py) y el chat
/siguiente-tarea-cos (sesion_delta.py --siguiente). REVISAR_ClickUp.md no lo
lee nadie.

Solo LEE el estado de clickup_ingress y su carpeta revisar/. La unica escritura
es decidir(): deja un fichero en clickup_ingress/decisiones/, que clickup_ingress
aplica en la pasada siguiente con confianza 1.0 y luego archiva.
"""
import json, os, datetime

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
GLOBAL  = os.path.join(os.path.dirname(SCRIPTS), "00_Global")
BASE    = os.path.join(GLOBAL, "clickup_ingress")
REVISAR = os.path.join(BASE, "revisar")
ESTADO  = os.path.join(BASE, "estado.json")
DECIS   = os.path.join(BASE, "decisiones")
MASTER  = os.path.join(GLOBAL, "master_todo.json")
ACCIONES = ("nueva", "vincular", "ignorar")


def _tareas():
    try:
        d = json.load(open(MASTER, encoding="utf-8"))
        return {t.get("id"): t for t in (d.get("tasks") if isinstance(d, dict) else d) or []}
    except Exception:
        return {}


def pendientes(tareas=None):
    """Casos abiertos: vistos == 'revisar' en estado.json, con su fichero mas reciente."""
    try:
        vistos = json.load(open(ESTADO, encoding="utf-8")).get("vistos") or {}
    except Exception:
        return []
    abiertos = {c for c, v in vistos.items() if v == "revisar"}
    if not abiertos or not os.path.isdir(REVISAR):
        return []
    ya_decididos = set()
    if os.path.isdir(DECIS):
        for n in os.listdir(DECIS):
            if n.endswith(".json"):
                ya_decididos.add(n[:-5].split("_")[-1])
    tareas = tareas if tareas is not None else _tareas()
    ultimo = {}
    for n in sorted(os.listdir(REVISAR)):
        if not n.endswith(".json"):
            continue
        cid = n[:-5].split("_")[-1]
        if cid in abiertos and cid not in ya_decididos:
            ultimo[cid] = n
    out = []
    for cid, n in ultimo.items():
        try:
            r = json.load(open(os.path.join(REVISAR, n), encoding="utf-8"))
        except Exception:
            continue
        p = r.get("propuesta") or {}
        tc = str(p.get("tarea_cos") or r.get("tarea_cos") or "").strip() or None
        try:
            conf = float(p.get("confianza")) if p.get("confianza") is not None else None
        except Exception:
            conf = None
        out.append({
            "clickup_id": cid,
            "titulo": r.get("titulo") or "",
            "lista": r.get("lista") or "",
            "url": "https://app.clickup.com/t/%s" % cid,
            "fecha": n[:8],
            "accion": (p.get("accion") or "").lower() or None,
            "confianza": conf,
            "tarea_cos": tc,
            "tarea_cos_titulo": (tareas.get(tc) or {}).get("titulo") if tc else None,
            "tarea_cos_estado": (tareas.get(tc) or {}).get("estado") if tc else None,
            "motivo": p.get("motivo") or r.get("motivo") or "",
            "candidatas": [((tareas.get(c) or {}).get("titulo") or c, (tareas.get(c) or {}).get("estado"))
                           for c in (r.get("candidatas") or [])[:3]],
        })
    out.sort(key=lambda x: x["fecha"])
    return out


def propuesta_txt(x):
    if x["accion"] == "vincular" and x["tarea_cos_titulo"]:
        return "enlazar con «%s» (%s)" % (x["tarea_cos_titulo"][:70], x["tarea_cos_estado"])
    if x["accion"] == "nueva":
        return "crear tarea nueva"
    if x["accion"] == "ignorar":
        return "ignorar"
    return "sin propuesta (%s)" % (x["motivo"][:60] or "el modelo no decidio")


RETENIDAS = os.path.join(BASE, "altas_retenidas.json")
CONFIRMADAS = os.path.join(BASE, "altas_confirmadas.json")


def altas_retenidas():
    """19/11/2026: tareas EPH que no reciben tarjeta hasta que Benjamin diga si o no."""
    try:
        ret = json.load(open(RETENIDAS, encoding="utf-8")).get("retenidas") or []
    except Exception:
        return []
    try:
        conf = json.load(open(CONFIRMADAS, encoding="utf-8"))
    except Exception:
        conf = {}
    return [x for x in ret if str(x.get("id")) not in conf]


def confirmar_alta(tid, decision, motivo=None):
    """Unico escritor de altas_confirmadas.json. 'si' = nace la tarjeta en la pasada
    siguiente; 'no' = esta tarea no va nunca a ClickUp."""
    decision = (decision or "").lower()
    if decision not in ("si", "no"):
        raise ValueError("decision %r: solo si/no" % decision)
    t = _tareas().get(tid)
    if not t:
        raise ValueError("%s no existe en el Tablero" % tid)
    if decision == "si" and t.get("ws") != "EPH":
        raise ValueError("%s es %s: en ClickUp solo entra EPH" % (tid, t.get("ws")))
    try:
        conf = json.load(open(CONFIRMADAS, encoding="utf-8"))
    except Exception:
        conf = {}
    conf[tid] = {"decision": decision, "fecha": datetime.datetime.now().isoformat(timespec="seconds"),
                 "motivo": motivo or "decision de Benjamin en el chat"}
    tmp = CONFIRMADAS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIRMADAS)
    return conf[tid]


def decidir(cid, accion, tarea_cos=None, motivo=None):
    accion = (accion or "").lower()
    if accion not in ACCIONES:
        raise ValueError("accion %r: solo %s" % (accion, "/".join(ACCIONES)))
    if accion == "vincular":
        t = _tareas().get(tarea_cos or "")
        if not t:
            raise ValueError("vincular necesita un ID del Tablero que exista (%r)" % tarea_cos)
        if t.get("ws") != "EPH":
            raise ValueError("%s es %s: en ClickUp solo entra EPH" % (tarea_cos, t.get("ws")))
        if (t.get("clickup_id") or "").strip() and t["clickup_id"] != cid:
            raise ValueError("%s ya esta enlazada con %s" % (tarea_cos, t["clickup_id"]))
    os.makedirs(DECIS, exist_ok=True)
    nombre = "%s_%s.json" % (datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), cid)
    with open(os.path.join(DECIS, nombre), "w", encoding="utf-8") as f:
        json.dump({"clickup_id": cid, "accion": accion, "tarea_cos": tarea_cos,
                   "motivo": motivo or "decision de Benjamin en el chat"}, f, ensure_ascii=False, indent=1)
    return nombre
