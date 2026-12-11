#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_vincular.py — pone el identificador de ClickUp en las tareas del Tablero.

POR QUE HACE FALTA (medido el 20/09/2026): de las 233 tareas de master_todo.json,
NINGUNA llevaba identificador de ClickUp. Sin ese dato, clickup_sync no puede
propagar nada: sabe que una tarea se ha cerrado, pero no que tarjeta es.

COMO VINCULA, y por que asi:
  El workspace tiene tarjetas repetidas literalmente — "3.1 Strategic Operating
  Masterplan" aparece cinco veces en cinco listas distintas. Un emparejamiento
  por parecido escribiria el identificador equivocado, y un identificador
  equivocado es peor que ninguno: cierra en ClickUp una tarjeta que nadie ha
  terminado. Por eso:

    · AUTOMATICO solo cuando el titulo normalizado coincide y hay UN solo
      candidato en todo el workspace. Cero ambiguedad, cero criterio.
    · Todo lo demas se propone en clickup_vinculos_propuestos.json con su
      puntuacion, y no se aplica hasta que Benjamin lo confirma con --aplicar.

MODOS:
  --proponer   lee ClickUp, propone, NO escribe en master_todo (por defecto)
  --aplicar    escribe los vinculos automaticos y los confirmados a mano
"""
import json, os, re, sys, datetime, unicodedata, urllib.request

AICOS_ROOT = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

GLOBAL    = os.path.join(AICOS_ROOT, "00_Global")
TODO      = os.path.join(GLOBAL, "master_todo.json")
PROPUESTAS= os.path.join(GLOBAL, "clickup_vinculos_propuestos.json")
ARCHIV    = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global__archiv")  # D9

API = "https://api.clickup.com/api/v2"
WORKSPACE = "9015492016"          # EPHEMERALL GROUP. La misma frontera que clickup_push.
UMBRAL_PROPUESTA = 0.62           # por debajo no se propone siquiera


def _token():
    t = os.environ.get("CLICKUP_TOKEN")
    if t:
        return t.strip()
    p = os.path.expanduser("~/.aicos/clickup_token")
    if os.path.exists(p):
        with open(p) as f:
            return f.read().strip()
    return None


def _get(path, token):
    req = urllib.request.Request(API + path, headers={"Authorization": token})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    # los prefijos de origen de Xavier no aportan al emparejamiento
    s = re.sub(r"^\[(acta|mail|whatsapp|llamada)\]\s*", "", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s):
    return {w for w in _norm(s).split() if len(w) > 2}


def _parecido(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _todas_las_tareas(token):
    """Todas las listas del workspace, y todas sus tareas (abiertas y cerradas)."""
    tareas = []
    espacios = _get("/team/%s/space?archived=false" % WORKSPACE, token).get("spaces", [])
    listas = []
    for sp in espacios:
        sid = sp["id"]
        for l in _get("/space/%s/list?archived=false" % sid, token).get("lists", []):
            listas.append(l)
        for fo in _get("/space/%s/folder?archived=false" % sid, token).get("folders", []):
            for l in fo.get("lists", []):
                listas.append(l)
    for l in listas:
        pagina = 0
        while True:
            d = _get("/list/%s/task?include_closed=true&subtasks=true&page=%d"
                     % (l["id"], pagina), token)
            lote = d.get("tasks", [])
            for t in lote:
                tareas.append({"id": t["id"], "name": t.get("name", ""),
                               "status": (t.get("status") or {}).get("status"),
                               "lista": l.get("name"), "list_id": l["id"]})
            if len(lote) < 100:
                break
            pagina += 1
    return tareas


def run(aplicar=False):
    datos = json.load(open(TODO))
    tareas = datos.get("tasks") or []
    token = _token()
    if not token:
        return {"error": "sin_token"}

    cu = _todas_las_tareas(token)
    # indice por titulo normalizado, para detectar el caso sin ambiguedad
    por_titulo = {}
    for c in cu:
        por_titulo.setdefault(_norm(c["name"]), []).append(c)

    autos, propuestas, sin_match = [], [], []
    for t in tareas:
        if t.get("clickup_id") or t.get("ws") != "EPH":
            continue
        clave = _norm(t.get("titulo"))
        exactos = por_titulo.get(clave, [])
        if len(exactos) == 1:
            autos.append((t, exactos[0], 1.0, "titulo identico y unico"))
            continue
        if len(exactos) > 1:
            sin_match.append((t, "titulo identico pero %d candidatos" % len(exactos)))
            continue
        mejor, punt = None, 0.0
        for c in cu:
            p = _parecido(t.get("titulo"), c["name"])
            if p > punt:
                mejor, punt = c, p
        if mejor and punt >= UMBRAL_PROPUESTA:
            propuestas.append((t, mejor, round(punt, 3), "parecido"))
        else:
            sin_match.append((t, "sin candidato por encima de %.2f" % UMBRAL_PROPUESTA))

    salida = {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "tareas_eph_sin_vincular": sum(1 for t in tareas
                                       if t.get("ws") == "EPH" and not t.get("clickup_id")),
        "tarjetas_clickup_leidas": len(cu),
        "automaticos": [{"cos": t.get("id"), "titulo": t.get("titulo"),
                         "clickup_id": c["id"], "clickup": c["name"],
                         "lista": c["lista"], "motivo": m}
                        for t, c, _p, m in autos],
        "para_confirmar": [{"cos": t.get("id"), "titulo": t.get("titulo"),
                            "clickup_id": c["id"], "clickup": c["name"],
                            "lista": c["lista"], "parecido": p, "confirmado": False}
                           for t, c, p, _m in propuestas],
        "sin_candidato": [{"cos": t.get("id"), "titulo": t.get("titulo"), "motivo": m}
                          for t, m in sin_match],
    }

    if not aplicar:
        _escribir(PROPUESTAS, salida)
        return {"automaticos": len(autos), "para_confirmar": len(propuestas),
                "sin_candidato": len(sin_match), "aplicado": False}

    # --aplicar: los automaticos + los que Benjamin haya marcado confirmado:true
    confirmados = {}
    previo = {}
    if os.path.exists(PROPUESTAS):
        try:
            previo = json.load(open(PROPUESTAS))
        except Exception:
            previo = {}
    for fila in previo.get("para_confirmar", []):
        if fila.get("confirmado") is True:
            confirmados[fila["cos"]] = fila["clickup_id"]
    for t, c, _p, _m in autos:
        confirmados[t.get("id")] = c["id"]

    os.makedirs(ARCHIV, exist_ok=True)
    sello = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    _escribir(os.path.join(ARCHIV, "master_todo_%s.json" % sello), datos)

    n = 0
    for t in tareas:
        cid = confirmados.get(t.get("id"))
        if cid and not t.get("clickup_id"):
            t["clickup_id"] = cid
            n += 1
    # el esquema tambien se documenta: quien lea el fichero tiene que ver el campo
    esq = datos.get("schema", {}).get("task")
    if isinstance(esq, list) and not any("clickup_id" in x for x in esq):
        esq.append("clickup_id (id de la tarjeta de ClickUp, o ausente)")
    datos["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    _escribir(TODO, datos)

    salida["aplicados"] = n
    _escribir(PROPUESTAS, salida)
    return {"aplicados": n, "para_confirmar": len(propuestas),
            "sin_candidato": len(sin_match), "aplicado": True}


def _escribir(ruta, obj):
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


if __name__ == "__main__":
    print(json.dumps(run(aplicar="--aplicar" in sys.argv), ensure_ascii=False, indent=1))
