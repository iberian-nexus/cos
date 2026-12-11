#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ws_frontera.py: segunda llave de la regla «en ClickUp no entra nada que no sea EPH». 19/11/2026.

POR QUE EXISTE. La primera llave (clickup_ingress._altas y clickup_sync miran ws == "EPH")
se fia de una etiqueta. Esa etiqueta la pone un modelo al leer una transcripcion, y el
29/10 etiqueto como EPH una llamada sobre Chargia/NetworkCore (Iberian Nexus) porque
hablaba de operadores de carga. El `if` dejo pasar la tarjeta 124ebdj21c6 y estuvo
tres semanas en el ClickUp de Xavier. El 02/10 paso lo mismo con Oriteral (124ebdhytyg).

QUE HACE. Mira el texto de la tarea (titulo, siguiente accion, notas) contra una lista
de entidades que solo pueden ser NEX o WM. Si aparece una, la tarea NO va a ClickUp,
diga lo que diga su ws, y queda escrita en 00_Global/ws_frontera_bloqueos.jsonl.

FALLA CERRADO. Si la lista no se puede leer, bloquea todo y lo dice. Un falso positivo
cuesta una tarjeta que no nace (se ve en el log y se decide en el chat). Un falso
negativo cuesta una cuenta de Iberian Nexus en el tablero de un socio.

