#!/usr/bin/env python3
import datetime
"""AI-CoS — Tablero de tareas (1_Hoy/Tablero_Tareas.xlsx desde D9, 11/12/2026): SOLO SALIDA.
Desde 04/08/2026 el Tablero no tiene columnas de entrada y nadie lee marcas de él.
La entrada de Benjamin vive en la hoja Google "Entrada_CoS" (Drive > AI-CoS > 00_Global),
que ningún proceso escribe nunca — solo él. La lee el Scan horario por el conector.
Motivo: colisión de dos escritores. Benjamin editaba el .xlsx en Drive web mientras el Mac
lo regeneraba desde master_todo.json; el guardia IDLE_SECONDS mira el mtime LOCAL, que no se
mueve al editar en el navegador, así que el Mac escribía último y borraba sus comentarios.
read_marks() queda desactivada (no borrada) como registro de ese diseño."""
import json, os, hashlib, datetime, time

from config import AICOS_ROOT, SCRIPTS_DIR, log
try:
    from puente_util import es_expediente as _es_expediente
except Exception:  # sin puente_util el Tablero sigue saliendo; regla minima local
    import re as _re_exp
    _RE_EXP = _re_exp.compile(r"^[OP]\d{5}[_ ]")
    def _es_expediente(nombre):
        return bool(_RE_EXP.match((nombre or "").strip()))


def es_tarjeta_coleccion(t):
    """COS-20261009-S4 (20/11/2026, Benjamin 09/10): las tarjetas de expediente
    O…/P… y las de cuenta (lista de embudo, clickup_no_tarea) no son tareas.
    Salen del Tablero SOLO en la vista: no se cambia su estado, no se marcan
    done y no se escribe nada en master_todo, asi que nada puede propagarse a
    ClickUp. Misma regla que puente_util.no_es_tarea y reporte_voz.SAMMEL."""
    return _es_expediente(str(t.get("titulo") or "")) or bool(t.get("clickup_no_tarea"))

BOARD = os.path.join(AICOS_ROOT, "1_Hoy", "Tablero_Tareas.xlsx")  # D9
MASTER = os.path.join(AICOS_ROOT, "00_Global", "master_todo.json")
DELTAS = os.path.join(AICOS_ROOT, "00_Global", "todo_deltas")
COMENT = os.path.join(AICOS_ROOT, "00_Global", "comentarios_tablero.json")
STATE = os.path.expanduser("~/.aicos/tablero_state.json")
# Vocabulario del Tablero (aprobado por Benjamin, 11/09/2026).
# OJO: hasta hoy "ok" era sinonimo de "cerrar", y por eso no habia forma de
# APROBAR nada desde la hoja. Ahora son tres cosas distintas.
MARKS_DONE = {"x", "✗", "✓", "done", "hecho", "erledigt"}   # cerrar / descartar
MARKS_OK   = {"ok", "si", "sí", "ja", "j", "adelante"}       # apruebo: hazlo
MARKS_NO   = {"no", "nok", "nein", "nunca"}                  # rechazo: no lo hagas
# Columnas que solo significan "hecho/cerrar" (Entrada_CoS col Hecho, Tareas col
# Cerrar): ahi un "ok" o un "si" siguen queriendo decir cerrar, como siempre.
MARKS_CERRAR = MARKS_DONE | MARKS_OK
MARKS_COMMENT = {"c", "com", "comentario", "k"}  # mantener abierta, implementar comentario
IDLE_SECONDS = 240  # no reescribir si el fichero se tocó hace menos de esto

def _load_state():
    try:
        with open(STATE) as f: return json.load(f)
    except Exception:
        return {}

def _save_state(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f: json.dump(d, f)

def read_marks():
    """DESACTIVADA 04/08/2026. La entrada pasó a la hoja "Entrada_CoS" (Drive, 00_Global),
    leída por el Scan horario. El Tablero es solo salida y ya no tiene columnas de entrada."""
    log("tablero read_marks: desactivada — la entrada vive en Entrada_CoS"); return
    try:
        from openpyxl import load_workbook
    except ImportError:
        log("tablero: falta openpyxl"); return
    if not os.path.exists(BOARD):
        return
    try:
        ws = load_workbook(BOARD, data_only=True).active
    except Exception as e:
        log(f"tablero read: fichero no legible ahora ({e}) — se reintenta próximo ciclo"); return
    now = datetime.datetime.now()
    try:
        with open(MASTER) as _f: known_ids = {t.get("id") for t in json.load(_f).get("tasks", [])}
    except Exception:
        known_ids = None
    clog = {"comentarios": []}
    if os.path.exists(COMENT):
        try:
            with open(COMENT) as f: clog = json.load(f)
        except Exception: pass
    vistos = {(c.get("task_id"), c.get("texto")) for c in clog["comentarios"]}
    done_vistos = _load_state().get("done_vistos", [])
    ops, nuevos_com, nuevos_done = [], [], []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or len(row) < 3: continue
        hecho = str(row[0] or "").strip().lower()
        comentario = str(row[1] or "").strip()
        tid = str(row[2] or "").strip()
        if not tid: continue
        if known_ids is not None and tid not in known_ids: continue  # blindaje anti-descuadre
        patch = {"id": tid, "actualizada": now.date().isoformat()}
        cambio = False
        if hecho in MARKS_CERRAR and tid not in done_vistos:
            patch.update({"estado": "done", "siguiente_accion": "Marcada como hecha por Benjamin en el Tablero"})
            nuevos_done.append(tid); cambio = True
        elif hecho in MARKS_COMMENT:
            patch["estado"] = "in_progress"
            patch["needs_impl"] = True  # el CoS debe implementar el comentario de col B, tarea sigue abierta
            cambio = True
        if comentario and (tid, comentario) not in vistos:
            patch["comentario_benjamin"] = f"[{now.strftime('%d/%m %H:%M')}] {comentario}"
            nuevos_com.append({"ts": now.isoformat(timespec="minutes"), "task_id": tid,
                               "texto": comentario, "atendido": False})
            cambio = True
        if cambio: ops.append({"op": "update", "task": patch})
    if nuevos_com:
        clog["comentarios"].extend(nuevos_com)
        with open(COMENT, "w") as f: json.dump(clog, f, ensure_ascii=False, indent=1)
    if nuevos_done:
        st = _load_state(); st["done_vistos"] = (done_vistos + nuevos_done)[-500:]; _save_state(st)
    if ops:
        os.makedirs(DELTAS, exist_ok=True)
        fn = f"{now.strftime('%Y%m%d_%H%M%S')}_tablero_delta.json"
        with open(os.path.join(DELTAS, fn), "w") as f:
            json.dump({"ops": ops}, f, ensure_ascii=False, indent=1)
        log(f"tablero read: {len(nuevos_done)} hecha(s), {len(nuevos_com)} comentario(s) capturados")

def _master_hash():
    with open(MASTER, "rb") as f: return hashlib.md5(f.read()).hexdigest()

def _edad_h(path):
    try: return (time.time() - os.path.getmtime(path)) / 3600.0
    except OSError: return None

def _modo_vacaciones():
    """True si hay un modo_vacaciones.json activo y HOY cae dentro de su rango."""
    try:
        f = os.path.join(AICOS_ROOT, "2_Ajustes", "modo_vacaciones.json")  # D9
        d = json.load(open(f))
        if not d.get("activo"):
            return False
        hoy = datetime.date.today().isoformat()
        return str(d.get("desde", "")) <= hoy <= str(d.get("hasta", "9999-12-31"))
    except Exception:
        return False


def _salud():
    """Watchdog mecanico: lee senales de disco y devuelve filas (comp, nivel, detalle).
    nivel: 'ok'|'warn'|'fail'. No depende de que cada script se auto-reporte — casi toda
    caida deja rastro (jobs apilados, retenidos, deltas sin compactar, pipeline en error,
    last_run viejo, bandeja envejeciendo). Un solo lector las caza todas."""
    G = os.path.join(AICOS_ROOT, "00_Global")
    filas = []
    # 1) pipeline
    ps = os.path.join(G, "pipeline_status.json")
    try:
        d = json.load(open(ps)); lr = d.get("last_run", "")
        try:
            edad_min = (datetime.datetime.now() - datetime.datetime.fromisoformat(lr)).total_seconds() / 60
        except Exception:
            edad_min = None
        comps = d.get("components", {})
        malas = ["%s: %s" % (k, (v.get("error") or "?")) for k, v in comps.items() if not v.get("ok")]
        # OJO (arreglo 26/08/2026): tablero.py corre DENTRO de run_pipeline, y run_pipeline
        # escribe pipeline_status.json DESPUES de la etapa "tablero". Lo que leemos aqui es
        # SIEMPRE la pasada ANTERIOR. Por tanto este fichero NO puede demostrar que el pipeline
        # este muerto: si estamos pintando el Tablero, el pipeline esta vivo por definicion.
        # `edad_min` solo mide el HUECO entre la pasada anterior y esta -> informativo, NUNCA fail.
        # Bug real: con el Mac suspendido en vacaciones el hueco fue de 171 min y el Tablero
        # canto "Pipeline: no corre" mientras el pipeline estaba corriendo en ese mismo instante.
        # Un pipeline de verdad caido se detecta por otra via: el Tablero deja de regenerarse
        # (la linea "Ultima actualizacion del CoS" se queda vieja) y el Scan/Brief, que corren en
        # la nube y son independientes, si avisan al leer pipeline_status.
        if malas:
            filas.append(("Pipeline", "fail", ("Etapa(s) en error: " + " | ".join(malas))[:140]))
        elif edad_min is not None and edad_min > 90:
            if _modo_vacaciones():
                filas.append(("Pipeline", "ok", "OK - hueco de %d min desde la pasada anterior; normal en vacaciones (Mac suspendido)" % edad_min))
            else:
                filas.append(("Pipeline", "warn", "Corriendo ahora, pero hubo un hueco de %d min desde la pasada anterior (Mac suspendido?)" % edad_min))
        else:
            filas.append(("Pipeline", "ok", "OK - last_run %s" % (lr[11:16] if len(lr) >= 16 else lr)))
    except Exception as e:
        filas.append(("Pipeline", "fail", "pipeline_status.json ilegible (%s)" % e))
    # 2) cola de jobs (build/dive/draft)
    JOBS = os.path.join(SCRIPTS_DIR, "jobs")
    try:
        js = [f for f in os.listdir(JOBS) if f.endswith(".json") and os.path.isfile(os.path.join(JOBS, f))]
        if js:
            vieja = max((_edad_h(os.path.join(JOBS, f)) or 0) for f in js)
            niv = "fail" if vieja > 6 else ("warn" if vieja > 2 else "ok")
            filas.append(("Cola de jobs", niv, "%d en cola, mas viejo %.1f h" % (len(js), vieja)))
        else:
            filas.append(("Cola de jobs", "ok", "vacia"))
    except Exception:
        filas.append(("Cola de jobs", "ok", "sin carpeta jobs"))
    # 3) retenidos S4 — con detalle (archivo + palabras que lo bloquearon)
    import re as _re
    RET = os.path.join(G, "deliver_queue", "retenidos")
    try:
        deliv = [f for f in os.listdir(RET)
                 if f.endswith((".pptx", ".xlsx", ".pdf", ".docx", ".md"))
                 and not f.endswith(SIDECAR := ".deliver.json")
                 and os.path.exists(os.path.join(RET, f + ".motivo.txt"))]
        if deliv:
            filas.append(("Retenidos S4", "warn",
                          "%d entregable(s) retenido(s) por confidencialidad — detalle debajo (los revisa y libera el Médico; o díselo en un chat)" % len(deliv)))
            for f in sorted(deliv):
                palabras = []
                try:
                    txt = open(os.path.join(RET, f + ".motivo.txt"), encoding="utf-8", errors="replace").read()
                    # Los dos escritores de .motivo.txt usaban formatos DISTINTOS para la misma
                    # linea (deriva de vocabulario, como paso con 'destino'/'raiz'):
                    #   deliver_queue   -> " - [entidad] X (workspace de origen: NEXUS)"
                    #   build_deliverable -> " - [entidad] X (origen: NEXUS)"
                    # El regex viejo exigia "(workspace", asi que TODA retencion venida del rail
                    # de BUILD mostraba "palabras: ?" (bug 26/08/2026). Ahora: se toma lo que hay
                    # tras "[tipo]" y se recorta el parentesis de origen, sea cual sea su
                    # redaccion; si no hay parentesis, se queda la linea entera.
                    for ln in txt.splitlines():
                        ln = ln.strip()
                        if not ln.startswith("-"):
                            continue
                        m = _re.search(r"\[[^\]]+\]\s*(.+)$", ln)
                        if not m:
                            continue
                        val = _re.sub(r"\s*\([^)]*origen[^)]*\)\s*$", "", m.group(1)).strip()
                        if val:
                            palabras.append(val)
                except Exception:
                    pass
                filas.append(("   \u21b3 " + f[:38], "warn", "palabras: " + (", ".join(palabras) or "?")))
        else:
            filas.append(("Retenidos S4", "ok", "ninguno"))
    except Exception:
        filas.append(("Retenidos S4", "ok", "ninguno"))
    # 4) deltas sin compactar
    try:
        ds = [f for f in os.listdir(DELTAS) if f.endswith(".json") and os.path.isfile(os.path.join(DELTAS, f))]
        filas.append(("Deltas sin compactar", "warn" if len(ds) > 40 else "ok", "%d en cola" % len(ds)))
    except Exception:
        filas.append(("Deltas sin compactar", "ok", "0"))
    # 5) entrada de Benjamin (bandeja): retirada el 02/12/2026 (D8, Entrada_CoS retirada).
    # 6) calendario — se mide el SINTOMA, no el metodo (07/09/2026)
    # Primera version (02/09) avisaba en cuanto method != "eventkit" y afirmaba
    # "hay huecos pero SIN TITULOS". Falso el 07/09: con Full Disk Access el
    # fallback de sqlite SI devuelve titulos. El control gritaba por un proxy
    # (el nombre del metodo) mientras la consecuencia que decia temer no existia.
    # Lo que importa es si los bloques traen titulo: eso es lo que el Brief
    # necesita para planificar. El metodo se informa, no se juzga.
    AV = os.path.join(G, "availability.json")
    try:
        av = json.load(open(AV))
        met = str(av.get("method") or "?")
        bl = av.get("busy_blocks") or []
        con = sum(1 for b in bl if str(b.get("titulo") or "").strip())
        edad_h = _edad_h(AV)
        if not bl:
            filas.append(("Calendario", "warn", "0 bloques (%s) — ¿calendarios sin mapear?" % met))
        elif con == 0:
            filas.append(("Calendario", "fail",
                          "%d bloques SIN TITULO (metodo '%s'): el Brief planifica a ciegas. "
                          "Reconceder el permiso ejecutando calendar_export.py desde Terminal "
                          "con ~/.aicos/venv/bin/python." % (len(bl), met)))
        elif con < len(bl) * 0.8:
            filas.append(("Calendario", "warn",
                          "solo %d de %d bloques traen titulo (metodo '%s')" % (con, len(bl), met)))
        elif edad_h is not None and edad_h > 6:
            filas.append(("Calendario", "warn", "availability.json tiene %.1f h (%s)" % (edad_h, met)))
        else:
            filas.append(("Calendario", "ok", "%d bloques con titulo (%s)" % (con, met)))
    except Exception as e:
        filas.append(("Calendario", "fail", "availability.json ilegible (%s)" % e))
    return filas

def _consolidar_hoy(base):
    """El conector cloud NO sobrescribe: Scan/Brief crean 'base (N).json' en vez de
    pisar 'base.json', y tablero leia el canonico viejo. Aqui (Mac, Python si
    sobrescribe) promovemos el mas reciente a 'base.json' y retiramos los duplicados.
    Devuelve el dict o None. Transporte determinista (Ley 2).

    ORDENA POR EL CAMPO `actualizado` DEL CONTENIDO, NO POR mtime (arreglo 07/09/2026).
    Google Drive reescribe la fecha de modificacion cuando sincroniza: el 07/09
    'hoy_scan.json' tenia mtime del 06/09 pero por dentro decia 04/09, mientras el
    duplicado fresco esperaba al lado. Con el criterio de mtime, la consolidacion
    puede quedarse el fichero VIEJO y BORRAR el nuevo — que es perder el trabajo del
    Scan en silencio. El reloj de dentro del fichero es el unico que no miente.
    """
    import glob
    G = os.path.join(AICOS_ROOT, "00_Global")
    canon = os.path.join(G, base + ".json")
    cands = [p for p in glob.glob(os.path.join(G, base + "*.json"))]
    # 09/12/2026 (Medico): el Scan del 08/12 creo '20261208_1253_hoy_scan.json' (y antes el
    # 27/10 y el 05/11). Sin esto la pasada no llega a Hoy y latidos da el Scan por vencido.
    cands += [p for p in glob.glob(os.path.join(G, "*_" + base + ".json"))
              if _re.match(r"\d{8}_\d{4}_" + _re.escape(base) + r"\.json$", os.path.basename(p))]
    if not cands:
        return None

    def _sello(p):
        """(fecha_de_contenido, mtime). El mtime solo desempata."""
        try:
            with open(p) as f:
                d = json.load(f)
            a = str(d.get("actualizado") or d.get("generado") or "")
            # normaliza 'Z' y offsets para poder comparar como texto ISO
            a = a.replace("Z", "+00:00")
            ts = datetime.datetime.fromisoformat(a) if a else None
            if ts is not None and ts.tzinfo is not None:
                ts = ts.astimezone().replace(tzinfo=None)
        except Exception:
            ts = None
        try:
            mt = os.path.getmtime(p)
        except OSError:
            mt = 0
        return (ts or datetime.datetime.min, mt)

    sellos = {p: _sello(p) for p in cands}
    newest = max(cands, key=lambda p: sellos[p])
    if newest != canon:
        try:
            data = open(newest, "rb").read()
            tmp = canon + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, canon)
            log("tablero: %s consolidado desde %s (contenido %s)"
                % (base, os.path.basename(newest), sellos[newest][0]))
        except Exception as e:
            log("tablero: no pude consolidar %s (%s)" % (base, e))
            return None
    dups = os.path.join(AICOS_ROOT, "9_Archivo", "hoy_dups")  # D9
    sello_canon = _sello(canon)
    for pth in cands:
        if pth == canon:
            continue
        # Guarda: no se retira un duplicado que sea MAS NUEVO que el canonico.
        # Si la promocion fallo, borrarlo destruiria la unica copia buena.
        if sellos[pth][0] > sello_canon[0]:
            log("tablero: NO retiro %s — es mas nuevo que el canonico y la promocion no cuajo"
                % os.path.basename(pth))
            continue
        try:
            os.makedirs(dups, exist_ok=True)
            os.replace(pth, os.path.join(dups, os.path.basename(pth)))
        except Exception:
            pass
    try:
        with open(canon) as f:
            return json.load(f)
    except Exception:
        return None


