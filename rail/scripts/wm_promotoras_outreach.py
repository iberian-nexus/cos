"""wm_promotoras_outreach.py — captación semanal de promotoras para WhyMalaga (WM).

Creado el 05/11/2026 a petición de Benjamin. Lo llama la tarea programada
"WM Promotoras - captación semanal" (martes) y se puede correr a mano.

Flujo con validación (decisión de Benjamin, 05/11/2026): ninguna promotora recibe
borrador sin que Benjamin o Borja la hayan marcado "Sí" en la columna Validación.
Así no se escribe en frío a quien Borja ya conoce o con quien WM ya trabaja.

Excel: Benjamin Shared/CRM/20261105_WM_Promotoras_Outreach_v1.xlsx
  hoja Promotoras (fila 1 título, 2 instrucciones, 3 cabecera)
  hoja Excluidas  (nunca se contactan; se comparan por nombre y dominio)
  hoja Log        (una fila por paso ejecutado)

Subcomandos:
  estado                 recuento + nombres/dominios ya conocidos (JSON) para deduplicar
  alta --json F          añade candidatas desde un JSON (lista de objetos) y deja un
                         barrido de correo WM por dominio (scripts/jobs) para detectar
                         hilos previos antes de redactar
  borradores --n 5       borradores para las validadas: job {"type":"draft","account":"wm"}
                         en scripts/jobs; el rail los convierte en borradores de Gmail WM.
                         Nunca se envía nada (S1).

Reglas: el script solo AÑADE filas y rellena sus propias columnas (Dominio, Alta,
Hilo previo WM, Borrador creado, Job, Estado). Nunca toca Validación ni comentarios.
Si el Excel está abierto (lock), no escribe nada.
"""
import argparse, datetime, json, os, re, sys, tempfile, unicodedata

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
except ImportError:
    sys.exit("falta openpyxl (pip install openpyxl)")

AQUI = os.path.dirname(os.path.abspath(__file__))
JOBS = os.path.join(AQUI, "jobs")
DIVES = os.path.join(os.path.dirname(AQUI), "WS_WhyMalaga", "dives")

HOME = os.path.expanduser("~")
REL = os.path.join("CRM", "20261105_WM_Promotoras_Outreach_v1.xlsx")
CANDIDATOS_XLSX = [
    os.path.join(HOME, "mnt", "Benjamin Shared", REL),
    os.path.join(HOME, "Library", "CloudStorage", "GoogleDrive-benjamin@whymalaga.com",
                 ".shortcut-targets-by-id", "1nTmA5RqPdb_pMJsXigscOjZPXbnvX8qz", "Benjamin Shared", REL),
    os.path.join(HOME, "Library", "CloudStorage", "GoogleDrive-benjamin@whymalaga.com",
                 "Meine Ablage", "Benjamin Shared", REL),
]

HOJA, HOJA_EXC, HOJA_LOG = "Promotoras", "Excluidas", "Log"
FILA_CAB = 3
CAB = ["ID", "Promotora", "Web", "Dominio", "Promoción", "Municipio", "Estado obra",
       "Fuente (URL)", "Gancho (1er párrafo del correo)", "Contacto", "Cargo", "Email",
       "Teléfono", "Tamaño", "Alta", "Validación (Sí/No)", "Comentario validación",
       "Hilo previo WM", "Borrador creado", "Job", "Estado", "Notas"]
CAB_EXC = ["Nombre", "Dominio", "Motivo"]
CAB_LOG = ["Fecha", "Paso", "Detalle"]

ZONA = {"malaga", "rincon de la victoria", "torremolinos", "benalmadena",
        "alhaurin de la torre", "alhaurin el grande", "cartama", "velez-malaga", "velez malaga"}
MAX_PENDIENTES = 15        # no se acumulan más de 15 candidatas sin validar
SI = {"si", "sí", "ok", "x", "yes"}

ASUNTO = "Comercialización de {promocion}"
CUERPO = """{saludo}

{gancho}

Soy Benjamin Bartsch, partner de WhyMalaga. Somos una agencia de Málaga con oficina en la Plaza de la Marina y comercializamos obra nueva para comprador nacional e internacional. Yo llevo el comprador germanoparlante, que es mi mercado de origen.

Nos podemos encargar de la comercialización completa de la promoción, desde el material de venta y los portales hasta los leads y las visitas. Y seguimos con el comprador hasta notaría y después, con nuestro servicio de relocation. Para el cliente extranjero eso pesa mucho.

Podemos trabajar sin exclusiva, si lo prefieres.

¿Te viene bien una llamada de 20 minutos la semana que viene? Si lo lleva otra persona, dime quién y se lo escribo directamente.

Un saludo,
Benjamin"""

