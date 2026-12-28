#!/usr/bin/env python3
"""sesion_delta.py — canal de salida de las sesiones de chat /siguiente-tarea-cos.

POR QUE EXISTE (01/10/2026)
---------------------------
Benjamin trabaja tareas una a una en un chat interactivo. Lo decidido ahi tiene que
llegar a master_todo.json sin que el chat escriba ficheros con dueno (Ley 1) ni
fabrique deltas a mano (L11: clave raiz equivocada -> se pierde en silencio).

Reparto:
  · El chat (LLM) solo redacta el CONTENIDO: un JSON pequeno con las ops.
  · Este script lo valida con el mismo validar_delta() de compact_deltas.py, sella el
    comentario como entrada_reader, asigna IDs de tareas nuevas sin colision y deja UN
    fichero nuevo en todo_deltas/. Lo aplica compact_deltas en la siguiente pasada.
  · Acuse: 00_Global/sesiones_log.md (escritor unico: este script) + modo --estado.

Uso:
  python3 sesion_delta.py entrada.json            # valida y escribe el delta
  python3 sesion_delta.py entrada.json --dry      # solo valida, no escribe
  python3 sesion_delta.py --estado NOMBRE_DELTA   # pendiente / aplicado / rechazado
  python3 sesion_delta.py --siguiente [ID,ID]     # la siguiente tarea (saltando esos IDs)

entrada.json:
  {"resumen": "una linea",
   "ops": [
     {"op": "update", "id": "EPH-20260911-3", "estado": "waiting",
      "siguiente_accion": "...", "comentario_benjamin": "texto literal de Benjamin",
      "nota_cos": "lo que se trabajo en la sesion", "deadline": "2026-10-08"},
     {"op": "add", "ws": "EPH", "titulo": "...", "siguiente_accion": "...",
      "prioridad": "High", "deadline": "2026-10-05"}
   ]}
"""
import json, os, re, sys, datetime
# Encargo de trabajo: "EJECUTAR:" o "EJECUTAR (...):" al inicio de siguiente_accion. Desde el
# 28/12/2026 (Executor apagado del todo, COS-20261211-S2) lo hace una sesion de chat:
# needs_impl lo sube en --siguiente y en Hoy («Te toca a ti»).
_EJECUTAR = re.compile(r"^\s*EJECUTAR\s*(\([^)]*\))?\s*:", re.I)
try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("Europe/Madrid")
except Exception:
    _TZ = None


def _ahora():
    # La sesion puede correr en la VM (UTC). Los sellos van siempre en hora de Madrid.
    return datetime.datetime.now(_TZ).replace(tzinfo=None) if _TZ else datetime.datetime.now()

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
ROOT    = os.path.dirname(SCRIPTS)
GLOBAL  = os.path.join(ROOT, "00_Global")
MASTER  = os.path.join(GLOBAL, "master_todo.json")
DELTAS  = os.path.join(GLOBAL, "todo_deltas")
LOG_MD  = os.path.join(GLOBAL, "sesiones_log.md")
ORIGEN  = "sesion_delta.py (chat /siguiente-tarea-cos)"

WS_OK      = {"EPH", "WM", "NEX", "COS", "TRD", "PERSONAL"}
ESTADOS    = {"inbox", "next", "in_progress", "waiting", "review", "done", "later", "cancelled", "postponed"}
PRIOS      = {"Critical", "High", "Normal", "Low"}
# 16/10/2026 (Medico, limitacion del Executor 15/10): las sesiones de voz escriben el estado
# en espanol ("en_curso", "cerrada") y la op entera se rechazaba, perdiendo su contenido.
# Se normaliza a minusculas sin acentos ni separadores y se traduce por esta tabla ANTES de
# validar. Solo sinonimos inequivocos; lo que no este aqui se sigue rechazando como antes.
SINONIMOS_ESTADO = {
    "encurso": "in_progress", "inprogress": "in_progress", "enprogreso": "in_progress",
    "progreso": "in_progress", "enmarcha": "in_progress",
    "cerrada": "done", "cerrado": "done", "completada": "done", "completado": "done",
    "hecha": "done", "hecho": "done", "finalizada": "done", "finalizado": "done",
    "terminada": "done", "terminado": "done",
    "siguiente": "next", "proxima": "next", "proximo": "next",
    "espera": "waiting", "enespera": "waiting", "esperando": "waiting",
    "revision": "review", "enrevision": "review", "pararevisar": "review",
    "aplazada": "postponed", "aplazado": "postponed", "pospuesta": "postponed",
    "postpuesta": "postponed",
    "cancelada": "cancelled", "cancelado": "cancelled", "anulada": "cancelled",
    "anulado": "cancelled", "canceled": "cancelled", "descartada": "cancelled",
    "masadelante": "later", "luego": "later",
    "entrada": "inbox", "bandeja": "inbox",
}


