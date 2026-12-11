"""Reuniones y notas de voz juzgadas en el Mac (11/12/2026, decisión de Benjamin, D7).

Hasta hoy las transcripciones de 00_Global/reuniones/ las leía el Scan una vez al día
(L-V 12:53). Ahora las lee el juez del Mac en cada pasada del pipeline, con el crédito
API (llm.preguntar_json, proposito "reuniones"). El Scan de L-V sigue de reserva: si el
juez no está disponible (sin clave, tope mensual, error de crédito) esta etapa no hace
nada y la transcripción sigue en `sin_procesar` para el Scan.

Qué hace con cada transcripción (las mismas reglas que tenía el Scan, sección 4):
- tareas nuevas: solo compromisos inequívocos DE BENJAMIN con resultado comprobable.
  ID <WS>-YYYYMMDD-R<n> (fecha de la reunión). Deadline: la dicha o +7 días ("Frist
  puesta por el CoS"). Los compromisos de terceros no son tareas (L79).
- notas en tareas abiertas cuando el compromiso ya existe.
- cierres: solo si Benjamin dice en primera persona que ya lo hizo, con cita literal.
  Nunca cierra tareas con tarjeta de ClickUp (eso es del Médico): van a dudas.
- dudas: salen en Hoy (00_Global/reuniones_dudas.json, lo pinta tablero.py).
- acuse con título y tipo en reuniones/acuses/<md>.ok (el Mac renombra la transcripción).

Control anti-invención: toda cita tiene que estar de verdad en la transcripción. Si no
está, la tarea o el cierre no se aplican y pasan a dudas.
"""
import datetime, json, os, re, unicodedata

from config import AICOS_ROOT, log
import llm

G = os.path.join(AICOS_ROOT, "00_Global")
BASE = os.path.join(AICOS_ROOT, "5_Reuniones")  # D9
ACUSES = os.path.join(BASE, "acuses")
INDICE = os.path.join(G, "reuniones_index.json")
TODO = os.path.join(G, "master_todo.json")
DELTAS = os.path.join(G, "todo_deltas")
DUDAS = os.path.join(G, "reuniones_dudas.json")
MAX_POR_PASADA = 3
MAX_CARACTERES = 90000
WS_VALIDOS = ("EPH", "WM", "NEX")
CERRADOS = ("done", "cancelled", "archived")

SISTEMA = """Eres el Chief of Staff de Benjamin Bartsch (Málaga). Lees la transcripción de una
reunión o de una nota de voz y propones qué entra en su lista de tareas. Sus tres
workspaces: EPH = Ephemerall Energy (es Managing Director; socio Xavier Gil "Xavi"),
WM = WhyMalaga (inmobiliaria, socio Borja), NEX = Iberian Nexus Consulting (su asesoría
propia; también su contabilidad y fiscalidad).

Tipo: "(nota de voz)" en la cabecera = Benjamin dictando: cada encargo que se haga a sí
mismo es tarea. "(reunion)" = conversación con terceros: busca compromisos. Si el
contenido contradice la cabecera, manda el contenido y dilo en "tipo".

Qué entra como tarea: SOLO lo inequívoco. Un compromiso DE BENJAMIN con un resultado que
se pueda comprobar (título tipo "Oferta a X enviada", nunca "Ver tema X"). Deadline: la
fecha que se dijo (convierte las relativas con la fecha de la reunión); si nadie dijo
fecha, pon 7 días desde la reunión y "frist_cos": true. Si el compromiso ya está en una de
las tareas abiertas que te paso, NO es tarea nueva: va en "notas_en_tareas" con su id.
Compromisos de terceros (Xavi, Borja, Frank, un cliente…) NO son tareas. Excepción: algo
que Benjamin pidió y espera o dice que va a seguir; entonces es suya, con su verbo
("Recibir X de Y y revisarlo"). Si no está claro, va a "dudas".
Workspace: el de la tarea. Si dudas entre dos, no la crees: va a "dudas".
Cierres: solo si Benjamin dice en primera persona que YA hizo algo ("ya se lo mandé") y
encaja con una tarea abierta de la lista. Ambiguo o nombre que puede estar mal
transcrito: a "dudas".
Whisper se inventa nombres y cifras: ante la duda, pregunta en "dudas", no supongas.
"cita": copia LITERAL de la transcripción (entre 8 y 40 palabras), sin corregir nada. Se
comprueba con el texto: una cita que no esté tal cual invalida la propuesta.
"titulo_fichero": 3 a 6 palabras con el interlocutor o el asunto real.
Nombres que siempre son de un workspace (por el origen y la frontera de Benjamin): %s.
Escribe en español. Prohibido: "con calma" y equivalentes, guiones o rayas en medio de
frase como inciso, "no es X, sino Y", enumeraciones de tres."""