SEMILLA_EXC = [
    ("Galaxia 31", "galaxia31.com", "Promoción que ya comercializa WM"),
    ("Salitre Homes", "", "Promoción asignada por Borja a Benjamin (nov 2026)"),
    ("Tu Casa Corp S.L.", "", "Figura como promotor en Acuerdo_Marco_WhyMalaga.docx: relación WM existente"),
    ("Ruabella", "", "Tiene carpeta en Benjamin Shared/Colaboradores: confirmar con Borja"),
]


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(s\.?\s?l\.?u?|s\.?\s?a\.?|sociedad limitada|grupo|promociones|inmobiliaria)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _dominio(url):
    u = str(url or "").strip().lower()
    u = re.sub(r"^https?://", "", u).split("/")[0]
    return u[4:] if u.startswith("www.") else u


def _slug(s, n=28):
    return re.sub(r"[^a-z0-9]+", "_", _norm(s))[:n].strip("_") or "x"


def _email_ok(e):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", str(e or "").strip(), re.I))


def _xlsx():
    for c in CANDIDATOS_XLSX:
        if os.path.isfile(c):
            return c
    return None


def _lock(ruta):
    d, b = os.path.dirname(ruta), os.path.basename(ruta)
    return any(os.path.exists(os.path.join(d, p)) for p in (".~lock." + b + "#", "~$" + b))


def _guardar(wb, ruta):
    fd, tmp = tempfile.mkstemp(prefix=".prom_", suffix=".xlsx", dir=os.path.dirname(ruta))
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, ruta)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def crear_excel(ruta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = HOJA
    ws["A1"] = "WhyMalaga · Captación de promotoras (Málaga y área metropolitana)"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Marca 'Sí' en Validación para que salga borrador el martes siguiente, 'No' para descartarla. "
                "Puedes corregir el Gancho antes de validar. Las columnas Dominio, Alta, Hilo previo WM, "
                "Borrador creado, Job y Estado las rellena el script.")
    ws["A2"].alignment = Alignment(wrap_text=False)
    for i, c in enumerate(CAB, 1):
        x = ws.cell(FILA_CAB, i, c)
        x.font = Font(bold=True, color="FFFFFF")
        x.fill = PatternFill("solid", fgColor="1F4E78")
    anchos = [9, 26, 28, 20, 26, 18, 16, 34, 60, 18, 16, 28, 14, 10, 11, 12, 26, 14, 12, 34, 22, 30]
    for i, w in enumerate(anchos, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws.freeze_panes = "C4"
    we = wb.create_sheet(HOJA_EXC)
    for i, c in enumerate(CAB_EXC, 1):
        we.cell(1, i, c).font = Font(bold=True)
    for r in SEMILLA_EXC:
        we.append(list(r))
    we.column_dimensions["A"].width, we.column_dimensions["B"].width, we.column_dimensions["C"].width = 26, 22, 70
    wl = wb.create_sheet(HOJA_LOG)
    for i, c in enumerate(CAB_LOG, 1):
        wl.cell(1, i, c).font = Font(bold=True)
    wl.column_dimensions["C"].width = 100
    _guardar(wb, ruta)


def _abrir():
    ruta = _xlsx()
    if not ruta:
        sys.exit("no encuentro el Excel en ninguna ruta conocida:\n  " + "\n  ".join(CANDIDATOS_XLSX))
    wb = openpyxl.load_workbook(ruta)
    ws = wb[HOJA]
    cab = {ws.cell(FILA_CAB, i).value: i for i in range(1, ws.max_column + 1) if ws.cell(FILA_CAB, i).value}
    falta = [c for c in CAB if c not in cab]
    if falta:
        sys.exit("faltan columnas en la hoja Promotoras: %s (no toco nada)" % falta)
    return ruta, wb, ws, cab


def _filas(ws, cab):
    for r in range(FILA_CAB + 1, ws.max_row + 1):
        if ws.cell(r, cab["Promotora"]).value:
            yield r


def _v(ws, cab, r, k):
    v = ws.cell(r, cab[k]).value
    return "" if v is None else str(v).strip()


def _conocidos(wb, ws, cab):
    nombres, dominios = set(), set()
    for r in _filas(ws, cab):
        nombres.add(_norm(_v(ws, cab, r, "Promotora")))
        d = _v(ws, cab, r, "Dominio") or _dominio(_v(ws, cab, r, "Web"))
        if d:
            dominios.add(d)
    we = wb[HOJA_EXC]
    for r in range(2, we.max_row + 1):
        if we.cell(r, 1).value:
            nombres.add(_norm(we.cell(r, 1).value))
        if we.cell(r, 2).value:
            dominios.add(_dominio(we.cell(r, 2).value))
    nombres.discard("")
    return nombres, dominios


def _log(wb, paso, detalle):
    wb[HOJA_LOG].append([datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), paso, detalle])


