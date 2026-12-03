#!/usr/bin/env python3
"""AI-CoS — Extractor del feedback del tracker semanal BB/XG (17/08/2026).

PROBLEMA QUE RESUELVE: Benjamin escribe su feedback de la reunión en una columna del
tracker .xlsx (Drive de EPH). El trigger del Prep Weekly corre en la nube y NO puede
leer un .xlsx binario de forma fiable (el conector devuelve base64 y re-emitirlo
corrompe). Ley 2: el transporte es de Python. Este script (Mac) lee el tracker y
publica el feedback como JSON de TEXTO en 00_Global, que el trigger sí lee barato.

Escritor único de `prep_bbxg_feedback.json`: este script.
No falla el pipeline si el tracker todavía no existe o el Drive de EPH no está
montado (devuelve sin más); sí falla —visible— si el tracker existe y no se puede leer.
"""
import os, re, json, datetime

from config import AICOS_ROOT, deliver_path, log

TRACKER = "EPH_Prep_Weekly_BBXG_Tracker.xlsx"
OUT = os.path.join(AICOS_ROOT, "00_Global", "prep_bbxg_feedback.json")
FEEDBACK_HDR = "Feedback reunión (Benjamin)"


def _localizar(path_override=None):
    if path_override:
        return path_override if os.path.exists(path_override) else None
    for destino in ("weekly_reports", "management"):
        try:
            p = os.path.join(deliver_path("eph", destino), TRACKER)
            if os.path.exists(p):
                return p
        except Exception:
            continue
    return None


def _hoja_feedback(ws):
    """Devuelve (cabeceras, filas_con_feedback) de una hoja del tracker."""
    hdr_row = fb_i = None
    hdr = []
    for ri, row in enumerate(ws.iter_rows(min_row=1, max_row=6, values_only=True), 1):
        vals = list(row or [])
        for ci, v in enumerate(vals, 1):
            if str(v or "").strip() == FEEDBACK_HDR:
                hdr_row, fb_i, hdr = ri, ci, [str(x or "").strip() for x in vals]
                break
        if fb_i:
            break
    if not fb_i:
        return [], [], 0
    filas = []
    total = 0
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        vals = list(row or [])
        if not any(str(v or "").strip() for v in vals):
            continue
        total += 1
        fb = vals[fb_i - 1] if fb_i - 1 < len(vals) else None
        if str(fb or "").strip():
            d = {}
            for ci, name in enumerate(hdr, 1):
                if not name or ci == fb_i:
                    continue
                v = vals[ci - 1] if ci - 1 < len(vals) else None
                if str(v or "").strip():
                    d[name] = str(v).strip()
            d["feedback"] = str(fb).strip()
            filas.append(d)
    return hdr, filas, total


# ── 02/11/2026: cierre automatico de la weekly ─────────────────────────────
# El prep del domingo arrastraba todo (64 filas en S41, 113 en S45) porque nadie
# rellenaba la columna de feedback desde S42. Desde hoy la weekly se cierra sola
# el lunes por la noche (tarea "EPH Cierre weekly BB/XG") a partir de las notas
# de Gemini y/o la grabacion. Este script, que ya corre cada 30 min, hace el
# TRANSPORTE determinista (Ley 2): localiza las fuentes de la weekly de la semana,
# vuelca la hoja vigente del tracker en texto y recoge el ultimo cierre. El LLM
# solo interpreta.
REUNIONES = os.path.join(AICOS_ROOT, "00_Global", "reuniones")
GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
AVAIL = os.path.join(GLOBAL, "availability.json")
_RE_WEEKLY = re.compile(r"weekly", re.I)
_RE_BBXG = re.compile(r"(BB\W{0,3}XG|EPHEMERALL\W+ENERGY)", re.I)
_RE_ORIGEN = re.compile(r"^- (?:Audio|Fichero) origen: `(.+?)`", re.M)
_RE_CIERRE = re.compile(r"^(\d{8})_EPH_Weekly_(S\d{2})_Cierre(?: \(\d+\))?\.json$")
_AUDIO = (".wav", ".m4a", ".mp3", ".mp4", ".aac", ".flac", ".ogg", ".opus", ".webm", ".mov")


def _es_weekly(txt):
    return bool(txt and _RE_WEEKLY.search(txt) and _RE_BBXG.search(txt))


def _semana(hoy):
    lunes = hoy - datetime.timedelta(days=hoy.weekday())
    return lunes, lunes + datetime.timedelta(days=6)


