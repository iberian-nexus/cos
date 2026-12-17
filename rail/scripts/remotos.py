#!/usr/bin/env python3
"""remotos.py — el CoS sin el Mac encendido (07/10/2026, decision de Benjamin).

POR QUE EXISTE
--------------
Benjamin trabaja a menudo con Claude cuando el Mac esta apagado. Sin el Mac no hay
shell: ni se lee master_todo.json ni corre sesion_delta.py. La carpeta AI-CoS vive en
su Drive de IBN, y el conector de Drive de las sesiones en la nube SI la ve (crear, no
sobrescribir). Este modulo cierra el circuito por el Drive:

  1. exportar()  -> 00_Global/TAREAS_ABIERTAS.json + .xlsx (escritor unico: este modulo)
     Foto ligera de las tareas abiertas, con una huella por tarea. Etapa 'exportar',
     despues de 'tablero'. Solo reescribe si cambian las tareas.
  2. ingerir()   <- 00_Global/todo_deltas/remotos/*.json  (los deja el chat sin Mac)
     Etapa 'remotos', DESPUES de 'deltas' (07/10: antes un delta local pendiente podia pisar lo remoto sin conflicto). Cada fichero pasa por las MISMAS reglas que
     sesion_delta.py (construir + validar_delta de compact_deltas). Si la tarea cambio
     desde la foto en la que se baso el chat (huella distinta), NO se aplica: va a
     remotos/rechazados/ con su motivo (conflicto). Lo valido se escribe como un delta
     normal en todo_deltas/ y lo aplica compact_deltas en la misma pasada.
     Rechazos nuevos -> la etapa devuelve ok:false, asi salen en REPARAR.md / «Hoy».
  3. paquete_viaje(desde, hasta) -> lista de tareas para un viaje: por defecto TODAS
     las abiertas con deadline <= fin del viaje (incluidas las vencidas). La lectura
     de contexto (actas, hilos, documentos) la hace una sesion LLM con el Mac encendido.

Formato de un delta remoto (lo escribe el chat con el conector de Drive):
  {"resumen": "...", "base": "<campo 'generado' de TAREAS_ABIERTAS.json>",
   "huellas": {"EPH-...": "<huella de esa tarea en la foto>"},
   "ops": [ ...exactamente como la entrada de sesion_delta.py... ]}

Uso manual:
  python3 remotos.py --exportar | --ingerir
  python3 remotos.py --viaje 2026-10-20 2026-10-27
"""
import json, os, sys, hashlib, shutil, datetime, re

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)
import sesion_delta as sd

FOTO      = os.path.join(sd.GLOBAL, "TAREAS_ABIERTAS.json")
FOTO_XLSX = os.path.join(sd.ROOT, "1_Hoy", "TAREAS_ABIERTAS.xlsx")  # D9;  # el conector de Drive lee xlsx como texto; el JSON lo devuelve en base64
REMOTOS   = os.path.join(sd.DELTAS, "remotos")
PROCESADOS = os.path.join(REMOTOS, "procesados")
RECHAZ    = os.path.join(REMOTOS, "rechazados")
CERRADAS  = {"done", "cancelled"}
CAMPOS_FOTO = ("id", "ws", "titulo", "estado", "prioridad", "score", "deadline", "actualizada",
               "siguiente_accion", "comentario_benjamin", "entregable", "documento_revisar",
               "dependencias", "clickup_url")
CORTE = {"siguiente_accion": 300, "comentario_benjamin": 200}
# 15/10/2026 (Medico): historial de huellas por foto. Las sesiones de voz a veces no
# tienen la huella y escriben un marcador ("FALTA_HUELLA"); antes eso se leia como
# huella distinta -> "la tarea cambio" (falso). Con el historial, la huella se toma de
# la foto citada en "base" y el control de conflictos sigue siendo exacto.
HUELLAS_HIST = os.path.join(sd.GLOBAL, "TAREAS_ABIERTAS_huellas.json")
N_HIST = 96
_HEX12 = re.compile(r"^[0-9a-f]{12}$")
# 29/10/2026 (Medico): solo sinonimos inequivocos; lo demas sigue rechazandose.
_PRIO_ES = {"critica": "Critical", "crítica": "Critical", "critical": "Critical",
            "alta": "High", "high": "High", "media": "Normal", "normal": "Normal",
            "baja": "Low", "low": "Low",
            # 18/11/2026 (Medico): la voz del 17/11 escribio 'Medium' (ingles) y sesion_delta
            # rechazo el delta entero (2 tareas nuevas del podcast). Medium/medio/mittel -> Normal.
            "medium": "Normal", "medio": "Normal", "mittel": "Normal",
            "hoch": "High", "niedrig": "Low"}