def _sistema():
    """SISTEMA con los nombres exclusivos de ~/cos/config/frontera.json (D6)."""
    try:
        fr = json.load(open(os.path.expanduser("~/cos/config/frontera.json")))
        pistas = "; ".join("%s = %s" % (ws, ", ".join(n)) for ws, n in (fr.get("exclusivos") or {}).items())
    except Exception:
        pistas = "NEX = Iberian Nexus, Chargia, NetworkCore, Oriteral, Mila, JI Asesores; WM = WhyMalaga, Galaxia 31"
    return SISTEMA % pistas


ESQUEMA = """{
 "tipo": "reunion|nota",
 "titulo_fichero": "3-6 palabras",
 "tareas_nuevas": [{"ws": "EPH|WM|NEX", "titulo": "...", "siguiente_accion": "Benjamin: ...",
                    "deadline": "YYYY-MM-DD", "frist_cos": true, "prioridad": "High|Normal|Low",
                    "cita": "texto literal"}],
 "notas_en_tareas": [{"id": "<id de la lista>", "nota": "qué se dijo", "cita": "texto literal"}],
 "cierres": [{"id": "<id de la lista>", "cita": "texto literal"}],
 "dudas": ["pregunta cerrada para Benjamin"]
}"""


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def cita_valida(cita, texto_norm):
    """La cita tiene que estar en el texto. Se compara normalizada (sin tildes ni
    puntuación) y basta un tramo de 6 palabras seguidas si la cita es larga."""
    c = _norm(cita).split()
    if len(c) < 4:
        return False
    if " ".join(c) in texto_norm:
        return True
    if len(c) < 8:
        return False
    # cita larga con algún retoque: la mitad de sus tramos de 6 palabras tienen que estar
    tramos = [" ".join(c[i:i + 6]) for i in range(0, len(c) - 5)]
    return sum(1 for t in tramos if t in texto_norm) * 2 >= len(tramos)


def empresa_de_origen(texto):
    """D6 (11/12/2026): la empresa la dice el origen, no el modelo. Las notas de Gemini
    llegan de una cuenta concreta (`..._eph_gemini.md`, `_wm_`, `_nex_`). Una grabación
    propia, una nota de voz o un audio suelto no la dicen: None = sin confirmar."""
    m = re.search(r"Fichero origen:\s*`([^`]+)`", texto[:2000])
    if m:
        k = re.search(r"_(eph|wm|nex)_gemini", m.group(1).lower())
        if k:
            return {"eph": "EPH", "wm": "WM", "nex": "NEX"}[k.group(1)]
    return None


def _fecha_reunion(md):
    m = re.match(r"^(\d{8})_\d{4}_(\d{8})?", md)
    if m:
        f = m.group(2) or m.group(1)
        try:
            return datetime.datetime.strptime(f, "%Y%m%d").date()
        except ValueError:
            pass
    return datetime.date.today()


def _ids_reservados(tareas):
    ids = {t.get("id") for t in tareas}
    for n in os.listdir(DELTAS):
        if n.endswith(".json"):
            try:
                for op in (json.load(open(os.path.join(DELTAS, n))).get("ops") or []):
                    t = op.get("task") or op
                    if t.get("id"):
                        ids.add(t["id"])
            except Exception:
                pass
    return ids


def _nuevo_id(ws, fecha, reservados):
    n = 1
    while "%s-%s-R%d" % (ws, fecha.strftime("%Y%m%d"), n) in reservados:
        n += 1
    nid = "%s-%s-R%d" % (ws, fecha.strftime("%Y%m%d"), n)
    reservados.add(nid)
    return nid


def _parecido(a, b):
    try:
        import clickup_ingress
        return clickup_ingress.parecido_espejo(a, b)
    except Exception:
        return 0.0


def _guardar_dudas(nuevas):
    if not nuevas:
        return
    try:
        d = json.load(open(DUDAS))
    except Exception:
        d = {"dudas": []}
    d["dudas"] = (d.get("dudas") or []) + nuevas
    corte = (datetime.date.today() - datetime.timedelta(days=14)).isoformat()
    d["dudas"] = [x for x in d["dudas"] if x.get("fecha", "") >= corte][-40:]
    d["generado"] = datetime.datetime.now().isoformat(timespec="seconds")
    tmp = DUDAS + ".tmp"
    json.dump(d, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, DUDAS)


