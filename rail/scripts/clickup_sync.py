#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_sync.py — Tablero <-> ClickUp, estado. v2, 20/09/2026 (tarde).

QUE RESUELVE (medido el 20/09/2026):
  · master_todo.json tenia 233 tareas y CERO llevaban identificador de ClickUp.
  · Caso real: 86cbex9n0 (Aramark Bochum), urgente, vencida el 13/09, en
    'in progress' con el trabajo entregado el 17/09.

REGLA DE BENJAMIN (20/09/2026): EN CONFLICTO MANDA CLICKUP.
  Si la tarjeta se ha movido desde el ultimo sello, la ha movido una persona.
  El Tablero se alinea con ella. Solo cuando ClickUp esta donde lo dejamos se
  propaga el cambio del CoS.

LO QUE CAMBIO EN v2, DESPUES DE LA REVISION ADVERSARIAL DE ESA MISMA TARDE.
La v1 tenia ocho agujeros. Los importantes, y por que el arreglo es el que es:

  a) SELLABA EL DESTINO ANTES DE SABER SI EL PUSH FUNCIONO. Si clickup_push
     fallaba, la tarea salia del conjunto de candidatas para siempre (estado
     'done' a los dos lados del sello) y la tarjeta se quedaba abierta para
     siempre. Es decir: el modulo escrito para arreglar el caso Bochum lo
     reproducia. Ahora se sella lo OBSERVADO y aparte se anota que se espera
     ('esperando'); si a las dos horas la tarjeta no esta donde se pidio, va a
     revisar/.
  b) EN LA PRIMERA OBSERVACION DE CADA TARJETA no habia sello de ClickUp, asi
     que 'manda ClickUp' no se aplicaba y el Tablero empujaba por encima de lo
     que hubiera puesto un humano. Justo al reves de la regla. Ahora la primera
     vez SIEMPRE manda ClickUp.
  c) UNA TARJETA BORRADA generaba un aviso nuevo cada 30 minutos, para siempre.
  d) DOS TAREAS CON EL MISMO clickup_id se pisaban el sello mutuamente y
     generaban ordenes contradictorias cada pasada.
  e) NO SE MIRABA EL ws: una tarea que pasara a NEX seguia empujando a ClickUp,
     rompiendo la regla del 11/09 ("en ClickUp no entra nada que no sea EPH").
  f) 'waiting' se traducia a 'pendiente', que en las listas en espanol es la
     columna de NO EMPEZADO: bloquear una tarea la devolvia al backlog de Xavier.
  g) Un estado de ClickUp desconocido se declaraba "no lo entiendo"... y a la
     pasada siguiente se empujaba por encima igualmente.
  h) Escribia en comentario_estado, que es de comentario_estado.py.

QUE SIGUE SIN HACER, A PROPOSITO:
  · No escribe en ClickUp. Eso es de clickup_push.py, que tiene la frontera.
  · No adivina identificadores. Vincular es de clickup_ingress.py.
  · No propaga inbox. (Hasta el 13/10/2026 tampoco next, review, later,
    postponed ni cancelled, «son nuestros, no de la columna de Xavier». Benjamin
    lo cambio el 13/10: lo que mueve en el CoS se refleja en ClickUp.)