def normalizar_estado(valor):
    """Devuelve el estado de catalogo para valor, o valor sin tocar si no se reconoce."""
    if not isinstance(valor, str):
        return valor
    if valor in ESTADOS:
        return valor
    import unicodedata
    k = "".join(c for c in unicodedata.normalize("NFD", valor.strip().lower())
                if unicodedata.category(c) != "Mn")
    k = re.sub(r"[\s_\-]+", "", k)
    for e in ESTADOS:
        if k == e.replace("_", ""):
            return e
    return SINONIMOS_ESTADO.get(k, valor)
CAMPOS_UPD = {"estado", "titulo", "siguiente_accion", "comentario_benjamin", "nota_cos", "deadline",
              "prioridad", "entregable", "documento_revisar", "duracion_min", "enlace",
              "ws", "ws_sin_confirmar"}   # 11/12/2026 (D6): Benjamin confirma o corrige la empresa
CAMPOS_ADD = CAMPOS_UPD | {"ws", "titulo", "dependencias"}
RE_FECHA   = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RE_NO      = re.compile(r"\]\s*NO desde el Tablero", re.I)
RE_SELLO   = re.compile(r"^\[\d{2}/\d{2} \d{2}:\d{2}\]\s*")
NOTA_MAX   = 2000


def _master():
    with open(MASTER) as f:
        return {t["id"]: t for t in json.load(f).get("tasks", [])}


def _ids_en_vuelo():
    """IDs con 'add' en deltas aun no aplicados (pendientes o de hoy en applied/)."""
    ids = set()
    hoy = _ahora().date().strftime("%Y%m%d")
    for d in (DELTAS, os.path.join(DELTAS, "applied")):
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith(".json") or (d != DELTAS and not fn.startswith(hoy)):
                continue
            try:
                for op in json.load(open(os.path.join(d, fn))).get("ops", []):
                    ids.add(op.get("task", {}).get("id"))
            except Exception:
                pass
    return ids


def _nuevo_id(ws, ocupados):
    # Espacio propio "-S<n>" (sesion): no compite con los IDs numericos que asigna
    # entrada_reader ni con los -B/-E/-R de otros escritores.
    base = "%s-%s-S" % (ws, _ahora().date().strftime("%Y%m%d"))
    n = 1
    while base + str(n) in ocupados:
        n += 1
    nid = base + str(n)
    ocupados.add(nid)
    return nid


def _sellar(texto, previo, ahora):
    limpio = " ".join((texto or "").split())
    if previo and RE_SELLO.sub("", previo).strip() == limpio:
        return previo
    return "[%s] %s" % (ahora.strftime("%d/%m %H:%M"), limpio)