import re as _re, hashlib as _hashlib

_AV_KEEP = _re.compile(r"[^0-9a-zA-Záéíóúüñ: ]")
def _norm_aviso(txt):
    t = str(txt or "").lower().strip()
    t = _AV_KEEP.sub(" ", t)
    return _re.sub(r"\s+", " ", t).strip()

_AV_TIME = _re.compile(r"\b([0-2]?\d:[0-5]\d)\b")
_AV_DATE = _re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_AV_DIAS = ["lunes","martes","miercoles","jueves","viernes","sabado","domingo"]
def _dia_key(low):
    """Dia al que se refiere un aviso de agenda: palabra de dia, fecha DD/MM, o hoy/manana."""
    import unicodedata
    low2 = "".join(c for c in unicodedata.normalize("NFD", low) if unicodedata.category(c)!="Mn")
    for d in _AV_DIAS:
        if d in low2: return d
    m=_AV_DATE.search(low2)
    if m:
        dd,mm=int(m.group(1)),int(m.group(2)); yy=int(m.group(3)) if m.group(3) else datetime.datetime.now().year
        if yy<100: yy+=2000
        try: return _AV_DIAS[datetime.date(yy,mm,dd).weekday()]
        except Exception: pass
    now=datetime.datetime.now()
    if "manana" in low2: return _AV_DIAS[(now+datetime.timedelta(days=1)).weekday()]
    if "hoy" in low2: return _AV_DIAS[now.weekday()]
    return None

def _aviso_id(txt):
    return _hashlib.sha1(_norm_aviso(txt).encode("utf-8")).hexdigest()[:10]

_RE_TID = _re.compile(r"\b([A-Z]{2,5}-\d{8}-[A-Za-z0-9]+)\b")
DECISIONES = os.path.join(AICOS_ROOT, "00_Global", "decisiones_tablero.json")
TTL_DESCARTE_DIAS = 7
ESTADOS_AJENOS = ("waiting", "postponed", "later")   # 09/11/2026: no cuentan como tuyas
DIAS_COLA = 14   # sin movimiento -> sale del Tablero y baja a la hoja Cola
DIAS_COLA_REVIEW = 7   # entregables en review sin tocar -> Cola antes (29/09/2026)
MOSTRAR_INDICIOS = False  # 29/09/2026: el "¿HECHA?" por parecido era ruido (3 de 4 falsos)
REVIEW_EN_HOY = 5
_SEC_MARKS = ("🔴", "⏲", "🧹", "📋", "⏱", "▶", "📄", "👤", "❓", "🏷", "⌛")
# COS-20261014-S10 (1): tareas abiertas cuya siguiente_accion empieza por
# "Benjamin:" (o "Benjamin (S5):", "BB:") son SUYAS, no del Executor. Se ven en Hoy
# en su propio bloque; no se toca su estado. La X solo quita la linea (7 dias).
_RE_ACCION_BENJAMIN = _re.compile(r"^\W*(benjamin|bb)\b\s*(\([^)]{0,40}\))?\s*:", _re.I)
TUYAS_EN_HOY = 8
# COS-20261014-S11 (5): preguntas de terceros sin respuesta (las marca mail_digest).
PREGUNTAS_EN_HOY = 5


def es_accion_de_benjamin(t):
    return bool(_RE_ACCION_BENJAMIN.match(str(t.get("siguiente_accion") or "")))


_RE_ENT_FICH = _re.compile(r"([\w.\-]+\.(?:md|docx|xlsx|pptx|pdf|csv|gdoc|gsheet|gslides))", _re.I)


def clave_entregable(v):
    """Identidad del entregable: nombre de fichero sin fecha inicial, sin _vN y sin
    extension, en minusculas. '20261008_EPH_Iberdrola_Contrato_redline_v3.docx' ->
    'eph_iberdrola_contrato_redline'. Varios ficheros -> unidos por '|'."""
    claves = []
    for f in _RE_ENT_FICH.findall(str(v or "")):
        b = _re.sub(r"\.[A-Za-z]+$", "", os.path.basename(f))
        b = _re.sub(r"^\d{8}(_\d{4})?_", "", b)
        b = _re.sub(r"_v\d+[a-z]?$", "", b, flags=_re.I).lower()
        if b and b not in claves:
            claves.append(b)
    return "|".join(claves)


def _preguntas_sin_respuesta():
    """Lee preguntas_sin_respuesta de los tres digests. Mas antiguas primero."""
    out = []
    for _ws in ("WS_Ephemerall", "WS_WhyMalaga", "WS_IberianNexus"):
        try:
            _d = json.load(open(os.path.join(AICOS_ROOT, _ws, "inbox_digest.json"), encoding="utf-8"))
        except Exception:
            continue
        for _p in (_d.get("preguntas_sin_respuesta") or []):
            if not _p.get("thread_id"): continue
            out.append(dict(_p, ws=_ws.replace("WS_", ""), cuenta=_d.get("account") or ""))
    out.sort(key=lambda x: (-int(x.get("dias") or 0), str(x.get("desde") or "")))
    return out
DIAS_DOCS_NUEVOS = 7     # = TTL_DESCARTE_DIAS: una X no puede caducar antes que la linea
DOCS_EN_HOY = 10
_RE_DOC_MAQUINA = _re.compile(r"(usage_rollup|_log\.md$|limitacion_|_scan\.|acuses_|_estado\.)", _re.I)
_EXT_DOC_HOY = (".md", ".docx", ".xlsx", ".pptx", ".pdf", ".gdoc", ".gsheet", ".gslides")


def _documentos_sin_tarea(tasks, diag=None):
    """Documentos recientes que ninguna tarea abierta nombra. Mira 00_Global
    (solo el primer nivel: las subcarpetas son de maquina) y las carpetas WS_*
    del AI-CoS (recursivo). REPARAR.md entra solo si hay algo roto."""
    lim = datetime.date.today() - datetime.timedelta(days=DIAS_DOCS_NUEVOS)
    abiertas = [t for t in tasks if t.get("estado") != "done"]
    texto_tareas = json.dumps(abiertas, ensure_ascii=False).lower()
    cand = []
    G = os.path.join(AICOS_ROOT, "00_Global")
    rutas = [os.path.join(G, f) for f in os.listdir(G)]
    for _d9 in ("3_Sistema", "1_Hoy"):   # D9: los documentos de sistema y lo de Benjamin salieron de 00_Global
        _pd9 = os.path.join(AICOS_ROOT, _d9)
        if os.path.isdir(_pd9):
            rutas += [os.path.join(_pd9, f) for f in os.listdir(_pd9)]
    for ws in os.listdir(AICOS_ROOT):
        if ws.startswith("WS_"):
            for dp, dn, fn in os.walk(os.path.join(AICOS_ROOT, ws)):
                dn[:] = [d for d in dn if not d.startswith((".", "_")) and d.lower() not in ("archiv", "dives")]
                rutas += [os.path.join(dp, f) for f in fn]
    for r in rutas:
        f = os.path.basename(r)
        if not os.path.isfile(r) or not f.lower().endswith(_EXT_DOC_HOY) or _RE_DOC_MAQUINA.search(f):
            continue
        m = _re.match(r"(\d{8})_", f)
        if not m:
            continue
        try:
            d = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if d < lim:
            continue
        base = os.path.splitext(f)[0].lower()
        if base in texto_tareas:
            continue
        cand.append({"fecha": d.strftime("%d/%m"), "_d": d, "nombre": f,
                     "donde": os.path.relpath(os.path.dirname(r), AICOS_ROOT),
                     "url": _url_fichero(r)})
    if diag:
        rp = os.path.join(AICOS_ROOT, "3_Sistema", "REPARAR.md")  # D9
        cand.insert(0, {"fecha": datetime.date.today().strftime("%d/%m"), "_d": datetime.date.today(),
                        "nombre": "REPARAR.md", "donde": "3_Sistema — %d problema(s) con su arreglo" % len(diag),
                        "url": _url_fichero(rp)})
        return cand[:1] + sorted(cand[1:], key=lambda x: x["_d"], reverse=True)
    return sorted(cand, key=lambda x: x["_d"], reverse=True)

_RE_DECISION = _re.compile(r"(decisi[oó]n?\s*:\s*)(.+)$", _re.I | _re.S)
_RE_ABIERTA = _re.compile(
    r"[¿\s](qu[eé]|qui[eé]n(?:es)?|cu[aá]l(?:es)?|c[oó]mo|cu[aá]nto?s?|d[oó]nde|cu[aá]ndo|por\s+qu[eé])\b",
    _re.I)

def _sanear_decision(txt):
    """Con la columna Accion (X/OK/NO) en el tab Hoy, un aviso que dice 'Decision:'
    esta prometiendo algo que se responde con OK o NO. Si la pregunta es ABIERTA
    ('¿que pides tu en la llamada y que pasa a Xavi?'), no es una decision: es
    trabajo, y Benjamin no puede contestarla desde la hoja. Aqui se reetiqueta
    para no mentirle. El arreglo de fondo va en los prompts del Brief y del Scan;
    esto es la red debajo (Ley 2: lo verificable, en Python)."""
    t = str(txt or "")
    m = _RE_DECISION.search(t)
    if not m: return t
    preg = m.group(2).strip()
    if not _RE_ABIERTA.search(" " + preg): return t
    mid = _RE_TID.search(t)
    destino = ("coméntala en %s" % mid.group(1)) if mid else "contéstala en un chat o por voz"
    return t[:m.start(1)] + "Pregunta abierta (no se responde con OK/NO, %s): %s" % (destino, preg)


_RE_ETQ_DIA = _re.compile(r"^\[(?:Scan|Brief) del [^\]]*\]\s*")

def _clave_aviso(txt):
    """Clave de descarte. Si el aviso nombra una tarea, la clave es LA TAREA.
    Antes era un sha1 del texto: como los avisos los redacta el LLM y cambian de
    palabras cada dia, el hash cambiaba solo y el aviso descartado reaparecia al
    dia siguiente (queja de Benjamin, 11/09). Sin ID, hash del texto normalizado."""
    # 27/10/2026 (Medico): la etiqueta de fecha de un Scan/Brief de otro dia no cambia la clave,
    # para que una X puesta al aviso sin etiqueta lo siga quitando cuando lleva etiqueta.
    txt = _RE_ETQ_DIA.sub("", str(txt or ""), count=1)
    m = _RE_TID.search(txt)
    return "task:" + m.group(1) if m else "txt:" + _aviso_id(txt)

def _av_feats(txt):
    txt=_RE_ETQ_DIA.sub("",str(txt or ""),count=1)  # 27/10 (Medico): la etiqueta no es el dia del aviso
    low=txt.lower()
    es_agenda = any(k in low for k in ("conflicto","solap","pisa","doble reserva"))
    return {"n":_norm_aviso(txt),
            "dk":_dia_key(low) if es_agenda else None,
            "t":frozenset(_AV_TIME.findall(low)) if es_agenda else frozenset()}

def _av_same(a,b):
    if a["n"]==b["n"]: return True
    if a["dk"] and b["dk"] and a["dk"]==b["dk"] and len(a["t"] & b["t"])>=2:
        return True
    return False

def _dedup_avisos(items):
    """Colapsa duplicados: exacto por texto normalizado, y conflictos de agenda por mismo
    DIA + >=2 horas en comun (no funde lunes con miercoles). Conserva el mas informativo."""
    out=[]; feats=[]
    for u in items:
        if not str(u or "").strip(): continue
        f=_av_feats(u); hit=-1
        for i,pf in enumerate(feats):
            if _av_same(f,pf): hit=i; break
        if hit>=0:
            if len(str(u))>len(str(out[hit])): out[hit]=u; feats[hit]=f
            continue
        out.append(u); feats.append(f)
    return out

def _parse_iso(x):
    try: return datetime.datetime.fromisoformat(str(x)[:19])
    except Exception: return None

def _emitir_cierres(tids, motivo):
    """Escribe un delta de cierre para la lista de tareas dada."""
    if not tids: return
    ts = datetime.datetime.now()
    ops = [{"op": "update", "task": {"id": tid, "estado": "done",
            "actualizada": ts.date().isoformat(),
            "siguiente_accion": motivo % ts.strftime("%d/%m/%Y %H:%M")}} for tid in tids]
    fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_cierre_hoy.json"))
    try:
        with open(fn, "w") as f:
            json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "tablero_hoy",
                       "ops": ops}, f, ensure_ascii=False, indent=1)
        log("tablero: %d cierre(s) desde el tab Hoy: %s" % (len(tids), ", ".join(tids)))
    except Exception as e:
        log("tablero: no pude emitir delta de cierre desde Hoy (%s)" % e)


def _registrar_decisiones(nuevas):
    """Persiste los OK/NO de la columna Accion para que los lea la proxima sesion
    (Brief/Executor). Dedup por (clave, decision)."""
    if not nuevas: return
    reg = {"decisiones": []}
    if os.path.exists(DECISIONES):
        try:
            with open(DECISIONES) as f: reg = json.load(f)
        except Exception: pass
    vistas = {(d.get("clave"), d.get("decision")) for d in reg.get("decisiones", [])}
    add = [d for d in nuevas if (d["clave"], d["decision"]) not in vistas]
    if not add: return
    reg.setdefault("decisiones", []).extend(add)
    try:
        with open(DECISIONES, "w") as f: json.dump(reg, f, ensure_ascii=False, indent=1)
        log("tablero: %d decision(es) OK/NO capturadas del tab Hoy" % len(add))
    except Exception as e:
        log("tablero: no pude escribir decisiones_tablero.json (%s)" % e)


def _emitir_decisiones_tarea(decisiones, tasks_by_id):
    """Un OK/NO sobre una linea que nombra una tarea tiene que LLEGAR a la tarea,
    no quedarse en un json que nadie lee. Transporte determinista (Ley 2): se
    emite un delta con el comentario de Benjamin; el OK ademas marca needs_impl:
    sube en /siguiente-tarea-cos y en «Te toca a ti» (Executor apagado, 28/12/2026)."""
    ops, ts = [], datetime.datetime.now()
    sello = ts.strftime("%d/%m %H:%M")
    for d in decisiones:
        if not d["clave"].startswith("task:"): continue
        tid = d["clave"][5:]
        t = tasks_by_id.get(tid)
        if not t or t.get("estado") == "done": continue
        txt = _re.sub(r"^[•\s]+", "", d["texto"])[:220]
        patch = {"id": tid, "actualizada": ts.date().isoformat(),
                 "comentario_benjamin": "[%s] %s desde el Tablero: %s" % (sello, d["decision"].upper(), txt)}
        if d["decision"] == "ok":
            patch["needs_impl"] = True
            if t.get("estado") in ("later", "waiting", "review"):
                patch["estado"] = "next"
        ops.append({"op": "update", "task": patch})
    if not ops: return
    fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_decision_hoy.json"))
    try:
        with open(fn, "w") as f:
            json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "tablero_hoy_decision",
                       "ops": ops}, f, ensure_ascii=False, indent=1)
        log("tablero: %d decision(es) OK/NO llevadas a su tarea" % len(ops))
    except Exception as e:
        log("tablero: no pude emitir delta de decision (%s)" % e)


_RUIDO_EV = set("""de la el los las un una y o a en para con por del al que re fwd rv su sus sobre
benjamin bartsch com es org net gmail hotmail outlook ephemerallgroup ephemerall energy
iberian nexus whymalaga 2026 2025 datos invitation carpeta compartida contigo mail correo
group grupo www http https""".split())

