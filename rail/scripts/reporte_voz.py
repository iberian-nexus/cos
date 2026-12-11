"""reporte_voz.py — Reporte de trabajo por VOZ (13/10/2026, encargo de Benjamin, tarea COS-20261013-S1).

Para la semana de viajes: Benjamin trabaja las tareas por audio con el Mac APAGADO.
La voz no tiene shell; solo lee ficheros del Drive por ID con read_file_content.
Por eso el reporte es un .docx de NOMBRE FIJO en 00_Global (sobrescribir conserva el
fileId de Drive) y lleva TODO el contexto de cada tarea: no hay que abrir nada más.

Reglas de Benjamin:
  - las tres unidades (EPH, WM, NEX y COS);
  - primero lo que depende de él, incluidos los terceros a los que puede empujar;
    después lo que solo espera a otros, para repasar;
  - en voz no se leen códigos de tarea ni cifras sueltas en los títulos: el título
    va limpio y el ID solo al final de cada ficha, para escribir el delta remoto;
  - las tarjetas O…/P… de ClickUp no son tareas y no salen.

Se regenera en cada pasada dentro de la ventana (VENTANA) y solo se reescribe si el
contenido cambió. Fuera de la ventana no hace nada. `python3 reporte_voz.py --forzar`
lo genera ya.
"""
import os, re, sys, json, hashlib, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sesion_delta as sd
from remotos import huella as _huella   # 16/10 (Medico): la huella va en cada ficha

VENTANA = ("2026-10-13", "2026-10-25")          # semana de viajes; ampliar aquí si Benjamin lo pide
SALIDAS = [os.path.join(sd.ROOT, "1_Hoy", "CoS_Reporte_Voz_%d.docx" % i) for i in (1, 2)]  # D9: 1_Hoy;  # nombres FIJOS, sin fecha, a propósito (fileId estable)
PRESUPUESTO = 25500   # caracteres REALES por parte. 15/10: read_file_content corta hacia ~28k reales (el markdown añade marcado); margen 10%
ESTADO = os.path.join(sd.GLOBAL, "reporte_voz_estado.json")
# 16/10/2026: copias traidas (00_Global/_traidos/) con su fileId de Drive, para que la voz las lea por ID sin buscar.
# Lo escribe una sesion con Mac/conector (no el rail). Formato: [{"titulo", "id", "tarea"}].
DOCS = os.path.join(sd.GLOBAL, "reporte_voz_documentos.json")


def _docs():
    try:
        return [d for d in json.load(open(DOCS)) if d.get("id")]
    except Exception:
        return []

ACCION = {"next", "in_progress", "review", "inbox"}
ESPERA = {"waiting"}
APARCADO = {"postponed", "later"}
WS_NOMBRE = {"EPH": "Ephemerall Energy", "WM": "WhyMalaga", "NEX": "Iberian Nexus", "COS": "Sistema CoS"}
EMPUJABLE = re.compile(r"reclam|insist|record|seguimiento|llamar|perseguir|empuj|pedir|^\s*benjamin", re.I)
SAMMEL = re.compile(r"^\s*[OP]\d{5}_")


def _txt(v, n):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    return (v[:n].rsplit(" ", 1)[0] + "…") if len(v) > n else v


def _ultimo_comentario(c):
    partes = re.split(r"(?=\[\d\d/\d\d)", str(c or ""))
    partes = [p.strip() for p in partes if p.strip()]
    return partes[-1] if partes else ""


def _dias(dl, hoy):
    try:
        return (datetime.date.fromisoformat(str(dl)[:10]) - hoy).days
    except Exception:
        return None


def _cuando(dl, hoy):
    d = _dias(dl, hoy)
    if d is None:
        return "sin fecha"
    if d < 0:
        return "vencida hace %d días" % -d if d < -1 else "vencida ayer"
    return {0: "vence hoy", 1: "vence mañana"}.get(d, "vence el %s" % datetime.date.fromisoformat(str(dl)[:10]).strftime("%d/%m"))


