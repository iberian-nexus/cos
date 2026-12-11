#!/usr/bin/env python3
"""obsoletas.py — candidatas a tarea obsoleta, con su contexto, para la Weekly Review.

POR QUE EXISTE (02/10/2026, decision de Benjamin)
-------------------------------------------------
El CoS cerraba tareas por prueba mecanica (hilo enviado, ClickUp completado) pero
ninguna cuando una decision posterior la dejaba superada. El 01-02/10, en una sola
sesion, salieron una docena asi (Albacete en espera, Compass a la espera de Aramark,
el hito de Endesa aclarado...). Benjamin: «no se cierra nada y no tengo tiempo de
revisar: lo claramente superado se cierra, y si hay duda va a Hoy».

Reparto (Ley 2: el transporte es Python, el juicio es del LLM):
  · Este script NO juzga ni cierra. Solo filtra candidatas y les junta el contexto
    posterior (tareas mas nuevas de la misma entidad, actas, correos).
  · La Weekly Review (Opus, vie 17:00) juzga: cierra por delta las superadas con
    evidencia citada (tope 15) y deja las dudosas en YYYYMMDD_obsoletas_veredicto.json.
  · tablero.py pinta las dudosas en Hoy (seccion 🧹; la X cierra) y lo cerrado en 7 dias.

Escritor unico de 00_Global/OBSOLETAS_CANDIDATAS.json. 1x/dia.
"""
import json, os, re, datetime, glob

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPTS)
G = os.path.join(ROOT, "00_Global")
OUT = os.path.join(G, "OBSOLETAS_CANDIDATAS.json")
DIAS = 14
ABIERTOS = ("next", "review", "in_progress", "inbox", "waiting")
RE_SAMMEL = re.compile(r"^[OP]\d{5}_")
STOP = {"benjamin", "xavier", "xavi", "revisar", "enviar", "preparar", "definir", "cerrar", "pedir",
        "entrada", "automatica", "clickup", "ephemerall", "energy", "acta", "tarea", "seguimiento",
        "sobre", "para", "desde", "antes", "despues", "propuesta", "presentar", "reunion", "unidad",
        "service", "charging", "destination", "canal", "workshop", "partner", "network", "modelo", "oferta",
        # 15/10/2026 (Medico, limitacion del Executor 14/10): palabras de calendario, etiquetas y
        # palabras comunes en ingles que casaban actas sin relacion ("mail", "together", "october").
        "mail", "email", "prepare", "send", "together", "with", "from", "about", "meeting", "call",
        "follow", "update", "review", "lunes", "martes", "miercoles", "miércoles", "jueves", "viernes",
        "sabado", "sábado", "domingo", "monday", "tuesday", "wednesday", "thursday", "friday",
        "saturday", "sunday", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
        "septiembre", "octubre", "noviembre", "diciembre", "january", "february", "march", "april",
        "june", "july", "august", "september", "october", "november", "december"}
VENTANA = 400   # dos entidades distintas a <= VENTANA caracteres = mencion del mismo asunto
# 04/11/2026 (Medico, limitacion del Executor 03/11): con motivo 'evidencia', un acta solo cuenta
# si el par cercano incluye una entidad RARA (presente en <= RARO_PCT de las actas). 'madrid+juan',
# 'padel+brasil', 'australia+frank' casaban actas sin relacion: 12 candidatas, 0 cierres.
RARO_PCT = 0.08
RARO_MIN = 3

try:
    from config import log
except Exception:
    def log(m): print(m)


def _d(x):
    try:
        return datetime.date.fromisoformat(str(x)[:10])
    except Exception:
        return None


def _tokens(t):
    txt = " ".join(str(t.get(k) or "") for k in ("titulo",))
    txt = re.sub(r"^\s*(\[[^\]]{1,20}\]\s*)+", "", txt)   # etiquetas de origen: [MAIL], [CU]...
    toks = set()
    for w in re.findall(r"[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ\-]{3,}", txt):
        if w.lower() not in STOP and not RE_SAMMEL.match(w):
            toks.add(w.lower())
    return toks


def _pos(tk, low):
    """Posiciones de tk como palabra entera (no 'mail' dentro de 'email', ni 'maria' en 'primaria')."""
    return [m.start() for m in re.finditer(r"(?<!\w)" + re.escape(tk) + r"(?!\w)", low)]


def _cerca(toks, low, raros=None):
    """(i, a, b) si dos entidades DISTINTAS aparecen a <= VENTANA caracteres; None si no.
    15/10/2026: antes bastaban 2 entidades en cualquier punto del acta (subcadena), lo que
    casaba 'modular', 'excel', 'channel'... de conversaciones sin relacion (0 de 9 cerrables)."""
    hits = sorted((p, tk) for tk in toks for p in _pos(tk, low))
    for x in range(len(hits)):
        for y in range(x + 1, len(hits)):
            if hits[y][0] - hits[x][0] > VENTANA:
                break
            if hits[y][1] != hits[x][1] and (raros is None or hits[x][1] in raros or hits[y][1] in raros):
                return hits[x][0], hits[x][1], hits[y][1]
    return None