def _pal_ev(txt, n=4):
    import unicodedata
    t = unicodedata.normalize("NFD", str(txt or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = _re.sub(r"[^a-z0-9 ]", " ", t)
    return {w for w in t.split() if len(w) >= n and w not in _RUIDO_EV}

def _enviados():
    """Correos que Benjamin YA mando (mail_digest, ultimos 14 dias)."""
    out = []
    for wsf in ("WS_Ephemerall", "WS_WhyMalaga"):
        p = os.path.join(AICOS_ROOT, wsf, "inbox_digest.json")
        try:
            with open(p) as f: d = json.load(f)
        except Exception: continue
        for e in d.get("enviados", []) or []:
            try:
                from email.utils import parsedate_to_datetime
                e = dict(e); e["_fecha"] = parsedate_to_datetime(e["date"]).date()
            except Exception:
                continue
            out.append(e)
    # 13/10/2026: ademas el acumulador evidencia_correo.jsonl (desde 09/09, sin el tope
    # de maxResults del digest), para que un hilo respondido hace >14 dias tambien cuente.
    vistos = {(e.get("thread_id"), e["_fecha"]) for e in out}
    try:
        from email.utils import parsedate_to_datetime
        for l in open(os.path.join(AICOS_ROOT, "00_Global", "evidencia_correo.jsonl")):
            try:
                c = json.loads(l)
                if c.get("direccion") != "enviado": continue
                f = parsedate_to_datetime(c["fecha"]).date()
            except Exception:
                continue
            if (c.get("thread_id"), f) in vistos: continue
            out.append({"thread_id": c.get("thread_id"), "to": c.get("con"), "subject": c.get("asunto"),
                        "date": c.get("fecha"), "_fecha": f})
    except Exception:
        pass
    return out

try:
    from zoneinfo import ZoneInfo as _ZI
    _TZ_MAD = _ZI("Europe/Madrid")
except Exception:
    _TZ_MAD = None

def _creado_borrador(draft_id):
    """Hora de creacion (naive, hora de Madrid) de un borrador del CoS, o None."""
    if not draft_id: return None
    try:
        with open(os.path.join(AICOS_ROOT, "00_Global", "borradores_cos_estado.json")) as f:
            d = json.load(f)
        for a in (d.get("abiertos") or []) + (d.get("cerrados") or d.get("retirados") or []):
            if isinstance(a, dict) and a.get("draft_id") == draft_id and a.get("creado"):
                return datetime.datetime.fromisoformat(str(a["creado"])[:19])
    except Exception:
        pass
    return None

_RE_RECIBIR = _re.compile(r"\s*(\[[^\]]*\]\s*)?(recibir|esperar|obtener|conseguir)\b", _re.I)
_RE_REABIERTA = _re.compile(r"CIERRE EN FALSO|Reabierta por", _re.I)
# 01/12/2026 (Médico): «Después, esperar …» en siguiente_accion = el envío no cierra la tarea.
_RE_ESPERA_TRAS_ENVIO = _re.compile(r"\b(despu[eé]s|luego)[,.]?\s+esperar\b", _re.I)

def _evidencia_envio(t, enviados):
    """¿Hay un correo enviado que sugiere que esta tarea ya esta hecha?

    DOS NIVELES, y la diferencia importa:
      · EVIDENCIA DURA: la tarea guarda `origen_hilo.thread_id` y ese hilo aparece
        en enviados -> Benjamin respondio el hilo que la origino. Cierra sola.
      · INDICIO: coincidencia de destinatario + 2 palabras de contenido del asunto.
        NO cierra nada. Solo marca la linea con "¿HECHA?" para que Benjamin la
        cierre con la X si procede.
    El criterio flojo (coincidencia de palabras sueltas) se probo el 11/09 y daba
    52 aciertos de 67 tareas, casi todos basura ('benjamin', 'com', '2026'). Por
    eso el listado de ruido y el doble requisito.
    Devuelve (nivel, texto_evidencia) o (None, None)."""
    # 29/09/2026: ademas del hilo que ORIGINO la tarea, vale el hilo del BORRADOR
    # que preparo el CoS para ella (`borrador_hilo.thread_id`, lo escribe el
    # Executor al crear el borrador). Si ese hilo aparece en enviados, lo mandaste.
    hilos = [h.get("thread_id") for h in (t.get("origen_hilo"), t.get("borrador_hilo"))
             if isinstance(h, dict) and h.get("thread_id")]
    hilo = hilos[0] if hilos else None
    try: creada = datetime.date.fromisoformat(str(t.get("creada"))[:10])
    except Exception: creada = None
    # 10/11/2026 (Médico): dos cierres en falso del 09/11.
    # (1) Tarea de RECIBIR algo de un tercero: que Benjamin escriba en el hilo
    #     (p. ej. el borrador que lo pide) no prueba que lo haya recibido
    #     (NEX-CONT-ASESORIA-T3). Sin evidencia dura; el indicio sigue valiendo.
    # (2) Tarea ya reabierta por un cierre en falso: solo cuentan envios
    #     posteriores a la reapertura (`actualizada`), nunca la misma prueba
    #     ya rechazada (EPH-20261020-5, recerrada con el envio del 21/10).
    if _RE_RECIBIR.match(str(t.get("titulo") or "")):
        hilo = None
    texto_notas = " ".join(str(t.get(k) or "") for k in ("siguiente_accion", "nota", "nota_cos"))
    if _RE_REABIERTA.search(texto_notas):
        try: creada = max(d for d in (creada, datetime.date.fromisoformat(str(t.get("actualizada"))[:10])) if d)
        except Exception: pass
    # 17/11/2026 (Médico): cierre en falso de EPH-20261027-R1 el 16/11 22:46. El
    #     Executor creó a las 22:45 un borrador en un hilo viejo (borrador_hilo) y el
    #     raíl cerró la tarea con un envío de ESE hilo del 05/11, anterior al borrador.
    #     En el hilo del borrador solo cuentan envíos desde la fecha del borrador.
    desde_hilo = {}
    _bh = t.get("borrador_hilo")
    if isinstance(_bh, dict) and _bh.get("thread_id"):
        try: desde_hilo[_bh["thread_id"]] = datetime.date.fromisoformat(str(_bh.get("fecha"))[:10])
        except Exception: pass
    # 26/11/2026 (Médico): cierre en falso de EPH-20261002-S2 el 25/11 22:18. El borrador
    #     se creó a las 22:17 y el envío de Benjamin en ese hilo era de las 12:08 del MISMO
    #     día: la comparación por fecha lo daba por posterior. El mismo día solo cuenta si la
    #     hora del envío es posterior a la creación del borrador (borradores_cos_estado.json);
    #     sin esa hora, no cuenta como evidencia dura.
    _bh_dt = _creado_borrador(_bh.get("draft_id")) if isinstance(_bh, dict) else None
    if hilo:
        for e in enviados:
            _desde = desde_hilo.get(e.get("thread_id"))
            if _desde and e["_fecha"] < _desde: continue
            if _desde and e["_fecha"] == _desde:
                try:
                    from email.utils import parsedate_to_datetime
                    _edt = parsedate_to_datetime(e["date"])
                    if _edt.tzinfo: _edt = _edt.astimezone(_TZ_MAD).replace(tzinfo=None)
                except Exception:
                    _edt = None
                if not (_bh_dt and _edt and _edt > _bh_dt): continue
            if e.get("thread_id") in hilos and (not creada or e["_fecha"] >= creada):
                return "dura", "respondiste el hilo «%s» el %s" % (
                    str(e.get("subject"))[:60], e["_fecha"].strftime("%d/%m"))
    try: act = datetime.date.fromisoformat(str(t.get("actualizada"))[:10])
    except Exception: act = None
    pt = _pal_ev(" ".join(str(t.get(k) or "") for k in ("titulo", "siguiente_accion", "nota", "contacto")))
    for e in enviados:
        if act and e["_fecha"] < act: continue
        dest = _pal_ev(e.get("to"))
        if not (dest & pt): continue
        if len(_pal_ev(e.get("subject")) & pt) < 2: continue
        return "indicio", "el %s escribiste a %s — «%s»" % (
            e["_fecha"].strftime("%d/%m"), str(e.get("to"))[:38], str(e.get("subject"))[:52])
    return None, None


def _dias_parada(t, hoy=None):
    """Dias sin movimiento. Fuente: `actualizada`; si falta, la fecha del propio ID."""
    hoy = hoy or datetime.date.today()
    d = None
    try:
        d = datetime.date.fromisoformat(str(t.get("actualizada"))[:10])
    except Exception:
        m = _re.match(r"[A-Z]{2,5}-(\d{8})-", str(t.get("id") or ""))
        if m:
            try: d = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
            except Exception: d = None
    return (hoy - d).days if d else 0


def _autocierre_evidencia(tasks_by_id, st):
    """Cierra SOLO con evidencia dura: la tarea nacida de un correo guarda
    `origen_hilo.thread_id` y ese hilo aparece en enviados. Nada de parecidos.
    Dedup por state. Devuelve n cerradas."""
    ya = set(st.get("autocierres", []))
    env = _enviados()
    cerrar, motivos = [], {}
    for tid, t in tasks_by_id.items():
        if t.get("estado") == "done" or tid in ya: continue
        niv, ev = _evidencia_envio(t, env)
        if niv == "dura":
            cerrar.append(tid); motivos[tid] = ev
    if not cerrar: return 0
    ts = datetime.datetime.now()
    # 01/12/2026 (Médico): dos cierres en falso del 30/11 (EPH-20261008-C4 constitución
    #     de la newco, EPH-20261119-S1 Kime/Macco). Su siguiente_accion decía «enviar …
    #     Después, esperar su respuesta»: el envío es solo el primer paso. Si la tarea
    #     anuncia una espera tras el envío, pasa a waiting con esa espera, no a done.
    ops = []
    for tid in cerrar:
        _sa = str(tasks_by_id[tid].get("siguiente_accion") or "")
        _m = _RE_ESPERA_TRAS_ENVIO.search(_sa)
        if _m:
            _resto = _sa[_m.end():].strip()
            _resto = (_resto.split(". ")[0].rstrip(". ") if _resto else "la respuesta")
            ops.append({"op": "update", "task": {"id": tid, "estado": "waiting",
                "actualizada": ts.date().isoformat(),
                "siguiente_accion": "Enviado (raíl, %s): %s. Ahora: esperar %s." % (
                    ts.strftime("%d/%m/%Y %H:%M"), motivos[tid], _resto)}})
        else:
            # 01/12/2026 (rediseño fase 1, L87): la decisión la toma regla_cierre por el
            #     verbo de la tarea. Si la regla no carga, nada se cierra: waiting.
            _t = tasks_by_id[tid]
            try:
                import regla_cierre as _rc
                _est, _por = _rc.decidir(_t.get("titulo"), _sa, bool(_t.get("clickup_id")))
            except Exception as _e:
                _est, _por = "waiting", "regla_cierre no disponible (%s)" % _e
            if _est == "done":
                ops.append({"op": "update", "task": {"id": tid, "estado": "done",
                    "actualizada": ts.date().isoformat(),
                    "siguiente_accion": "Cerrada por el raíl con evidencia (%s): %s." % (
                        ts.strftime("%d/%m/%Y %H:%M"), motivos[tid])}})
            else:
                ops.append({"op": "update", "task": {"id": tid, "estado": "waiting",
                    "actualizada": ts.date().isoformat(),
                    "siguiente_accion": "Enviado (raíl, %s): %s. Falta confirmar que la tarea está hecha (%s): la cierra el Médico por contexto o Benjamin." % (
                        ts.strftime("%d/%m/%Y %H:%M"), motivos[tid], _por)}})
    fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_autocierre.json"))
    try:
        with open(fn, "w") as f:
            json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "autocierre_evidencia",
                       "ops": ops}, f, ensure_ascii=False, indent=1)
        st["autocierres"] = sorted(ya | set(cerrar))
        log("tablero: %d autocierre(s) con evidencia dura (done o waiting según regla_cierre): %s" % (len(cerrar), ", ".join(cerrar)))
    except Exception as e:
        log("tablero: no pude emitir delta de autocierre (%s)" % e)
        return 0
    return len(cerrar)


FRIST_COS_DIAS = 7


def _frist_cos(tasks_by_id, st):
    """04/12/2026 (Benjamin, opcion A de COS-20261201-S6): una tarea next/review sin
    deadline no sale nunca en /siguiente-tarea-cos. El rail le pone hoy + 7 (dia
    laborable) y lo marca en nota_cos para que se vea y se pueda corregir.
    No toca tareas con tarjeta de ClickUp: su fecha manda en ClickUp (D3).
    Dedup por state: una tarea recibe la frist una sola vez; si Benjamin la borra,
    no se vuelve a poner. Devuelve n tareas."""
    ya = set(st.get("frist_cos", []))
    hoy = datetime.date.today()
    d = hoy + datetime.timedelta(days=FRIST_COS_DIAS)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    ops, ids = [], []
    for tid, t in tasks_by_id.items():
        if not tid or tid in ya or t.get("clickup_id"):
            continue
        if t.get("estado") not in ("next", "review") or str(t.get("deadline") or "").strip():
            continue
        marca = "[%s] Frist puesta por el CoS (%d dias): llego sin fecha." % (hoy.strftime("%d/%m"), FRIST_COS_DIAS)
        nota = marca + ((" || " + t["nota_cos"]) if t.get("nota_cos") else "")
        ops.append({"op": "update", "task": {"id": tid, "deadline": d.isoformat(),
                    "frist_auto": True, "nota_cos": nota}})
        ids.append(tid)
    if not ops:
        return 0
    ts = datetime.datetime.now()
    fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_frist_cos.json"))
    try:
        with open(fn, "w") as f:
            json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "frist_cos",
                       "ops": ops}, f, ensure_ascii=False, indent=1)
        st["frist_cos"] = sorted(ya | set(ids))
        log("tablero: frist del CoS (%s) a %d tarea(s) sin fecha: %s" % (d.isoformat(), len(ids), ", ".join(ids)))
    except Exception as e:
        log("tablero: no pude emitir delta de frist del CoS (%s)" % e)
        return 0
    return len(ids)

def _capturar_acciones_cola(tasks_by_id):
    """LEER ANTES DE SOBRESCRIBIR. Hoja `Cola`, columna A:
        X   -> cerrar la tarea
        OK  -> devolverla al Tablero (se le pone `actualizada` = hoy, y por eso
               deja de cumplir el criterio de antiguedad; sin estado nuevo)
    Nada se cierra solo por estar en la Cola: la Cola es un aparcadero, no una
    papelera."""
    from openpyxl import load_workbook
    cerrar, revivir = [], []
    if not os.path.exists(BOARD): return 0
    try:
        wb = load_workbook(BOARD, read_only=True, data_only=True)
        if "Cola" in wb.sheetnames:
            for row in wb["Cola"].iter_rows(min_row=2, values_only=True):
                mark = str((row[0] if len(row) > 0 else None) or "").strip().lower()
                tid = str((row[1] if len(row) > 1 else None) or "").strip()
                if not tid or not mark: continue
                t = tasks_by_id.get(tid)
                if not t or t.get("estado") == "done": continue
                if mark in MARKS_DONE: cerrar.append(tid)
                elif mark in MARKS_OK: revivir.append(tid)
        wb.close()
    except Exception as e:
        log("tablero: no pude leer la hoja Cola (%s)" % e)
    _emitir_cierres(cerrar, "Cerrada por Benjamin con X en la hoja Cola (%s), aplicada por tablero.py.")
    if revivir:
        ts = datetime.datetime.now()
        ops = [{"op": "update", "task": {"id": tid, "actualizada": ts.date().isoformat(),
                "comentario_benjamin": "[%s] Rescatada de la Cola por Benjamin" % ts.strftime("%d/%m %H:%M")}}
               for tid in revivir]
        fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_cola_revive.json"))
        try:
            with open(fn, "w") as f:
                json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "tablero_cola",
                           "ops": ops}, f, ensure_ascii=False, indent=1)
            log("tablero: %d tarea(s) devueltas al Tablero desde la Cola: %s" % (len(revivir), ", ".join(revivir)))
        except Exception as e:
            log("tablero: no pude emitir delta de rescate de Cola (%s)" % e)
    return len(cerrar) + len(revivir)


# ── HOJA "Documentos" (13/09/2026, a petición de Benjamin) ────────────────────
# "muchas veces no sé cuáles son los documentos y dónde están". Estaban: en el
# campo `entregable` de la tarea, en `enlace`, en los sidecars de deliver_queue y
# en reuniones/. Repartidos en cuatro sitios y ninguno consultable de un vistazo.
# Esta hoja no genera información nueva: la reúne. Determinista (Ley 2).
_RE_FECHA_NOMBRE = _re.compile(r"(20\d{6})")
_RE_URL = _re.compile(r"https?://\S+")
_PREFIJOS_LARGOS = [
    ("/Users/benjaminb./Library/CloudStorage/GoogleDrive-b.bartsch@ephemerallgroup.com/", "Drive EPH: "),
    ("/Users/benjaminb./Library/CloudStorage/GoogleDrive-benjamin@whymalaga.com/", "Drive WM: "),
    ("/Users/benjaminb./Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/", "Drive NEX: "),
    ("/Users/benjaminb./Library/CloudStorage/", "Drive: "),
]


