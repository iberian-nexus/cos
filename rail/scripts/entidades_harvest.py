#!/usr/bin/env python3
"""AI-CoS P08 (06/08/2026) — Cosecha determinista de entidades por workspace.

Mantiene 00_Global/entidades.json SIN trabajo manual: nombres y dominios que
entran por fuentes ESTRUCTURADAS quedan asignados al workspace del que vienen.
Regla anti-falso-positivo: una entidad vista en fuentes de >=2 workspaces pasa
a "compartida" y NUNCA bloquea. Los overrides de Benjamin (entregas forzadas)
tambien marcan compartida (via entidades_overrides.jsonl, escrito por
deliver_queue). El filtro que consume esta lista vive en deliver_queue.py.

UN FICHERO, UN ESCRITOR: entidades.json lo escribe SOLO este script.
Extraer nombres de texto libre es heuristica, no interpretacion perfecta:
la red dura independiente es el patron de IDs (en deliver_queue), que no
depende de esta lista."""
import json, os, re, datetime

from config import AICOS_ROOT, log

GLOBAL    = os.path.join(AICOS_ROOT, "00_Global")
SALIDA    = os.path.join(GLOBAL, "entidades.json")
OVERRIDES = os.path.join(AICOS_ROOT, "2_Ajustes", "entidades_overrides.jsonl")  # D9
MASTER    = os.path.join(GLOBAL, "master_todo.json")
DIGESTS   = {"EPH": os.path.join(AICOS_ROOT, "WS_Ephemerall", "inbox_digest.json"),
             "WM":  os.path.join(AICOS_ROOT, "WS_WhyMalaga", "inbox_digest.json")}

WS_NORM = {"EPH": "EPH", "WM": "WM", "NEX": "NEXUS", "NEXUS": "NEXUS",
           "COS": "COS", "TRD": "TRD", "TRADING": "TRD", "PERSONAL": "PERSONAL"}

STOP = set("""benjamin bartsch claude cos scan brief executor tablero entrada drive google gmail docs sheets
excel word pdf python mac macos clickup linkedin instagram whatsapp web app json xlsx pptx docx gdoc md
malaga málaga madrid espana españa spain alemania deutschland germany europa europe uk usa brasil mexico
méxico latam dach andalucia andalucía sevilla barcelona valencia torremolinos fuengirola marbella
lunes martes miercoles miércoles jueves viernes sabado sábado domingo enero febrero marzo abril mayo junio
julio agosto septiembre octubre noviembre diciembre monday tuesday january february march april may june
el la los las un una unos unas si sí no para con de del en es hay ver hoy ayer mañana esta este esto esa
ese aqui aquí alli allí segun según tras entre sobre desde hasta donde cuando como que porque pero
high low normal critical done next waiting review inbox later todo ok aviso nota tarea tareas fila
reunion reunión propuesta borrador informe lista carta email correo mail fichero carpeta objetivo
base regla paso fase caso datos deadline score idea urgente pendiente reunidos claude
grupo group team gmbh slu sl gbr ag inc llc ltd co kg
crear revisar preparar enviar leer llamar buscar decidir confirmar actualizar investigar desarrollar
oferta cliente clientes partner partners proveedor proveedores empresa empresas servicio servicios
aramark
seguro probable suponiendo hola proceso propiedad property imagen nivel manager users library meet scope
energy city international iberia torrejon governance briefs decks slides drives workshop microsoft
powerpoint business model click whats linked pagers proof evening network green cloud legal comunicacion
monetization incorporacion new listing lead llamada atendida entry exit earnings buch ordenes commercial
sales director managing executive committee facility management country solutions solution select
who we are why this now what each side brings the closest match three possible homes inside actually
contains apartamento piso torre puerto parque estudio ausbildung abs geteilte ablagen just walk out
notifications operator ownership models space grotesk instalar decision decisiones consecuencias
buscar identificar contactar mandar responder analizar disenar kick-off kickoff followup
follow-up one-pager onepager deck research shortlist longlist briefing intro respuesta seguimiento
son off task tasks due date changed from to fan zone
completada confirmado causa ninguna opcion solo cita ruta unit check guarda reautenticar oauth
min_horas hora horas dias semana semanas mes año presupuesto precio coste costes total resumen grid
detalle version""".split())
# 'aramark' NO deberia estar en stop — se quita abajo; en stop van solo genericos.
STOP.discard("aramark")

DOMINIOS_GENERICOS = {"gmail.com", "googlemail.com", "google.com", "outlook.com", "hotmail.com",
                      "yahoo.com", "icloud.com", "me.com", "clickup.com", "linkedin.com",
                      "docs.google.com", "calendly.com", "zoom.us", "microsoft.com", "apple.com"}

RE_NOMBRE = re.compile(r"\b([A-ZÁÉÍÓÚÜÑ][a-záéíóúüñ0-9'&-]{2,}(?:\s+[A-ZÁÉÍÓÚÜÑ][\w'&-]{1,})*)")


def _dominio(addr):
    m = re.search(r"@([\w.-]+)", addr or "")
    if not m:
        return None
    partes = m.group(1).lower().split(".")
    return ".".join(partes[-2:]) if len(partes) >= 2 else None