def _clasificar(tasks, hoy):
    a, b, c = [], [], []
    for t in tasks.values():
        e = t.get("estado")
        if SAMMEL.match(str(t.get("titulo") or "")):
            continue
        if e in ACCION:
            a.append(t)
        elif e in ESPERA:
            (a if EMPUJABLE.search(str(t.get("siguiente_accion") or "")) else b).append(t)
        elif e in APARCADO:
            c.append(t)
    def clave(t):
        d = _dias(t.get("deadline"), hoy)
        # Lo del sistema CoS va al final: en el coche se trabaja negocio, no fontanería.
        return (1 if t.get("ws") == "COS" else 0, 0 if d is not None and d <= 2 else 1,
                -(t.get("score") or 0), d if d is not None else 999)
    a.sort(key=clave); b.sort(key=clave)
    c.sort(key=lambda t: str(t.get("deadline") or "9999"))
    return a, b, c


def _campos(t, hoy, larga=True):
    """Texto exacto de la ficha (lo mismo que se escribe y lo que se mide)."""
    ws = WS_NOMBRE.get(t.get("ws"), t.get("ws") or "")
    titulo = _txt(t.get("titulo"), 140)
    meta = "%s · %s · estado %s" % (ws, _cuando(t.get("deadline"), hoy), t.get("estado"))
    campos = [("Qué falta", t.get("siguiente_accion"), 380 if larga else 60)]
    if larga:
        nota = t.get("nota_cos") or t.get("nota") or ""
        if "clickup_ingress" in nota[:60]:      # texto de máquina, no aporta en voz
            nota = ""
        campos += [("Lo último que dijiste", _ultimo_comentario(t.get("comentario_benjamin")), 200),
                   ("Lo que sabe el CoS", nota, 170),
                   ("Entregable", t.get("entregable"), 120)]
    campos = [(e, _txt(v, n)) for e, v, n in campos]
    return titulo, meta, [(e, v) for e, v in campos if v]


def _largo(t, hoy, larga=True):
    titulo, meta, campos = _campos(t, hoy, larga)
    # +80: número, "Referencia para el delta: ID · huella H" y el marcado que añade el conector
    return len(titulo) + len(meta) + sum(len(e) + len(v) + 4 for e, v in campos) + 80


def _ficha(doc, t, hoy, n, larga=True):
    titulo, meta, campos = _campos(t, hoy, larga)
    doc.add_heading("%d. %s" % (n, titulo), level=3)
    p = doc.add_paragraph()
    p.add_run(meta).italic = True
    for etiqueta, v in campos:
        q = doc.add_paragraph()
        q.add_run(etiqueta + ": ").bold = True
        q.add_run(v)
    # 16/10/2026 (Medico, orden de Benjamin): la huella junto a la referencia. Antes la sesion de
    # voz tenia que buscarla en TAREAS_ABIERTAS.xlsx y acababa escribiendo "FALTA_HUELLA".
    doc.add_paragraph("Referencia para el delta: %s · huella %s" % (t.get("id"), _huella(t))).runs[0].font.size = None


def _nuevo(titulo, sub):
    from docx import Document
    d = Document()
    d.add_heading(titulo, level=1)
    d.add_paragraph(sub)
    return d


