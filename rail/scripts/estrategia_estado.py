#!/usr/bin/env python3
"""AI-CoS — lector de estado del tracker de estrategia EPH (01/09/2026).

El trigger de estrategia NO abre el Excel. Lee este JSON, que es texto y cuesta
casi nada, y decide en que modo esta:

  PREGUNTAR  no hay tracker, o la hoja abierta esta cerrada -> hoja nueva
  AMPLIAR    hay hoja abierta y la casilla de control esta vacia -> solo anade
             las preguntas nuevas de la semana, sin tocar lo respondido
  LEER       la casilla 'LISTO PARA LEER' tiene una X -> procesa las respuestas

Mismo patron que prep_feedback_extract.py: el Mac convierte un binario en texto
para que la sesion cloud no tenga que tocarlo.
"""
import datetime, json, os, sys

from config import AICOS_ROOT, deliver_path, log

NOMBRE = "EPH_Estrategia_Preguntas.xlsx"
DESTINO = "estrategia"
SALIDA = os.path.join(AICOS_ROOT, "00_Global", "estrategia_estado.json")
ETIQUETA = "LISTO PARA LEER"
COL_RESP = "Respuesta de Benjamin"


def _ruta():
    try:
        return os.path.join(deliver_path("eph", DESTINO), NOMBRE)
    except Exception as e:
        log("estrategia_estado: no resuelvo el destino (%s)" % e)
        return None


def _leer_hoja(ws):
    """Devuelve (control_listo, cabecera_fila, columnas, filas)."""
    listo = False
    hdr_row = None
    cols = []
    for ri, row in enumerate(ws.iter_rows(min_row=1, max_row=8, values_only=True), 1):
        vals = [str(v).strip() if v is not None else "" for v in (row or [])]
        if vals and vals[0].upper().startswith(ETIQUETA):
            marca = vals[1] if len(vals) > 1 else ""
            listo = bool(marca.strip())
        if COL_RESP in vals:
            hdr_row = ri
            cols = vals
            break
    if hdr_row is None:
        return listo, None, [], []
    filas = []
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        vals = [("" if v is None else str(v).strip()) for v in row]
        if not any(vals):
            continue
        filas.append(dict(zip(cols, vals + [""] * (len(cols) - len(vals)))))
    return listo, hdr_row, cols, filas


def run():
    ruta = _ruta()
    est = {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
           "fichero": ruta, "existe": False, "modo": "PREGUNTAR"}
    if not ruta or not os.path.exists(ruta):
        _publicar(est)
        return est
    try:
        from openpyxl import load_workbook
        wb = load_workbook(ruta, data_only=True)
    except Exception as e:
        # Un tracker abierto en Excel puede estar bloqueado; no es un fallo del
        # sistema y no debe dejar el estado en un valor enganoso.
        est["error"] = "no se pudo abrir (%s)" % e
        est["modo"] = "DESCONOCIDO"
        _publicar(est)
        return est

    est["existe"] = True
    est["hojas"] = list(wb.sheetnames)
    est["modificado"] = datetime.datetime.fromtimestamp(
        os.path.getmtime(ruta)).isoformat(timespec="seconds")
    hoja = wb.sheetnames[0]          # la mas reciente se inserta como primera
    est["hoja"] = hoja
    listo, hdr, cols, filas = _leer_hoja(wb[hoja])
    est["control_listo"] = listo
    try:
        barrer_jobs()
    except Exception as e:
        log("estrategia_estado: barrer_jobs ERROR %s" % e)
    try:
        _exportar_voz(hoja, listo, filas)
    except Exception as e:
        log("estrategia_estado: exportar_voz ERROR %s" % e)
    est["preguntas"] = len(filas)
    resp = [f for f in filas if f.get(COL_RESP)]
    est["respondidas"] = len(resp)
    est["pendientes"] = [{"id": f.get("ID", ""), "pregunta": f.get("Pregunta", "")[:200]}
                         for f in filas if not f.get(COL_RESP)]
    if listo:
        est["modo"] = "LEER"
        est["respuestas"] = [{"id": f.get("ID", ""), "bloque": f.get("Bloque", ""),
                              "pregunta": f.get("Pregunta", ""),
                              "respuesta": f.get(COL_RESP, "")} for f in resp]
    elif filas:
        est["modo"] = "AMPLIAR"
    else:
        est["modo"] = "PREGUNTAR"
    _publicar(est)
    return est