def construir(entrada, tasks):
    errores, ops = [], []
    ahora = _ahora()
    ocupados = set(tasks) | _ids_en_vuelo()
    for i, op in enumerate(entrada.get("ops") or []):
        tipo = op.get("op")
        campos = {k: v for k, v in op.items() if k not in ("op", "id")}
        permitidos = CAMPOS_UPD if tipo == "update" else CAMPOS_ADD
        sobra = set(campos) - permitidos
        if tipo not in ("update", "add"):
            errores.append("op %d: tipo %r (solo update/add)" % (i, tipo)); continue
        if sobra:
            errores.append("op %d: campos no permitidos %s" % (i, sorted(sobra))); continue
        if "estado" in campos:
            campos["estado"] = normalizar_estado(campos["estado"])
        if "estado" in campos and campos["estado"] not in ESTADOS:
            errores.append("op %d: estado %r fuera de catalogo" % (i, campos["estado"])); continue
        if "prioridad" in campos and campos["prioridad"] not in PRIOS:
            errores.append("op %d: prioridad %r (Critical/High/Normal/Low)" % (i, campos["prioridad"])); continue
        if campos.get("deadline") and not RE_FECHA.match(str(campos["deadline"])):
            errores.append("op %d: deadline %r no es YYYY-MM-DD" % (i, campos["deadline"])); continue
        if tipo == "update":
            tid = (op.get("id") or "").strip()
            if tid not in tasks:
                errores.append("op %d: update sobre ID inexistente %r" % (i, tid)); continue
            previo = tasks[tid]
        else:
            ws = str(op.get("ws", "")).upper()
            if ws not in WS_OK or not str(op.get("titulo", "")).strip():
                errores.append("op %d: add necesita ws valido y titulo" % i); continue
            campos["ws"] = ws
            campos.setdefault("estado", "next")
            campos["creada"] = _ahora().date().isoformat()
            campos["origen"] = ORIGEN
            tid, previo = _nuevo_id(ws, ocupados), {}
        # EJECUTAR: (20/10/2026, COS-20261014-S10). Un encargo para el Mac dictado en
        # chat o en voz empieza siguiente_accion por "EJECUTAR:". El rail lo traduce a
        # needs_impl, que el Executor cuenta como P1; sin la marca, el texto libre se
        # descartaba. Determinista: solo el prefijo, sin heuristica.
        # 30/10/2026 (Benjamin, COS-20261025-S2 opcion C): tambien "EJECUTAR (...):" -- una
        # voz del 26/10 escribio "EJECUTAR (Executor, no Benjamin): ..." y se perdia.
        if _EJECUTAR.match(str(campos.get("siguiente_accion", ""))):
            campos["needs_impl"] = True
            if "estado" not in campos and previo.get("estado") in ("later", "waiting", "review", None):
                campos["estado"] = "next"
        elif previo.get("needs_impl") and "siguiente_accion" in campos:
            campos["needs_impl"] = False   # el chat ya lo trabajo y dejo otro paso
        if "comentario_benjamin" in campos:
            campos["comentario_benjamin"] = _sellar(campos["comentario_benjamin"],
                                                    previo.get("comentario_benjamin"), ahora)
        if "nota_cos" in campos:
            linea = "[%s sesion] %s" % (ahora.strftime("%d/%m %H:%M"), " ".join(campos["nota_cos"].split()))
            viejo = previo.get("nota_cos") or ""
            campos["nota_cos"] = (linea + (" || " + viejo if viejo else ""))[:NOTA_MAX]
        campos["id"] = tid
        campos["actualizada"] = _ahora().date().isoformat()
        ops.append({"op": tipo, "task": campos})
    return ops, errores


def validar_con_compact(delta, tasks):
    try:
        sys.path.insert(0, SCRIPTS)
        from compact_deltas import validar_delta
    except Exception as e:  # fuera del Mac config.py puede no cargar: nuestras reglas bastan
        return None, ["validar_delta no disponible (%s): validado solo con reglas propias" % e]
    return validar_delta(delta, tasks)


def log_md(nombre, resumen, ops, dry):
    if dry:
        return
    lineas = ["", "## %s · %s" % (_ahora().strftime("%Y-%m-%d %H:%M"), nombre),
              "- %s" % (resumen or "(sin resumen)")]
    for o in ops:
        t = o["task"]
        lineas.append("- %s %s → %s" % (o["op"], t["id"], ", ".join(
            "%s=%s" % (k, str(v)[:60]) for k, v in t.items() if k not in ("id", "actualizada"))))
    with open(LOG_MD, "a") as f:
        f.write("\n".join(lineas) + "\n")


def estado(nombre):
    for sub, txt in (("", "PENDIENTE (lo aplica compact_deltas en la siguiente pasada, <=30 min)"),
                     ("applied", "APLICADO"), ("rechazados", "RECHAZADO")):
        p = os.path.join(DELTAS, sub, nombre)
        if os.path.exists(p):
            print(txt)
            mot = p + ".motivo.txt"
            if os.path.exists(mot):
                print(open(mot).read())
            return
    print("NO ENCONTRADO: %s" % nombre)


ABIERTOS = {"next", "review", "in_progress", "inbox"}
PRIO_PESO = {"Critical": 3, "High": 2, "Normal": 1, "Low": 0}