def generar(hoy=None):
    hoy = hoy or sd._ahora().date()
    tasks = sd._master()
    a, b, c = _clasificar(tasks, hoy)
    cab = ("Generado el %s. %d tareas que dependen de ti, %d en espera de otros, %d aparcadas. "
           "Para cambiar una tarea: un fichero nuevo en todo_deltas/remotos/ con la referencia y la huella "
           "que van al final de su ficha (no hace falta abrir TAREAS_ABIERTAS.xlsx). "
           "Estados válidos, escritos así: %s. Plantilla: "
           '{"resumen": "...", "ops": [{"op": "update", "id": "<referencia>", "huella": "<huella>", '
           '"estado": "...", "comentario_benjamin": "...", "nota_cos": "..."}]}. '
           "Una sola op por tarea y sesión; los campos que no cambian, fuera."
           % (sd._ahora().strftime("%d/%m/%Y a las %H:%M"), len(a), len(b), len(c),
              ", ".join(sorted(sd.ESTADOS))))
    d1 = _nuevo("Reporte de voz · Parte 1 de 2", cab)
    docs = _docs()
    if docs:
        d1.add_heading("Documentos para leer (abrir con read_file_content y su ID; no leer el ID en voz alta)", level=2)
        for d in docs:
            d1.add_paragraph("%s — tarea %s — ID: %s" % (d.get("titulo"), d.get("tarea", "-"), d["id"]), style="List Bullet")
    d1.add_heading("Bloque 1 · Depende de ti (incluye a quién puedes empujar)", level=2)
    usado, i = 0, 0
    usado = len(cab) + sum(len(str(d.get("titulo"))) + len(str(d.get("tarea"))) + 60 for d in docs) + (120 if docs else 0)  # cabecera y documentos cuentan
    while i < len(a) and usado + _largo(a[i], hoy) <= PRESUPUESTO:
        _ficha(d1, a[i], hoy, i + 1); usado += _largo(a[i], hoy); i += 1
    d1.add_paragraph("Sigue en la Parte 2, desde la tarea %d." % (i + 1) if i < len(a) else "Fin del bloque 1.")
    d2 = _nuevo("Reporte de voz · Parte 2 de 2", cab)
    # Parte 2 también con tope: lo que no cabe se dice en voz alta, nunca se corta a media frase.
    u2, fuera = 0, {"mías": 0, "en espera": 0, "aparcadas": 0}
    if i < len(a):
        d2.add_heading("Bloque 1 (continuación) · Depende de ti", level=2)
        for j in range(i, len(a)):
            larga = a[j].get("ws") != "COS"   # fontanería del CoS: ficha corta (en el coche se trabaja negocio)
            if u2 + _largo(a[j], hoy, larga) > PRESUPUESTO:
                fuera["mías"] += 1; continue
            _ficha(d2, a[j], hoy, j + 1, larga); u2 += _largo(a[j], hoy, larga)
    d2.add_heading("Bloque 2 · Esperando a otros, para repasar", level=2)
    for k, t in enumerate(b, 1):
        if u2 + _largo(t, hoy, False) > PRESUPUESTO:
            fuera["en espera"] += 1; continue
        _ficha(d2, t, hoy, k, larga=False); u2 += _largo(t, hoy, False)
    d2.add_heading("Bloque 3 · Aparcadas (solo título y fecha)", level=2)
    for t in c:
        linea = "%s — %s, %s" % (_txt(t.get("titulo"), 120), WS_NOMBRE.get(t.get("ws"), t.get("ws")),
                                 _cuando(t.get("deadline"), hoy))
        if u2 + len(linea) + 10 > PRESUPUESTO:
            fuera["aparcadas"] += 1; continue
        d2.add_paragraph(linea, style="List Bullet"); u2 += len(linea) + 10
    resto = ", ".join("%d %s" % (v, k) for k, v in fuera.items() if v)
    d2.add_paragraph("FIN DEL REPORTE. " + ("No caben aquí: %s. Están en TAREAS_ABIERTAS.xlsx." % resto if resto
                                            else "Están todas las tareas."))
    firma_docs = json.dumps(_docs(), sort_keys=True)
    firma = hashlib.sha1(json.dumps([[t.get("id"), t.get("estado"), t.get("siguiente_accion"),
                                      t.get("comentario_benjamin"), t.get("deadline"), _huella(t)] for t in a + b + c] + [firma_docs],
                                    ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return [d1, d2], firma, (len(a), len(b), len(c))


def run(forzar=False):
    hoy = sd._ahora().date()
    # 09/11/2026 (Benjamin): el reporte de voz ya no depende de una semana de viaje; esta siempre
    # activo (VENTANA queda solo como referencia historica). Sin cambios, se reescribe igual cada
    # 3 h para que la cabecera "Generado el" no lo haga parecer viejo en la sesion de voz.
    docs, firma, n = generar(hoy)
    try:
        _e = json.load(open(ESTADO))
        prev, gen_prev = _e.get("firma"), _e.get("generado")
    except Exception:
        prev, gen_prev = None, None
    try:
        edad_h = (sd._ahora() - datetime.datetime.fromisoformat(gen_prev)).total_seconds() / 3600
    except Exception:
        edad_h = 9999
    if prev == firma and all(os.path.exists(x) for x in SALIDAS) and not forzar and edad_h < 3:
        return {"ok": True, "detalle": "sin cambios"}
    import io
    for doc, salida in zip(docs, SALIDAS):
        buf = io.BytesIO()
        doc.save(buf)
        # Sobrescribir el MISMO fichero (sin rename ni temporal) para que Drive conserve el fileId.
        with open(salida, "wb") as g:
            g.write(buf.getvalue())
    json.dump({"firma": firma, "generado": sd._ahora().isoformat(timespec="seconds"), "n": n},
              open(ESTADO, "w"))
    return {"ok": True, "detalle": "reporte voz: %d mías, %d en espera, %d aparcadas" % n}


if __name__ == "__main__":
    print(run(forzar="--forzar" in sys.argv))