# ── Puente para el chat de voz (18/11/2026, decision de Benjamin) ──────────
# El chat de voz no tiene Mac ni puede abrir el tracker de EPH. Dos piezas:
#  1. _exportar_voz: copia legible de la hoja abierta en 00_Global, nombre fijo,
#     escrita con os.replace (Drive conserva el ID, igual que TAREAS_ABIERTAS.xlsx).
#  2. aplicar_respuestas: job {"type":"estrategia_respuestas"} en scripts/jobs/
#     (lo despacha deep_dive.py) que escribe las respuestas en la columna
#     "Respuesta de Benjamin" del tracker. Nunca pisa una respuesta: si la celda
#     ya tiene texto, anade debajo con fecha. Copia previa en archiv/.
VOZ_XLSX = os.path.join(AICOS_ROOT, "1_Hoy", "ESTRATEGIA_PREGUNTAS_ABIERTAS.xlsx")  # D9


def _exportar_voz(hoja, listo, filas):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    wb = Workbook()
    ws = wb.active
    ws.title = "Preguntas"
    gen = datetime.datetime.now().isoformat(timespec="seconds")
    abiertas = [f for f in filas if not f.get(COL_RESP)]
    resp = [f for f in filas if f.get(COL_RESP)]
    ws.append(["generado", gen, "hoja", hoja, "abiertas", len(abiertas),
               "respondidas", len(resp), "listo_para_leer", "X" if listo else ""])
    ws.append([])
    cab = ["Estado", "ID", "Bloque", "Pregunta", "Por qué importa ahora", "Evidencia", COL_RESP]
    ws.append(cab)
    for c in ws[3]:
        c.font = Font(bold=True)
    for est_txt, grupo in (("abierta", abiertas), ("respondida", resp)):
        for f in grupo:
            fila = [f.get(k, "") for k in cab[1:]]
            if est_txt == "respondida":
                fila[3] = fila[4] = ""   # en voz sobra el contexto largo de lo ya respondido
            ws.append([est_txt] + fila)
    for col, w in zip("ABCDEFG", (11, 7, 24, 70, 45, 40, 60)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    r2 = wb.create_sheet("Recibido")
    r2.append(["cuando", "fichero", "resultado", "detalle"])
    try:
        rec = json.load(open(RECIBOS)) if os.path.exists(RECIBOS) else []
    except Exception:
        rec = []
    for x in reversed(rec[-20:]):
        r2.append([x.get("cuando"), x.get("fichero"), x.get("resultado"), x.get("detalle")])
    for col, w in zip("ABCD", (20, 45, 12, 90)):
        r2.column_dimensions[col].width = w
    tmp = os.path.join(os.path.dirname(VOZ_XLSX), ".ESTRATEGIA_PREGUNTAS_ABIERTAS.tmp.xlsx")
    wb.save(tmp)
    os.replace(tmp, VOZ_XLSX)


JOBS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs")
RECIBOS = os.path.join(AICOS_ROOT, "00_Global", "estrategia_recibos.json")


class FormatoError(Exception):
    """El fichero no se puede interpretar: se aparta a jobs/_bloqueados y se avisa
    en el recibo. No se reintenta (reintentar no lo arregla)."""


def _recibo(fichero, resultado, detalle):
    try:
        rec = json.load(open(RECIBOS)) if os.path.exists(RECIBOS) else []
    except Exception:
        rec = []
    rec.append({"cuando": datetime.datetime.now().isoformat(timespec="seconds"),
                "fichero": fichero, "resultado": resultado, "detalle": detalle})
    rec = rec[-40:]
    tmp = RECIBOS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    os.replace(tmp, RECIBOS)


def _id_norm(v):
    import re
    t = re.sub(r"\s+", "", str(v or "")).upper()
    m = re.match(r"^Q?0*(\d+)([A-Z]?)$", t)
    return ("Q%s%s" % (m.group(1).zfill(2), m.group(2).lower())) if m else t


def normalizar_job(texto, fichero=""):
    """Acepta las variantes que produce un chat (sobre todo el de voz) y devuelve
    el job canonico. Lanza FormatoError con un motivo legible si no hay forma."""
    import re
    t = (texto or "").lstrip("\ufeff").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t).strip()
    if not t:
        raise FormatoError("fichero vacio (si se creo como Google Doc, falta disableConversionToGoogleType: true)")
    try:
        raw = json.loads(t)
    except Exception as e:
        i, j = t.find("{"), t.rfind("}")
        try:
            raw = json.loads(t[i:j + 1]) if i >= 0 and j > i else None
        except Exception:
            raw = None
        if raw is None:
            raise FormatoError("no es JSON valido (%s)" % str(e)[:80])
    if isinstance(raw, list):
        raw = {"respuestas": raw}
    if not isinstance(raw, dict):
        raise FormatoError("el JSON no es un objeto")
    tipo = str(raw.get("type") or raw.get("tipo") or "").strip().lower()
    if tipo and tipo not in ("estrategia_respuestas", "estrategia_respuesta", "respuestas_estrategia"):
        raise FormatoError("type '%s' no es estrategia_respuestas" % tipo)
    lista = None
    for k in ("respuestas", "answers", "respuesta", "items"):
        if k in raw:
            lista = raw[k]
            break
    if isinstance(lista, dict):
        lista = [{"id": k, "respuesta": v} for k, v in lista.items()]
    if lista is None:
        lista = []
    if not isinstance(lista, list):
        raise FormatoError("'respuestas' no es una lista")
    resps, malas = [], 0
    for it in lista:
        if not isinstance(it, dict):
            malas += 1
            continue
        qid = next((it[k] for k in ("id", "ID", "pregunta_id", "qid", "pregunta") if it.get(k)), "")
        txt = next((it[k] for k in ("respuesta", "answer", "texto", "text", "respuesta_benjamin") if it.get(k)), "")
        if isinstance(txt, list):
            txt = " ".join(str(x) for x in txt)
        qid, txt = _id_norm(qid), str(txt).strip()
        if qid and txt:
            resps.append({"id": qid, "respuesta": txt})
        else:
            malas += 1
    nuevas = raw.get("nuevas") or raw.get("preguntas_nuevas") or []
    if isinstance(nuevas, dict):
        nuevas = [nuevas]
    nuevas = [n for n in nuevas if isinstance(n, dict) and str(n.get("pregunta", "")).strip()]
    listo = raw.get("listo")
    listo = listo is True or str(listo).strip().lower() in ("true", "si", "sí", "x", "1", "yes")
    if not resps and not nuevas and not listo:
        raise FormatoError("no trae ninguna respuesta valida (%d elementos sin id o sin texto)" % malas)
    hoja = str(raw.get("hoja") or raw.get("sheet") or "").strip().upper() or None
    return {"type": "estrategia_respuestas", "hoja": hoja, "respuestas": resps,
            "nuevas": nuevas, "listo": listo, "origen": raw.get("origen") or "chat",
            "_malas": malas, "_fichero": fichero}