# 16/10/2026 (Medico, orden de Benjamin): conflicto POR CAMPO. Antes una huella distinta
# rechazaba el delta entero aunque la sesion de voz solo anadiera una nota o tocara un campo
# que nadie mas habia cambiado. Ahora: se guarda un hash por campo para cada huella vista
# en las fotos (clave "_campos" del historial); si la tarea cambio, solo se apartan los
# campos que la sesion quiere escribir Y que cambiaron desde su foto. Lo que cambio un
# delta remoto anterior (Benjamin por voz, <48 h) no cuenta como conflicto.
CAMPOS_HUELLA = ("estado", "siguiente_accion", "comentario_benjamin", "deadline", "prioridad", "titulo")
HORAS_PROPIOS = 48


def _hc(v):
    return hashlib.sha1(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]


def _campos_h(t):
    return {k: _hc(t.get(k)) for k in CAMPOS_HUELLA}


def _propios():
    """{(id, campo): {hash}} de lo escrito por deltas remotos en las ultimas HORAS_PROPIOS."""
    out, lim = {}, datetime.datetime.now().timestamp() - HORAS_PROPIOS * 3600
    for d in (sd.DELTAS, os.path.join(sd.DELTAS, "applied")):
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            ruta = os.path.join(d, fn)
            if "_delta_remoto_" not in fn or not fn.endswith(".json") or os.path.getmtime(ruta) < lim:
                continue
            try:
                for op in json.load(open(ruta)).get("ops", []):
                    t = op.get("task") or {}
                    for k in CAMPOS_HUELLA:
                        if k in t:
                            out.setdefault((t.get("id"), k), set()).add(_hc(t[k]))
            except Exception:
                pass
    return out