def _limpia(seq):
    """Recorta stopwords en los bordes de una secuencia capitalizada."""
    palabras = seq.split()
    while palabras and palabras[0].lower().strip(".&'-") in STOP:
        palabras.pop(0)
    while palabras and palabras[-1].lower().strip(".&'-") in STOP:
        palabras.pop()
    return " ".join(w.strip(".,'\u2019") for w in palabras).strip()


def _candidatos_texto(texto):
    out = {}
    # trocear por puntuacion de frase: una secuencia capitalizada nunca cruza un punto
    trozos = re.split(r"[.!?;:()\[\]{}\"«»""''|]+|\s[-—>]+\s", texto or "")
    for m in (mm for tz in trozos for mm in RE_NOMBRE.finditer(tz)):
        c = _limpia(m.group(1).strip())
        if not c or len(c) < 4:
            continue
        low = c.lower()
        if low in STOP or re.fullmatch(r"[\d\s.-]+", low):
            continue
        if re.match(r"^(eph|wm|nex|nexus|cos|trd)-", low):   # IDs de tarea: los cubre el regex del filtro
            continue
        multi = " " in c
        out.setdefault(low, {"nombre": c, "multi": multi, "n": 0})
        out[low]["n"] += 1
    return out


def run():
    vistos = {}   # clave -> {"nombre", "ws": set, "fuentes": set, "n": int, "multi": bool}

    def anota(clave, nombre, ws, fuente, n=1, multi=True):
        e = vistos.setdefault(clave, {"nombre": nombre, "ws": set(), "fuentes": set(), "n": 0, "multi": multi})
        e["ws"].add(ws); e["fuentes"].add(fuente); e["n"] += n
        e["multi"] = e["multi"] or multi

    # 1) Correo (estructurado): nombre y dominio del remitente -> ws de la cuenta
    for ws, path in DIGESTS.items():
        try:
            with open(path) as f:
                msgs = json.load(f).get("messages", [])
        except Exception:
            continue
        for m in msgs:
            frm = m.get("from", "")
            nombre = re.sub(r"<[^>]*>", "", frm).strip().strip('"')
            if nombre and nombre.lower() not in STOP and len(nombre) >= 4 and "@" not in nombre:
                anota(nombre.lower(), nombre, ws, "mail")
            dom = _dominio(frm)
            if dom and dom not in DOMINIOS_GENERICOS:
                anota(dom, dom, ws, "mail-dominio")

    # 2) Tareas: nombres propios en titulo/siguiente_accion/nota -> ws de la tarea
    try:
        with open(MASTER) as f:
            tasks = json.load(f).get("tasks", [])
    except Exception:
        tasks = []
    for t in tasks:
        ws = WS_NORM.get(str(t.get("ws", "")).upper())
        if not ws:
            continue
        texto = " . ".join(str(t.get(k, "") or "") for k in
                           ("titulo", "siguiente_accion", "nota", "comentario_benjamin"))
        for low, c in _candidatos_texto(texto).items():
            anota(low, c["nombre"], ws, "tarea", n=c["n"], multi=c["multi"])

    # 3) Overrides de Benjamin: "compartida" (global) o "ws_extra" (membresia por ws)
    try:
        SENSIBLES = set(x.lower() for x in json.load(open(os.path.join(GLOBAL, "entidades_sensibles.json"))))
    except Exception:
        SENSIBLES = set()
    forzadas, ws_extra = set(), {}
    if os.path.exists(OVERRIDES):
        with open(OVERRIDES) as f:
            for line in f:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                clave = o.get("entidad_clave")
                if not clave:
                    continue
                if o.get("accion") == "ws_extra":
                    ws_extra.setdefault(clave, set()).update(o.get("ws", []))
                else:
                    forzadas.add(clave)
    for clave, extra in ws_extra.items():
        if clave in vistos:
            vistos[clave]["ws"].update(extra)
            vistos[clave]["fuentes"].add("override")

    entidades = []
    for clave, e in vistos.items():
        # P08 fix (12/08): solo entidades MULTI-PALABRA (nombres/empresas reales) o
        # nombres sueltos de la lista curada entidades_sensibles.json. Las palabras
        # sueltas auto-cosechadas causaban falsos positivos masivos (Origen, Resto,
        # Ejecutar, Form...) que retenian entregables legitimos.
        if not e["multi"] and clave not in SENSIBLES:
            continue
        # >=3 ws = claramente generica; con 2 la MEMBRESIA ya da la precision
        # (bloquea solo al tercero). Override "compartida" = global explicito.
        compartida = len(e["ws"]) >= 3 or clave in forzadas
        entidades.append({"clave": clave, "nombre": e["nombre"], "ws": sorted(e["ws"]),
                          "compartida": compartida, "fuentes": sorted(e["fuentes"])})
    entidades.sort(key=lambda x: (x["compartida"], x["clave"]))

    out = {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
           "contrato": "el filtro de deliver_queue solo retiene entidades con compartida=false y ws ajeno al destino",
           "n": len(entidades), "entidades": entidades}
    tmp = SALIDA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SALIDA)
    log(f"entidades_harvest OK: {len(entidades)} entidades ({sum(1 for x in entidades if x['compartida'])} compartidas)")


if __name__ == "__main__":
    run()