def procesar_fichero(path):
    """Punto de entrada unico (deep_dive y el barrido de run()). Mueve el fichero
    a done/ o a _bloqueados/ y deja recibo. Re-lanza solo los errores que se
    arreglan solos (tracker abierto o bloqueado): ahi el fichero se queda."""
    import shutil
    fname = os.path.basename(path)
    try:
        texto = open(path, encoding="utf-8", errors="replace").read()
        job = normalizar_job(texto, fname)
    except FormatoError as e:
        dest = os.path.join(JOBS_DIR, "_bloqueados")
        os.makedirs(dest, exist_ok=True)
        shutil.move(path, os.path.join(dest, fname))
        with open(os.path.join(dest, fname + ".motivo.txt"), "w") as f:
            f.write(str(e) + "\n")
        _recibo(fname, "RECHAZADO", str(e))
        log("estrategia_respuestas %s RECHAZADO: %s" % (fname, e))
        return "RECHAZADO: %s" % e
    res = aplicar_respuestas(job)
    dest = os.path.join(JOBS_DIR, "done")
    os.makedirs(dest, exist_ok=True)
    shutil.move(path, os.path.join(dest, fname))
    _recibo(fname, "OK", res)
    return res


def barrer_jobs():
    """Ficheros de respuestas que deep_dive no ve (sin .json, .txt) o que llegaron
    como Google Doc (.gdoc = puntero sin contenido)."""
    if not os.path.isdir(JOBS_DIR):
        return
    for fn in sorted(os.listdir(JOBS_DIR)):
        p = os.path.join(JOBS_DIR, fn)
        if not os.path.isfile(p) or "estrateg" not in fn.lower() or fn.endswith(".json"):
            continue
        if fn.endswith(".gdoc") or fn.endswith(".gsheet"):
            import shutil
            dest = os.path.join(JOBS_DIR, "_bloqueados")
            os.makedirs(dest, exist_ok=True)
            shutil.move(p, os.path.join(dest, fn))
            _recibo(fn, "RECHAZADO", "se creo como documento de Google, no como fichero JSON "
                                     "(falta contentMimeType application/json y disableConversionToGoogleType true)")
            continue
        try:
            procesar_fichero(p)
        except Exception as e:
            log("estrategia barrer_jobs %s: %s" % (fn, e))