# Google Drive para escritorio guarda el ID del fichero en un atributo extendido
# de cada fichero del volumen montado. O sea: el enlace de Drive de CUALQUIER
# documento que el Mac haya dejado en Drive se puede construir sin llamar a
# ningun conector y sin red. Antes solo tenian "Abrir" los documentos CREADOS por
# el conector (34 de 106); el resto los escribio el Mac en la carpeta montada y
# nadie les habia preguntado nunca su ID. Verificado el 13/09 contra el conector:
# el xattr devuelve exactamente el mismo id.
_XATTR_DRIVE = "com.google.drivefs.item-id#S"
_CLOUDSTORAGE = "/Library/CloudStorage/"


# El campo `enlace` NO tiene formato: lo han escrito sesiones distintas durante dos
# meses y conviven "EPH Drive: 01.01.07/Decks/x.pptx", "Drive NEXUS: /Users/...",
# "Listings/.../x.xlsx (Drive de WhyMalaga)". Parsearlo es perseguir un formato que
# no existe. Se resuelve por NOMBRE DE FICHERO contra un indice de los volumenes de
# Drive montados, que es el unico dato estable. El indice se cachea 12 h porque
# recorrer Drive para escritorio no es gratis y el pipeline corre cada 30 min.
IDX_DRIVE = os.path.join(AICOS_ROOT, "00_Global", "drive_files_index.json")
IDX_TTL_H = 12
IDX_SEG_MAX = 45
_EXT_DOC = (".pdf", ".pptx", ".xlsx", ".docx", ".md", ".csv", ".png", ".jpg", ".txt", ".json",
            ".gdoc", ".gsheet", ".gslides")   # los .g* son Documentos de Google: el .md subido
                                              # se convierte y el fichero original deja de existir


def _raices_drive():
    raices = []
    try:
        from config import load_config
        for _ws, cfg in (load_config().get("deliver_map") or {}).items():
            r = cfg.get("root")
            if r and os.path.isdir(r):
                raices.append(r)
    except Exception as e:
        log("tablero: no pude leer deliver_map para el indice de Drive (%s)" % e)
    if not raices:   # puente (VM): las unidades cuelgan de ~/mnt
        base = os.path.expanduser("~/mnt")
        if os.path.isdir(base):
            raices = [os.path.join(base, d) for d in os.listdir(base)
                      if os.path.isdir(os.path.join(base, d))]
    # AI-CoS SIEMPRE, y al final: las transcripciones y los documentos de
    # 00_Global tambien viven en Drive y tambien tienen enlace. Ojo al orden —
    # si se añade antes del bloque de arriba, `raices` deja de estar vacia y el
    # respaldo del puente no llega a ejecutarse (fallo del 13/09: el indice paso
    # de 5.679 ficheros a 1.067 y los enlaces cayeron del 79% al 36%).
    if os.path.isdir(AICOS_ROOT) and AICOS_ROOT not in raices:
        raices.append(AICOS_ROOT)
    return raices