def construir(hoy=None):
    hoy = hoy or datetime.date.today()
    tasks = json.load(open(os.path.join(G, "master_todo.json"))).get("tasks", [])
    cands = []
    for t in tasks:
        if t.get("estado") not in ABIERTOS or RE_SAMMEL.match(str(t.get("titulo") or "")):
            continue
        dl, ac = _d(t.get("deadline")), _d(t.get("actualizada"))
        if t.get("estado") == "waiting" and dl and dl >= hoy:
            continue  # aparcada a proposito con fecha futura
        tocada = ac and (hoy - ac).days <= 7   # tocada esta semana: viva, aunque la fecha sea vieja
        if not tocada and ((dl and (hoy - dl).days > DIAS) or (ac and (hoy - ac).days > DIAS)):
            t["_motivo_cand"] = "parada"
            cands.append(t)
        elif not (t.get("comentario_benjamin") and ac and (hoy - ac).days < 14):
            # 13/10/2026 (Benjamin: «deberia haber sido cerrada»): tambien las vivas, pero
            # SOLO si hay evidencia posterior fuerte (acta o correo con >=2 entidades).
            t["_motivo_cand"] = "evidencia"
            cands.append(t)
    actas = sorted(glob.glob(os.path.join(ROOT, "5_Reuniones", "2026*.md")))
    correos = []
    try:
        for l in open(os.path.join(G, "evidencia_correo.jsonl")):
            correos.append(json.loads(l))
    except Exception:
        pass
    lows = {}
    for a in actas:
        try:
            lows[a] = open(a, errors="ignore").read()
        except Exception:
            pass
    _df = {}

    def raro(tk):
        if tk not in _df:
            _df[tk] = sum(1 for x in lows.values() if _pos(tk, x.lower()))
        return _df[tk] <= max(RARO_MIN, int(len(lows) * RARO_PCT))
    salida = []
    for t in cands:
        desde = _d(t.get("actualizada")) or _d(t.get("creada")) or hoy
        toks = _tokens(t)
        nuevas = []
        for o in tasks:
            if o is t or not toks or o.get("ws") != t.get("ws"):  # S4: solo el mismo workspace
                continue
            od = _d(o.get("actualizada")) or _d(o.get("creada"))
            if od and od > desde and (toks & _tokens(o)):
                nuevas.append({k: (str(o.get(k))[:220] if k == "siguiente_accion" else o.get(k))
                               for k in ("id", "estado", "titulo", "siguiente_accion", "actualizada")})
        ctx_actas = []
        # 17/10/2026 (Medico, opcion A de Benjamin 16/10, COS-20261015-S3): las actas solo son
        # evidencia para tareas EPH (frontera S4); WM/NEX/COS se juzgan por tareas y correos.
        for a in (actas if t.get("ws") == "EPH" else []):
            fd = _d("%s-%s-%s" % (os.path.basename(a)[:4], os.path.basename(a)[4:6], os.path.basename(a)[6:8]))
            if not fd or fd <= desde or not toks:
                continue
            txt = lows.get(a)
            if txt is None:
                continue
            low = txt.lower()
            c = _cerca(toks, low, {tk for tk in toks if raro(tk)} if t.get("_motivo_cand") == "evidencia" else None)
            if not c:
                continue
            i = c[0]
            ctx_actas.append({"acta": os.path.basename(a), "clave": c[1] + "+" + c[2],
                              "extracto": " ".join(txt[max(0, i - 120):i + VENTANA + 100].split())})
        ctx_correo = []
        for c in correos:
            try:
                cd = datetime.datetime.strptime(c.get("fecha", "")[:16].strip(), "%a, %d %b %Y").date()
            except Exception:
                cd = None
            blob = (c.get("asunto", "") + " " + c.get("con", "")).lower()
            if cd and cd > desde and sum(1 for tk in toks if _pos(tk, blob)) >= 2:
                ctx_correo.append({k: c.get(k) for k in ("direccion", "fecha", "con", "asunto")})
        if t.get("_motivo_cand") == "evidencia" and not (ctx_actas or ctx_correo):
            continue
        salida.append({
            "motivo_candidata": t.get("_motivo_cand"),
            "tarea": {k: (str(t.get(k))[:500] if isinstance(t.get(k), str) else t.get(k))
                      for k in ("id", "ws", "titulo", "estado", "prioridad", "deadline", "actualizada",
                                "siguiente_accion", "comentario_benjamin", "clickup_id")},
            "entidades": sorted(toks),
            "tareas_posteriores": nuevas[:6],
            "actas_posteriores": ctx_actas[-3:],
            "correos_posteriores": ctx_correo[-3:],
        })
    salida.sort(key=lambda x: (str(x["tarea"].get("deadline") or "9999")))
    return {"generado": datetime.datetime.now().isoformat(timespec="seconds"), "dias": DIAS,
            "n": len(salida), "candidatas": salida}


def run():
    hoy = datetime.date.today()
    if os.path.exists(OUT) and datetime.date.fromtimestamp(os.path.getmtime(OUT)) == hoy:
        return
    res = construir(hoy)
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    log("obsoletas: %d candidatas" % res["n"])


if __name__ == "__main__":
    import sys
    if "--dry" in sys.argv:
        r = construir()
        print(r["n"], "candidatas")
        for c in r["candidatas"][:6]:
            print(c["tarea"]["id"], c["entidades"], "| post:", [x["id"] for x in c["tareas_posteriores"]],
                  "| actas:", [x["acta"][:30] for x in c["actas_posteriores"]], "| correos:", len(c["correos_posteriores"]))
    else:
        run()