def aplicar_respuestas(job):
    """Job {"type":"estrategia_respuestas","hoja":"S04","respuestas":[{"id","respuesta"}],
    "listo":false,"origen":"chat de voz"}. Lanza excepcion si el tracker no se puede
    abrir o guardar (p. ej. abierto en Excel): el job se queda en jobs/ y se reintenta."""
    import shutil
    from openpyxl import load_workbook
    ruta = _ruta()
    if not ruta or not os.path.exists(ruta):
        raise RuntimeError("estrategia_respuestas: no existe el tracker")
    resps = [r for r in (job.get("respuestas") or []) if str(r.get("id", "")).strip()
             and str(r.get("respuesta", "")).strip()]
    if not resps and not job.get("listo") and not job.get("nuevas"):
        return "estrategia_respuestas: nada que aplicar"
    destino = os.path.dirname(ruta)
    arch = os.path.join(destino, "archiv")
    os.makedirs(arch, exist_ok=True)
    shutil.copy2(ruta, os.path.join(arch, "EPH_Estrategia_Preguntas_%s_antes_respuestas_voz.xlsx"
                                    % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")))
    wb = load_workbook(ruta)
    hoja = job.get("hoja") or wb.sheetnames[0]
    if hoja not in wb.sheetnames:
        raise RuntimeError("estrategia_respuestas: la hoja %s no existe" % hoja)
    ws = wb[hoja]
    hdr = ctrl = None
    for ri in range(1, 9):
        vals = [str(c.value).strip() if c.value is not None else "" for c in ws[ri]]
        if vals and vals[0].upper().startswith(ETIQUETA):
            ctrl = ri
        if COL_RESP in vals:
            hdr = ri
            cols = vals
            break
    if hdr is None:
        raise RuntimeError("estrategia_respuestas: la hoja %s no tiene columna '%s'" % (hoja, COL_RESP))
    c_id = cols.index("ID") + 1
    c_r = cols.index(COL_RESP) + 1
    filas = {}
    for ri in range(hdr + 1, ws.max_row + 1):
        v = ws.cell(ri, c_id).value
        if v is not None and str(v).strip():
            filas[_id_norm(v)] = ri
    hoy = datetime.datetime.now().strftime("%d/%m")
    origen = job.get("origen") or "chat"
    escritas, anadidas, desconocidas = [], [], []
    for r in resps:
        qid = _id_norm(r["id"])
        txt = str(r["respuesta"]).strip()
        ri = filas.get(qid)
        if not ri:
            desconocidas.append(qid)
            continue
        cel = ws.cell(ri, c_r)
        prev = "" if cel.value is None else str(cel.value).strip()
        if not prev:
            cel.value = txt
            escritas.append(qid)
        elif txt not in prev:
            cel.value = prev + "\n[%s %s] %s" % (hoy, origen, txt)
            anadidas.append(qid)
    if job.get("listo") and ctrl:
        ws.cell(ctrl, 2).value = "X"
    nuevas = [n for n in (job.get("nuevas") or []) if str(n.get("pregunta", "")).strip()]
    if nuevas:
        # Preguntas que salieron en el chat y no estan en la hoja: el lauf de los
        # martes las lee de aqui y decide si entran (filtro y marco del prompt).
        notas = os.path.join(AICOS_ROOT, "2_Ajustes", "ESTRATEGIA_NOTAS_CHAT.md")  # D9
        with open(notas, "a") as f:
            for n in nuevas:
                f.write("- [%s %s] (%s) %s :: %s\n" % (
                    datetime.datetime.now().strftime("%Y-%m-%d"), origen,
                    n.get("bloque", "sin bloque"), str(n["pregunta"]).strip(),
                    str(n.get("respuesta", "")).strip() or "sin respuesta"))
    if escritas or anadidas or (job.get("listo") and ctrl):
        tmp = os.path.join(destino, ".EPH_Estrategia_Preguntas.tmp.xlsx")
        wb.save(tmp)
        os.replace(tmp, ruta)
    res = "estrategia_respuestas %s: %d escritas, %d anadidas, %d ID desconocidos %s, %d nuevas a notas%s" % (
        hoja, len(escritas), len(anadidas), len(desconocidas), desconocidas[:10], len(nuevas),
        " · LISTO marcado" if job.get("listo") and ctrl else "")
    log(res)
    return res


def _publicar(est):
    tmp = SALIDA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(est, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SALIDA)
    log("estrategia_estado: modo=%s hoja=%s %s/%s respondidas" % (
        est.get("modo"), est.get("hoja", "-"),
        est.get("respondidas", 0), est.get("preguntas", 0)))


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1)[:900])