def _fecha_nombre(f):
    m = re.match(r"(\d{8})_", f)
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def _weekly_semana(ahora=None):
    ahora = ahora or datetime.datetime.now()
    lunes, domingo = _semana(ahora.date())
    out = {"semana": "S%02d" % lunes.isocalendar()[1], "lunes": lunes.isoformat(),
           "hoy": ahora.date().isoformat(), "hoy_es_lunes": ahora.weekday() == 0,
           "evento": None, "fuentes": [], "audio_pendiente": [], "estado": None}
    # evento en el calendario (availability.json, lo escribe calendar_export)
    try:
        av = json.load(open(AVAIL, encoding="utf-8"))
        for b in av.get("busy_blocks", []):
            ini = str(b.get("start") or "")
            if not _es_weekly(b.get("titulo")) or len(ini) < 10:
                continue
            d = datetime.date.fromisoformat(ini[:10])
            if lunes <= d <= domingo:
                out["evento"] = {"inicio": ini, "titulo": b.get("titulo"),
                                 "pasado": ini <= ahora.strftime("%Y-%m-%dT%H:%M"),
                                 "es_hoy": d == ahora.date()}
                break
    except Exception as e:
        out["evento_error"] = str(e)[:120]
    # transcripciones ya indexadas (cabecera con el origen) y texto aun en entrada/
    for carpeta, sub in (("reuniones", REUNIONES), ("entrada", os.path.join(REUNIONES, "entrada"))):
        if not os.path.isdir(sub):
            continue
        for f in sorted(os.listdir(sub)):
            p = os.path.join(sub, f)
            if not os.path.isfile(p):
                continue
            d = _fecha_nombre(f) or datetime.date.fromtimestamp(os.path.getmtime(p))
            if not (lunes <= d <= domingo):
                continue
            if f.lower().endswith(_AUDIO):
                if carpeta == "entrada" and _es_weekly(f):
                    out["audio_pendiente"].append(f)
                continue
            if not f.endswith(".md"):
                continue
            try:
                cab = "".join(open(p, encoding="utf-8", errors="replace").readlines()[:12])
            except Exception:
                continue
            m = _RE_ORIGEN.search(cab)
            origen = m.group(1) if m else f
            if not (_es_weekly(origen) or _es_weekly(f)):
                continue
            low = (cab + f).lower()
            tipo = ("audio" if "whisper" in low else
                    "gemini" if ("gemini" in low or "notas:" in low) else "texto")
            out["fuentes"].append({"fichero": f, "carpeta": carpeta, "tipo": tipo,
                                   "fecha": d.isoformat(), "origen": origen,
                                   "palabras": len(open(p, encoding="utf-8", errors="replace").read().split())})
    if out["fuentes"]:
        out["estado"] = "con_fuentes"
    elif out["audio_pendiente"]:
        out["estado"] = "pendiente_transcripcion"
    elif out["evento"] and out["evento"]["pasado"]:
        out["estado"] = "sin_fuentes"
    elif out["evento"]:
        out["estado"] = "reunion_pendiente"
    else:
        out["estado"] = "sin_reunion_en_calendario"
    return out


def _cierre_ultimo():
    """Ultimo fichero que dejo la tarea de cierre en 00_Global (solo lectura)."""
    cands = []
    for f in os.listdir(GLOBAL):
        m = _RE_CIERRE.match(f)
        if m:
            cands.append((m.group(1), os.path.getmtime(os.path.join(GLOBAL, f)), f, m.group(2)))
    if not cands:
        return None
    _, _, f, sem = sorted(cands)[-1]
    try:
        datos = json.load(open(os.path.join(GLOBAL, f), encoding="utf-8"))
    except Exception as e:
        return {"fichero": f, "semana": sem, "error": "ilegible: %s" % str(e)[:120]}
    return {"fichero": f, "semana": sem, "datos": datos}


def _hoja_actual(wb):
    """La primera pestana (la mas reciente) entera, en texto."""
    if not wb.sheetnames:
        return None
    ws = wb[wb.sheetnames[0]]
    filas = [[("" if v is None else str(v)) for v in row]
             for row in ws.iter_rows(values_only=True) if any(v not in (None, "") for v in row)]
    return {"hoja": wb.sheetnames[0], "filas": filas}


def run(path_override=None):
    src = _localizar(path_override)
    if not src:
        # todavía no hay tracker (primera semana) o el Drive de EPH no está montado
        log("prep_feedback: sin tracker todavía (nada que extraer)")
        return None
    from openpyxl import load_workbook
    wb = load_workbook(src, read_only=True, data_only=True)
    hojas = []
    actual = _hoja_actual(wb)
    for name in wb.sheetnames:
        _hdr, filas, total = _hoja_feedback(wb[name])
        hojas.append({"hoja": name, "filas_totales": total,
                      "con_feedback": len(filas), "feedback": filas})
    wb.close()
    out = {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
           "fichero": src, "tracker": TRACKER,
           "hojas": hojas,
           "hoja_actual": actual,
           "weekly_semana": _weekly_semana(),
           "cierre_ultimo": _cierre_ultimo(),
           "nota": ("Feedback que Benjamin dejó en la columna '%s' del tracker. "
                    "El Prep Weekly DEBE cerrar el bucle sobre estas líneas antes de "
                    "escribir la hoja nueva." % FEEDBACK_HDR)}
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    tot = sum(h["con_feedback"] for h in hojas)
    log("prep_feedback: %d hoja(s), %d línea(s) con feedback -> %s" % (len(hojas), tot, os.path.basename(OUT)))
    return OUT


if __name__ == "__main__":
    import sys
    print(run(sys.argv[1] if len(sys.argv) > 1 else None))