"""
import json, os, datetime, urllib.request, urllib.error, glob, shutil

from puente_util import (Cerrojo, PuenteError, leer_json_estricto, leer_estado,
                         escribir_json, guardar_todo, clickup_ids_duplicados,
                         no_es_tarea)

AICOS_ROOT = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

GLOBAL   = os.path.join(AICOS_ROOT, "00_Global")
TODO     = os.path.join(GLOBAL, "master_todo.json")
ARCHIV   = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global__archiv")  # D9
JOBS     = os.path.join(GLOBAL, "clickup_jobs")
REVISAR  = os.path.join(JOBS, "revisar")
ESTADO   = os.path.join(GLOBAL, "clickup_sync_estado.json")
INFORME  = os.path.join(GLOBAL, "clickup_sync_ultimo.json")

API = "https://api.clickup.com/api/v2"
WORKSPACE = "9015492016"
WS_ORIGEN = "EPH"
HORAS_ESPERA_PUSH = 2

# 13/10/2026 (Benjamin: «lo que muevo en el CoS se tiene que reflejar en ClickUp»):
# antes solo salian done/in_progress/waiting; next, review, postponed, later y
# cancelled se quedaban en el CoS. inbox sigue sin salir (no es una decision).
BENJAMIN_ID = "106653698"   # su usuario en el workspace de ClickUp (igual que clickup_ingress)
# 22/10/2026: estados cerrados (una tarea ajena abierta se cierra para Benjamin).
CERRADOS = {"done", "cancelled"}
PROPAGABLES = {"done", "in_progress", "waiting", "next", "review", "postponed", "later", "cancelled"}

# Del CoS al literal de ClickUp. Orden de preferencia; se usa el primero que
# EXISTA de verdad en la lista de esa tarea. 'pendiente' ya NO es sinonimo de
# 'waiting' (fallo f): en las listas en espanol es la columna de no empezado.
SINONIMOS = {
    "done":        ["complete", "completado", "completed", "done", "cerrado",
                    "closed", "finalizado", "terminado"],
    "in_progress": ["in progress", "en progreso", "en curso", "doing", "in_progress"],
    "waiting":     ["en espera", "waiting", "on hold", "stand by", "bloqueado", "blocked"],
    # 13/10/2026. Si la lista no tiene un estado propio, se usa el mas cercano
    # que SI exista; si no hay ninguno, va a revisar (no se inventa).
    "next":        ["pendiente", "to do", "por hacer", "abierto", "open", "planning"],
    "review":      ["review", "en revision", "en revisión", "validation", "en progreso", "in progress", "en curso"],
    "postponed":   ["aplazado", "postponed", "en espera", "on hold", "stand by", "waiting"],
    "later":       ["mas tarde", "later", "en espera", "on hold", "stand by", "waiting"],
    "cancelled":   ["cancelado", "cancelled", "canceled", "descartado", "discard"],
}
# Pares que significan lo mismo a ambos lados: en la primera lectura no hay nada
# que decidir ni que empujar (13/10/2026).
EQUIVALENTES = {("inbox", "next"), ("review", "in_progress"),
                ("postponed", "waiting"), ("later", "waiting")}
SIN_TOCAR = {"inbox", "next"}   # columnas de ClickUp que nadie ha trabajado aun

# Del literal de ClickUp al CoS, para cuando manda ClickUp. Es mas amplio que el
# inverso de SINONIMOS: aqui hay que entender TODO lo que vemos, no solo lo que
# sabemos escribir. 'pendiente' entra como 'next' (planificado, no empezado),
# que no es propagable y por tanto no rebota.
ENTRANTE = {
    "complete": "done", "completado": "done", "completed": "done", "done": "done",
    "cerrado": "done", "closed": "done", "finalizado": "done", "terminado": "done",
    "in progress": "in_progress", "en progreso": "in_progress",
    "en curso": "in_progress", "doing": "in_progress",
    "en espera": "waiting", "waiting": "waiting", "on hold": "waiting",
    "bloqueado": "waiting", "blocked": "waiting",
    "pendiente": "next", "to do": "next", "por hacer": "next", "abierto": "next",
    "open": "next", "nuevo": "next", "new": "next", "inbox": "inbox",
    # 13/10/2026: listas en ingles de Xavier (inbox, analisys, planning, in progress,
    # validation, aproved, stand by, Closed, archived, discard, complete), la lista
    # en espanol (abierto, en curso, en revisión, completado) y las de cuentas.
    "planning": "next", "analisys": "in_progress", "analysis": "in_progress",
    "validation": "review", "en revisión": "review", "en revision": "review",
    "aproved": "in_progress", "approved": "in_progress", "stand by": "waiting",
    "discard": "cancelled", "archived": "cancelled",
    "contacted": "waiting", "development": "in_progress",
}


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
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _sellos(ultimo, cid):
    """Compatibilidad con el formato v1, que guardaba solo la cadena del CoS."""
    v = ultimo.get(cid)
    if isinstance(v, dict):
        return v.get("cos"), v.get("cu"), v.get("esperando"), v.get("esperando_desde")
    return v, None, None, None


def _estados_de_la_lista(list_id, token, cache):
    if list_id in cache:
        return cache[list_id]
    try:
        d = _get("/list/%s" % list_id, token)
        nombres = [s.get("status", "") for s in (d.get("statuses") or [])]
    except Exception:
        nombres = []
    cache[list_id] = nombres
    return nombres


def _resolver(semantico, disponibles):
    bajos = {n.lower(): n for n in disponibles if n}
    for cand in SINONIMOS.get(semantico, []):
        if cand.lower() in bajos:
            return bajos[cand.lower()]
    return None


def _horas(iso, ahora):
    try:
        return (ahora - datetime.datetime.fromisoformat(iso)).total_seconds() / 3600.0
    except Exception:
        return 0.0


MIGRACION = os.path.join(JOBS, "migracion_20261013_primera_lectura.json")

def _migrar_primera_lectura(ultimo):
    """Una sola vez (13/10/2026): las tarjetas que se quedaron en «primera lectura:
    el Tablero dice X y la tarjeta Y» se vuelven a leer como primera lectura, para
    que les aplique la regla nueva. Sus ficheros de revisar/ pasan a revisar/archiv/.
    Lo hace esta etapa, bajo su cerrojo: el sello sigue teniendo un solo escritor."""
    if os.path.exists(MIGRACION):
        return
    cids = set()
    arch = os.path.join(REVISAR, "archiv")
    os.makedirs(arch, exist_ok=True)
    for f in glob.glob(os.path.join(REVISAR, "*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if str(d.get("motivo") or "").startswith("primera lectura: el Tablero dice"):
            cid = d.get("task_id")
            if cid:
                cids.add(cid)
            shutil.move(f, os.path.join(arch, os.path.basename(f)))
    for cid in cids:
        v = ultimo.get(cid)
        if isinstance(v, dict) and not v.get("esperando") and not v.get("congelado"):
            ultimo.pop(cid, None)
    # Congeladas por un estado que ahora SI se entiende: se descongelan y se releen.
    for cid, v in list(ultimo.items()):
        if isinstance(v, dict) and v.get("congelado") and str(v.get("cu") or "").lower() in ENTRANTE:
            ultimo.pop(cid, None); cids.add(cid)
    for f in glob.glob(os.path.join(REVISAR, "*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        m = str(d.get("motivo") or "")
        if d.get("task_id") in cids or "no tiene equivalente en la lista" in m or m.startswith("la API responde 5"):
            shutil.move(f, os.path.join(arch, os.path.basename(f)))
    escribir_json(MIGRACION, {"fecha": datetime.datetime.now().isoformat(timespec="seconds"),
                              "tarjetas": sorted(cids)})
    print("clickup_sync: migracion primera lectura, %d tarjetas se releen" % len(cids))


def run():
    try:
        with Cerrojo("clickup_puente"):
            return _run()
    except PuenteError as e:
        return {"ok": False, "motivo": str(e)}


def _run():
    os.makedirs(JOBS, exist_ok=True)
    os.makedirs(REVISAR, exist_ok=True)
    ahora = datetime.datetime.now()
    sello = ahora.strftime("%Y%m%d_%H%M")

    datos  = leer_json_estricto(TODO)          # explota si no se puede leer
    tareas = datos.get("tasks") or []
    if not tareas:
        return {"ok": False, "motivo": "master_todo.json sin tareas: no toco nada"}

    ultimo, aviso_estado = leer_estado(ESTADO)
    _migrar_primera_lectura(ultimo)

    informe = {"generado": ahora.isoformat(timespec="seconds"),
               "tareas_tablero": len(tareas),
               "con_clickup_id": sum(1 for t in tareas if t.get("clickup_id")),
               "candidatas": 0, "jobs": 0, "revisar": 0,
               "adoptadas_de_clickup": 0, "duplicados": 0,
               "sin_token": False, "detalle": []}
    if aviso_estado:
        informe["aviso"] = aviso_estado

    # --- duplicados: dos tareas sobre la misma tarjeta (fallo d) -------------
    dup = clickup_ids_duplicados(tareas)
    apartados = set(dup)
    if dup:
        informe["duplicados"] = len(dup)
        escribir_json(os.path.join(REVISAR, "PERSISTENTE_duplicados.json"),
                      {"motivo": "varias tareas del Tablero apuntan a la misma tarjeta; "
                                 "no se toca ninguna hasta que Benjamin decida cual vale",
                       "duplicados": dup})

    candidatas = []
    for t in tareas:
        cid = (t.get("clickup_id") or "").strip()
        if not cid or cid in apartados:
            continue
        # fallo e: en ClickUp no entra nada que no sea EPH, tampoco si la tarea
        # cambio de workspace DESPUES de haberse vinculado.
        if t.get("ws") != WS_ORIGEN:
            escribir_json(os.path.join(REVISAR, "PERSISTENTE_ws_%s.json" % cid),
                          {"task_id": cid, "tarea_cos": t.get("id"), "ws": t.get("ws"),
                           "motivo": "la tarea del Tablero ya no es EPH pero sigue "
                                     "vinculada a una tarjeta de ClickUp"})
            informe["revisar"] += 1
            continue
        if t.get("clickup_roto"):
            continue                              # ya avisado, ver fallo c
        est = (t.get("estado") or "").strip()
        cos_sellado, cu_sellado, esperando, _desde = _sellos(ultimo, cid)
        empuje  = est in PROPAGABLES and cos_sellado != est
        primera = cu_sellado is None
        vigilar = primera or bool(esperando) or not (
            est == "done" and ENTRANTE.get(str(cu_sellado).lower()) == "done")
        if not (empuje or vigilar):
            continue
        candidatas.append((cid, est, t))

    informe["candidatas"] = len(candidatas)
    if not candidatas:
        escribir_json(INFORME, informe)
        escribir_json(ESTADO, ultimo)
        return {"ok": True, "candidatas": 0, "jobs": 0}

    token = _token()
    if not token:
        informe["sin_token"] = True
        escribir_json(INFORME, informe)
        return {"ok": False, "motivo": "sin token de ClickUp",
                "candidatas": len(candidatas)}

    cache, ops, revisar, adoptadas = {}, [], [], []

    def _adoptar(t, est, sem, actual, nota):
        if sem != est:
            adoptadas.append(t.get("id"))
            t["estado"] = sem
            t["actualizada"] = ahora.date().isoformat()
            # fallo h: comentario_estado es de comentario_estado.py; aqui se usa
            # un campo propio para no destruir su veredicto ATENDIDO/PENDIENTE.
            t["nota_clickup"] = ("%s — %s (%s -> %s, literal '%s')"
                                 % (ahora.date().isoformat(), nota, est, sem, actual))
            informe["detalle"].append({"task_id": t.get("clickup_id"),
                                       "accion": "adoptado_de_clickup",
                                       "de": est, "a": sem, "literal": actual})

    for cid, est, t in candidatas:
        cos_sellado, cu_sellado, esperando, esperando_desde = _sellos(ultimo, cid)
        try:
            tarea = _get("/task/%s" % cid, token)
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                # fallo c: la tarjeta ya no existe (o no la vemos). Se avisa UNA
                # vez, se marca la tarea y se deja de preguntar cada 30 minutos.
                t["clickup_roto"] = "%s: la API responde %s al leerla" % (
                    ahora.date().isoformat(), e.code)
                revisar.append((cid, est, t,
                                "la tarjeta no existe o no es visible (HTTP %s). "
                                "El enlace del Tablero apunta a algo que ya no esta; "
                                "no se vuelve a preguntar hasta que se limpie "
                                "'clickup_roto' en la tarea." % e.code))
                adoptadas.append(t.get("id"))     # hay que guardar la marca
                continue
            revisar.append((cid, est, t, "la API responde %s al leer la tarea" % e.code))
            continue
        except Exception as e:
            # transitorio: ni se sella ni se avisa, se reintenta en 30 minutos
            informe["detalle"].append({"task_id": cid, "accion": "reintentar",
                                       "motivo": str(e)[:120]})
            continue

        # la tarjeta puede haberse movido de workspace (fallo e, segunda mitad)
        if str(tarea.get("team_id") or "") != WORKSPACE:
            escribir_json(os.path.join(REVISAR, "PERSISTENTE_workspace_%s.json" % cid),
                          {"task_id": cid, "tarea_cos": t.get("id"),
                           "motivo": "la tarjeta vive ahora en el workspace %s y solo "
                                     "esta permitido %s" % (tarea.get("team_id"), WORKSPACE)})
            informe["revisar"] += 1
            continue

        # --- 0a. tarjeta de otra persona (14/10/2026, regla de Benjamin) -------
        # Si la tarjeta tiene responsables y Benjamin no esta entre ellos, el CoS
        # no la mueve ni adopta su estado: es trabajo de otro.
        _asig = [str(a.get("id")) for a in (tarea.get("assignees") or [])]
        if _asig and BENJAMIN_ID not in _asig:
            # 22/10/2026 (regla de Benjamin, COS-20261022-S2): una tarjeta que no es
            # suya no tiene vinculo con el CoS. Se quita el vinculo (clickup_id ->
            # clickup_id_desvinculado) y, si la tarea seguia abierta, se cierra para
            # Benjamin. Vale igual si nunca fue suya o si en ClickUp pasa de el a otro.
            # A ClickUp no se le escribe nada: la tarjeta sigue viva para quien la lleva.
            # Sin clickup_id, ni este modulo ni ningun push vuelven a tocarla; si un dia
            # se la reasignan a el, clickup_ingress la vera como tarjeta nueva.
            _quien = ", ".join(sorted((a.get("username") or a.get("email") or str(a.get("id")))
                                      for a in (tarea.get("assignees") or [])))
            _hoy = ahora.date().isoformat()
            t["clickup_id_desvinculado"] = cid
            t["clickup_id"] = None
            _de = est
            if est not in CERRADOS:
                t["estado"] = "done"
                t["actualizada"] = _hoy
                est = "done"
            t["nota_clickup"] = ("%s — tarjeta %s asignada en ClickUp a %s, no a Benjamin: "
                                 "vinculo quitado%s" % (_hoy, cid, _quien,
                                 "" if _de in CERRADOS else ", cerrada para Benjamin (%s -> done)" % _de))
            informe["detalle"].append({"task_id": cid, "accion": "ajena_desvinculada",
                                       "tarea_cos": t.get("id"), "de": _de, "a": est,
                                       "lleva": _quien})
            adoptadas.append(t.get("id"))   # hay que guardar el cambio
            ultimo[cid] = {"cos": est, "cu": (tarea.get("status") or {}).get("status", ""),
                           "ajena": True}
            continue

        # --- 0. ¿es esto una tarea siquiera? ---------------------------------
        # Guarda anadida el 21/09/2026 despues de cerrar por error el expediente
        # O26012 en ClickUp. Se mira ANTES que nada: sobre un expediente o una
        # cuenta no se empuja, no se adopta y no se avisa cada media hora.
        _lid = (tarea.get("list") or {}).get("id")
        _est_lista = _estados_de_la_lista(_lid, token, cache) if _lid else []
        _no, _motivo = no_es_tarea(tarea.get("name"), _est_lista)
        if _no:
            if not t.get("clickup_no_tarea"):
                t["clickup_no_tarea"] = _motivo
                adoptadas.append(t.get("id"))
                escribir_json(os.path.join(REVISAR, "PERSISTENTE_no_tarea_%s.json" % cid),
                              {"task_id": cid, "tarea_cos": t.get("id"),
                               "titulo": tarea.get("name"), "motivo": _motivo,
                               "accion": "el puente no tocara esta tarjeta; quita "
                                         "'clickup_id' de la tarea del Tablero si el "
                                         "enlace no deberia existir"})
            ultimo[cid] = {"cos": est, "cu": (tarea.get("status") or {}).get("status", ""),
                           "congelado": True}
            continue

        actual = (tarea.get("status") or {}).get("status", "")
        sem_actual = ENTRANTE.get(actual.lower())

        # --- 1. primera observacion de la tarjeta ----------------------------
        # Aqui NO hay conflicto que resolver: nadie ha movido nada delante de
        # nosotros, simplemente los dos lados llevaban vidas separadas. Aplicar
        # "manda ClickUp" en bruto seria tan malo como lo contrario: las 159
        # tareas ya cerradas en el Tablero volverian a abrirse contra una
        # tarjeta que nadie ha tocado en un mes — justo el caso Bochum, pero al
        # reves. Se decide por quien tiene la informacion mas fresca:
        #   · CoS 'done' y tarjeta abierta  -> el CoS sabe mas (entrego el
        #     trabajo). Se empuja. ESTE ES EL CASO BOCHUM.
        #   · CoS no 'done' y tarjeta cerrada -> alguien la cerro; el CoS va por
        #     detras. Se adopta.
        #   · Cualquier otro desacuerdo -> no lo se, y lo escribo una vez en
        #     revisar/ en lugar de inventarme una direccion.
        empuja_directo = False
        sin_comentario = False
        if cu_sellado is None:
            cu_cerrada = sem_actual == "done"
            if sem_actual is None:
                revisar.append((cid, est, t,
                                "primera lectura y el estado '%s' no lo se traducir; "
                                "no adopto lo que no entiendo" % actual))
                ultimo[cid] = {"cos": est, "cu": actual, "congelado": True}
                continue
            if est != "done" and cu_cerrada:
                _adoptar(t, est, sem_actual, actual,
                         "primera lectura: la tarjeta ya estaba cerrada y el Tablero no")
                ultimo[cid] = {"cos": sem_actual, "cu": actual}
                continue
            if sem_actual == est:
                ultimo[cid] = {"cos": est, "cu": actual}
                continue
            if (est, sem_actual) in EQUIVALENTES:
                ultimo[cid] = {"cos": est, "cu": actual}
                continue
            if sem_actual in SIN_TOCAR and est in PROPAGABLES:
                # 13/10/2026, regla de Benjamin: la tarjeta sigue sin tocar en
                # ClickUp y el CoS ya la movio -> el CoS sabe mas, se empuja.
                empuja_directo = True
                sin_comentario = True   # alineacion inicial: sin 66 avisos a Xavier
            elif est == "done" and not cu_cerrada:
                # salta los bloques 2-4: no hay sello previo que comparar, y
                # compararlo con None hacia que "cu_movido" fuera siempre cierto
                # y se adoptara justo lo que queremos empujar.
                empuja_directo = True
            else:
                revisar.append((cid, est, t,
                                "primera lectura: el Tablero dice '%s' y la tarjeta '%s'. "
                                "No se cual manda, asi que no toco ninguno de los dos."
                                % (est, actual)))
                ultimo[cid] = {"cos": est, "cu": actual}
                continue

        # --- 2. se pidio un cambio y aun no se ve (fallo a) -------------------
        if esperando and not empuja_directo:
            if actual.lower() == str(esperando).lower():
                ultimo[cid] = {"cos": est, "cu": actual}       # el push llego
                informe["detalle"].append({"task_id": cid, "accion": "push_confirmado",
                                           "estado": actual})
                continue
            if _horas(esperando_desde, ahora) >= HORAS_ESPERA_PUSH:
                revisar.append((cid, est, t,
                                "se pidio mover la tarjeta a '%s' hace mas de %d h y "
                                "sigue en '%s': el job no se ha aplicado"
                                % (esperando, HORAS_ESPERA_PUSH, actual)))
                ultimo[cid] = {"cos": est, "cu": actual}       # se deja de esperar
                continue
            continue                                           # aun dentro de plazo

        cu_movido = (not empuja_directo) and actual.lower() != str(cu_sellado).lower()

        # --- 3. conflicto: manda ClickUp -------------------------------------
        if cu_movido:
            if sem_actual is None:
                # fallo g: antes se avisaba y a la pasada siguiente se empujaba
                # por encima igualmente. Ahora la tarea queda CONGELADA: nada
                # sale del CoS hacia esa tarjeta hasta que un humano lo resuelva.
                revisar.append((cid, est, t,
                                "ClickUp se movio a '%s', que no se traducir. La tarea "
                                "queda congelada: no se empuja nada hasta que se quite "
                                "'congelado' del sello." % actual))
                ultimo[cid] = {"cos": est, "cu": actual, "congelado": True}
                continue
            _adoptar(t, est, sem_actual, actual, "la tarjeta la movio una persona")
            ultimo[cid] = {"cos": sem_actual, "cu": actual}
            continue

        if (ultimo.get(cid) or {}).get("congelado"):
            continue                                # sigue congelada, no se toca

        # --- 4. solo vigilabamos ---------------------------------------------
        if not empuja_directo and not (est in PROPAGABLES and cos_sellado != est):
            ultimo[cid] = {"cos": est, "cu": actual}
            continue

        # --- 5. el CoS se movio: traducir y pedir el cambio -------------------
        list_id = (tarea.get("list") or {}).get("id")
        disponibles = _estados_de_la_lista(list_id, token, cache) if list_id else []
        destino = _resolver(est, disponibles)
        if not destino:
            revisar.append((cid, est, t,
                            "'%s' no tiene equivalente en la lista '%s' (estados: %s)"
                            % (est, (tarea.get("list") or {}).get("name"),
                               ", ".join(disponibles) or "desconocidos")))
            continue
        if actual.lower() == destino.lower():
            ultimo[cid] = {"cos": est, "cu": actual}
            informe["detalle"].append({"task_id": cid, "accion": "ya_estaba",
                                       "estado": destino})
            continue

        _op = {
            "task_id": cid,
            "estado": destino,
            "evidencia": "Tablero del CoS (master_todo.json, tarea %s): estado '%s' "
                         "a %s. Propagado por clickup_sync."
                         % (t.get("id"), est, datos.get("updated")),
            "comentario": "El CoS ha movido esta tarea a '%s' en el Tablero. "
                          "Siguiente accion registrada: %s"
                          % (est, (t.get("siguiente_accion") or "sin registrar")),
        }
        if sin_comentario:
            _op.pop("comentario")
        else:
            # 19/11/2026: el comentario copia la siguiente accion en la tarjeta. Si
            # nombra algo de NEX/WM, se manda sin ese texto (falla cerrado).
            try:
                import ws_frontera as _wf
                _bl, _hits = _wf.bloquea(t.get("siguiente_accion"))
            except Exception:
                _bl, _hits = True, [("error", "ws_frontera")]
            if _bl:
                _op["comentario"] = "El CoS ha movido esta tarea a '%s' en el Tablero." % est
                try:
                    _wf.registrar(t.get("id"), "clickup_sync (comentario recortado)", _hits, t.get("titulo"))
                except Exception:
                    pass
        ops.append(_op)
        # Se sella lo OBSERVADO, y aparte lo que se espera. Nunca se da por hecho
        # un cambio que todavia no ha escrito nadie.
        ultimo[cid] = {"cos": est, "cu": actual, "esperando": destino,
                       "esperando_desde": ahora.isoformat(timespec="seconds")}
        informe["detalle"].append({"task_id": cid, "accion": "job",
                                   "de": actual, "a": destino})

    if ops:
        escribir_json(os.path.join(JOBS, "%s_sync.json" % sello),
                      {"generado": ahora.isoformat(timespec="seconds"),
                       "source": "clickup_sync", "ws": WS_ORIGEN, "ops": ops})
        informe["jobs"] = len(ops)

    for cid, est, t, motivo in revisar:
        escribir_json(os.path.join(REVISAR, "%s_%s.json" % (sello, cid)),
                      {"task_id": cid, "estado_cos": est, "tarea_cos": t.get("id"),
                       "titulo": t.get("titulo"), "motivo": motivo})
    informe["revisar"] += len(revisar)
    informe["adoptadas_de_clickup"] = len(set(adoptadas))

    if adoptadas:
        guardar_todo(TODO, datos, ARCHIV, sello, "sync")

    escribir_json(ESTADO, ultimo)
    escribir_json(INFORME, informe)
    return {"ok": True, "candidatas": len(candidatas), "jobs": informe["jobs"],
            "revisar": informe["revisar"], "adoptadas": informe["adoptadas_de_clickup"],
            "duplicados": informe["duplicados"]}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