def cmd_estado(_a):
    ruta, wb, ws, cab = _abrir()
    cuenta = {}
    for r in _filas(ws, cab):
        e = _v(ws, cab, r, "Estado") or "(vacío)"
        cuenta[e] = cuenta.get(e, 0) + 1
    nombres, dominios = _conocidos(wb, ws, cab)
    print(json.dumps({"excel": ruta, "abierto": _lock(ruta), "por_estado": cuenta,
                      "nombres_conocidos": sorted(nombres), "dominios_conocidos": sorted(dominios)},
                     ensure_ascii=False, indent=1))


def cmd_alta(a):
    ruta, wb, ws, cab = _abrir()
    if _lock(ruta):
        sys.exit("el Excel está abierto: no toco nada, la próxima pasada lo reintenta")
    datos = json.load(open(a.json, encoding="utf-8"))
    if isinstance(datos, dict):
        datos = datos.get("candidatas", [])
    nombres, dominios = _conocidos(wb, ws, cab)
    pendientes = sum(1 for r in _filas(ws, cab) if _v(ws, cab, r, "Estado") == "pendiente validar")
    hueco = max(0, MAX_PENDIENTES - pendientes)
    hoy = datetime.date.today()
    n_id = sum(1 for _ in _filas(ws, cab))
    altas, rechazos = [], []
    for c in datos:
        nom, web = (c.get("promotora") or "").strip(), (c.get("web") or "").strip()
        dom = _dominio(web)
        muni = _norm(c.get("municipio")).replace(" ", " ")
        motivo = None
        for k in ("promotora", "web", "promocion", "municipio", "fuente", "gancho"):
            if not str(c.get(k) or "").strip():
                motivo = "falta %s" % k
                break
        if not motivo and muni not in {_norm(z) for z in ZONA}:
            motivo = "municipio fuera de zona: %s" % c.get("municipio")
        if not motivo and not (_email_ok(c.get("email")) or "formulario" in str(c.get("notas", "")).lower()):
            motivo = "sin email público ni formulario anotado"
        if not motivo and (_norm(nom) in nombres or (dom and dom in dominios)):
            motivo = "ya conocida o excluida"
        if not motivo and len(altas) >= hueco:
            motivo = "tope de %d pendientes de validar alcanzado" % MAX_PENDIENTES
        if motivo:
            rechazos.append((nom or "?", motivo))
            continue
        n_id += 1
        fila = {k: "" for k in CAB}
        fila.update({"ID": "PRM-%03d" % n_id, "Promotora": nom, "Web": web, "Dominio": dom,
                     "Promoción": c.get("promocion", ""), "Municipio": c.get("municipio", ""),
                     "Estado obra": c.get("estado_obra", ""), "Fuente (URL)": c.get("fuente", ""),
                     "Gancho (1er párrafo del correo)": c.get("gancho", ""),
                     "Contacto": c.get("contacto", ""), "Cargo": c.get("cargo", ""),
                     "Email": (c.get("email") or "").strip(), "Teléfono": c.get("telefono", ""),
                     "Tamaño": c.get("tamano", ""), "Alta": hoy, "Estado": "pendiente validar",
                     "Notas": c.get("notas", "")})
        ws.append([fila[k] for k in CAB])
        nombres.add(_norm(nom))
        if dom:
            dominios.add(dom)
            os.makedirs(JOBS, exist_ok=True)
            job = {"name": "wm_promotora_%s" % _slug(dom), "account": "wm",
                   "query": "from:%s OR to:%s" % (dom, dom), "max": 10}
            with open(os.path.join(JOBS, "%s_dive_promotora_%s.json" % (
                    datetime.datetime.now().strftime("%Y%m%d_%H%M"), _slug(dom))), "w", encoding="utf-8") as f:
                json.dump(job, f, ensure_ascii=False)
        altas.append(nom)
    _log(wb, "alta", "%d altas: %s · %d rechazadas: %s" % (
        len(altas), ", ".join(altas) or "-", len(rechazos), "; ".join("%s (%s)" % x for x in rechazos) or "-"))
    _guardar(wb, ruta)
    print("altas: %d" % len(altas))
    for x in altas:
        print("  + %s" % x)
    print("rechazadas: %d" % len(rechazos))
    for x in rechazos:
        print("  - %s: %s" % x)