def _config_juez():
    try:
        c = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")))
        return str((c.get("reuniones") or {}).get("juez") or "scan").lower()
    except Exception:
        return "scan"


def procesar(md, tareas, reservados, hoy_txt):
    """Juzga una transcripción. Devuelve (ops, dudas, acuse) o lanza ValueError con motivo."""
    ruta = os.path.join(BASE, md)
    texto = open(ruta, encoding="utf-8", errors="replace").read()
    recorte = ""
    if len(texto) > MAX_CARACTERES:
        texto = texto[:MAX_CARACTERES]
        recorte = "\n[transcripción recortada a %d caracteres]" % MAX_CARACTERES
    abiertas = [t for t in tareas if t.get("estado") not in CERRADOS and t.get("ws") in WS_VALIDOS
                and not t.get("archivado")]
    lista = "\n".join("- %s [%s · %s] %s" % (t.get("id"), t.get("ws"), t.get("estado"),
                                             (t.get("titulo") or "")[:140]) for t in abiertas)
    fecha = _fecha_reunion(md)
    ws_origen = empresa_de_origen(texto)
    usuario = ("FICHERO: %s\nFECHA DE LA REUNIÓN: %s\nHOY: %s\n\nTAREAS ABIERTAS:\n%s\n\n"
               "TRANSCRIPCIÓN:\n%s%s" % (md, fecha.isoformat(), hoy_txt, lista, texto, recorte))
    dato, motivo = llm.preguntar_json(_sistema(), usuario, esquema_pista=ESQUEMA, proposito="reuniones")
    if dato is None:
        raise ValueError(motivo)
    tnorm = _norm(texto)
    por_id = {t.get("id"): t for t in tareas}
    ops, dudas = [], []
    sello = "[%s reuniones_juez]" % datetime.date.today().strftime("%d/%m")

    def duda(txt):
        dudas.append({"fecha": datetime.date.today().isoformat(), "fichero": md, "texto": str(txt)[:300]})

    for x in dato.get("tareas_nuevas") or []:
        ws = ws_origen or str(x.get("ws") or "").upper()
        tit = str(x.get("titulo") or "").strip()
        cita = x.get("cita") or ""
        if ws not in WS_VALIDOS or not tit:
            duda("¿De qué workspace es «%s»? (%s)" % (tit[:90], ws or "sin ws")); continue
        if not cita_valida(cita, tnorm):
            duda("Propuesta de tarea «%s» sin cita comprobable en la transcripción: ¿la creo?" % tit[:90]); continue
        # ya existe algo muy parecido en el mismo workspace: nota, no tarea
        gemela = next((t for t in abiertas if t.get("ws") == ws and _parecido(tit, t.get("titulo")) >= 0.8), None)
        if gemela:
            ops.append({"op": "update", "task": {"id": gemela["id"], "actualizada": hoy_txt,
                        "nota_cos": ((gemela.get("nota_cos") or "") + " | " if gemela.get("nota_cos") else "")
                        + "%s %s: «%s»" % (sello, md, cita[:300])}})
            continue
        dl = str(x.get("deadline") or "")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", dl):
            dl = (fecha + datetime.timedelta(days=7)).isoformat()
            x["frist_cos"] = True
        nota = "%s Reunión %s. Cita literal: «%s»." % (sello, md, cita[:400])
        if x.get("frist_cos"):
            nota += " Frist puesta por el CoS (7 días desde la reunión)."
        pr = x.get("prioridad") if x.get("prioridad") in ("High", "Normal", "Low") else "Normal"
        ops.append({"op": "add", "task": {
            "id": _nuevo_id(ws, fecha, reservados), "ws": ws, "titulo": tit[:200], "estado": "next",
            "prioridad": pr, "deadline": dl,
            "siguiente_accion": str(x.get("siguiente_accion") or ("Benjamin: " + tit))[:400],
            "nota": nota, "origen": "reuniones_juez (%s)" % md,
            "ws_sin_confirmar": ws_origen is None,
            "creada": hoy_txt, "actualizada": hoy_txt}})

    for x in dato.get("notas_en_tareas") or []:
        t = por_id.get(str(x.get("id") or ""))
        if not t or t.get("estado") in CERRADOS:
            continue
        if not cita_valida(x.get("cita") or "", tnorm):
            continue
        ops.append({"op": "update", "task": {"id": t["id"], "actualizada": hoy_txt,
                    "nota_cos": ((t.get("nota_cos") or "") + " | " if t.get("nota_cos") else "")
                    + "%s %s: %s «%s»" % (sello, md, str(x.get("nota") or "")[:200],
                                          str(x.get("cita") or "")[:250])}})

    for x in dato.get("cierres") or []:
        t = por_id.get(str(x.get("id") or ""))
        cita = x.get("cita") or ""
        if not t or t.get("estado") in CERRADOS:
            continue
        if not cita_valida(cita, tnorm):
            duda("¿Cierro %s («%s»)? La cita propuesta no está en la transcripción." % (t["id"], (t.get("titulo") or "")[:70])); continue
        if str(t.get("clickup_id") or "").strip():
            duda("¿Cierro %s («%s»)? En la reunión dices: «%s». Tiene tarjeta de ClickUp: la cierra el Médico o tú."
                 % (t["id"], (t.get("titulo") or "")[:70], cita[:160])); continue
        ops.append({"op": "update", "task": {"id": t["id"], "estado": "done", "actualizada": hoy_txt,
                    "siguiente_accion": "Cerrada por evidencia: %s, cita «%s»" % (md, cita[:200])}})

    for q in dato.get("dudas") or []:
        duda(q)

    tipo = dato.get("tipo") if dato.get("tipo") in ("reunion", "nota") else None
    titulo = str(dato.get("titulo_fichero") or "").strip()[:80]
    acuse = "".join(l + "\n" for l in (("titulo: " + titulo) if titulo else "",
                                        ("tipo: " + tipo) if tipo else "") if l)
    return ops, dudas, acuse


