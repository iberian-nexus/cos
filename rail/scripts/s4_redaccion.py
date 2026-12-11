#!/usr/bin/env python3
"""AI-CoS — redaccion neutra aprendida para el filtro S4 (18/11/2026, COS-20261109-S1).

Cuando el filtro de confidencialidad retiene un entregable por un falso positivo
(p. ej. "Iberian Nexus" dentro de un documento de EPH), el Medico lo reescribe, lo
libera y apunta la sustitucion en 2_Ajustes/S4_redaccion_neutra.jsonl. Este modulo
aplica esas sustituciones EXACTAS al contenido de todo entregable de EPH o WM antes
de que pase el filtro, para que el mismo fallo no vuelva, venga del proceso que venga.

No relaja el filtro: solo cambia frases ya aprendidas; lo demas se filtra igual.
Cada cambio queda en 00_Global/S4_redaccion_log.jsonl (lo lee el Medico para su parte).

Regla (una linea JSON): {"buscar": "Iberian Nexus", "poner": "la sociedad de Benjamin",
 "ws_destino": ["eph","wm"], "origen": "...", "fecha": "YYYY-MM-DD", "activa": true}
Comparacion sin distinguir mayusculas y por palabra completa; las reglas largas van primero.
"""
import datetime, json, os, re

from config import AICOS_ROOT, log

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
REGLAS = os.path.join(AICOS_ROOT, "2_Ajustes", "S4_redaccion_neutra.jsonl")  # D9
REGISTRO = os.path.join(GLOBAL, "S4_redaccion_log.jsonl")
_CACHE = {"mtime": None, "reglas": []}


def reglas(ws):
    ws = (ws or "").lower()
    try:
        mt = os.path.getmtime(REGLAS)
    except OSError:
        return []
    if _CACHE["mtime"] != mt:
        rs = []
        for line in open(REGLAS, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("activa", True) and str(r.get("buscar", "")).strip() and "poner" in r:
                rs.append(r)
        rs.sort(key=lambda r: -len(r["buscar"]))
        _CACHE.update({"mtime": mt, "reglas": rs})
    return [r for r in _CACHE["reglas"]
            if ws in [str(w).lower() for w in (r.get("ws_destino") or ["eph", "wm"])]]


def _patron(buscar):
    return re.compile(r"(?<!\w)" + re.escape(buscar.strip()) + r"(?!\w)", re.IGNORECASE)


def aplicar_texto(texto, ws, cuenta=None):
    if not isinstance(texto, str) or not texto:
        return texto
    for r in reglas(ws):
        nuevo, n = _patron(r["buscar"]).subn(r["poner"], texto)
        if n:
            texto = nuevo
            if cuenta is not None:
                cuenta[r["buscar"]] = cuenta.get(r["buscar"], 0) + n
    return texto


def aplicar_obj(obj, ws, cuenta=None):
    """Recorre un spec JSON (dict/list/str) y sustituye en todos los textos."""
    if isinstance(obj, str):
        return aplicar_texto(obj, ws, cuenta)
    if isinstance(obj, list):
        return [aplicar_obj(x, ws, cuenta) for x in obj]
    if isinstance(obj, dict):
        return {k: (aplicar_obj(v, ws, cuenta) if k not in ("buscar", "base", "biblioteca", "origen") else v)
                for k, v in obj.items()}
    return obj


def registrar(entregable, ws, cuenta, via):
    if not cuenta:
        return
    try:
        with open(REGISTRO, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                                "entregable": entregable, "ws": ws, "via": via,
                                "cambios": cuenta}, ensure_ascii=False) + "\n")
        log("s4_redaccion %s (%s): %s" % (entregable, via, cuenta))
    except Exception as e:
        log("s4_redaccion AVISO registro: %s" % e)


def aplicar_fichero_texto(path, ws):
    """Para entregables de texto de la cola (.md, .txt, .csv): reescribe en sitio."""
    if not path.lower().endswith((".md", ".txt", ".csv")):
        return {}
    try:
        t = open(path, encoding="utf-8").read()
    except Exception:
        return {}
    cuenta = {}
    n = aplicar_texto(t, ws, cuenta)
    if cuenta:
        tmp = path + ".s4tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(n)
        os.replace(tmp, path)
        registrar(os.path.basename(path), ws, cuenta, "cola")
    return cuenta