def huella(t):
    base = {k: t.get(k) for k in ("estado", "siguiente_accion", "comentario_benjamin",
                                   "deadline", "prioridad", "titulo")}
    return hashlib.sha1(json.dumps(base, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _abiertas(tasks):
    out = []
    for t in tasks.values():
        if t.get("estado") in CERRADAS:
            continue
        r = {k: t.get(k) for k in CAMPOS_FOTO if t.get(k) not in (None, "", [])}
        for k, n in CORTE.items():
            if isinstance(r.get(k), str) and len(r[k]) > n:
                r[k] = r[k][:n] + "…"
        r["huella"] = huella(t)
        out.append(r)
    out.sort(key=lambda r: (r.get("deadline") or "9999", -(r.get("score") or 0)))
    return out


def exportar():
    tareas = _abiertas(sd._master())
    previo, gen_previo = None, None
    if os.path.exists(FOTO):
        try:
            _p = json.load(open(FOTO))
            previo, gen_previo = _p.get("tareas"), _p.get("generado")
        except Exception:
            previo = None
    # 09/11/2026 (Benjamin, modo voz): sin cambios la foto conservaba su "generado" viejo y la
    # sesion de voz la daba por desfasada (lunes 09:00 veia "viernes 14:17" con el contenido al dia).
    # Ahora, si la foto no cambia pero tiene mas de 60 min, se reescribe con hora nueva.
    if previo == tareas and os.path.exists(FOTO_XLSX):
        try:
            edad_min = (sd._ahora() - datetime.datetime.fromisoformat(gen_previo)).total_seconds() / 60
        except Exception:
            edad_min = 9999
        if edad_min < 60:
            return {"ok": True, "detalle": "sin cambios (%d abiertas)" % len(tareas)}
    doc = {"generado": sd._ahora().isoformat(timespec="seconds"),
           "nota": "Foto de las tareas abiertas para sesiones sin Mac. Escritor unico: remotos.py. "
                   "Para cambiar algo, delta remoto en todo_deltas/remotos/ citando 'generado' y la huella.",
           "n": len(tareas), "tareas": tareas}
    tmp = FOTO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FOTO)
    _guardar_hist(doc, sd._master())
    _xlsx(doc)
    return {"ok": True, "detalle": "%d abiertas exportadas" % len(tareas)}


def _leer_hist():
    try:
        h = json.load(open(HUELLAS_HIST))
        return h if isinstance(h, dict) else {}
    except Exception:
        return {}


def _guardar_hist(doc, tasks=None):
    h = _leer_hist()
    campos = h.pop("_campos", {}) if isinstance(h.get("_campos"), dict) else {}
    h.pop("_campos", None)
    h[doc["generado"]] = {t["id"]: t["huella"] for t in doc["tareas"] if t.get("id")}
    for k in sorted(h)[:-N_HIST]:
        del h[k]
    for t in (tasks or {}).values():
        if t.get("estado") not in CERRADAS:
            campos[huella(t)] = _campos_h(t)
    vivas = {v for foto in h.values() for v in foto.values()}
    h["_campos"] = {k: v for k, v in campos.items() if k in vivas}
    tmp = HUELLAS_HIST + ".tmp"
    with open(tmp, "w") as f:
        json.dump(h, f, ensure_ascii=False)
    os.replace(tmp, HUELLAS_HIST)


def _huella_de_base(base, tid, hist):
    """Huella que tenia tid en la foto 'base' (acepta base con o sin segundos)."""
    if not base:
        return None
    fotos = sorted((k for k in hist if not k.startswith("_")), reverse=True)
    for g in fotos:
        if g == base or g.startswith(base) or g[:16] == str(base)[:16]:
            return (hist.get(g) or {}).get(tid)
    # 16/12/2026 (Benjamin): una base que no es la hora de ninguna foto (el chat del 15/12
    # puso 21:23:57; las fotos eran 20:52 y 21:55) se rechazaba como CONFLICTO aunque la
    # tarea no habia cambiado. Ahora vale la ultima foto ANTERIOR a esa base: si la tarea
    # cambio despues, la huella no coincide y sigue el control por campo de siempre.
    b = str(base)
    if len(b) == 16:
        b += ":59"
    for g in fotos:
        if g <= b:
            return (hist.get(g) or {}).get(tid)
    return None


def _rechazos_recientes():
    if not os.path.isdir(RECHAZ):
        return []
    lim = datetime.datetime.now().timestamp() - 24 * 3600
    return sorted(f for f in os.listdir(RECHAZ) if f.endswith(".json")
                  and os.path.getmtime(os.path.join(RECHAZ, f)) > lim)


def _xlsx(doc):
    from openpyxl import Workbook
    cols = ["id", "ws", "estado", "prioridad", "score", "deadline", "titulo", "siguiente_accion",
            "comentario_benjamin", "entregable", "huella"]
    wb = Workbook(); ws = wb.active; ws.title = "Abiertas"
    ws.append(["Foto generada: %s · %d tareas abiertas · escritor: remotos.py" % (doc["generado"], doc["n"])])
    ws.append(cols)
    for t in doc["tareas"]:
        ws.append([t.get(c) if not isinstance(t.get(c), (list, dict)) else json.dumps(t.get(c), ensure_ascii=False) for c in cols])
    tmp = os.path.join(os.path.dirname(FOTO_XLSX), ".TAREAS_ABIERTAS.tmp.xlsx")  # D9: mismo directorio que el destino (Drive conserva el ID)
    wb.save(tmp)
    os.replace(tmp, FOTO_XLSX)


def _apartar(ruta, destino, motivo=None):
    os.makedirs(destino, exist_ok=True)
    final = os.path.join(destino, os.path.basename(ruta))
    shutil.move(ruta, final)
    if motivo:
        with open(final + ".motivo.txt", "w") as f:
            f.write("%s\n%s\n" % (sd._ahora().isoformat(timespec="seconds"), motivo))


def ingerir():
    if not os.path.isdir(REMOTOS):
        return {"ok": True, "detalle": "sin bandeja remota"}
    ficheros = sorted(f for f in os.listdir(REMOTOS) if f.endswith(".json"))
    if not ficheros:
        # 15/10 (Medico): un rechazo salia en REPARAR solo durante UNA pasada (30 min) y
        # luego desaparecia hasta el umbral de 24 h. Ahora sigue en rojo mientras haya
        # rechazos de <24 h en el primer nivel de rechazados/ (se acusan moviendolos a archiv/).
        pend = _rechazos_recientes()
        if pend:
            return {"ok": False, "motivo": "remotos: %d delta(s) remoto(s) rechazados sin revisar en todo_deltas/remotos/rechazados/: %s"
                    % (len(pend), ", ".join(pend))}
        return {"ok": True, "detalle": "nada pendiente"}
    hist = _leer_hist()
    hcampos = hist.get("_campos") or {}
    propios = _propios()
    aplicados, rechazados, parciales, whatsapps = [], [], [], []
    for fn in ficheros:
        ruta = os.path.join(REMOTOS, fn)
        try:
            entrada = json.load(open(ruta))
            # 16/10/2026: la voz escribio 28 deltas como UNA op suelta {"op":..,"id":..,"base":..} sin envoltorio
            # y todos cayeron por 'sin ops'. Se envuelve aqui: el contenido era correcto, solo fallaba la forma.
            if isinstance(entrada, dict) and "ops" not in entrada and entrada.get("op") in ("update", "add"):
                _op = dict(entrada); _base = _op.pop("base", None)
                entrada = {"base": _base, "resumen": "(envuelto) %s %s" % (_op.get("op"), _op.get("id")), "ops": [_op]}
            # 26/11/2026 (Medico): la voz del 25/11 escribio el delta como una LISTA de ops sin envoltorio
            # y la etapa cayo con "'list' object has no attribute 'get'", bloqueando tambien los ficheros
            # siguientes de la bandeja. Una lista de ops validas se envuelve; cualquier otra forma se aparta.
            if isinstance(entrada, list) and entrada and all(isinstance(o, dict) and o.get("op") in ("update", "add") for o in entrada):
                entrada = {"resumen": "(envuelto, lista) " + ", ".join("%s %s" % (o.get("op"), o.get("id")) for o in entrada),
                           "ops": entrada}
            if not isinstance(entrada, dict):
                raise ValueError("forma no reconocida (%s); se espera {\"ops\": [...]}" % type(entrada).__name__)
        except Exception as e:
            _apartar(ruta, RECHAZ, "JSON ilegible: %s" % e); rechazados.append(fn); continue
        # 03/12/2026: WhatsApp dictado (voz o chat) -> pestaña WhatsApp del Tablero. No es una tarea.
        if str(entrada.get("tipo") or "").lower() == "whatsapp":
            try:
                import whatsapp_triage as _wt
                _wt.anadir_manual(entrada, fn.replace(".json", ""))
                _apartar(ruta, PROCESADOS); whatsapps.append(fn)
            except Exception as e:
                _apartar(ruta, RECHAZ, "WhatsApp dictado no valido: %s" % e); rechazados.append(fn)
            continue
        # 16/12/2026 (Benjamin): orden del embudo de propiedades (skill /nueva-promocion) -> embudo.aplicar_orden.
        # Excel ocupado: el fichero se queda en la bandeja y se reintenta en la pasada siguiente.
        if str(entrada.get("tipo") or "").lower() == "embudo":
            try:
                import embudo as _em
                _em.aplicar_orden(entrada)
                _apartar(ruta, PROCESADOS); whatsapps.append(fn)
            except Exception as e:
                if type(e).__name__ == "Pospuesto":
                    continue
                _apartar(ruta, RECHAZ, "orden de embudo no valida: %s" % e); rechazados.append(fn)
            continue
        tasks = sd._master()
        huellas = dict(entrada.get("huellas") or {})
        # 10/10/2026: las sesiones de voz ponen la huella DENTRO de cada op ("huella": ...).
        # Se acepta igual: se pasa al mapa y se quita de la op (sesion_delta no la admite).
        for _op in entrada.get("ops") or []:
            # 11/11/2026 (Medico): la voz del 10/11 metio los cambios dentro de "campos": {...}
            # y sesion_delta rechazo 8 deltas enteros ('campos no permitidos'). Se aplanan aqui;
            # un campo que ya este suelto en la op gana. Lo no permitido sigue rechazandose.
            if isinstance(_op, dict) and isinstance(_op.get("campos"), dict):
                for _k, _v in _op.pop("campos").items():
                    _op.setdefault(_k, _v)
            if isinstance(_op, dict) and "huella" in _op:
                _h = _op.pop("huella")
                if _op.get("id") and _h and _op.get("id") not in huellas:
                    huellas[_op["id"]] = _h
            # 29/10/2026 (Medico): las instrucciones del proyecto piden "base" en CADA op
            # update, y sesion_delta la rechaza ('campos no permitidos'). El 28/10 eso tiro
            # entera una sesion de voz de 11 ops. Se sube al envoltorio, como la huella.
            if isinstance(_op, dict) and "base" in _op:
                _b = _op.pop("base")
                if _b and not entrada.get("base"):
                    entrada["base"] = _b
            # 29/10/2026 (Medico): prioridad dicha en castellano ('media') -> catalogo.
            if isinstance(_op, dict) and isinstance(_op.get("prioridad"), str):
                _op["prioridad"] = _PRIO_ES.get(_op["prioridad"].strip().lower(), _op["prioridad"])
        conflictos, apartados = [], []
        for op in entrada.get("ops") or []:
            if op.get("op") != "update":
                continue
            tid = op.get("id")
            if tid not in tasks:
                continue  # construir() lo rechaza con su mensaje
            visto = huellas.get(tid)
            if not (isinstance(visto, str) and _HEX12.match(visto)):
                marcador = visto
                visto = _huella_de_base(entrada.get("base"), tid, hist)
                if not visto and marcador:
                    conflictos.append("%s: huella no valida (%r) y la foto %s no esta en el historial de huellas"
                                      % (tid, marcador, entrada.get("base", "?")))
                    continue
            if not visto:
                conflictos.append("%s: falta la huella de la foto en la que se baso el cambio" % tid)
            elif visto != huella(tasks[tid]):
                snap = hcampos.get(visto)
                if not snap:
                    conflictos.append("%s: la tarea cambio despues de la foto (%s) y no hay detalle por campo de esa foto"
                                      % (tid, entrada.get("base", "?")))
                    continue
                actual = _campos_h(tasks[tid])
                for k in CAMPOS_HUELLA:
                    # 20/10/2026 (Medico): si la tarea YA tiene el valor pedido, no hay conflicto:
                    # el campo se da por cumplido y se quita de la op (antes se apartaba y dejaba
                    # remotos en rojo por 'estado: ahora done, querias done').
                    if k in op and tasks[tid].get(k) == op[k]:
                        op.pop(k); continue
                    if k in op and actual[k] != snap.get(k) and actual[k] not in propios.get((tid, k), ()):
                        apartados.append({"id": tid, "campo": k, "queria": op.pop(k),
                                          "ahora": tasks[tid].get(k)})
        if conflictos:
            _apartar(ruta, RECHAZ, "CONFLICTO, no aplicado:\n- " + "\n- ".join(conflictos))
            rechazados.append(fn); continue
        if apartados:
            entrada["ops"] = [o for o in entrada["ops"] if o.get("op") != "update"
                              or set(o) - {"op", "id"}]
            parcial = {"base": entrada.get("base"), "resumen": "Campos NO aplicados de " + fn,
                       "ops": []}
            for a in apartados:
                o = next((x for x in parcial["ops"] if x["id"] == a["id"]), None)
                if not o:
                    o = {"op": "update", "id": a["id"], "huella": huella(tasks[a["id"]])}
                    parcial["ops"].append(o)
                o[a["campo"]] = a["queria"]
            nombre_p = fn.replace(".json", "") + "_NO_APLICADO.json"
            ruta_p = os.path.join(REMOTOS, nombre_p)
            with open(ruta_p, "w") as f:
                json.dump(parcial, f, ensure_ascii=False, indent=1)
            # 29/10/2026 (Medico): el motivo se escribe DESPUES de saber si el resto entro;
            # el 28/10 decia "el resto SI se aplico" y construir() lo habia rechazado entero.
            _txt_p = ("No aplicado (cambio despues de tu foto; si sigues queriendo esto, reinyecta "
                      "este fichero: ya lleva la huella actual):\n- " + "\n- ".join(
                          "%s · %s: ahora %r, querias %r" % (a["id"], a["campo"], str(a["ahora"])[:120],
                                                            str(a["queria"])[:120]) for a in apartados))
            parciales.append(nombre_p)
            if not entrada["ops"]:
                _apartar(ruta_p, RECHAZ, "CONFLICTO PARCIAL: %s no tenia nada mas que aplicar. " % fn + _txt_p)
                _apartar(ruta, PROCESADOS); continue
        # 20/10/2026 (Medico): una op que se quedo sin campos (todo ya cumplido) no se escribe.
        entrada["ops"] = [o for o in entrada.get("ops") or [] if o.get("op") != "update"
                          or set(o) - {"op", "id"}]
        if not entrada["ops"]:
            _apartar(ruta, PROCESADOS); aplicados.append(fn); continue
        ops, errores = sd.construir(entrada, tasks)
        err = None
        if not (errores or not ops):
            delta = {"ops": ops, "origen": "remotos.py (chat sin Mac)", "resumen": entrada.get("resumen", "")}
            err, _ = sd.validar_con_compact(delta, tasks)
        if apartados and os.path.exists(ruta_p):
            _apartar(ruta_p, RECHAZ, ("CONFLICTO PARCIAL: el resto de %s TAMPOCO se aplico (ver su .motivo.txt). "
                                      if (errores or not ops or err) else
                                      "CONFLICTO PARCIAL: el resto de %s SI se aplico. ") % fn + _txt_p)
        if errores or not ops:
            _apartar(ruta, RECHAZ, "Reglas de sesion_delta:\n- " + "\n- ".join(errores or ["sin ops"]))
            rechazados.append(fn); continue
        if err:
            _apartar(ruta, RECHAZ, "validar_delta: %s" % err); rechazados.append(fn); continue
        nombre = sd._ahora().strftime("%Y%m%d_%H%M%S_delta_remoto_") + fn.replace(".json", "")[:40] + ".json"
        with open(os.path.join(sd.DELTAS, nombre), "w") as f:
            json.dump(delta, f, ensure_ascii=False, indent=1)
        sd.log_md(nombre + " (remoto: %s)" % fn, entrada.get("resumen"), ops, False)
        _apartar(ruta, PROCESADOS)
        aplicados.append(fn)
    det = "remotos: %d a todo_deltas, %d WhatsApp al Tablero, %d rechazados" % (len(aplicados), len(whatsapps), len(rechazados))
    if parciales:
        det += ", %d con campos no aplicados (%s)" % (len(parciales), ", ".join(parciales))
    if rechazados or parciales:
        return {"ok": False, "motivo": det + " (ver todo_deltas/remotos/rechazados/: " + ", ".join(rechazados + parciales) + ")"}
    return {"ok": True, "detalle": det}


def paquete_viaje(desde, hasta):
    tasks = sd._master()
    sel = [t for t in _abiertas(tasks) if t.get("deadline") and t["deadline"] <= hasta]
    return {"viaje": {"desde": desde, "hasta": hasta}, "criterio": "abiertas con deadline <= fin del viaje (incluye vencidas)",
            "n": len(sel), "tareas": sel}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--exportar"]:
        print(exportar())
    elif a[:1] == ["--ingerir"]:
        print(ingerir())
    elif a[:1] == ["--viaje"] and len(a) >= 3:
        print(json.dumps(paquete_viaje(a[1], a[2]), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