def _salud_rojos():
    try:
        import openpyxl
        wb = openpyxl.load_workbook(os.path.join(ROOT, "1_Hoy", "Tablero_Tareas.xlsx"), read_only=True)
        return [" · ".join(str(c) for c in r[1:] if c) for r in wb["🩺 Salud"].iter_rows(values_only=True)
                if r and r[0] == "🔴"]
    except Exception as e:
        return ["(no pude leer 🩺 Salud: %s)" % e]


# 08/10/2026 (Benjamin): avisar cuando la tarea propuesta viene de la hoja Cola del Tablero
# (tablero.py la esconde de "Tareas" tras 14 dias sin movimiento, 7 si esta en review).
DIAS_COLA, DIAS_COLA_REVIEW = 14, 7
def _en_cola(t, hoy):
    d = None
    try:
        d = datetime.date.fromisoformat(str(t.get("actualizada"))[:10])
    except Exception:
        m = re.match(r"[A-Z]{2,5}-(\d{8})-", str(t.get("id") or ""))
        if m:
            try: d = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
            except Exception: d = None
    if not d: return None
    dias = (hoy - d).days
    if dias >= DIAS_COLA or (t.get("estado") == "review" and dias >= DIAS_COLA_REVIEW):
        return dias
    return None


def siguiente(saltar, n_extra=4):
    """Orden: 🔴 Salud -> vencidas o con deadline <= 2 dias (score) -> resto (score).
    Excluye waiting/postponed/later/done/cancelled y las que Benjamin salta en la sesion."""
    hoy = _ahora().date()
    abiertas = [t for t in _master().values() if t.get("estado") in ABIERTOS and t["id"] not in saltar]
    # Un NO de Benjamin en el Tablero = "no me lo vuelvas a proponer": no se propone.
    rechazadas = [t["id"] for t in abiertas if RE_NO.search(t.get("comentario_benjamin") or "")]
    tasks = [t for t in abiertas if t["id"] not in rechazadas]
    def clave(t):
        dl = t.get("deadline")
        try:
            dias = (datetime.date.fromisoformat(str(dl)[:10]) - hoy).days
        except Exception:
            dias = None
        urgente = (dias is not None and dias <= 2) or bool(t.get("needs_impl"))
        return (0 if urgente else 1, -(t.get("score") or 0), -PRIO_PESO.get(t.get("prioridad"), 1),
                dias if dias is not None else 999)
    tasks.sort(key=clave)
    # 19/10/2026: tarjetas de ClickUp sin tarea en el CoS. Van primero: son una
    # frase cada una (crear / enlazar / ignorar), no una tarea que trabajar.
    try:
        import clickup_pendientes as _cp
        _pend = _cp.pendientes(_master())
    except Exception as _e:
        _pend = []; print("== (clickup_pendientes fallo: %s)" % _e)
    if _pend:
        print("== 🔗 CLICKUP SIN TAREA EN EL COS (%d) — decide con: sesion_delta.py --clickup <id> nueva|ignorar|vincular <ID>" % len(_pend))
        for x in _pend:
            print("  - %s | %s | lista %s | desde %s" % (x["clickup_id"], x["titulo"][:110], x["lista"], x["fecha"]))
            print("      propuesta: %s%s" % (_cp.propuesta_txt(x),
                  "" if x["confianza"] is None else " (confianza %.2f)" % x["confianza"]))
            print("      motivo: %s" % x["motivo"][:220])
            if x["candidatas"]:
                print("      candidatas: %s" % " ; ".join("%s [%s]" % (t[:60], e) for t, e in x["candidatas"]))
    try:
        _ret = _cp.altas_retenidas()
    except Exception as _e:
        _ret = []; print("== (altas retenidas fallo: %s)" % _e)
    if _ret:
        print("== 🔗 TAREAS EPH SIN TARJETA, ESPERAN TU OK (%d) — decide con: sesion_delta.py --alta <ID> si|no" % len(_ret))
        for x in _ret:
            print("  - %s | %s | %s" % (x.get("id"), str(x.get("titulo"))[:100], str(x.get("motivo"))[:160]))
    rojos = [r for r in _salud_rojos()]
    print("== 🔴 SALUD (%d)" % len(rojos))
    for r in rojos:
        print("  -", r[:300])
    if not tasks:
        print("== Nada abierto."); return
    t = tasks[0]
    print("== SIGUIENTE TAREA")
    _c = _en_cola(t, hoy)
    if _c is not None:
        print("  ⚠️ VIENE DE LA COLA: %d dias sin movimiento, no aparece en la hoja Tareas del Tablero" % _c)
    for k in ("id", "ws", "titulo", "estado", "prioridad", "score", "deadline", "siguiente_accion",
              "comentario_benjamin", "nota_cos", "nota", "entregable", "documento_revisar", "enlace",
              "contacto", "origen_hilo", "borrador_hilo", "clickup_url", "dependencias", "duracion_min"):
        if t.get(k) not in (None, "", []):
            print("  %s: %s" % (k, str(t[k])[:1200]))
    print("== DESPUES")
    if rechazadas:
        print("  (no propuestas por tu NO en el Tablero: %s)" % ", ".join(rechazadas))
    for x in tasks[1:1 + n_extra]:
        print("  %s%s (%s, %s, dl %s) %s" % (x["id"], " [COLA]" if _en_cola(x, hoy) is not None else "",
                                          x.get("score"), x.get("estado"), x.get("deadline"),
                                          str(x.get("titulo"))[:90]))


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "--siguiente":
        siguiente(set(x.strip() for x in (a[1] if len(a) > 1 else "").split(",") if x.strip())); return
    if a[0] == "--estado":
        estado(a[1]); return
    if a[0] == "--alta":
        # 19/11/2026: confirmar si una tarea retenida recibe tarjeta en ClickUp.
        import clickup_pendientes as _cp
        if len(a) < 3:
            print("uso: --alta <ID_CoS> si|no [motivo]"); sys.exit(2)
        try:
            print("ALTA", a[1], _cp.confirmar_alta(a[1], a[2], " ".join(a[3:]) or None),
                  "-> clickup_ingress la aplica en la pasada siguiente (<=30 min)")
        except ValueError as e:
            print("NO ESCRITA:", e); sys.exit(1)
        return
    if a[0] == "--clickup":
        # 19/10/2026: decision de Benjamin sobre una tarjeta sin tarea.
        import clickup_pendientes as _cp
        if len(a) < 3:
            print("uso: --clickup <clickup_id> nueva|ignorar|vincular <ID_CoS> [motivo]"); sys.exit(2)
        cid, acc = a[1], a[2].lower()
        dest = a[3] if acc == "vincular" and len(a) > 3 else None
        mot = " ".join(a[4:] if acc == "vincular" else a[3:]) or None
        try:
            print("DECISION ESCRITA", _cp.decidir(cid, acc, dest, mot),
                  "-> la aplica clickup_ingress en la pasada siguiente (<=30 min)")
        except ValueError as e:
            print("NO ESCRITA:", e); sys.exit(1)
        return
    dry = "--dry" in a
    entrada = json.load(open(a[0]))
    tasks = _master()
    ops, errores = construir(entrada, tasks)
    if errores or not ops:
        print("NO ESCRITO. Errores:\n- " + "\n- ".join(errores or ["sin ops"])); sys.exit(1)
    delta = {"ops": ops, "origen": ORIGEN, "resumen": entrada.get("resumen", "")}
    err, avisos = validar_con_compact(delta, tasks)
    for av in avisos or []:
        print("aviso:", av)
    if err:
        print("NO ESCRITO. validar_delta:", err); sys.exit(1)
    nombre = _ahora().strftime("%Y%m%d_%H%M%S_delta_sesion.json")
    if dry:
        print("DRY OK ->", nombre); print(json.dumps(delta, ensure_ascii=False, indent=1)); return
    # 19/11/2026: dos deltas en el mismo segundo se pisaban (se perdio uno). Sufijo.
    _base, _n = nombre[:-len("_delta_sesion.json")], 2
    while os.path.exists(os.path.join(DELTAS, nombre)):
        nombre = "%s_%d_delta_sesion.json" % (_base, _n); _n += 1
    with open(os.path.join(DELTAS, nombre), "x") as f:
        json.dump(delta, f, ensure_ascii=False, indent=1)
    log_md(nombre, entrada.get("resumen"), ops, dry)
    print("ESCRITO", nombre)
    for o in ops:
        print(" ", o["op"], o["task"]["id"])


if __name__ == "__main__":
    main()