def _indice_drive():
    """{nombre_fichero_en_minusculas: ruta}. Cacheado en disco."""
    try:
        if os.path.exists(IDX_DRIVE):
            edad = (time.time() - os.path.getmtime(IDX_DRIVE)) / 3600.0
            if edad < IDX_TTL_H:
                return json.load(open(IDX_DRIVE, encoding="utf-8"))
    except Exception:
        pass
    idx, t0 = {}, time.time()
    for raiz in _raices_drive():
        for dirpath, dirnames, filenames in os.walk(raiz):
            if time.time() - t0 > IDX_SEG_MAX:
                log("tablero: indice de Drive cortado por tiempo (%ds)" % IDX_SEG_MAX)
                break
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if fn.startswith(".") or not fn.lower().endswith(_EXT_DOC):
                    continue
                idx.setdefault(fn.lower(), os.path.join(dirpath, fn))
        else:
            continue
        break
    try:
        tmp = IDX_DRIVE + ".tmp"
        json.dump(idx, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        os.replace(tmp, IDX_DRIVE)
    except Exception as e:
        log("tablero: no pude guardar el indice de Drive (%s)" % e)
    log("tablero: indice de Drive %d ficheros en %.1fs" % (len(idx), time.time() - t0))
    return idx


def _busca_en_drive(nombre, idx):
    """Por nombre exacto; si el documento se anoto sin extension, prueba las usuales."""
    n = str(nombre or "").strip().lower()
    if not n:
        return ""
    if n in idx:
        return idx[n]
    for ext in _EXT_DOC:
        if n + ext in idx:
            return idx[n + ext]
    # Al subir un .md/.docx a Drive se convierte en Documento de Google y el
    # fichero pasa a llamarse igual pero con extension .gdoc: el nombre que
    # guardamos ("x.md") ya no existe en disco. Prueba tambien sin extension.
    raiz = n.rsplit(".", 1)[0] if "." in n else n
    if raiz != n:
        if raiz in idx:
            return idx[raiz]
        for ext in _EXT_DOC:
            if raiz + ext in idx:
                return idx[raiz + ext]
    return ""


def _ruta_real(v):
    """Extrae la ruta de un campo que puede venir como 'Drive EPH: /Users/...'."""
    v = str(v or "").strip().strip('"')
    i = v.find("/Users/")
    if i >= 0:
        v = v[i:]
    if not v.startswith("/"):
        return ""
    if os.path.exists(v):
        return v
    # Cuando esto se ejecuta desde el puente (VM Linux) las unidades de Drive
    # cuelgan de ~/mnt. En el Mac no hace falta: la rama de arriba ya acierta.
    j = v.find(_CLOUDSTORAGE)
    if j >= 0:
        alt = os.path.expanduser("~/mnt/") + v[j + len(_CLOUDSTORAGE):]
        if os.path.exists(alt):
            return alt
    return ""


def _drive_url(v):
    ruta = _ruta_real(v)
    if not ruta:
        return ""
    try:
        fid = os.getxattr(ruta, _XATTR_DRIVE).decode("utf-8", "replace").strip("\x00").strip()
    except Exception:
        return ""
    if not fid:
        return ""
    low = ruta.lower()
    if low.endswith(".gdoc"):    return "https://docs.google.com/document/d/%s/edit" % fid
    if low.endswith(".gsheet"):  return "https://docs.google.com/spreadsheets/d/%s/edit" % fid
    if low.endswith(".gslides"): return "https://docs.google.com/presentation/d/%s/edit" % fid
    return "https://drive.google.com/file/d/%s/view" % fid


def _url_fichero(ruta):
    """Enlace de Drive si el fichero ya tiene id; si no, busqueda en Drive por nombre."""
    u = _drive_url(ruta)
    if u:
        return u
    # 30/09/2026: Benjamin abre el Tablero en el navegador (Drive). Un file://
    # alli no funciona (salia "http://reparar.md/"). Comodin: busqueda en Drive
    # por el nombre exacto, que siempre lleva al fichero.
    if ruta:
        from urllib.parse import quote
        return "https://drive.google.com/drive/search?q=" + quote('"%s"' % os.path.basename(ruta))
    return ""


def _acorta_ruta(v):
    v = str(v or "")
    for pre, rep in _PREFIJOS_LARGOS:
        i = v.find(pre)
        if i >= 0:
            v = v[:i] + rep + v[i + len(pre):]
    # el campo `enlace` ya venia como "Drive EPH: /Users/.../GoogleDrive-.../..."
    # y la sustitucion de arriba dejaba "Drive EPH: Drive EPH: ...". Colapsa repeticiones.
    v = _re.sub(r"(Drive [A-Z]{2,3}: )(?:\1)+", r"\1", v)
    v = _re.sub(r"Drive [A-Z]{2,3}: (Drive [A-Z]{2,3}: )", r"\1", v)
    return v.strip()[:160]


def _doc_nombre(txt):
    t = _re.sub(r"^[•\s]+", "", str(txt or "")).strip()
    t = _re.sub(r"^computer://", "", t)
    t = _re.split(r"\s+—\s+|\s+-\s+constru|\s+\(", t)[0].strip()
    if "/" in t and not t.startswith("http"):
        t = t.rsplit("/", 1)[-1].strip()   # "EPH Drive: 01.01.07/Decks/x.pptx" -> "x.pptx"
    return t[:110]


def _fecha_doc(nombre, fallback):
    m = _RE_FECHA_NOMBRE.search(str(nombre or ""))
    if m:
        v = m.group(1)
        return "%s-%s-%s" % (v[:4], v[4:6], v[6:])
    return str(fallback or "")[:10]


def _documentos(tasks):
    """Reúne todos los documentos entregados con su enlace y su ubicación."""
    docs = {}
    try:
        _idx = _indice_drive()
    except Exception as e:
        log("tablero: sin indice de Drive (%s)" % e); _idx = {}

    def _add(nombre, ws, tipo, url, ubic, tid, titulo, fecha):
        if not nombre: return
        k = nombre.lower()
        prev = docs.get(k)
        if prev:   # completa huecos, no pisa lo que ya tenía
            for campo, val in (("url", url), ("ubic", ubic), ("tid", tid), ("titulo", titulo)):
                if not prev.get(campo) and val: prev[campo] = val
            return
        docs[k] = {"nombre": nombre, "ws": ws or "", "tipo": tipo, "url": url or "",
                   "ubic": ubic or "", "tid": tid or "", "titulo": titulo or "", "fecha": fecha or ""}

    # 1) el campo `entregable` / `enlace` de cada tarea
    for t in tasks:
        ent = t.get("entregable"); enl = t.get("enlace")
        if not ent and not enl: continue
        blob = "%s %s" % (ent or "", enl or "")
        m = _RE_URL.search(blob)
        url = m.group(0).rstrip(".,;)") if m else ""
        nombre = _doc_nombre(ent) or _doc_nombre(enl)
        if nombre.startswith("http"):
            # el `entregable` empezaba por la URL: el nombre util esta en otra parte
            resto = _RE_URL.sub(" ", "%s %s" % (ent or "", enl or "")).strip(" —-·|")
            nombre = _doc_nombre(resto) or (str(t.get("titulo") or "")[:110])
        if not url:
            url = _drive_url(enl) or _drive_url(ent) or _drive_url(_busca_en_drive(nombre, _idx))
        ubic = _acorta_ruta(enl or ent) if not str(enl or ent or "").startswith("http") else ""
        _add(nombre, t.get("ws"), "entregable", url, ubic, t.get("id"),
             t.get("titulo"), _fecha_doc(nombre, t.get("actualizada")))

    # 2) sidecars de deliver_queue/done: lo que el puente llevó a Drive
    dq = os.path.join(AICOS_ROOT, "00_Global", "deliver_queue", "done")
    if os.path.isdir(dq):
        for fn in os.listdir(dq):
            if not fn.endswith(".deliver.json"): continue
            nombre = fn[:-len(".deliver.json")]
            try:
                sc = json.load(open(os.path.join(dq, fn)))
            except Exception:
                sc = {}
            ubic = "Drive %s / %s" % (str(sc.get("ws") or "").upper(), sc.get("destino") or "?")
            fecha = _fecha_doc(nombre, datetime.datetime.fromtimestamp(
                os.path.getmtime(os.path.join(dq, fn))).date().isoformat())
            _add(nombre, str(sc.get("ws") or "").upper(), "entregado a Drive",
                 _drive_url(_busca_en_drive(nombre, _idx)), ubic, sc.get("task_id"), "", fecha)

    # 3) transcripciones de reuniones
    rd = os.path.join(AICOS_ROOT, "5_Reuniones")  # D9
    if os.path.isdir(rd):
        for fn in sorted(os.listdir(rd)):
            if not fn.endswith(".md") or fn == "LEEME.md": continue
            _add(fn[:-3], "", "transcripción", _drive_url(os.path.join(rd, fn)),
                 "AI-CoS / 5_Reuniones", "", "", _fecha_doc(fn, ""))

    return sorted(docs.values(), key=lambda d: (d["fecha"] or "", d["nombre"]), reverse=True)


def _capturar_acciones_hoy(st, tasks_by_id):
    """LEER ANTES DE SOBRESCRIBIR. Columna C ('Accion') del tab Hoy vigente:

        X   cerrar / descartar esta linea
        OK  apruebo: hazlo
        NO  rechazo: no lo hagas, y no me lo vuelvas a proponer

    Si la linea esta en el bloque 'Pendiente de ti' y nombra una tarea, la X
    CIERRA la tarea (antes ese bloque ni siquiera tenia celda de entrada: la X
    de Benjamin se leia, se hasheaba y se guardaba como 'aviso descartado' sobre
    unas lineas que se regeneran del estado — o sea, no hacia nada).

    Devuelve (claves_descartadas, n_descartes_nuevos, n_decisiones)."""
    from openpyxl import load_workbook
    desc = dict(st.get("avisos_descartados", {}))
    lim = datetime.datetime.now() - datetime.timedelta(days=TTL_DESCARTE_DIAS)
    desc = {k: v for k, v in desc.items() if _parse_iso(v) and _parse_iso(v) >= lim}
    nuevos = 0; decisiones = []; cerrar = []
    _confirmar_empresa = []
    if os.path.exists(BOARD):
        try:
            wb = load_workbook(BOARD, read_only=True, data_only=True)
            if "Hoy" in wb.sheetnames:
                seccion = ""
                for row in wb["Hoy"].iter_rows(min_row=1, values_only=True):
                    txt = row[1] if len(row) > 1 else None
                    mark = str((row[2] if len(row) > 2 else None) or "").strip().lower()
                    t = str(txt or "").strip()
                    if t and t[0] in _SEC_MARKS:
                        seccion = t[0]; continue
                    if not t or not mark: continue
                    clave = _clave_aviso(t)
                    if seccion == "❓":  # COS-20261014-S11: clave estable por hilo
                        _mh = _re.search(r"\bhilo ([0-9a-f]{10,})\b", t)
                        if _mh: clave = "hilo:" + _mh.group(1)
                    if seccion == "⌛":  # L91: clave propia, no tapa la pregunta del mismo hilo
                        _mh = _re.search(r"\bhilo ([0-9a-f]{10,})\b", t)
                        if _mh: clave = "borr:" + _mh.group(1)
                    # 11/12/2026 (D6, Benjamin: "con un boton"): en la seccion 🏷 la celda
                    # Accion confirma la empresa. OK = la propuesta; EPH/WM/NEX = esa.
                    if seccion == "🏷":
                        m = _RE_TID.search(t)
                        mp = _re.search(r"propuesta (EPH|WM|NEX)\b", t)
                        ws_ok = mark.upper() if mark.upper() in ("EPH", "WM", "NEX") else (
                            mp.group(1) if (mp and mark in MARKS_OK) else None)
                        if m and ws_ok:
                            _confirmar_empresa.append((m.group(1), ws_ok))
                            if clave not in desc:
                                desc[clave] = datetime.datetime.now().isoformat(timespec="seconds")
                                nuevos += 1
                            continue
                    if mark in MARKS_DONE:
                        m = _RE_TID.search(t)
                        if seccion in ("⏲", "🧹") and m:  # 🧹 (02/10): la X cierra la obsoleta
                            tid = m.group(1)
                            tk = tasks_by_id.get(tid)
                            if tk and tk.get("estado") != "done" and tid not in cerrar:
                                cerrar.append(tid)
                        if clave not in desc:
                            desc[clave] = datetime.datetime.now().isoformat(timespec="seconds")
                            nuevos += 1
                    elif mark in MARKS_OK or mark in MARKS_NO:
                        dec = "ok" if mark in MARKS_OK else "no"
                        decisiones.append({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                                           "clave": clave, "decision": dec, "texto": t[:300]})
                        # 13/09: ANTES solo el NO silenciaba la linea. Un OK se registraba,
                        # emitia su delta... y la linea volvia identica a la mañana siguiente,
                        # porque el filtro de la linea 979 solo mira `avisos_descartados`.
                        # Benjamin aprobaba, veia reaparecer lo mismo y concluia — con razon —
                        # que su OK no habia servido de nada. Un OK es una decision TOMADA:
                        # deja de preguntarse.
                        if clave not in desc:
                            desc[clave] = datetime.datetime.now().isoformat(timespec="seconds")
                            nuevos += 1
            wb.close()
        except Exception as e:
            log("tablero: no pude leer acciones del tab Hoy (%s)" % e)
    _emitir_cierres(cerrar, "Cerrada por Benjamin con X en el tab Hoy (%s), aplicada por tablero.py.")
    if _confirmar_empresa:
        _ts = datetime.datetime.now()
        try:
            with open(os.path.join(DELTAS, _ts.strftime("%Y%m%d_%H%M%S_empresa_hoy.json")), "w") as f:
                json.dump({"generado": _ts.isoformat(timespec="seconds"), "source": "tablero_hoy",
                           "ops": [{"op": "update", "task": {"id": tid, "ws": ws, "ws_sin_confirmar": False,
                                    "actualizada": _ts.date().isoformat()}} for tid, ws in _confirmar_empresa]},
                          f, ensure_ascii=False, indent=1)
            log("tablero: empresa confirmada en Hoy: %s" % ", ".join("%s=%s" % x for x in _confirmar_empresa))
        except Exception as e:
            log("tablero: no pude emitir la confirmacion de empresa (%s)" % e)
    _registrar_decisiones(decisiones)
    _emitir_decisiones_tarea(decisiones, tasks_by_id)
    st["avisos_descartados"] = desc
    return set(desc.keys()), nuevos, len(decisiones) + len(cerrar)


def _capturar_whatsapp_desestimadas():
    """09/12/2026 (Benjamin): una X en la columna F ('Desestimar') de la pestaña WhatsApp retira esa
    propuesta. La clave va en la columna G. LEER ANTES DE SOBRESCRIBIR, como las demas capturas."""
    from openpyxl import load_workbook
    if not os.path.exists(BOARD):
        return 0
    claves = []
    wb = load_workbook(BOARD, read_only=True, data_only=True)
    try:
        if "💬 WhatsApp" in wb.sheetnames:
            for r in wb["💬 WhatsApp"].iter_rows(min_row=3, values_only=True):
                r = list(r) + [None] * 7
                if str(r[5] or "").strip().lower() in MARKS_DONE and r[6]:
                    claves.append(str(r[6]).strip())
    finally:
        wb.close()
    if not claves:
        return 0
    import whatsapp_triage as _wt
    n = _wt.retirar(claves)
    if n:
        log("tablero: %d propuesta(s) de WhatsApp desestimadas con X" % n)
    return n


def _capturar_cierres_tablero(tasks_by_id, st):
    """LEER ANTES DE SOBRESCRIBIR (decision Benjamin 13/08): Benjamin puede cerrar una tarea
    poniendo una X en la columna 'Cerrar (X)' del propio Tablero, sin ir a Entrada_CoS. Aqui,
    ANTES de regenerar, leemos el Tablero vigente, capturamos esas X y emitimos un delta de
    cierre por cada una. Solo la X (cierre), nunca comentarios (una X es instantanea; el riesgo
    de colision editar-en-web-mientras-el-Mac-sobrescribe es minimo, asumido por Benjamin).
    Dedup por state para no reemitir. Devuelve (pendientes_set, n_nuevos)."""
    from openpyxl import load_workbook
    ya = dict(st.get("cierres_tablero", {}))
    nuevos = []
    if os.path.exists(BOARD):
        try:
            wb = load_workbook(BOARD, read_only=True, data_only=True)
            if "Tareas" in wb.sheetnames:
                sh = wb["Tareas"]
                hdr = None
                for row in sh.iter_rows(min_row=2, max_row=2, values_only=True):
                    hdr = list(row); break
                col_id = col_x = None
                if hdr:
                    for i, h in enumerate(hdr):
                        hl = str(h or "").strip().lower()
                        if hl == "id": col_id = i
                        if hl.startswith("cerrar"): col_x = i
                if col_id is not None and col_x is not None:
                    for row in sh.iter_rows(min_row=3, values_only=True):
                        tid = row[col_id] if col_id < len(row) else None
                        mark = row[col_x] if col_x < len(row) else None
                        if not tid:
                            continue
                        if str(mark or "").strip().lower() in MARKS_CERRAR:
                            t = tasks_by_id.get(tid)
                            if t and t.get("estado") != "done" and tid not in ya:
                                nuevos.append(tid)
            wb.close()
        except Exception as e:
            log("tablero: no pude leer cierres del Tablero (%s)" % e)
    if nuevos:
        ts = datetime.datetime.now()
        ops = [{"op": "update", "task": {"id": tid, "estado": "done",
                "actualizada": ts.date().isoformat(),
                "siguiente_accion": "Cerrada por Benjamin con X en el Tablero (%s), aplicada por tablero.py." % ts.strftime("%d/%m/%Y %H:%M")}}
               for tid in nuevos]
        fn = os.path.join(DELTAS, ts.strftime("%Y%m%d_%H%M%S_cierre_tablero.json"))
        try:
            with open(fn, "w") as f:
                json.dump({"generado": ts.isoformat(timespec="seconds"), "source": "tablero_x", "ops": ops}, f, ensure_ascii=False, indent=1)
            for tid in nuevos:
                ya[tid] = ts.date().isoformat()
            log("tablero: %d cierre(s) por X capturados del Tablero: %s" % (len(nuevos), ", ".join(nuevos)))
        except Exception as e:
            log("tablero: no pude emitir delta de cierre por X (%s)" % e)
    ya = {tid: d for tid, d in ya.items() if tasks_by_id.get(tid, {}).get("estado") != "done"}
    st["cierres_tablero"] = ya
    return set(ya.keys()) | set(nuevos), len(nuevos)


# 17/10/2026 (Benjamin, Medico): dos plazos para los avisos urgentes del Scan.
# Los TECNICOS (pipeline, Mac, jobs, etapas... + palabra de fallo) caducan a las 3 h: su version
# fiable es el 🔧 de diagnostico.py, que se recalcula en cada pasada. Los de NEGOCIO se quedan
# hasta que el Scan siguiente reescriba hoy_scan.json (no caducan por reloj).
SCAN_TECNICO_HORAS = 3
_RE_SCAN_SYS = _re.compile(r"(pipeline|\bmac\b|ra[ií]l|\bjobs?\b|jobs/|etapa|componente|dives|\bbuild\b|timebox|token|HTTP \d{3})", _re.I)
_RE_SCAN_ERR = _re.compile(r"(error|fall|sin procesar|bloquead|\b40[13]\b|no encuentr|no autoriz|caduc|ca[ií]d|parad|apagad|suspendid|degradad|no corre|no ha corrido|no han corrido|sin correr|sin completar)", _re.I)
# 10/12/2026 (Medico): "El rail del Mac lleva sin completar una pasada" (Scan 10/12 12:55, Mac
# apagado por el viaje) no casaba y siguio en Hoy con el rail ya en marcha.


def _caducar_tecnicos_scan(hoy_scan, ahora=None):
    if not hoy_scan or not hoy_scan.get("urgente"):
        return hoy_scan
    try:
        act = datetime.datetime.fromisoformat(str(hoy_scan.get("actualizado")))
        if act.tzinfo:
            act = act.astimezone().replace(tzinfo=None)
        horas = ((ahora or datetime.datetime.now()) - act).total_seconds() / 3600
    except Exception:
        return hoy_scan
    # 27/10/2026 (Medico): los urgentes de NEGOCIO siguen hasta el Scan siguiente (17/10), pero si
    # son de otro dia van etiquetados como los del Brief (L38): el Scan del lunes 17:08 decia
    # "Conflicto de agenda ahora: ..." y a las 02:12 del martes se pintaba igual, sin fecha.
    _ahora = ahora or datetime.datetime.now()
    if act.date() < _ahora.date():
        _etq = "[Scan del %s, sin confirmar hoy] " % act.strftime("%d/%m %H:%M")
        hoy_scan = dict(hoy_scan)
        hoy_scan["urgente"] = [u if _RE_ETQ_DIA.match(str(u)) else _etq + str(u) for u in hoy_scan["urgente"]]
    if horas <= SCAN_TECNICO_HORAS:
        return hoy_scan
    tec = [u for u in hoy_scan["urgente"] if _RE_SCAN_SYS.search(str(u)) and _RE_SCAN_ERR.search(str(u))]
    if not tec:
        return hoy_scan
    for u in tec:
        log("tablero: aviso tecnico del Scan caducado (%.1f h; lo vigila diagnostico.py): %s" % (horas, str(u)[:110]))
    out = dict(hoy_scan)
    out["urgente"] = [u for u in hoy_scan["urgente"] if u not in tec]
    return out


def write_board(force=False):
    """Regenera el Tablero SOLO si el estado cambió y nadie lo edita ahora."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        return
    st = _load_state()
    # LEER ANTES DE SOBRESCRIBIR: cierres por X del Tablero (siempre, aunque no regeneremos)
    try:
        with open(MASTER) as _f0:
            _m0 = json.load(_f0)
    except Exception:
        _m0 = {"tasks": []}
    _tbid0 = {t.get("id"): t for t in _m0.get("tasks", [])}
    _pend_cierre, _n_cierres = _capturar_cierres_tablero(_tbid0, st)
    _avisos_desc, _n_desc, _n_dec = _capturar_acciones_hoy(st, _tbid0)
    try:
        _capturar_whatsapp_desestimadas()
    except Exception as _e:
        log("tablero: desestimar WhatsApp fallo (%s)" % _e)
    _n_cola = _capturar_acciones_cola(_tbid0)
    _n_auto = _autocierre_evidencia(_tbid0, st)
    try:
        _n_auto += _frist_cos(_tbid0, st)
    except Exception as _e:
        log("tablero: frist del CoS fallo (%s)" % _e)
    _save_state(st)  # persistir dedup/descartes aunque salgamos temprano
    if _n_cierres or _n_desc or _n_dec or _n_cola or _n_auto:
        force = True
    mh = _master_hash()
    board_exists = os.path.exists(BOARD)
    # ¿alguien editó el Tablero hace poco? → no tocar (evita pisar edición en curso)
    if board_exists:
        edad = time.time() - os.path.getmtime(BOARD)
        if edad < IDLE_SECONDS and not force:
            log(f"tablero write: fichero editado hace {int(edad)}s — se pospone para no pisar edición"); return
    # regenerar si: cambió el estado, no existe, cambió algún hoy_*.json, o el
    # tablero tiene > 20 min (para refrescar "Última actualización" y el tab Hoy).
    HOY_SCAN = os.path.join(AICOS_ROOT, "00_Global", "hoy_scan.json")
    HOY_BRIEF = os.path.join(AICOS_ROOT, "00_Global", "hoy_brief.json")
    _consolidar_hoy("hoy_scan"); _consolidar_hoy("hoy_brief")
    def _mt(f): 
        try: return os.path.getmtime(f)
        except OSError: return 0
    hoy_nuevo = board_exists and max(_mt(HOY_SCAN), _mt(HOY_BRIEF)) > os.path.getmtime(BOARD)
    board_viejo = board_exists and (time.time() - os.path.getmtime(BOARD)) > 1200
    if board_exists and st.get("master_hash") == mh and not force and not hoy_nuevo and not board_viejo:
        return
    # La entrada (marcas/comentarios) ya no vive en el Tablero: está en la hoja
    # "Entrada_CoS" (Drive > AI-CoS > 00_Global), que lee el Scan horario.
    with open(MASTER) as f: master = json.load(f)
    tasks = master.get("tasks", [])
    # índice ligero: el Scan valida IDs con esto en vez de leer los 132 KB del master
    try:
        idx = []
        for t in tasks:
            _e = {"id": t.get("id"), "ws": t.get("ws"), "estado": t.get("estado"),
                  "prioridad": t.get("prioridad"), "score": t.get("score"),
                  "deadline": t.get("deadline")}
            # COS-20261014-S10: campos solo cuando aplican (el indice se lee en cada
            # pasada del Executor). accion_benjamin -> fuera de P2. entregable_clave ->
            # anti-repeticion por identidad del entregable, no solo por fecha.
            if t.get("estado") not in ("done", "cancelled"):
                if es_accion_de_benjamin(t):
                    _e["accion_benjamin"] = True
                _ck = clave_entregable(t.get("entregable"))
                if _ck:
                    _e["entregable_clave"] = _ck
            idx.append(_e)
        tmpi = os.path.join(AICOS_ROOT, "00_Global", "master_index.json") + ".tmp"
        with open(tmpi, "w") as f:
            json.dump({"generado": datetime.datetime.now().isoformat(timespec="seconds"),
                       "n": len(idx), "tasks": idx}, f, ensure_ascii=False)
        os.replace(tmpi, os.path.join(AICOS_ROOT, "00_Global", "master_index.json"))
    except Exception as e:
        log(f"tablero: no se pudo escribir master_index ({e})")
    # S4 (14/10/2026): foto de las ABIERTAS con cuerpo, < 100 KB, para las sesiones en la
    # nube que leen mal master_todo.json por el conector Drive. Misma etapa que el indice.
    try:
        import master_abiertas
        _ra = master_abiertas.escribir(tasks, os.path.join(AICOS_ROOT, "00_Global", "master_abiertas.json"))
        if _ra.get("fichas"):
            log("tablero: master_abiertas %d B, %d completas, %d en ficha" % (_ra["bytes"], _ra["completas"], _ra["fichas"]))
    except Exception as e:
        log(f"tablero: no se pudo escribir master_abiertas ({e})")
    def _hoy(f):
        try:
            with open(f) as fh: return json.load(fh)
        except Exception: return None
    hoy_scan = _hoy(HOY_SCAN); hoy_brief = _hoy(HOY_BRIEF)
    hoy_scan = _caducar_tecnicos_scan(hoy_scan)
    # Caducidad del Brief (L38). El Brief de las 17:00 escribe el plan del dia
    # SIGUIENTE ("para"): es valido ese dia y solo ese. Sin caducidad, un brief
    # de anteayer se seguia pintando en la pestana Hoy como si fuera de hoy.
    # No lo tiramos entero: el resumen/timeboxing caducan, pero los avisos
    # urgentes se conservan etiquetados para no perder algo real por silencio.
    if hoy_brief:
        _para = str(hoy_brief.get("para") or "")[:10]
        _hoyd = datetime.date.today().isoformat()
        if _para and _para < _hoyd:
            log("tablero: hoy_brief caducado (para=%s, hoy=%s) — solo urgentes, etiquetados" % (_para, _hoyd))
            hoy_brief = {"actualizado": hoy_brief.get("actualizado"), "para": _para,
                         "caducado": True, "resumen": [], "timeboxing": [],
                         "urgente": ["[Brief del %s, sin confirmar hoy] %s" % (_para[5:], u)
                                     for u in (hoy_brief.get("urgente") or [])]}
            # 29/09/2026: Evening Brief apagado. Sin brief nuevo, estos avisos se
            # quedarian para siempre. Tras 3 dias se retiran (el Scan ya los ha visto).
            try:
                if (datetime.date.today() - datetime.date.fromisoformat(_para)).days > 3:
                    log("tablero: hoy_brief de %s retirado (>3 dias, Brief apagado)" % _para)
                    hoy_brief = None
            except Exception:
                pass
    # 29/09/2026: las archivadas (p.ej. fichas de cliente de ClickUp a las que se
    # retiro el enlace el 21/09) seguian saliendo como VENCIDAS en "Pendiente de ti".
    # 09/11/2026: tambien fuera las cancelled (16 seguian contando como abiertas).
    _vivas = sorted([t for t in tasks if t.get("estado") not in ("done", "cancelled") and t.get("id") not in _pend_cierre
                     and str(t.get("archivado")).lower() != "true"
                     and not es_tarjeta_coleccion(t)], key=lambda t: -(t.get("score") or 0))
    # Cola: lo que lleva DIAS_COLA sin moverse sale del Tablero. No se cierra:
    # baja a una hoja aparte del mismo Excel para revisarlo en bloque.
    _hoy_d = datetime.date.today()
    # 29/09/2026: un entregable en review que no has tocado en DIAS_COLA_REVIEW
    # dias baja a la Cola antes que el resto. 56 de 115 abiertas estaban en review.
    en_cola = [t for t in _vivas if _dias_parada(t, _hoy_d) >= DIAS_COLA
               or (t.get("estado") == "review" and _dias_parada(t, _hoy_d) >= DIAS_COLA_REVIEW)]
    _cola_ids = {t.get("id") for t in en_cola}
    abiertas = [t for t in _vivas if t.get("id") not in _cola_ids]
    hechas = [t for t in tasks if t.get("estado") == "done"]
    # 09/11/2026 (Benjamin): "133 abiertas" mezclaba lo suyo con lo que espera a
    # terceros o esta aparcado. Se cuenta y se ordena por separado; nada se cierra.
    _tuyas_tab = [t for t in abiertas if t.get("estado") not in ESTADOS_AJENOS]
    _ajenas_tab = [t for t in abiertas if t.get("estado") in ESTADOS_AJENOS]
    _n_tuyas = sum(1 for t in _vivas if t.get("estado") not in ESTADOS_AJENOS)
    _n_tuyas_cola = sum(1 for t in en_cola if t.get("estado") not in ESTADOS_AJENOS)
    _n_review = sum(1 for t in _vivas if t.get("estado") == "review")
    _n_espera = sum(1 for t in _vivas if t.get("estado") == "waiting")
    _n_aparc = sum(1 for t in _vivas if t.get("estado") in ("postponed", "later"))
    wb = Workbook(); ws = wb.active; ws.title = "Tareas"
    headers = ["ID", "WS", "Prio", "Score",
               "Tarea", "Siguiente acción", "Documento a revisar", "Deadline", "Estado", "Comentario", "Cerrar (X)"]
    widths = [16, 8, 8, 6, 42, 48, 34, 11, 10, 40, 10]
    hf = Font(name="Arial", bold=True, color="FFFFFF", size=10)
    fill = PatternFill("solid", fgColor="1A1A2E")
    body = Font(name="Arial", size=10)
    wrap = Alignment(wrap_text=True, vertical="top")
    link = Font(name="Arial", size=10, color="0563C1", underline="single")
    ahora = datetime.datetime.now()
    ws.cell(row=1, column=1, value="Última actualización del CoS: %s" % ahora.strftime("%d/%m/%Y %H:%M"))
    ws.cell(row=1, column=1).font = Font(name="Arial", bold=True, size=11, color="1A1A2E")
    for c, (h, w) in enumerate(zip(headers, widths), 1):
        cell = ws.cell(row=2, column=c, value=h); cell.font = hf; cell.fill = fill
        ws.column_dimensions[get_column_letter(c)].width = w
    r = 3
    def _com(t):
        """Comentario de Benjamin + veredicto del raíl sobre si ya fue atendido
        (comentario_estado.py, L37). Van juntos a proposito: leer la queja sin
        saber si ya se resolvio es exactamente el error del Brief del 01/09."""
        base = t.get("comentario_benjamin") or ""
        est = t.get("comentario_estado") or ""
        if base and est.startswith(("ATENDIDO", "PENDIENTE")):
            return "%s\n→ %s" % (base, est.split(".")[0] + ".")
        return base
    for t in _tuyas_tab + [None] + _ajenas_tab:
        if t is None:
            if _ajenas_tab:
                sc = ws.cell(row=r, column=5, value="▼ ESPERANDO A OTROS O APARCADAS (%d) · no cuentan como tuyas" % len(_ajenas_tab))
                sc.font = Font(name="Arial", bold=True, size=10, color="666666")
                for c in range(1, 12):
                    ws.cell(row=r, column=c).fill = PatternFill("solid", fgColor="E8E8E8")
                r += 1
            continue
        enlace = t.get("enlace") or ""
        vals = [t.get("id"), t.get("ws"), t.get("prioridad"), t.get("score"),
                t.get("titulo"), t.get("siguiente_accion"), "", t.get("deadline") or "", t.get("estado"),
                _com(t), ""]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(row=r, column=c, value=v); cell.font = body
            if c in (5, 6, 10): cell.alignment = wrap
        ec = ws.cell(row=r, column=7)
        if enlace:
            if str(enlace).startswith("http"):
                ec.value = "Abrir documento"; ec.hyperlink = enlace; ec.font = link
            else:
                ec.value = enlace; ec.font = body; ec.alignment = wrap
        r += 1
    # cabecera 'Cerrar (X)' (col 11) resaltada: es una CELDA DE ENTRADA (pon X para cerrar)
    hx = ws.cell(row=2, column=11); hx.fill = PatternFill("solid", fgColor="C9A227")
    ws.freeze_panes = "A3"; ws.auto_filter.ref = f"A2:K{max(r-1,2)}"

    # ===== Hoja COLA (aparcadero, no papelera) =====
    # Todo lo que lleva DIAS_COLA sin moverse sale del Tablero y baja aqui. No se
    # cierra nada solo: Benjamin revisa en bloque y decide con la columna A.
    colaws = wb.create_sheet("Cola")
    col_h = ["Acción", "ID", "WS", "Días", "Tarea", "Siguiente acción", "Documento", "Estado", "Comentario"]
    col_w = [9, 16, 8, 7, 46, 50, 32, 10, 40]
    colaws.cell(row=1, column=1,
        value="COLA — %d tareas sin movimiento desde hace %d días o más · A: X = cerrar · OK = devolver al Tablero"
              % (len(en_cola), DIAS_COLA)).font = Font(name="Arial", bold=True, size=11, color="1A1A2E")
    for c, (h, w) in enumerate(zip(col_h, col_w), 1):
        cc = colaws.cell(row=2, column=c, value=h); cc.font = hf; cc.fill = fill
        colaws.column_dimensions[get_column_letter(c)].width = w
    colaws.cell(row=2, column=1).fill = PatternFill("solid", fgColor="C9A227")
    cr = 3
    for t in sorted(en_cola, key=lambda x: -_dias_parada(x, _hoy_d)):
        ac = colaws.cell(row=cr, column=1, value="")
        ac.fill = PatternFill("solid", fgColor="F6EFD0")
        ac.alignment = Alignment(horizontal="center", vertical="top")
        for c, v in enumerate([t.get("id"), t.get("ws"), _dias_parada(t, _hoy_d),
                               t.get("titulo"), t.get("siguiente_accion"), "",
                               t.get("estado"), _com(t)], 2):
            cc = colaws.cell(row=cr, column=c, value=v); cc.font = body; cc.alignment = wrap
        enl = t.get("enlace") or ""
        dc = colaws.cell(row=cr, column=7)
        if enl:
            if str(enl).startswith("http"):
                dc.value = "Abrir documento"; dc.hyperlink = enl; dc.font = link
            else:
                dc.value = enl; dc.font = body
        cr += 1
    colaws.freeze_panes = "A3"
    if cr > 3:
        colaws.auto_filter.ref = "A2:I%d" % (cr - 1)

    # ===== Tab HOY (mecánico + interpretativo) =====
    hoyws = wb.create_sheet("Hoy")
    hoyws.column_dimensions["A"].width = 3
    hoyws.column_dimensions["B"].width = 118
    hoyws.column_dimensions["C"].width = 11
    hoy_r = [1]
    H1 = Font(name="Arial", bold=True, size=14, color="1A1A2E")
    H2 = Font(name="Arial", bold=True, size=11, color="1A1A2E")
    red = Font(name="Arial", bold=True, size=11, color="B00020")
    def _line(txt, font=None, bullet=False, accion=None):
        c = hoyws.cell(row=hoy_r[0], column=2, value=(("•  " if bullet else "") + str(txt)))
        c.font = font or body; c.alignment = wrap
        # CELDA DE ENTRADA en TODAS las lineas con bullet, no solo en los avisos
        # (antes solo el bloque rojo tenia celda; la X en el resto no hacia nada).
        if accion is None: accion = bullet
        if accion:
            xc = hoyws.cell(row=hoy_r[0], column=3, value="")
            xc.fill = PatternFill("solid", fgColor="F6EFD0")
            xc.alignment = Alignment(horizontal="center", vertical="top")
        hoy_r[0]+=1
    def _sec(txt, font=H2):
        hoy_r[0]+=1; _line(txt, font)
    _line("HOY — %s" % ahora.strftime("%A %d/%m/%Y %H:%M"), H1)
    # 13/12/2026 (Benjamin): tres cifras con nombre parecido no cuadraban. «Pendiente de ti»
    # es solo la seccion ⏲ (review, vencidas, vencen hoy); aqui va el total, con su reparto.
    _line("Tuyas abiertas: %d (%d en el Tablero, %d en la hoja Cola · %d en review) · Esperando a otros: %d · Aparcadas: %d"
          % (_n_tuyas, _n_tuyas - _n_tuyas_cola, _n_tuyas_cola, _n_review, _n_espera, _n_aparc), Font(name="Arial", bold=True, size=10, color="1A1A2E"))
    _line("Columna C · X = cerrar o descartar  ·  OK = apruebo, hazlo  ·  NO = rechazo, no me lo vuelvas a proponer",
          Font(name="Arial", size=9, italic=True, color="8A6D00"))
    _line("En «Pendiente de ti» la X CIERRA la tarea. En el resto, solo quita la linea.",
          Font(name="Arial", size=9, italic=True, color="8A6D00"))
    _hc = hoyws.cell(row=hoy_r[0]-2, column=3, value="Acción")
    _hc.font = Font(name="Arial", size=9, bold=True, color="8A6D00")
    _hc.fill = PatternFill("solid", fgColor="C9A227")
    hoy_r[0]+=1

    hoyd = ahora.date().isoformat()
    review = [t for t in abiertas if t.get("estado")=="review"]
    vencidas = [t for t in _tuyas_tab if (t.get("deadline") or "") and str(t.get("deadline"))<hoyd]
    hoy_dl = [t for t in _tuyas_tab if str(t.get("deadline") or "")==hoyd]
    _venc_ajenas = [t for t in _ajenas_tab if (t.get("deadline") or "") and str(t.get("deadline"))<=hoyd]
    # 0) SALUD del sistema (watchdog mecánico) — lo ROJO sube a "Requieren tu revisión"
    salud = _salud()
    # 29/09/2026: los fallos de etapa del pipeline pasan por diagnostico.py, que
    # devuelve QUE HACER (y escribe REPARAR.md con comandos y texto para un chat).
    # El resto de filas rojas del watchdog se quedan como estaban, salvo la de
    # "Pipeline" y la de "Cola de jobs", que el diagnostico ya explica.
    try:
        import diagnostico
        _diag = diagnostico.run()
    except Exception as _e:
        log("tablero: diagnostico fallo (%s)" % _e)
        _diag = None
    if _diag is None:
        sys_fail = ["Sistema · %s: %s" % (c, det) for (c, niv, det) in salud if niv == "fail"]
    else:
        sys_fail = list(_diag) + ["Sistema · %s: %s" % (c, det) for (c, niv, det) in salud
                                  if niv == "fail" and not (_diag and c in ("Pipeline", "Cola de jobs"))]
    # 1) interpretativo: lo urgente que marcó el Scan / Brief.
    #    Brief ANTES que Scan: en colisión gana la versión más rica. Luego dedup y quita descartados.
    urg_raw = list(sys_fail)
    # 29/09/2026: el Evening Brief se apaga. El aviso de timebox.py ("tarea con
    # vencimiento <= 2 dias sin hueco en el calendario") solo llegaba via Brief;
    # ahora lo pinta el Tablero directamente, sin modelo de por medio.
    try:
        _tba = json.load(open(os.path.join(AICOS_ROOT, "00_Global", "timebox_aviso.json"), encoding="utf-8"))
        if str(_tba.get("dia") or "")[:10] >= hoyd:
            # 15/10/2026: timebox_aviso.json se escribe por la tarde y no se reescribe al cerrar
            # una tarea; sin este filtro una tarea ya cerrada seguia en "Requieren tu revision".
            _tba_cerradas = {t.get("id") for t in tasks if t.get("estado") in ("done", "cancelled")} | set(_pend_cierre)
            for _t in (_tba.get("tareas") or []):
                if _t.get("id") in _tba_cerradas:
                    continue
                urg_raw.append("⏳ Sin hueco en el calendario el %s para %s — %s (vence %s)" % (
                    str(_tba.get("dia"))[:10], _t.get("id"), (_t.get("titulo") or "")[:70], _t.get("deadline")))
    except Exception:
        pass
    # 02/12/2026 (D7, riesgo "se agota el credito"): aviso en Hoy desde el primer peldano
    # de la escalera del juez (50 % del tope mensual). Sin aviso por debajo.
    try:
        import llm as _llm
        _cfg, _con, _juez = _llm._abrir()
        try:
            _ej = _juez.estado(_con, _cfg)
        finally:
            try: _con.close()
            except Exception: pass
        _niv = _ej.get("nivel")
        if _niv:
            _que = {"aviso": "todo sigue igual",
                    "filtro_estricto": "como mucho 40 juicios al día",
                    "haiku": "ClickUp se juzga con Haiku",
                    "programado": "el juez está parado y vuelve el Scan de las 12:53 hasta el día 1"}.get(_niv, _niv)
            urg_raw.append("💳 Juez por API: %.2f $ de %.0f $ este mes (%d %%): %s" % (
                _ej.get("gastado_usd") or 0, _ej.get("tope_usd") or 0,
                round(100 * (_ej.get("fraccion") or 0)), _que))
    except Exception as _e:
        log("tablero: estado del juez no leido (%s)" % _e)
    for src in (hoy_brief, hoy_scan):
        if src: urg_raw += (src.get("urgente") or [])
    urg = _dedup_avisos(urg_raw)
    urg = [u for u in urg if _clave_aviso(u) not in _avisos_desc]
    urg = [_sanear_decision(u) for u in urg]
    # Filtro de avisos desmentidos por el raíl (02/09, L37). Un aviso del
    # Scan/Brief que reclama algo sobre una tarea cuyo `comentario_estado` dice
    # ATENDIDO parte de una premisa falsa: consta trabajo posterior al ultimo
    # comentario de Benjamin. Caso real: el Brief del 01/09 19:12 pedia el OK de
    # EPH-20260814-3 cuatro horas despues de que el Executor rehiciera el
    # trabajo. La tarea NO desaparece del Tablero: sigue en "Pendiente de ti"
    # con su estado real (review). Lo que se cae es la reclamacion inventada.
    # Un aviso interpretativo que afirma que el raíl no corre es una afirmacion
    # sobre la que _salud() es la autoridad: lo sabe de forma mecanica y ahora.
    # El Brief del viernes 04/09 escribio "el raíl del Mac no corre desde las
    # 13:52" y, como su campo `para` era el lunes, seguia pintandose el lunes con
    # el Mac ya encendido. Un hecho de maquina caduca en minutos, no en dias:
    # si el watchdog dice que el pipeline esta OK, el aviso esta desmentido.
    # 29/09/2026: el Scan repetia con otras palabras el error de etapa que ya
    # pinta el raíl ("⚠ Pipeline dives: 1 job sin procesar..."). La autoridad sobre
    # errores de maquina es diagnostico.py: los avisos interpretativos sobre fallos
    # tecnicos se caen.
    if _diag is not None:
        _re_sys = _re.compile(r"(pipeline|\bjobs?\b|jobs/|etapa|componente|ra[ií]l|dives|\bbuild\b|timebox|token|HTTP \d{3})", _re.I)
        _re_err = _re.compile(r"(error|fall|sin procesar|bloquead|\b40[13]\b|no encuentr|no autoriz|caduc)", _re.I)
        _fuera_s = [u for u in urg if not str(u).startswith("🔧") and _re_sys.search(str(u)) and _re_err.search(str(u))]
        urg = [u for u in urg if u not in _fuera_s]
        for _u in _fuera_s:
            log("tablero: aviso tecnico del Scan/Brief descartado (lo explica REPARAR.md): %s" % str(_u)[:110])
    _pipe_ok = any(c == "Pipeline" and niv == "ok" for (c, niv, _d) in salud)
    # 17/10/2026 (Medico): el Scan del viernes 17:00 escribio "el pipeline del Mac no ha corrido"
    # y, como el Scan no corre en fin de semana, el aviso se pintaba con el Mac ya en marcha.
    if _pipe_ok:
        _re_caido = _re.compile(
            r"(pipeline|ra[ií]l|mac)\b.{0,60}?"
            r"(degradad|no corre|no ha corrido|no han corrido|sin correr|no est[aá] corriendo|caid|ca[ií]d|apagad|suspendid|parad)",
            _re.I | _re.S)
        _fuera_p = [u for u in urg if _re_caido.search(str(u))]
        urg = [u for u in urg if not _re_caido.search(str(u))]
        for _u in _fuera_p:
            log("tablero: aviso descartado (el watchdog dice que el pipeline corre): %s" % str(_u)[:110])
    _atendidas = {t.get("id") for t in tasks
                  if str(t.get("comentario_estado") or "").startswith("ATENDIDO")}
    if _atendidas:
        _re_id = _re.compile(r"\b([A-Z]{2,5}-\d{8}-[A-Za-z0-9]+)\b")
        _antes = len(urg)
        _fuera = [u for u in urg if _atendidas & set(_re_id.findall(str(u)))]
        urg = [u for u in urg if not (_atendidas & set(_re_id.findall(str(u))))]
        for _u in _fuera:
            log("tablero: aviso descartado (tarea ya atendida tras el comentario): %s" % str(_u)[:110])
    if urg:
        _sec("🔴 Requieren tu revisión")
        # 30/09/2026: cada linea 🔧 lleva enlace en la columna D: el de la accion
        # (p.ej. «Habilitar» la API) o, si no hay, REPARAR.md.
        _urls_diag = {str(x): getattr(x, "url", None) for x in (_diag or [])}
        _rep = _url_fichero(os.path.join(AICOS_ROOT, "3_Sistema", "REPARAR.md"))
        for u in urg[:12]:
            _r = hoy_r[0]
            _line(u, red, bullet=True)
            if str(u).startswith("🔧"):
                _u = _urls_diag.get(str(u)) or _rep
                if _u:
                    _lc = hoyws.cell(row=_r, column=4, value="Arreglar" if _urls_diag.get(str(u)) else "Abrir REPARAR.md")
                    _lc.hyperlink = _u; _lc.font = link
    # 2) mecánico: en review / vencidas / vencen hoy
    if review or vencidas or hoy_dl:
        # 13/12/2026 (Benjamin, opción A): la cabecera lleva el total y el reparto por
        # empresa, para que se vea lo de NEX/CONT aunque la lista corte en cinco.
        _pend = {}
        for _t in list(review) + list(vencidas) + list(hoy_dl):
            _pend[_t.get("id")] = _t
        _por_ws = {}
        for _t in _pend.values():
            _w = (_t.get("ws") or "?")
            _por_ws[_w] = _por_ws.get(_w, 0) + 1
        _orden = ["EPH", "WM", "NEX", "COS"]
        _ws_txt = " · ".join("%s %d" % (w, _por_ws[w]) for w in _orden + sorted(k for k in _por_ws if k not in _orden) if _por_ws.get(w))
        _sec("⏲ Pendiente de ti · %d (%s)" % (len(_pend), _ws_txt))
        _env_ev = _enviados()
        def _ev(t):
            """Indicio de que ya esta hecha. NO cierra: invita a cerrarla con la X."""
            niv, txt = _evidencia_envio(t, _env_ev)
            return ("   ·  ¿HECHA? %s" % txt) if (niv == "indicio" and MOSTRAR_INDICIOS) else ""
        # 09/11/2026 (Benjamin): primero lo que es, la ID solo al final como referencia.
        for t in vencidas[:8]: _line("VENCIDA %s · %s%s  (%s)" % (t.get("deadline"), (t.get("titulo") or "")[:90], _ev(t), t.get("id")), red, bullet=True)
        if _venc_ajenas:
            _line("%d esperando a otros o aparcadas con fecha pasada · bloque gris de la hoja Tareas" % len(_venc_ajenas), Font(name="Arial", size=9, italic=True, color="666666"))
        for t in hoy_dl[:8]: _line("VENCE HOY · %s%s  (%s)" % ((t.get("titulo") or "")[:90], _ev(t), t.get("id")), body, bullet=True)
        _rv = sorted(review, key=lambda t: -(t.get("score") or 0))
        for t in _rv[:REVIEW_EN_HOY]: _line("En review · %s → %s%s  (%s)" % ((t.get("titulo") or "")[:60], _RE_ACCION_BENJAMIN.sub("", str(t.get("siguiente_accion") or ""), count=1).strip()[:80], _ev(t), t.get("id")), body, bullet=True)
        if len(_rv) > REVIEW_EN_HOY:
            _line("…y %d más en review (hoja Tareas). Lo que lleva >%d días sin tocar ya está en la hoja Cola." % (len(_rv) - REVIEW_EN_HOY, DIAS_COLA_REVIEW), body, bullet=True)
    # 2-bis) 👤 TE TOCA A TI (COS-20261014-S10): next/in_progress con siguiente_accion
    #     "Benjamin: ...". Antes solo salian en "Top accionable" mezcladas con lo del
    #     Executor, que no puede hacerlas (P2 las excluye). Estado intacto; la X solo
    #     quita la linea; OK/NO llegan a la tarea como cualquier decision de Hoy.
    try:
        _ya = {t.get("id") for t in vencidas[:8]} | {t.get("id") for t in hoy_dl[:8]}
        _tuyas = [t for t in abiertas if t.get("estado") in ("next", "in_progress")
                  and (es_accion_de_benjamin(t) or t.get("needs_impl")) and t.get("id") not in _ya]
        _tuyas = [t for t in _tuyas if _clave_aviso(t.get("id")) not in _avisos_desc]
        _tuyas.sort(key=lambda t: (str(t.get("deadline") or "9999"), -(t.get("score") or 0)))
        if _tuyas:
            _sec("👤 Te toca a ti (o a un chat con /siguiente-tarea-cos) — X quita la línea, no cierra")
            for t in _tuyas[:TUYAS_EN_HOY]:
                _sa = _RE_ACCION_BENJAMIN.sub("", str(t.get("siguiente_accion") or ""), count=1).strip()
                _dl = (" · vence %s" % t.get("deadline")) if t.get("deadline") else ""
                _line("%s → %s%s  (%s)" % ((t.get("titulo") or "")[:60], _sa[:85], _dl, t.get("id")), body, bullet=True)
            if len(_tuyas) > TUYAS_EN_HOY:
                _line("…y %d más en la hoja Tareas." % (len(_tuyas) - TUYAS_EN_HOY), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion te-toca-a-ti fallo (%s)" % _e)
    # 2-ter) ❓ PREGUNTAS SIN CONTESTAR (COS-20261014-S11): ultimo mensaje del hilo es
    #     de un tercero, pregunta directa, sin enviado posterior, > 5 dias. Lo decide
    #     mail_digest (determinista). Tope PREGUNTAS_EN_HOY, mas antiguas primero.
    try:
        _pq = [p for p in _preguntas_sin_respuesta()
               if ("hilo:%s" % p.get("thread_id")) not in _avisos_desc]
        if _pq:
            _sec("❓ Preguntas de terceros sin contestar (>5 días) — X quita la línea")
            for p in _pq[:PREGUNTAS_EN_HOY]:
                _r = hoy_r[0]
                _de = _re.sub(r"\s*<[^>]*>", "", str(p.get("de") or "")).strip('" ') or str(p.get("de") or "")
                # el thread_id va en la linea: es la clave estable de la X (los dias cambian)
                _line("%dd · %s · %s — %s · «%s» · hilo %s" % (int(p.get("dias") or 0), p.get("ws"), _de[:30],
                      str(p.get("asunto") or "")[:55], str(p.get("pregunta") or "")[:90], p.get("thread_id")),
                      body, bullet=True)
                _u = "https://mail.google.com/mail/u/?authuser=%s#all/%s" % (p.get("cuenta"), p.get("thread_id"))
                _lc = hoyws.cell(row=_r, column=4, value="Abrir hilo"); _lc.hyperlink = _u; _lc.font = link
            if len(_pq) > PREGUNTAS_EN_HOY:
                _line("…y %d más en los digests (preguntas_sin_respuesta)." % (len(_pq) - PREGUNTAS_EN_HOY), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion preguntas fallo (%s)" % _e)
    # 2-quater) ⌛ BORRADORES CON HUECOS PASADOS (29/12/2026, L91): el correo ofrece dias
    #     que ya no existen. Solo avisa; el borrador no se toca.
    try:
        import borradores_cos as _bc
        from config import load_config as _lcfg
        _cad = [b for b in _bc.caducados() if ("borr:%s" % b.get("thread_id")) not in _avisos_desc]
        if _cad:
            _sec("⌛ Borradores con fechas ya pasadas: cámbialas antes de enviar · X quita la línea")
            _ctas = _lcfg().get("mail_accounts", {})
            for b in _cad[:8]:
                _r = hoy_r[0]
                _pa = b.get("para"); _pa = ", ".join(_pa) if isinstance(_pa, list) else str(_pa or "")
                _q = ("no queda ningún hueco (el último, %s)" % b["ultimo"].strftime("%d/%m %H:%M")) if not b["vivos"] else (
                     "%d de %d huecos pasados" % (b["pasados"], b["pasados"] + b["vivos"]))
                _line("%s · %s · «%s» · %s · hilo %s" % (str(b.get("cuenta") or "").upper(), _pa[:40],
                      str(b.get("asunto") or "")[:55], _q, b.get("thread_id")), body, bullet=True)
                _u = "https://mail.google.com/mail/u/?authuser=%s#all/%s" % (
                    (_ctas.get(b.get("cuenta")) or {}).get("email", ""), b.get("thread_id"))
                _lc = hoyws.cell(row=_r, column=4, value="Abrir hilo"); _lc.hyperlink = _u; _lc.font = link
            if len(_cad) > 8:
                _line("…y %d más." % (len(_cad) - 8), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion borradores caducados fallo (%s)" % _e)
    # 2a) 🧹 POSIBLEMENTE OBSOLETAS (02/10/2026, decision de Benjamin): la Weekly Review
    #     juzga las candidatas de obsoletas.py. Las claramente superadas las cierra ella
    #     por delta; las dudosas las deja en 00_Global/YYYYMMDD_obsoletas_veredicto.json
    #     y salen aqui. La X cierra la tarea (igual que en «Pendiente de ti»); NO la deja abierta.
    try:
        import glob as _glob
        tasks_by_id = {t.get("id"): t for t in tasks}
        _vs = sorted(_glob.glob(os.path.join(AICOS_ROOT, "00_Global", "2026*_obsoletas_veredicto*.json")))
        _dud, _cer = [], []
        _lim = datetime.date.today() - datetime.timedelta(days=7)
        for _f in _vs:
            try:
                _fd = datetime.date(int(os.path.basename(_f)[:4]), int(os.path.basename(_f)[4:6]), int(os.path.basename(_f)[6:8]))
                _v = json.load(open(_f))
            except Exception:
                continue
            # 13/10/2026: hay veredicto diario (Executor 22:00) ademas del semanal ->
            # dudosas = union de los ultimos 7 dias, sin repetir id.
            if _f == _vs[-1] or _fd >= _lim:
                _ids = {x.get("id") for x in _dud}
                _dud = [x for x in _dud] + [x for x in (_v.get("dudosas") or []) if x.get("id") not in _ids]
                _dud = [x for x in _dud if (tasks_by_id.get(x.get("id")) or {}).get("estado") not in (None, "done", "cancelled")]
            if _fd >= _lim:
                _cer += [x.get("id") for x in (_v.get("cerradas") or []) if x.get("id")]
        if _dud or _cer:
            _sec("🧹 ¿Obsoletas? (la X cierra · NO la deja abierta)")
            for x in _dud[:10]:
                _tk = tasks_by_id.get(x["id"]) or {}
                _line("%s · %s  (%s)" % ((_tk.get("titulo") or "")[:70], str(x.get("motivo") or "")[:110], x["id"]), body, bullet=True)
            if _cer:
                _line("Cerradas por el CoS esta semana (superadas, con prueba en la tarea): %s" % ", ".join(_cer[:20]), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion obsoletas fallo (%s)" % _e)
    # 2a-quinquies) ❓ EMPRESA SIN CONFIRMAR (11/12/2026, D6): tareas cuyo origen no dice la
    #     empresa (grabacion propia, nota de voz). No reciben tarjeta de ClickUp hasta que
    #     Benjamin confirma en el chat ("confirma X en EPH": update ws + ws_sin_confirmar false).
    try:
        _sc = [t for t in abiertas if t.get("ws_sin_confirmar")]
        if _sc:
            _sec("🏷 Empresa sin confirmar · en Acción: OK = la propuesta, o escribe EPH, WM o NEX")
            for t in _sc[:8]:
                _line("%s · propuesta %s (%s)" % ((t.get("titulo") or "")[:90], t.get("ws"), t.get("id")), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion sin confirmar fallo (%s)" % _e)
    # 2a-quater) 🎙 REUNIONES: PREGUNTAS (11/12/2026, D7): dudas que deja reuniones_juez al
    #     leer una transcripcion (compromiso de un tercero, workspace dudoso, cierre sin
    #     prueba). Ultimos 7 dias. Se contestan en el chat o con un comentario en la tarea.
    try:
        _dj = json.load(open(os.path.join(AICOS_ROOT, "00_Global", "reuniones_dudas.json")))
        _lim7 = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
        _dd = [x for x in (_dj.get("dudas") or []) if x.get("fecha", "") >= _lim7]
        if _dd:
            _sec("🎙 Reuniones: preguntas del CoS")
            for x in _dd[-8:]:
                _line("%s · %s" % (str(x.get("texto") or "")[:150], str(x.get("fichero") or "")[:45]), body, bullet=True)
    except FileNotFoundError:
        pass
    except Exception as _e:
        log("tablero: seccion reuniones fallo (%s)" % _e)
    # 2a-ter) 🔁 CLICKUP POR REVISAR (11/12/2026, D3 activo): tarjetas que el espejo no da
    #     de alta solo (posible duplicado de otra tarea viva) y casos viejos del juez.
    #     Desde D8 no salian en ningun sitio. Se resuelven en ClickUp (descartar la tarjeta
    #     duplicada o reasignarla); si se cierra alli, el puente la archiva solo.
    try:
        _rv = os.path.join(AICOS_ROOT, "00_Global", "clickup_ingress", "revisar")
        _cas = []
        if os.path.isdir(_rv):
            for _n in sorted(os.listdir(_rv), reverse=True):
                if not _n.endswith(".json") or "duplicados" in _n:
                    continue
                try:
                    _j = json.load(open(os.path.join(_rv, _n)))
                except Exception:
                    continue
                _cas.append(_j)
        if _cas:
            _sec("🔁 ClickUp por revisar (resolver en ClickUp)")
            for _j in _cas[:8]:
                _r = hoy_r[0]
                _line("%s · %s" % (str(_j.get("titulo") or "")[:75], str(_j.get("motivo") or "")[:120]), body, bullet=True)
                _u = _j.get("url") or ("https://app.clickup.com/t/%s" % _j.get("clickup_id"))
                _lc = hoyws.cell(row=_r, column=4, value="Abrir"); _lc.hyperlink = _u; _lc.font = link
            if len(_cas) > 8:
                _line("…y %d más en 00_Global/clickup_ingress/revisar/." % (len(_cas) - 8), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion clickup por revisar fallo (%s)" % _e)
    # 2a-bis) 🔧 ATASCADOS >48h (13/10/2026, L71, COS-20261001-4): rechazos, errores de
    #     entrega y retenciones sin consumidor. Cada fichero con >48h sale aqui con la
    #     primera linea de su motivo. Resuelto = se mueve a <carpeta>/archiv/ (S3) y desaparece.
    try:
        _G = os.path.join(AICOS_ROOT, "00_Global")
        _atas = []
        _ahora = datetime.datetime.now().timestamp()
        for _rel in ("todo_deltas/rechazados", "todo_deltas/remotos/rechazados",
                     "deliver_queue/error", "deliver_queue/retenidos"):
            _dd = os.path.join(_G, _rel)
            if not os.path.isdir(_dd): continue
            _vistos = set()
            for _n in sorted(os.listdir(_dd)):
                _fp = os.path.join(_dd, _n)
                if not os.path.isfile(_fp) or _n.startswith(".") or _n.endswith(".motivo.txt"): continue
                _base = _n[:-len(".deliver.json")] if _n.endswith(".deliver.json") else _n
                if _base in _vistos: continue
                _vistos.add(_base)
                _h = (_ahora - os.path.getmtime(_fp)) / 3600
                if _h < 48: continue
                _mot = ""
                for _m in (_fp + ".motivo.txt", os.path.join(_dd, _base + ".motivo.txt"),
                           os.path.join(_dd, _base + ".deliver.json.motivo.txt")):
                    if os.path.exists(_m):
                        try:
                            _mot = next((l.strip() for l in open(_m, errors="ignore")
                                         if l.strip() and not _re.match(r"^\d{4}-\d{2}-\d{2}T[\d:]+$", l.strip())), "")
                        except Exception:
                            pass
                        break
                _atas.append((int(_h // 24), _rel, _base, _mot))
        if _atas:
            _atas.sort(key=lambda x: -x[0])
            _sec("🔧 Atascados >48h (rechazos, errores, retenciones) — resuelto = mover a archiv/")
            for _d, _rel, _b, _mot in _atas[:8]:
                _line("%dd · %s/%s — %s" % (_d, _rel.split("/")[-1], _b[:55], _mot[:90]), red, bullet=True)
            if len(_atas) > 8:
                _line("…y %d más en esas carpetas." % (len(_atas) - 8), body, bullet=True)
    except Exception as _e:
        log("tablero: seccion atascados fallo (%s)" % _e)
    # 2b) 📄 DOCUMENTOS NUEVOS SIN TAREA (29/09/2026, regla de Benjamin): todo
    #     documento que escriba el CoS (o un chat) tiene que estar referenciado en
    #     una tarea o aqui. 00_Global tiene >200 ficheros sueltos y lo que no se
    #     enlaza no existe. Criterio: ficheros con fecha YYYYMMDD_ y extension de
    #     documento, de los ultimos DIAS_DOCS_NUEVOS dias, que NINGUNA tarea
    #     abierta nombra. La X quita la linea (se guarda como descarte).
    try:
        _docs_nuevos = _documentos_sin_tarea(tasks, _diag)
    except Exception as _e:
        log("tablero: documentos sin tarea fallo (%s)" % _e)
        _docs_nuevos = []
    if _docs_nuevos:
        _sec("📄 Documentos nuevos para ti (sin tarea)")
        for _d in _docs_nuevos[:DOCS_EN_HOY]:
            _r = hoy_r[0]
            _line("%s · %s — %s" % (_d["fecha"], _d["nombre"], _d["donde"]), body, bullet=True)
            if _d.get("url"):
                _lc = hoyws.cell(row=_r, column=4, value="Abrir"); _lc.hyperlink = _d["url"]; _lc.font = link
        if len(_docs_nuevos) > DOCS_EN_HOY:
            _line("…y %d más de los últimos %d días. Marca con X los que ya has visto." % (
                len(_docs_nuevos) - DOCS_EN_HOY, DIAS_DOCS_NUEVOS), body, bullet=True)
    # 2b-bis) 💬 WHATSAPP (22/10/2026): borradores de respuesta que dejo
    #     whatsapp_triage.py tras el veredicto del Scan. Nunca se envian: Benjamin
    #     los copia. La linea se va sola cuando contesta en ese chat.
    try:
        import whatsapp_triage as _wat
        _wab = _wat.borradores_vivos()
    except Exception as _e:
        log("tablero: whatsapp fallo (%s)" % _e)
        _wab = []
    if _wab:
        _sec("💬 WhatsApp — %d borrador%s para copiar" % (len(_wab), "" if len(_wab) == 1 else "es"))
        _wurl = _url_fichero(os.path.join(AICOS_ROOT, "1_Hoy", "WHATSAPP_TRIAGE.md"))
        for _x in _wab[:8]:
            _r = hoy_r[0]
            _line("%s (%s) — %s%s" % (_x.get("chat", "")[:40], _x.get("ws", ""),
                                      (_x.get("por_que") or "")[:70],
                                      " · con huecos" if _x.get("faltan") else ""), body, bullet=True)
            if _wurl:
                _lc = hoyws.cell(row=_r, column=4, value="Abrir"); _lc.hyperlink = _wurl; _lc.font = link
    # 2c) 🔗 CLICKUP SIN TAREA EN EL COS (19/10/2026, regla de Benjamin): toda tarjeta
    #     que no se enlaza ni se crea sola sale aqui con la propuesta del sistema.
    #     Se decide en el chat (/siguiente-tarea-cos) o pidiendolo: «la X, crea / enlaza».
    try:
        import clickup_pendientes as _cpd
        _cpp = _cpd.pendientes({t.get("id"): t for t in tasks})
    except Exception as _e:
        log("tablero: clickup sin tarea fallo (%s)" % _e)
        _cpp = []
    if _cpp:
        _sec("🔗 ClickUp sin tarea en el CoS (%d) — confírmalo en /siguiente-tarea-cos" % len(_cpp))
        for _x in _cpp[:8]:
            _r = hoy_r[0]
            _line("%s — propuesta: %s" % (_x["titulo"][:70], _cpd.propuesta_txt(_x)[:80]), body, bullet=True)
            _lc = hoyws.cell(row=_r, column=4, value="Abrir"); _lc.hyperlink = _x["url"]; _lc.font = link
        if len(_cpp) > 8:
            _line("…y %d más. Salen todas en /siguiente-tarea-cos." % (len(_cpp) - 8), body, bullet=True)
    # 2d) 19/11/2026: tareas EPH retenidas antes de nacer en ClickUp (grabacion
    #     propia o nombran algo de NEX/WM). Se decide en /siguiente-tarea-cos.
    try:
        _ret = _cpd.altas_retenidas()
    except Exception as _e:
        log("tablero: altas retenidas fallo (%s)" % _e)
        _ret = []
    if _ret:
        _sec("🔗 Tareas EPH sin tarjeta, esperan tu OK (%d) — decídelo en /siguiente-tarea-cos" % len(_ret))
        for _x in _ret[:8]:
            _line("%s — %s" % (str(_x.get("titulo"))[:70], str(_x.get("motivo"))[:80]), body, bullet=True)
    # 3) plan de mañana del Brief
    if hoy_brief:
        res = hoy_brief.get("resumen") or []
        if res:
            _sec("📋 Brief para %s" % (hoy_brief.get("para") or "mañana"))
            for x in res[:14]: _line(x, body, bullet=True)
        tb = hoy_brief.get("timeboxing") or []
        if tb:
            _sec("⏱ Time boxing propuesto")
            for x in tb[:12]: _line(x, body, bullet=True)
    # 4) top accionable por score
    _sec("▶ Top accionable")
    for t in [x for x in abiertas if x.get("estado") in ("next","in_progress")
              and not es_accion_de_benjamin(x)][:8]:  # las de "Benjamin:" van en 👤
        _line("%s → %s  (%s)" % ((t.get("titulo") or "")[:60], str(t.get("siguiente_accion") or "")[:80], t.get("id")), body, bullet=True)
    # nota de fuentes
    hoy_r[0]+=1
    fuentes=[]
    if hoy_scan and hoy_scan.get("actualizado"): fuentes.append("scan "+str(hoy_scan["actualizado"])[11:16])
    if hoy_brief and hoy_brief.get("actualizado"): fuentes.append("brief "+str(hoy_brief["actualizado"])[5:16])
    _line("Fuentes: %s · Tablero regenerado %s" % (", ".join(fuentes) or "solo datos de tareas", ahora.strftime("%H:%M")), Font(name="Arial", size=9, italic=True, color="666666"))
    # Hoy como primera pestaña
    wb.move_sheet("Hoy", -(wb.index(hoyws)))
    # ===== Tab SALUD (watchdog mecánico) =====
    saludws = wb.create_sheet("🩺 Salud")
    saludws.column_dimensions["A"].width = 4
    saludws.column_dimensions["B"].width = 24
    saludws.column_dimensions["C"].width = 96
    saludws.cell(row=1, column=2, value="SALUD DEL CoS — %s" % ahora.strftime("%d/%m/%Y %H:%M")).font = H1
    saludws.cell(row=2, column=2, value="🟢 ok · 🟡 revisar · 🔴 caído — watchdog mecánico (no depende de que cada script se auto-reporte)").font = Font(name="Arial", size=9, italic=True, color="666666")
    _emoji = {"ok": "🟢", "warn": "🟡", "fail": "🔴"}
    sr = 4
    for (c, niv, det) in salud:
        saludws.cell(row=sr, column=1, value=_emoji.get(niv, "")).font = body
        cc = saludws.cell(row=sr, column=2, value=c); cc.font = (red if niv == "fail" else H2)
        dc = saludws.cell(row=sr, column=3, value=det); dc.font = body; dc.alignment = wrap
        sr += 1
    wb.move_sheet("🩺 Salud", 1 - wb.index(saludws))

    # ===== Tab TARJETAS PARADAS (ClickUp) =====
    # Lo escribe clickup_karteileichen.py una vez al dia. Aqui solo se pinta: si
    # el fichero no esta, no hay pestana y no pasa nada.
    try:
        with open(os.path.join(AICOS_ROOT, "00_Global",
                               "clickup_karteileichen.json")) as _fk:
            _kl = json.load(_fk)
    except Exception:
        _kl = None
    if _kl:
        klws = wb.create_sheet("🧟 Tarjetas paradas")
        for _c, _w_ in (("A", 5), ("B", 9), ("C", 9), ("D", 78), ("E", 16), ("F", 26)):
            klws.column_dimensions[_c].width = _w_
        _r = [1]
        _res = _kl.get("resumen", {})
        klws.cell(row=1, column=2, value="TARJETAS DE CLICKUP QUE NADIE TOCA — %s"
                  % str(_kl.get("generado", ""))[:16].replace("T", " ")).font = H1
        klws.cell(row=2, column=2,
                  value=("%d abiertas tuyas · %d paradas · %d sin enlace con el Tablero · "
                         "%d ya cerradas en el CoS · %d al dia. Umbral: %d dias sin tocar."
                         % (_res.get("abiertas", 0), _res.get("paradas", 0),
                            _res.get("sin_enlace", 0), _res.get("cerradas_en_el_cos", 0),
                            _res.get("al_dia", 0), _kl.get("umbral_dias_sin_tocar", 14)))
                  ).font = Font(name="Arial", size=9, italic=True, color="666666")
        _r[0] = 4

        def _bloque(titulo, clave, nota):
            filas = _kl.get(clave) or []
            c = klws.cell(row=_r[0], column=2, value="%s (%d)" % (titulo, len(filas)))
            c.font = H2
            _r[0] += 1
            n = klws.cell(row=_r[0], column=2, value=nota)
            n.font = Font(name="Arial", size=9, italic=True, color="666666")
            n.alignment = wrap
            _r[0] += 1
            for _t, _col in (("venc.", 2), ("quieta", 3), ("tarjeta", 4),
                             ("estado", 5), ("lista", 6)):
                h = klws.cell(row=_r[0], column=_col, value=_t)
                h.font = Font(name="Arial", bold=True, size=9, color="1A1A2E")
            _r[0] += 1
            for f in filas[:40]:
                klws.cell(row=_r[0], column=2,
                          value=("%dd" % f["dias_vencida"]) if f["dias_vencida"] else ""
                          ).font = (red if f["dias_vencida"] > 7 else body)
                klws.cell(row=_r[0], column=3,
                          value=("%dd" % f["dias_sin_tocar"]) if f["dias_sin_tocar"] >= 0 else "?"
                          ).font = body
                tc = klws.cell(row=_r[0], column=4, value=f.get("titulo") or "")
                tc.font = body; tc.alignment = wrap
                if f.get("url"):
                    tc.hyperlink = f["url"]
                    tc.font = Font(name="Arial", size=10, color="1242C8", underline="single")
                klws.cell(row=_r[0], column=5,
                          value="%s%s" % (f.get("estado") or "",
                                          " / CoS %s" % f["estado_cos"] if f.get("estado_cos") else "")
                          ).font = body
                klws.cell(row=_r[0], column=6, value=f.get("lista") or "").font = body
                _r[0] += 1
            if len(filas) > 40:
                klws.cell(row=_r[0], column=4,
                          value="... y %d mas (el detalle completo en "
                                "00_Global/clickup_karteileichen.json)" % (len(filas) - 40)
                          ).font = Font(name="Arial", size=9, italic=True, color="666666")
                _r[0] += 1
            _r[0] += 2

        _bloque("PARADAS DE VERDAD", "paradas",
                "Vencidas o sin tocar. El CoS tampoco sabe mas: aqui hace falta una "
                "decision tuya o de Xavi, no un automatismo.")
        _bloque("SIN ENLACE CON EL TABLERO", "sin_enlace",
                "Tarjetas abiertas sin tarea del CoS detras (aparecen tambien arriba si "
                "estan paradas). Candidatas al emparejamiento manual pendiente.")
        _bloque("EL CoS YA LAS DIO POR HECHAS", "cerradas_en_el_cos",
                "El Tablero dice 'done' y la tarjeta sigue abierta. Las cierra "
                "clickup_sync en la siguiente pasada; aqui solo se ven.")

        klws.cell(row=_r[0], column=2,
                  value="Esto NO se escribe en ClickUp. Decision del 20/09/2026: de "
                        "momento solo en tu Tablero; si poner tambien un comentario en "
                        "la tarjeta se decide el 04/10/2026 con datos."
                  ).font = Font(name="Arial", size=9, italic=True, color="666666")
        wb.move_sheet("🧟 Tarjetas paradas", 2 - wb.index(klws))
    ws3 = wb.create_sheet("Cómo dar entrada al CoS")
    ws3.column_dimensions["A"].width = 128
    _h = Font(name="Arial", bold=True, size=12, color="1A1A2E")
    _sub = Font(name="Arial", bold=True, size=10, color="1A1A2E")
    _wrap = Alignment(wrap_text=True, vertical="top")
    _r3 = [1]
    def _w(txt, font=None):
        c = ws3.cell(row=_r3[0], column=1, value=txt); c.font = font or body; c.alignment = _wrap; _r3[0] += 1
    _w("CÓMO DAR ENTRADA AL CoS", _h)
    _w("Este fichero (el Tablero) es SOLO lectura: no escribas aquí, se regenera y se pierde.", body)
    _w("Cambios, tareas nuevas y comentarios: en un chat (/siguiente-tarea-cos) o por voz. Sin Mac también: quedan en todo_deltas/remotos y se aplican cuando el Mac vuelve. Entrada_CoS se retiró el 02/12/2026.", body)
    _r3[0] += 1
    _w("QUÉ PUEDES MARCAR AQUÍ", _sub)
    _w("• Hoja Cola: todo lo que lleva %d días sin moverse. Columna A: X = cerrar · OK = devolverla al Tablero. Nada se cierra solo por estar ahí." % DIAS_COLA, body)
    _w("• En la pestaña Hoy, columna C: X = cerrar/descartar · OK = apruebo, hazlo · NO = rechazo.", body)
    _w("  En «Pendiente de ti» la X cierra la tarea; en los avisos solo quita la línea (7 días).", body)
    _w("• Que el CoS desarrolle una tarea ya: pídela en un chat, que la hace en el momento. Un OK en Hoy la sube entre lo urgente de /siguiente-tarea-cos. Nada la hace solo: el Executor se apagó el 28/12/2026.", body)
    _w("• Pestaña WhatsApp: propuestas de respuesta a los chats de la lista blanca y a los leads de Galaxia 31. El botón abre el chat con el texto escrito; tú decides si lo envías. Cuando contestas (o lo anotas en el Historial), la fila desaparece. Para descartarla sin contestar, pon una X en «Desestimar (X)».", body)
    _w("• LIBERAR palabra del filtro S4 (falso positivo que retiene un entregable): en A escribe LIBERAR-S4 y en C las palabras separadas por comas (respeta multi-palabra, p.ej. \"Casa Padel\"). Es determinista, no pasa por el LLM: esas palabras dejan de bloquear y el retenido afectado sale en la siguiente pasada. Mira qué palabras retienen cada entregable en la hoja \"🩺 Salud\".", body)
    # ===== Tab 💬 WHATSAPP (02/12/2026, prueba pedida por Benjamin) =====
    # Una fila por propuesta de respuesta, con un enlace que abre el chat con el texto
    # ya escrito (no lo envía). Probado por Benjamin el 02/12/2026: solo wa.me funciona.
    # Incluye los leads de Galaxia 31 (whatsapp_triage._galaxia).
    try:
        from urllib.parse import quote as _q
        wws = wb.create_sheet("💬 WhatsApp", 1)
        wws.cell(row=1, column=1, value="WHATSAPP · propuestas de respuesta · el enlace abre el chat con el texto escrito, "
                 "sin enviarlo · generado %s" % datetime.datetime.now().strftime("%d/%m %H:%M")
                 ).font = Font(name="Arial", bold=True, size=11, color="1A1A2E")
        for c, (h, w) in enumerate(zip(["Chat", "WS", "Último mensaje", "Propuesta", "Abrir en WhatsApp", "Desestimar (X)", "clave"],
                                       [28, 6, 14, 80, 22, 14, 8]), 1):
            cc = wws.cell(row=2, column=c, value=h); cc.font = hf; cc.fill = fill
            wws.column_dimensions[get_column_letter(c)].width = w
        _filas = []
        try:
            import whatsapp_triage as _wat2
            for _x in _wat2.borradores_vivos()[:30]:
                _jid = str(_x.get("jid") or "")
                _tel = _x.get("telefono") or (_jid.split("@")[0] if _jid.endswith("@s.whatsapp.net") else "")
                _txt = _x.get("borrador") or ""
                # 02/12/2026: solo wa.me funciona desde la pagina del Tablero (prueba de Benjamin).
                # Sin numero (grupos), wa.me/?text= abre WhatsApp para elegir el chat.
                _url = (("https://wa.me/%s?text=%s" % (_tel, _q(_txt))) if _tel else
                        ("https://wa.me/?text=%s" % _q(_txt))) if _txt else ""
                _filas.append((_x.get("chat", ""), _x.get("ws", ""), _x.get("ultimo_fecha", ""), _txt, _url, _x.get("clave", "")))
        except Exception as _e:
            log("tablero: pestaña WhatsApp sin propuestas (%s)" % _e)
        for _i, (_chat, _ws, _ult, _txt, _url, _clv) in enumerate(_filas, 3):
            for c, v in enumerate([_chat, _ws, _ult, _txt], 1):
                cc = wws.cell(row=_i, column=c, value=v); cc.font = body; cc.alignment = wrap
            wws.cell(row=_i, column=7, value=_clv).font = Font(name="Arial", size=6, color="999999")   # 09/12/2026
            _lc = wws.cell(row=_i, column=5)
            if _url:
                _lc.value = "Abrir en WhatsApp"; _lc.hyperlink = _url; _lc.font = link
            else:
                _lc.value = "sin texto propuesto"; _lc.font = body
        wws.freeze_panes = "A3"
    except Exception as _e:
        log("tablero: pestaña WhatsApp fallo (%s)" % _e)
    # ===== Tab DOCUMENTOS =====
    docs = _documentos(list(abiertas) + list(hechas))
    dws = wb.create_sheet("📄 Documentos")
    dws.cell(row=1, column=1,
        value="DOCUMENTOS — %d entregados · dónde están y cómo abrirlos · generado %s"
              % (len(docs), datetime.datetime.now().strftime("%d/%m %H:%M"))
        ).font = Font(name="Arial", bold=True, size=11, color="1A1A2E")
    dh = ["Fecha", "WS", "Documento", "Tipo", "Abrir", "Dónde está", "Tarea", "Título de la tarea"]
    dw = [11, 6, 56, 18, 18, 52, 16, 44]
    for c, (h, w) in enumerate(zip(dh, dw), 1):
        cc = dws.cell(row=2, column=c, value=h); cc.font = hf; cc.fill = fill
        dws.column_dimensions[get_column_letter(c)].width = w
    dr = 3
    for d in docs:
        for c, v in enumerate([d["fecha"], d["ws"], d["nombre"], d["tipo"]], 1):
            cc = dws.cell(row=dr, column=c, value=v); cc.font = body; cc.alignment = wrap
        ab = dws.cell(row=dr, column=5)
        if d["url"]:
            ab.value = "Abrir"; ab.hyperlink = d["url"]; ab.font = link
        else:
            ab.value = "—"; ab.font = body
        for c, v in enumerate([d["ubic"], d["tid"], d["titulo"]], 6):
            cc = dws.cell(row=dr, column=c, value=v); cc.font = body; cc.alignment = wrap
        dr += 1
    dws.freeze_panes = "A3"
    if dr > 3:
        dws.auto_filter.ref = "A2:H%d" % (dr - 1)

    ws2 = wb.create_sheet("Hechas")
    ws2.append(["ID", "WS", "Tarea", "Documento", "Comentario", "Actualizada"])
    for c in range(1, 7):
        hc = ws2.cell(row=1, column=c); hc.font = hf; hc.fill = fill
    for t in sorted(hechas, key=lambda t: t.get("actualizada") or "", reverse=True)[:80]:
        rr = ws2.max_row + 1
        ws2.append([t.get("id"), t.get("ws"), t.get("titulo"),
                    "", t.get("comentario_benjamin") or "", t.get("actualizada")])
        enl = t.get("enlace") or ""
        dc = ws2.cell(row=rr, column=4)
        if enl:
            if str(enl).startswith("http"):
                dc.value = "Abrir documento"; dc.hyperlink = enl; dc.font = link
            else:
                dc.value = enl; dc.font = body; dc.alignment = wrap
    for col, w in (("A",16),("B",6),("C",42),("D",40),("E",40),("F",12)):
        ws2.column_dimensions[col].width = w
    tmp = BOARD + ".tmp"
    wb.save(tmp); os.replace(tmp, BOARD)
    st["master_hash"] = mh; _save_state(st)
    log(f"tablero regenerado: {len(abiertas)} abiertas, {len(hechas)} hechas")

if __name__ == "__main__":
    write_board()