def _hilo_previo(dom):
    """None = barrido aún no llegó · 0 = sin hilos · n = hilos con ese dominio en WM."""
    if not dom:
        return 0
    p = os.path.join(DIVES, "wm_promotora_%s.json" % _slug(dom))
    if not os.path.isfile(p):
        return None
    try:
        d = json.load(open(p, encoding="utf-8"))
        return int(d.get("count") or len(d.get("messages") or []))
    except Exception:
        return None


def _saludo(contacto):
    pila = str(contacto or "").strip().split(" ")[0]
    return "Hola %s," % pila if pila and pila[0].isupper() else "Hola,"


def cmd_borradores(a):
    ruta, wb, ws, cab = _abrir()
    if _lock(ruta):
        sys.exit("el Excel está abierto: no toco nada, la próxima pasada lo reintenta")
    ahora = datetime.datetime.now()
    hoy = ahora.date()
    hechos, aparte = [], []
    for r in _filas(ws, cab):
        val = _norm(_v(ws, cab, r, "Validación (Sí/No)"))
        estado = _v(ws, cab, r, "Estado")
        nom = _v(ws, cab, r, "Promotora")
        if val == "no" and estado == "pendiente validar":
            ws.cell(r, cab["Estado"]).value = "descartada en validación"
            continue
        if val not in {_norm(s) for s in SI} or _v(ws, cab, r, "Borrador creado"):
            continue
        if estado.startswith("revisar") or estado.startswith("sin email"):
            continue
        if len(hechos) >= a.n:
            continue
        hp = _hilo_previo(_v(ws, cab, r, "Dominio"))
        if hp is None:
            aparte.append("%s: el barrido de correo WM aún no ha llegado, sale la semana que viene" % nom)
            continue
        if hp > 0:
            ws.cell(r, cab["Hilo previo WM"]).value = "Sí (%d)" % hp
            ws.cell(r, cab["Estado"]).value = "revisar: hay correo previo en WM"
            aparte.append("%s: ya hay %d correo(s) con su dominio en WM, no redacto" % (nom, hp))
            continue
        ws.cell(r, cab["Hilo previo WM"]).value = "No"
        em = _v(ws, cab, r, "Email")
        if not _email_ok(em):
            ws.cell(r, cab["Estado"]).value = "sin email: contactar por formulario o teléfono"
            aparte.append("%s: validada pero sin email, toca formulario o teléfono (%s)" % (
                nom, _v(ws, cab, r, "Teléfono") or "sin teléfono"))
            continue
        cuerpo = CUERPO.format(saludo=_saludo(_v(ws, cab, r, "Contacto")),
                               gancho=_v(ws, cab, r, "Gancho (1er párrafo del correo)"))
        job = {"type": "draft", "account": "wm", "to": [em], "cc": [],
               "subject": ASUNTO.format(promocion=_v(ws, cab, r, "Promoción")), "body": cuerpo}
        fname = "%s_draft_promotora_%02d_%s.json" % (ahora.strftime("%Y%m%d_%H%M"), len(hechos) + 1, _slug(nom))
        os.makedirs(JOBS, exist_ok=True)
        with open(os.path.join(JOBS, fname), "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False)
        ws.cell(r, cab["Borrador creado"]).value = hoy
        ws.cell(r, cab["Job"]).value = fname
        ws.cell(r, cab["Estado"]).value = "borrador en Gmail WM, enviar a mano"
        hechos.append("%s <%s>" % (nom, em))
    _log(wb, "borradores", "%d jobs: %s · aparte: %s" % (len(hechos), ", ".join(hechos) or "-", "; ".join(aparte) or "-"))
    _guardar(wb, ruta)
    print("borradores: %d" % len(hechos))
    for x in hechos:
        print("  ✉ %s" % x)
    for x in aparte:
        print("  · %s" % x)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("estado")
    s = sub.add_parser("alta"); s.add_argument("--json", required=True)
    s = sub.add_parser("borradores"); s.add_argument("--n", type=int, default=5)
    sub.add_parser("crear-excel")
    a = ap.parse_args()
    if a.cmd == "crear-excel":
        destino = CANDIDATOS_XLSX[0] if os.path.isdir(os.path.dirname(CANDIDATOS_XLSX[0])) else CANDIDATOS_XLSX[1]
        if os.path.exists(destino):
            sys.exit("ya existe, no lo piso: %s" % destino)
        crear_excel(destino)
        print("creado: %s" % destino)
        return
    {"estado": cmd_estado, "alta": cmd_alta, "borradores": cmd_borradores}[a.cmd](a)


if __name__ == "__main__":
    main()