def run():
    if _config_juez() != "api":
        return {"ok": True, "motivo": "reuniones con el Scan (config)"}
    if not llm.disponible():
        return {"ok": True, "motivo": "juez no disponible: las reuniones esperan al Scan de reserva"}
    # La lista la calcula el juez: el indice esconde 2 h las nuevas para que el Scan de
    # reserva no las lea a la vez (reuniones_transcribe._reservada_al_juez).
    import reuniones_transcribe as rt
    acusados = {m for m in (rt._nombre_md(a) for a in os.listdir(ACUSES)) if m}
    pend = [f for f in sorted(os.listdir(BASE))
            if f.endswith(".md") and f != "LEEME.md" and f not in acusados]
    if not pend:
        return {"ok": True, "procesadas": 0}
    tareas = json.load(open(TODO)).get("tasks") or []
    reservados = _ids_reservados(tareas)
    hoy_txt = datetime.date.today().isoformat()
    todas_ops, todas_dudas, hechas, fallos = [], [], [], []
    for md in sorted(pend)[:MAX_POR_PASADA]:
        try:
            ops, dudas, acuse = procesar(md, tareas, reservados, hoy_txt)
        except Exception as e:
            fallos.append("%s: %s" % (md, str(e)[:160]))
            continue
        todas_ops += ops
        todas_dudas += dudas
        # 11/12/2026: dos transcripciones de la misma reunion (Marketlyzer) dieron dos
        # tareas casi iguales. Lo creado en esta pasada cuenta ya como tarea abierta.
        tareas = tareas + [o["task"] for o in ops if o.get("op") == "add"]
        hechas.append((md, acuse))
    if todas_ops:
        ahora = datetime.datetime.now()
        nombre = "%s_reuniones_delta.json" % ahora.strftime("%Y%m%d_%H%M%S")
        cuerpo = {"generado": ahora.isoformat(timespec="seconds"), "source": "reuniones_juez",
                  "resumen": "Reuniones juzgadas en el Mac: %s" % ", ".join(m for m, _ in hechas),
                  "ops": todas_ops}
        tmp = os.path.join(DELTAS, "." + nombre + ".tmp")
        json.dump(cuerpo, open(tmp, "w"), ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(DELTAS, nombre))
    _guardar_dudas(todas_dudas)
    # el acuse va al final: solo se acusa lo que ya dejó su delta escrito
    for md, acuse in hechas:
        with open(os.path.join(ACUSES, md + ".ok"), "w", encoding="utf-8") as f:
            f.write(acuse)
    r = {"ok": not fallos or bool(hechas), "procesadas": len(hechas), "ops": len(todas_ops),
         "dudas": len(todas_dudas), "quedan": max(0, len(pend) - MAX_POR_PASADA)}
    if fallos:
        r["fallos"] = fallos
        log("reuniones_juez: %d fallo(s): %s" % (len(fallos), "; ".join(fallos)[:300]))
    return r


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