La lista vive en 00_Global/ws_frontera_entidades.json y se amplia sin tocar codigo.
Nombres de pila sueltos (Victor, Martin, Jorge) NO van en la lista: hay varios Victor,
y el de Macco Robotics es EPH.
"""
import json, os, re, unicodedata, datetime

AICOS_ROOT = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
LISTA = os.path.join(GLOBAL, "ws_frontera_entidades.json")
LOG = os.path.join(GLOBAL, "ws_frontera_bloqueos.jsonl")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", s)


_cache = {"mtime": None, "patrones": None}


def _patrones():
    """[(regex, ws, termino)]. Lanza excepcion si la lista no se puede usar."""
    mt = os.path.getmtime(LISTA)
    if _cache["mtime"] == mt and _cache["patrones"] is not None:
        return _cache["patrones"]
    with open(LISTA, encoding="utf-8") as f:
        d = json.load(f)
    pats = []
    for ws in ("NEX", "WM"):
        for termino in d.get(ws) or []:
            t = _norm(termino).strip()
            if len(t) < 3:
                continue
            pats.append((re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])"), ws, termino))
    if not pats:
        raise ValueError("la lista no tiene ningun termino")
    _cache.update(mtime=mt, patrones=pats)
    return pats


def bloquea(*textos):
    """(True, [(termino, ws), ...]) si algun texto nombra una entidad NEX/WM.
    (True, [("LISTA_ILEGIBLE", motivo)]) si no se puede comprobar. (False, []) si pasa."""
    try:
        pats = _patrones()
    except Exception as e:
        return True, [("LISTA_ILEGIBLE", "%s: %s" % (LISTA, e))]
    texto = _norm(" | ".join(str(t) for t in textos if t))
    hits = [(termino, ws) for rx, ws, termino in pats if rx.search(texto)]
    return bool(hits), hits


def registrar(tarea_id, donde, hits, titulo=None):
    linea = {"fecha": datetime.datetime.now().isoformat(timespec="seconds"),
             "tarea": tarea_id, "titulo": titulo, "donde": donde,
             "entidades": [{"termino": a, "ws": b} for a, b in hits],
             "efecto": "no se escribe en ClickUp; decidir en el chat (cambiar ws o ampliar/corregir la lista)"}
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return linea


# ---------------------------------------------------------------------------
# Regla de Benjamin (19/11/2026): las tareas que salen de SUS grabaciones (audio
# transcrito en el Mac) no reciben tarjeta automatica. Esas reuniones no traen
# procedencia: el ws lo pone un modelo por el tema (asi entro la de Mexico).
# Las notas de Gemini de la cuenta EPH si la traen (calendario de Ephemerall).
# Sin fichero de origen localizable tambien se pide confirmacion (falla cerrado).
REUNIONES = os.path.join(AICOS_ROOT, "5_Reuniones")  # D9
CONFIRMADAS = os.path.join(GLOBAL, "clickup_ingress", "altas_confirmadas.json")
_RE_FICH = re.compile(r"(\d{8}_\d{4}_[A-Za-z0-9_\-.\u00c0-\u017f]+)")


def origen_reunion(t):
    """None si la tarea no sale de una reunion (ID sin -R<n>). Si sale:
    'eph_gemini' | 'grabacion' | 'desconocido', y el fichero encontrado."""
    if not re.search(r"-R\d+$", str(t.get("id") or "")):
        return None, None
    texto = " ".join(str(t.get(k) or "") for k in ("nota", "nota_cos", "siguiente_accion"))
    try:
        ficheros = sorted(f for f in os.listdir(REUNIONES) if f.endswith(".md"))
    except Exception:
        return "desconocido", None
    for tok in _RE_FICH.findall(texto):
        tok = tok[:-3] if tok.endswith(".md") else tok.rstrip(".")
        for f in ficheros:
            # el nombre citado es el de origen; el de reuniones/ se renombra. Comparten
            # el sello AAAAMMDD_HHMM del deposito.
            if f[:13] == tok[:13]:
                try:
                    with open(os.path.join(REUNIONES, f), encoding="utf-8", errors="ignore") as h:
                        cab = h.read(2500).lower()
                except Exception:
                    return "desconocido", f
                if "_eph_gemini" in cab or "cuenta eph" in cab:
                    return "eph_gemini", f
                return "grabacion", f
    return "desconocido", None


_cache_t = {"mtime": None, "rx": None}


def tercero_en_titulo(titulo):
    """20/11/2026 (Benjamin, COS-20261022-S2). Nombre del miembro del workspace con el
    que EMPIEZA el titulo ("Xavier Gil: ...", "Frank Markus (Australia): ..."), o None.
    Regla L79: el CoS no lleva tareas de terceros; una asi no recibe tarjeta a nombre
    de Benjamin sin su OK. Nombres en la clave TERCEROS_TITULO de la lista."""
    mt = os.path.getmtime(LISTA)
    if _cache_t["mtime"] != mt:
        with open(LISTA, encoding="utf-8") as f:
            nombres = [_norm(n).strip() for n in (json.load(f).get("TERCEROS_TITULO") or [])]
        nombres = sorted({n for n in nombres if len(n) >= 3}, key=len, reverse=True)
        _cache_t.update(mtime=mt, rx=re.compile(
            r"^\s*(%s)\s*(\([^)]*\))?\s*[:\-\u2013]" % "|".join(re.escape(n) for n in nombres))
            if nombres else None)
    m = _cache_t["rx"].match(_norm(titulo)) if _cache_t["rx"] else None
    return m.group(1) if m else None


def decision_alta(tid):
    """'si' | 'no' | None. La escribe clickup_pendientes.confirmar_alta (sesion_delta --alta)."""
    try:
        with open(CONFIRMADAS, encoding="utf-8") as f:
            return (json.load(f).get(str(tid)) or {}).get("decision")
    except Exception:
        return None


def revisar_alta(t):
    """Antes de crear una tarjeta. (None, None) = puede nacer.
    ('no', motivo) = Benjamin dijo que no. ('retener', motivo) = espera su OK."""
    dec = decision_alta(t.get("id"))
    if dec == "no":
        return "no", "Benjamin decidio que no va a ClickUp"
    if dec == "si":
        return None, None
    b, hits = bloquea(t.get("titulo"), t.get("siguiente_accion"), t.get("nota"),
                      t.get("nota_cos"), t.get("comentario_benjamin"))
    if b:
        return "retener", "nombra %s" % ", ".join("%s (%s)" % h for h in hits)
    try:
        _ter = tercero_en_titulo(t.get("titulo"))
    except Exception as _e:
        return "retener", "lista de terceros ilegible (%s)" % _e
    if _ter:
        return "retener", ("el titulo empieza por '%s': parece tarea de otro (regla L79). "
                           "Si es tuya: --alta <ID> si" % _ter)
    org, fich = origen_reunion(t)
    if org == "grabacion":
        return "retener", "sale de una grabacion propia (%s): el ws lo puso un modelo" % fich
    if org == "desconocido":
        return "retener", "sale de una reunion sin fichero de origen localizable"
    return None, None


if __name__ == "__main__":
    import sys
    print(json.dumps(bloquea(*sys.argv[1:]), ensure_ascii=False))
