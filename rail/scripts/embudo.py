#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""embudo.py — embudo por propiedad de WhyMalaga, en dos fases (16/12/2026, decision de Benjamin).

UN PROCESO POR PROPIEDAD (configuracion en 2_Ajustes/embudos.json, una entrada por propiedad):
  Fase 1  Captacion del propietario: contacto, visita, propuesta de mandato, espera de firma.
          Si un propietario pasa a "Mandato firmado", la propiedad entra sola en la fase 2.
          Si todos los propietarios quedan en "Descartado", la propiedad se da por descartada.
  Fase 2  Venta a clientes: captura de leads (correo WM), chats de WhatsApp, calendario.
Con mandato ya firmado se entra directamente en la fase 2 (fase_inicial 2 en la configuracion).

NO TOCA NADA DE GALAXIA 31. Galaxia sigue con sus scripts (galaxia_leads, galaxia31_llamadas,
galaxia_whatsapp, galaxia31_whatsapp_sync). De ellos solo se importan funciones de lectura.
Convivencia en el calendario:
  - Los bloques de este motor llevan la marca privada cos_embudo=1 (nunca cos_llamada) y el titulo
    empieza por "⏳ 🏡". La regex de Galaxia ("⏳ 📞" / "⏳ 💬") no los ve: ni los borra ni los toma
    por bloques manuales de un lead suyo.
  - Para Galaxia son citas ocupadas (las ve en availability.json). Este motor ve los de Galaxia como
    ocupados (availability.json, su plan de la pasada y la lista viva del calendario IBN).

EXCEL POR PROPIEDAD (en la carpeta del listing, WM Drive): hojas Propietario, Clientes, Historial, Leeme.
  El motor SOLO AÑADE FILAS (leads nuevos y mensajes de WhatsApp). Nunca cambia una celda existente:
  copia en la carpeta de archivo del listing, verificacion celda a celda y restauracion si algo difiere.
  No escribe si el fichero esta abierto o se edito hace menos de 5 minutos.

CALENDARIO (solo IBN, S2): bloques propios ⏳, ocupados como los de Galaxia (orden de Benjamin 03/11).
  Descripcion en texto plano (16/12): 1) el mensaje en la primera linea; 2) enlace con el texto ya
  escrito, solo en su linea; 3) enlace corto al chat; 4) paso y guion; 5) un solo historial, lo ultimo
  primero. Ubicacion = tel:+<numero>. Huella por bloque (estado, accion, fecha, ultimo movimiento):
  si cambia, se rehacen el paso y el texto. Con texto_juez=true el texto lo escribe el juez por API
  (llm.py), una llamada por bloque cambiado; si no hay juez, plantilla.

MODO (embudos.json -> "modo"): "seco" calcula todo y lo deja en WS_WhyMalaga/embudos_estado.json, sin
  escribir ni en el Excel ni en el calendario. "real" escribe. Cada propiedad puede ir en seco aparte.

Uso:  python3 embudo.py --dry-run          plan sin escribir (tambien desde el puente)
      python3 embudo.py --crear <clave>    crea el Excel de una propiedad desde la plantilla
      python3 embudo.py --plantilla <ruta> escribe la plantilla vacia
"""
import os, re, sys, json, shutil, time, hashlib, datetime
from urllib.parse import quote as _quote

from config import load_config, AICOS_ROOT, log, jornada
import idioma_wa

CONFIG = os.path.join(AICOS_ROOT, "2_Ajustes", "embudos.json")
ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "embudos_estado.json")
WA_SALIDA = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "embudos_whatsapp.json")
DISPO = os.path.join(AICOS_ROOT, "00_Global", "availability.json")
GALAXIA_PLAN = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia31_llamadas_estado.json")
RAICES_WM = [
    "/Users/benjaminb./Library/CloudStorage/GoogleDrive-benjamin@whymalaga.com/"
    ".shortcut-targets-by-id/1nTmA5RqPdb_pMJsXigscOjZPXbnvX8qz/Benjamin Shared",
    os.path.expanduser("~/mnt/Benjamin Shared"),
]
CALENDAR = "benjamin@iberian-nexus.com"
TITULO = "⏳ \U0001F3E1"          # ⏳ 🏡
MARCA = "cos_embudo"
EDICION_MIN = 5 * 60
DUR = {"llamada": 15, "mensaje": 10}
PASO_MIN = {"llamada": 20, "mensaje": 15}
GAPS = {1: 1, 2: 2, 3: 3, 4: 4}
HORA = re.compile(r"(\d{1,2}):(\d{2})")
SKIP = re.compile(r"(aplazado|lista de espera|sin acci[oó]n|[eé]l avisa|ella avisa|esperar[aá]?)", re.I)

# ------------------------------------------------------------------ plantilla del Excel
COLS = ["ID", "Nombre", "Teléfono", "Email", "Prefiere", "Canal de entrada", "Origen / agencia", "Perfil",
        "1er contacto", "Último contacto", "Nº contactos", "Días sin contacto", "Estado", "Próxima acción",
        "Fecha próxima", "Visita (dd/mm/aaaa hh:mm)", "Notas", "Correo", "Acepta avisos"]
C = {n: i for i, n in enumerate(COLS)}           # indice 0
COLS_H = ["Fecha", "ID", "Nombre", "Canal", "Quién", "Qué pasó", "Resultado", "Enlace"]
ESTADOS_PROP = ["Primer contacto", "Visita agendada", "Visita hecha", "Propuesta enviada", "Esperando firma",
                "Mandato firmado", "Descartado"]
ESTADOS_CLI = ["Nuevo", "Contactado", "Visita agendada", "Visita hecha", "Oferta", "Reserva", "Arras", "Vendido",
               "Aplazado", "Descartado"]
CERRADOS_CLI = {"reserva", "arras", "vendido", "descartado"}
QUIEN = ["Benjamin", "Contacto", "Agencia", "CoS"]
LEEME = [
    "Embudo de la propiedad. Lo lee el CoS en cada pasada (scripts/embudo.py). Configuración: 2_Ajustes/embudos.json.",
    "El CoS solo AÑADE filas (leads nuevos en Clientes y mensajes de WhatsApp en Historial). Nunca cambia lo que escribes tú.",
    "Fase 1: la hoja Propietario. Cuando un propietario pasa a «Mandato firmado», la propiedad entra en la fase 2.",
    "Fase 2: la hoja Clientes. Cada cliente vivo tiene su siguiente paso en el calendario IBN (⏳ 🏡).",
    "Estado, Próxima acción y Fecha próxima mandan: si pones una fecha, el bloque va ese día. «a partir de las HH:MM» fija la hora.",
    "Historial: una fila por contacto (llamada, WhatsApp, correo, visita). Quién = Benjamin, Contacto, Agencia o CoS.",
    "Prefiere: llamada, WhatsApp o correo. Con WhatsApp o correo el bloque es para escribir, no para llamar.",
    "Teléfono con 9 cifras (o con prefijo +34 / +49). Sin teléfono no hay enlace de WhatsApp ni llamada.",
]


def crear_excel(ruta, prop=None, semilla=None):
    """Excel nuevo desde la plantilla. No pisa nunca un fichero que ya existe."""
    if os.path.exists(ruta):
        raise RuntimeError("ya existe, no lo piso: %s" % ruta)
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = openpyxl.Workbook()
    cab = Font(bold=True, color="FFFFFF")
    fondo = PatternFill("solid", fgColor="1F3A5F")
    anchos = [8, 22, 15, 26, 11, 20, 18, 14, 12, 14, 11, 11, 18, 36, 13, 20, 40, 10, 11]
    for i, (hoja, estados) in enumerate((("Propietario", ESTADOS_PROP), ("Clientes", ESTADOS_CLI))):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = hoja
        ws.append(COLS)
        for j, c in enumerate(ws[1]):
            c.font, c.fill = cab, fondo
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[c.column_letter].width = anchos[j]
        ws.freeze_panes = "C2"
        dv = DataValidation(type="list", formula1='"%s"' % ",".join(estados), allow_blank=True)
        ws.add_data_validation(dv)
        dv.add("M2:M500")
        dv2 = DataValidation(type="list", formula1='"llamada,WhatsApp,correo"', allow_blank=True)
        ws.add_data_validation(dv2)
        dv2.add("E2:E500")
    wh = wb.create_sheet("Historial")
    wh.append(COLS_H)
    for j, c in enumerate(wh[1]):
        c.font, c.fill = cab, fondo
        wh.column_dimensions[c.column_letter].width = [16, 8, 22, 14, 11, 70, 20, 10][j]
    wh.freeze_panes = "A2"
    dvq = DataValidation(type="list", formula1='"%s"' % ",".join(QUIEN), allow_blank=True)
    wh.add_data_validation(dvq)
    dvq.add("E2:E5000")
    wl = wb.create_sheet("Leeme")
    wl.column_dimensions["A"].width = 120
    if prop:
        wl.append(["%s · %s · %s" % (prop.get("nombre"), prop.get("ws", "WM"), prop.get("tipo", ""))])
        wl["A1"].font = Font(bold=True, size=13)
    for t in LEEME:
        wl.append([t])
    if prop and prop.get("reglas"):
        wl.append([""])
        wl.append(["Reglas de esta propiedad (las usa el CoS en los textos):"])
        for r in prop["reglas"]:
            wl.append(["· " + r])
    wl.append([""])
    wl.append(["Estados de Propietario: " + ", ".join(ESTADOS_PROP)])
    wl.append(["Estados de Clientes: " + ", ".join(ESTADOS_CLI)])
    semilla = semilla or {}
    for hoja in ("Propietario", "Clientes"):
        ws = wb[hoja]
        for f in semilla.get(hoja, []):
            r = ws.max_row + 1
            _fila_contacto(ws, r, f)
    for f in semilla.get("Historial", []):
        _fila_historial(wh, wh.max_row + 1, f)
    wb.calculation.fullCalcOnLoad = True
    tmp = ruta + ".cos_tmp.xlsx"
    wb.save(tmp)
    os.replace(tmp, ruta)
    return ruta


def _fila_contacto(ws, r, f):
    from openpyxl.styles import Font
    vals = {0: f.get("id"), 1: f.get("nombre"), 2: f.get("tel"), 3: f.get("email"), 4: f.get("prefiere"),
            5: f.get("canal"), 6: f.get("origen"), 7: f.get("perfil"),
            8: _fecha(f.get("primer")) if f.get("primer") else None,
            12: f.get("estado"), 13: f.get("accion"), 14: _fecha(f.get("proxima")) if f.get("proxima") else None,
            15: f.get("visita"), 16: f.get("notas"), 18: f.get("avisos")}
    for i, v in vals.items():
        if v not in (None, ""):
            ws.cell(r, i + 1, v)
    ws.cell(r, 10, '=IFERROR(_xlfn.MAXIFS(Historial!$A:$A,Historial!$B:$B,A%d),"")' % r)
    ws.cell(r, 11, "=COUNTIF(Historial!$B:$B,A%d)" % r)
    ws.cell(r, 12, '=IF(J%d="","",TODAY()-INT(J%d))' % (r, r))
    if f.get("enlace"):
        ws.cell(r, 18, '=HYPERLINK("%s","abrir")' % f["enlace"]).font = Font(color="0563C1", underline="single")


def _fila_historial(wh, r, f):
    from openpyxl.styles import Font
    fe = f.get("fecha")
    if isinstance(fe, str):
        fe = datetime.datetime.fromisoformat(fe)
    wh.cell(r, 1, fe)
    wh.cell(r, 1).number_format = "dd/mm/yyyy hh:mm"
    wh.cell(r, 2, f.get("id"))
    wh.cell(r, 3, '=IF(B{0}="","",IFERROR(INDEX(Clientes!$B:$B,MATCH(B{0},Clientes!$A:$A,0)),'
                  'IFERROR(INDEX(Propietario!$B:$B,MATCH(B{0},Propietario!$A:$A,0)),"?")))'.format(r))
    for i, k in ((4, "canal"), (5, "quien"), (6, "que"), (7, "res")):
        if f.get(k) not in (None, ""):
            wh.cell(r, i, f[k])
    if f.get("enlace"):
        wh.cell(r, 8, '=HYPERLINK("%s","abrir")' % f["enlace"]).font = Font(color="0563C1", underline="single")


# ------------------------------------------------------------------ utilidades
def _m(hhmm):
    h, m = str(hhmm).split(":")[:2]
    return int(h) * 60 + int(m)


def _hhmm(x):
    return "%02d:%02d" % (x // 60, x % 60)


def _fecha(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    s = str(v or "").strip()
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    try:
        return datetime.date.fromisoformat(s[:10])
    except Exception:
        return None


def _dt(v):
    if isinstance(v, datetime.datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, datetime.date):
        return datetime.datetime(v.year, v.month, v.day)
    try:
        return datetime.datetime.fromisoformat(str(v)).replace(tzinfo=None)
    except Exception:
        return None


def _lab(d):
    return d.weekday() < 5


def _suma_lab(d, n):
    while n > 0:
        d += datetime.timedelta(days=1)
        if _lab(d):
            n -= 1
    return d


def _prev_lab(d):
    d -= datetime.timedelta(days=1)
    while not _lab(d):
        d -= datetime.timedelta(days=1)
    return d


def _prox_lab(d):
    while not _lab(d):
        d += datetime.timedelta(days=1)
    return d


def _n(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).strip().lower()


def tel_wa(t):
    """Digitos con prefijo de pais para wa.me / tel:. '' si no vale."""
    if re.search(r"err[oó]ne|sin tel|no v[aá]lid", str(t or ""), re.I):
        return ""
    d = re.sub(r"\D", "", str(t or ""))
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9 and d[0] in "6789":
        d = "34" + d
    return d if 11 <= len(d) <= 15 else ""


def tel_fmt(t):
    d = tel_wa(t)
    if d.startswith("34") and len(d) == 11:
        d = d[2:]
        return "%s %s %s %s" % (d[:3], d[3:5], d[5:7], d[7:])
    return ("+" + d) if d else str(t or "sin teléfono")


def cargar_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def ruta_excel(prop):
    for raiz in RAICES_WM:
        p = os.path.join(raiz, prop["carpeta"], prop["excel"])
        if os.path.isdir(os.path.join(raiz, prop["carpeta"])):
            return p
    return None


# ------------------------------------------------------------------ lectura del Excel
def leer(ruta):
    import openpyxl
    wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    out = []
    for hoja, rol in (("Propietario", "propietario"), ("Clientes", "cliente")):
        filas = list(wb[hoja].iter_rows(values_only=True))
        for r in filas[1:]:
            r = list(r) + [None] * len(COLS)
            if not r[0]:
                continue
            out.append(dict(id=str(r[0]).strip(), nombre=str(r[1] or "").strip(), tel=r[2], email=r[3],
                            prefiere=_n(r[4]), canal=r[5] or "", origen=r[6] or "", perfil=r[7] or "",
                            primer=_fecha(r[8]), estado=str(r[12] or "").strip(), accion=str(r[13] or ""),
                            proxima=_fecha(r[14]), visita=r[15], notas=str(r[16] or ""), rol=rol))
    hist = {}
    for r in list(wb["Historial"].iter_rows(values_only=True))[1:]:
        if r and r[0] and r[1]:
            f = _dt(r[0])
            if f:
                hist.setdefault(str(r[1]).strip(), []).append(
                    dict(fecha=f, canal=str(r[3] or ""), quien=str(r[4] or ""), que=str(r[5] or ""), res=str(r[6] or "")))
    wb.close()
    for v in hist.values():
        v.sort(key=lambda x: x["fecha"])
    return out, hist


def fase(contactos):
    props = [c for c in contactos if c["rol"] == "propietario"]
    est = {_n(c["estado"]) for c in props}
    if "mandato firmado" in est:
        return 2
    if props and est == {"descartado"}:
        return 0
    return 1


# ------------------------------------------------------------------ siguiente paso
def _es_benjamin(x):
    return _n(x.get("quien")) == "benjamin"      # las filas "CoS" son anotaciones, no toques


HECHO_SI_ESCRIBE = re.compile(r"\s*(contestar|responder|escribir|enviar|mandar|reenviar|reply|send|write)\b", re.I)
# 29/12/2026: mensajes del contacto que no piden respuesta («lo miro luego y te digo», «No worries at all»)
ACUSE = re.compile(r"\b(lo miro|lo miramos|lo vemos|lo veo|te digo|te decimos|te comento|luego|m[aá]s adelante|gracias|vale|ok|okay|"
                   r"perfecto|genial|de acuerdo|entendido|estupendo|no worries|thanks|thank you|we(?:'ll| will) (?:come back|let you know|get back)|"
                   r"let us (?:have a look|think)|sounds good|great|danke|alles klar|melde mich|schaue)\b", re.I)


def es_acuse(texto):
    t = str(texto or "")
    return bool(t) and "?" not in t and len(t) < 220 and bool(ACUSE.search(t))


def _es_contacto(x):
    return _n(x.get("quien")) in ("contacto", "lead", "propietario", "cliente")


def paso(c, h, wa_msgs, hoy, prop, cal):
    """Siguiente paso del contacto: dict o (None, motivo). h = historial del Excel; wa_msgs = chat."""
    est = _n(c["estado"])
    acc = c["accion"]
    # una sola linea de tiempo: Excel + WhatsApp (los mensajes de Benjamin en el chat cuentan como toque)
    eventos = [dict(x, origen="excel") for x in h]
    for m in wa_msgs or []:
        f = _dt(m.get("fecha"))
        if f:
            eventos.append(dict(fecha=f, canal="WhatsApp", quien="Benjamin" if m.get("quien") == "Benjamin" else "Contacto",
                                que=m.get("texto") or "", res="", origen="wa", id=m.get("id")))
    eventos.sort(key=lambda x: x["fecha"])
    toques = sorted({x["fecha"].date() for x in eventos if _es_benjamin(x)})
    n, ultimo = len(toques), (toques[-1] if toques else None)
    act = [x["fecha"].date() for x in eventos]
    ult_act = max(act) if act else (c["primer"] or hoy)
    tel = bool(tel_wa(c["tel"]))
    escribe = c["prefiere"] in ("whatsapp", "correo") or not tel
    tipo_def = "mensaje" if escribe else "llamada"
    base = dict(id=c["id"], n=n, ultimo=ultimo, ult_act=ult_act, rol=c["rol"])
    rev = int(cal.get("revision_dias", 5))

    if c["rol"] == "cliente" and est in CERRADOS_CLI:
        return None, "cerrado"
    if c["rol"] == "propietario" and est == "descartado":
        return None, "cerrado"
    if c["rol"] == "propietario" and est == "mandato firmado":
        dias = prop.get("aviso_propietario_dias")
        if not dias:
            return None, "mandato firmado (sin avisos de seguimiento configurados)"
        due = max(_prox_lab(ult_act + datetime.timedelta(days=int(dias))), hoy)
        return dict(base, tipo=tipo_def, due=due, minstart=0, prio=3, motivo="novedades al propietario (cada %s días)" % dias,
                    clase="aviso_propietario"), None
    if SKIP.search(acc) or est == "aplazado":
        vencido = bool(c["proxima"] and c["proxima"] <= hoy)
        callado = bool(not c["proxima"] and (hoy - ult_act).days >= 14)
        if not (vencido or callado):
            return None, "aplazado"

    # 1) el contacto escribio despues de nuestro ultimo toque
    if n and eventos and _es_contacto(eventos[-1]) and eventos[-1]["fecha"].date() >= ultimo \
            and _n(eventos[-1].get("res")) not in ("cortesia", "posible descarte") and not es_acuse(eventos[-1].get("que")):
        return dict(base, tipo="llamada" if (tel and not escribe) else "mensaje", due=hoy, minstart=0, prio=0,
                    motivo="te ha escrito y no le has contestado", clase="respuesta"), None
    if eventos and _n(eventos[-1].get("res")) == "posible descarte":
        return None, "posible descarte"

    # 2) visita agendada
    if est == "visita agendada":
        vd = _fecha(c["visita"])
        hm = HORA.search(str(c["visita"] or ""))
        vh = int(hm.group(1)) * 60 + int(hm.group(2)) if hm else 0
        if vd and vd >= hoy:
            due = max(_prev_lab(vd), hoy)
            if ultimo and ultimo >= due:
                return None, "visita confirmada"
            return dict(base, tipo="mensaje", due=due, minstart=16 * 60, prio=1, motivo="confirmar la visita del %s" % vd.strftime("%d/%m"),
                        clase="confirmar_visita", vhora=vh), None
        if vd:
            if ultimo and ultimo > vd:
                return None, "visita seguida"
            return dict(base, tipo=tipo_def, due=max(_prox_lab(vd + datetime.timedelta(days=1)), hoy), minstart=0, prio=1,
                        motivo="después de la visita del %s" % vd.strftime("%d/%m"), clase="post_visita"), None

    # 2b) estados del CRM con seguimiento propio (23/12/2026, diseño de embudos v2, apartado 3)
    if c["rol"] == "cliente" and est in SEGUIMIENTO_CLI and not (c["proxima"] and (not ultimo or c["proxima"] > ultimo)):
        ref = ultimo or ult_act
        return dict(base, tipo=tipo_def, due=max(_suma_lab(ref, SEGUIMIENTO_CLI[est]), hoy), minstart=0, prio=2,
                    motivo="seguimiento (%s)" % c["estado"].lower(), clase="seguimiento"), None
    if c["rol"] == "cliente" and est == "reserva en curso" and not (c["proxima"] and (not ultimo or c["proxima"] > ultimo)):
        return dict(base, tipo="mensaje", due=max(_prox_lab(ult_act + datetime.timedelta(days=2)), hoy), minstart=0, prio=2,
                    motivo="reserva: 2 días sin actividad anotada", clase="revision"), None

    # 3) fecha fijada a mano
    minstart = 0
    hm = HORA.search(acc)
    if hm and not (c["proxima"] and c["proxima"] < hoy):
        minstart = int(hm.group(1)) * 60 + int(hm.group(2))
    if c["proxima"] and (not ultimo or c["proxima"] > ultimo):
        # 28/12/2026: si la accion dice llamar, es llamada aunque el contacto prefiera WhatsApp
        tipo_f = "llamada" if re.search(r"\b(llam|call|anruf|telefon)", acc, re.I) else tipo_def
        return dict(base, tipo=tipo_f, due=max(c["proxima"], hoy), minstart=minstart, prio=0 if hm else 2,
                    motivo="fecha fijada: %s" % (acc[:80] or "sin acción anotada"), clase="manual"), None

    # 4) fase 1, propietario
    if c["rol"] == "propietario":
        # 29/12/2026: el CRM no tiene «propuesta enviada» (6. Visita / Reunión -> visita hecha). Si Benjamin ya mando
        # propuesta, mandato o encargo, se sigue la firma y no se pide otra vez «enviar la propuesta» (Esperanza, 04/01)
        if est == "visita hecha" and any(_es_benjamin(x) and re.search(r"propuesta|mandato|encargo", str(x.get("que") or ""), re.I)
                                         for x in eventos):
            est = "propuesta enviada"
        if est == "visita hecha":
            return dict(base, tipo="mensaje", due=max(_prox_lab(ult_act + datetime.timedelta(days=1)), hoy), minstart=0, prio=1,
                        motivo="enviar la propuesta de mandato", clase="propuesta"), None
        if est in ("propuesta enviada", "esperando firma"):
            gap = int(cal.get("firma_seguimiento_lab", 3))
            ref = ultimo or ult_act
            due = _suma_lab(ref, gap) if (hoy - ref).days < rev + gap else _prox_lab(ult_act + datetime.timedelta(days=rev))
            return dict(base, tipo=tipo_def, due=max(due, hoy), minstart=minstart, prio=2,
                        motivo="seguimiento del mandato (último toque %s)" % ref.strftime("%d/%m"), clase="firma"), None
        # primer contacto: misma ruta que un cliente
    # 5) ruta de contacto
    if n >= 5:
        return dict(base, tipo="mensaje", due=max(_prox_lab(ult_act + datetime.timedelta(days=rev)), hoy), minstart=minstart,
                    prio=3, motivo="revisión: %d días sin actividad anotada" % rev, clase="revision"), None
    if n == 0:
        return dict(base, tipo=tipo_def, due=_prox_lab(max(hoy, c["primer"] or hoy)), minstart=minstart, prio=0,
                    motivo="contacto nuevo", clase="nuevo"), None
    tipo = "mensaje" if (n == 4 or escribe) else "llamada"
    return dict(base, tipo=tipo, due=max(_suma_lab(ultimo, GAPS[n]), hoy), minstart=minstart, prio=3,
                motivo="último mensaje" if n == 4 else "reintento %d" % n, clase="ultimo" if n == 4 else "reintento"), None


# ------------------------------------------------------------------ textos
def _minuscula(t):
    """'Hola Pedro, Te he llamado' -> 'Hola Pedro, te he llamado' (no toca la presentacion 'soy Benjamin')."""
    return re.sub(r"^(Hola[^,.]*), (¿?)([A-ZÁÉÍÓÚÑ])", lambda m: m.group(1) + ", " + m.group(2) + m.group(3).lower(), t or "")


PLANT = {  # 28/12/2026: plantillas de reserva fuera del espanol (si el juez no da texto valido)
    "en": {"confirmar_visita": "{hola}, just confirming the visit to {obj}. Does it still suit you?",
           "post_visita": "{hola}, what did you think of {obj}? Happy to talk whenever suits you.",
           "revision": "{hola}, are you still interested in {obj}? If not, just tell me and I'll close it.",
           "ultimo": "{hola}, I don't want to bother you. If {obj} doesn't fit any more, let me know.",
           "firma": "{hola}, did you have a chance to look at the agreement I sent? If anything needs changing, we'll sort it.",
           "aviso_propietario": "{hola}, a quick update on {obj}.",
           "llamada": "{hola}, I tried to call you about {obj}. When's a good time to talk?",
           "otro": "{hola}, did you have a chance to look at the information on {obj}? If it fits, let's talk."},
    "de": {"confirmar_visita": "{hola}, ich wollte den Besichtigungstermin für {obj} bestätigen. Passt es Ihnen noch?",
           "post_visita": "{hola}, wie hat Ihnen {obj} gefallen? Wir können gern jederzeit sprechen.",
           "revision": "{hola}, sind Sie noch an {obj} interessiert? Wenn nicht, sagen Sie mir kurz Bescheid.",
           "ultimo": "{hola}, ich möchte nicht stören. Wenn {obj} nicht mehr passt, geben Sie mir bitte kurz Bescheid.",
           "firma": "{hola}, konnten Sie sich den Auftrag ansehen, den ich Ihnen geschickt habe? Wenn etwas anzupassen ist, klären wir das.",
           "aviso_propietario": "{hola}, ein kurzes Update zu {obj}.",
           "llamada": "{hola}, ich habe versucht, Sie wegen {obj} anzurufen. Wann passt es Ihnen?",
           "otro": "{hola}, konnten Sie sich die Informationen zu {obj} ansehen? Wenn es passt, sprechen wir."},
}


def texto_plantilla(p, c, prop):
    lang = c.get("idioma") or "es"
    if lang in PLANT:
        k = p["clase"]
        if k in ("respuesta", "propuesta"):
            return ""
        nom = c["nombre"].split(" ")[0].title() if c["nombre"] and not c["nombre"].startswith("(") else ""
        hola = idioma_wa.SALUDO[lang] + (" " + nom if nom else "")
        obj = prop.get("objeto_" + lang) or prop.get("corto") or prop.get("nombre")  # "objeto" esta en espanol
        t = PLANT[lang].get(k) or (PLANT[lang]["llamada"] if p["tipo"] == "llamada" else PLANT[lang]["otro"])
        return t.format(hola=hola, obj=obj)
    return _minuscula(_texto_plantilla(p, c, prop))


def _texto_plantilla(p, c, prop):
    """WhatsApp sugerido. Reglas: no presentarse si ya hubo contacto, sin el telefono de Benjamin,
    sin precios no publicados, sin '+ IVA'."""
    nom = c["nombre"].split(" ")[0].title() if c["nombre"] and not c["nombre"].startswith("(") else ""
    hola = "Hola %s" % nom if nom else "Hola"
    pres = ", soy Benjamin, de Why Malaga." if p["n"] == 0 else ","
    obj = prop.get("objeto") or prop.get("nombre")
    t = (prop.get("textos") or {}).get("%s_%s" % (p["rol"], p["clase"])) or (prop.get("textos") or {}).get(p["clase"])
    if t:
        return t.format(hola=hola, pres=pres, objeto=obj, nombre=nom).strip()
    k = p["clase"]
    if k == "confirmar_visita":
        return "%s%s Te escribo para confirmar la visita a %s. ¿Sigue yéndote bien?" % (hola, pres, obj)
    if k == "post_visita":
        return "%s%s ¿Qué te pareció %s? Cuando quieras lo hablamos." % (hola, pres, obj)
    if k == "respuesta":
        return ""        # contestar a lo que ha escrito: la plantilla no sabe que dijo
    if k == "revision":
        return "%s%s ¿Sigues interesado en %s? Si ya no, dímelo y lo cierro." % (hola, pres, obj)
    if k == "ultimo":
        return "%s%s ¿Sigue encajándote %s? Si prefieres retomarlo más adelante, me lo dices sin problema." % (hola, pres, obj)  # 01/01/2027: sin ultimatum (regla de Galaxia del 22/12)
    if k == "firma":
        return "%s%s ¿Pudieron mirar el encargo que les envié? Si hay algo que ajustar, lo vemos." % (hola, pres)
    if k == "propuesta":
        return ""        # se manda la propuesta de mandato (documento), no un WhatsApp de plantilla
    if k == "aviso_propietario":
        return "%s%s Te cuento cómo va %s." % (hola, pres, obj)
    if p["tipo"] == "llamada" and p["n"] == 0:
        return "%s%s Te he llamado por tu interés en %s. Llámame cuando puedas o dime a qué hora te va bien y te llamo yo." % (hola, pres, obj)
    if p["tipo"] == "llamada":
        return "%s%s Te he intentado llamar por %s. ¿Te va bien que te llame hoy o prefieres otra hora?" % (hola, pres, obj)
    return "%s%s ¿Pudiste mirar la información de %s? Si te encaja, lo hablamos." % (hola, pres, obj)


SISTEMA_TEXTO = """Eres el Chief of Staff de Benjamin Bartsch (WhyMalaga, inmobiliaria en Malaga). Redactas el
WhatsApp que Benjamin enviara a mano a un contacto de una propiedad, segun el paso que toca. Lees la conversacion
entera (Excel y chat) y escribes lo que encaja con lo ultimo que se hablo: si ya le escribio, no repitas lo mismo;
si ya hablaron, no te presentes. No inventes nada: lo que falte va como [FALTA: ...]. Sin el telefono de Benjamin,
sin '+ IVA', solo precios publicados. Frases cortas, cercano, directo. Prohibido: "no es X, sino Y", enumeraciones
de tres, rayas en medio de frase, "con calma", cierres de poster. Nunca suena a ultimatum: jamas "ultima vez", "ultimo mensaje", "no te escribo mas" ni parecido. Sin firma. Escribe en el idioma del campo "idioma" (el que se usa en su chat) y empieza
por el saludo de ese idioma ("Hola <nombre>,", "Hi <name>,", "Hallo <Name>,")."""
ESQUEMA_TEXTO = '{"texto": "mensaje de WhatsApp", "guion": "una o dos frases para la llamada", "faltan": ["..."]}'


def texto_valido(t):
    """Mismas barreras que Galaxia (galaxia31_llamadas._valida_msg) y sin huecos [FALTA]."""
    if not t or not (20 <= len(t) <= 520) or not idioma_wa.empieza_bien(t):
        return False
    bajo = t.lower()
    # 01/01/2027: misma barrera anti-ultimatum que Galaxia (22/12)
    if re.search(r"(ultima vez|\u00faltima vez|ultimo mensaje|\u00faltimo mensaje|ultima oportunidad|\u00faltima oportunidad|no te escribo m|no volver\u00e9 a escribir|no te escribir\u00e9|ultim\u00e1tum|ultimatum|last message|last time i|won't write again|letzte nachricht)", bajo):
        return False
    return not ("\u2014" in t or "\u2013" in t or "+ iva" in bajo or "con calma" in bajo or "660 588 816" in t
                or "660588816" in t or "[falta" in bajo or "no es " in bajo and ", sino" in bajo)


def texto_juez(p, c, prop, eventos):
    try:
        import llm
        if not llm.disponible() or llm.presupuesto_restante() <= 12:  # 29/12/2026: deja reserva para las citas
            return None
        dossier = {"idioma": idioma_wa.NOMBRE.get(c.get("idioma") or "es"),
                   "propiedad": prop.get("nombre"), "objeto": prop.get("objeto"), "reglas": prop.get("reglas", []),
                   "rol": p["rol"], "contacto": c["nombre"], "estado": c["estado"], "proxima_accion": c["accion"],
                   "paso": p["motivo"], "tipo": p["tipo"], "ya_hubo_contacto": p["n"] > 0,
                   "conversacion": [{"fecha": e["fecha"].strftime("%d/%m %H:%M"), "quien": e["quien"], "canal": e.get("canal"),
                                     "texto": str(e.get("que") or "")[:400]} for e in eventos[-20:]]}
        dato, err = llm.preguntar_json(SISTEMA_TEXTO, json.dumps(dossier, ensure_ascii=False, default=str),
                                       max_tokens=600, esquema_pista=ESQUEMA_TEXTO, proposito="whatsapp")
        if dato and texto_valido(str(dato.get("texto") or "").strip()):
            dato["texto"] = str(dato["texto"]).strip()
            return dato
        log("embudo: %s sin texto valido del juez; queda la plantilla" % c["id"])
    except Exception as e:
        log("embudo: juez de texto fallo (%s)" % e)
    return None


def guion(p, c, prop):
    g = (prop.get("guiones") or {}).get("%s_%s" % (p["rol"], p["clase"])) or (prop.get("guiones") or {}).get(p["rol"])
    if g:
        return g
    if p["clase"] == "respuesta":
        return "Ha escrito después de tu último toque. Lee el chat y contesta hoy."
    if p["clase"] == "propuesta":
        return "Prepara y envía la propuesta de mandato. Pide los documentos que falten."
    if p["clase"] == "firma":
        return "Pregunta si han mirado el encargo y qué falta para firmarlo."
    if p["clase"] == "revision":
        return "Sin actividad anotada. Decide: volver a contactar o cerrar como Descartado."
    return "Objetivo: siguiente paso concreto (visita, documentación u oferta)."


def eventos_de(c, h, wa_msgs):
    ev = [dict(x) for x in h]
    for m in wa_msgs or []:
        f = _dt(m.get("fecha"))
        if f:
            ev.append(dict(fecha=f, canal="WhatsApp", quien="Benjamin" if m.get("quien") == "Benjamin" else "Contacto",
                           que=m.get("texto") or "", res=""))
    vistos, out = set(), []
    for e in sorted(ev, key=lambda e: e["fecha"]):
        limpio = re.sub(r"^(whatsapp enviado|whatsapp|mensaje)\s*:\s*", "", str(e["que"]).strip(), flags=re.I)
        k = (e["fecha"].strftime("%d/%m"), re.sub(r"\W+", "", limpio.lower())[:40])
        if k in vistos:
            continue
        vistos.add(k)
        out.append(e)
    return out


def huella(c, p, eventos):
    ult = eventos[-1] if eventos else {}
    s = json.dumps([c["estado"], c["accion"], str(c["proxima"]), str(c["visita"]), p and p["clase"], p and p["tipo"],
                    str(ult.get("fecha")), str(ult.get("que"))[:80], c.get("idioma") or "es"], ensure_ascii=False)
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def descripcion(p, c, prop, eventos, texto, gui, ruta):
    tel = tel_wa(c["tel"])
    lin = []
    if texto:
        lin.append(texto)
        if tel:
            lin.append("▶ Abrir el chat con el texto ya escrito:")
            lin.append("https://wa.me/%s?text=%s" % (tel, _quote(texto)))
            lin.append("▶ Solo el chat: https://wa.me/%s" % tel)
        lin.append("")
    elif tel:
        lin += ["▶ Abrir el chat: https://wa.me/%s" % tel, ""]
    lin.append("%s (%s) · %s · %s" % (c["nombre"], tel_fmt(c["tel"]), "propietario" if c["rol"] == "propietario" else "cliente",
                                      prop.get("nombre")))
    lin.append("Paso: %s" % p["motivo"])
    lin.append("Guion: %s" % gui)
    lin.append("Estado: %s · próxima acción: %s%s" % (c["estado"] or "sin estado", c["accion"][:140] or "sin anotar",
                                                    (" (%s)" % c["proxima"].strftime("%d/%m")) if c["proxima"] else ""))
    if c["notas"]:
        lin.append("Notas: " + c["notas"][:240])
    if prop.get("reglas"):
        lin.append("Reglas:")
        lin += ["· " + r for r in prop["reglas"]]
    lin.append("")
    lin.append("Lo último primero:")
    for e in list(reversed(eventos))[:8]:
        lin.append("· %s %s %s: %s%s" % (e["fecha"].strftime("%d/%m %H:%M"), e.get("canal") or "", e["quien"],
                                         str(e["que"]).replace("\n", " / ")[:160], (" → " + e["res"][:50]) if e.get("res") else ""))
    if not eventos:
        lin.append("· sin movimientos anotados")
    lin.append("")
    if c.get("crm_tipo"):
        lin.append("CRM: %s (%s). Cuéntame el resultado en el chat de la promoción y lo apunto." % (c["id"], c.get("estado_crm") or c["estado"]))
    else:
        lin.append("Excel: %s · %s. Luego cuéntame el resultado en el chat y lo anoto." % (c["id"], os.path.basename(ruta or "")))
    return "\n".join(lin)


# ------------------------------------------------------------------ calendario
def _servicio():
    import timebox
    return timebox._servicio()


def _iso_local(d, hh=0, mm=0):
    from zoneinfo import ZoneInfo
    return datetime.datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo("Europe/Madrid")).isoformat()


def ibn_eventos(svc, desde, hasta):
    items, tok = [], None
    while True:
        r = svc.events().list(calendarId=CALENDAR, timeMin=_iso_local(desde), timeMax=_iso_local(hasta + datetime.timedelta(days=1)),
                              singleEvents=True, maxResults=250, pageToken=tok).execute()
        items += r.get("items", [])
        tok = r.get("nextPageToken")
        if not tok:
            return items


def es_propio(ev):
    return ((ev.get("extendedProperties") or {}).get("private") or {}).get(MARCA) == "1"


def ocupado(dispo, dia, almuerzo, extra):
    f = dia.isoformat()
    for ev in dispo.get("all_day_events", []) or []:
        s = json.dumps(ev, ensure_ascii=False)
        if f in s and re.search(r"(vacacion|urlaub|festivo|feiertag|holiday|libre|viaje|reise|✈)", s, re.I):
            return None
    fuera = list(extra)
    for b in dispo.get("busy_blocks", []):
        if not str(b.get("start", "")).startswith(f):
            continue
        t = (b.get("titulo") or "")
        if t.startswith(TITULO) or t.strip().endswith("?"):
            continue
        if b.get("all_day"):
            return None
        ini, fin = _m(b["start"][11:16]), _m(b["end"][11:16])
        loc = (b.get("location") or "").strip()
        if loc and not re.match(r"^(https?://|meet\.|zoom\.|teams\.|tel:)", loc, re.I):
            ini, fin = ini - 30, fin + 30
        else:
            fin += 10
        fuera.append((max(0, ini), fin))
    if almuerzo:
        fuera.append((_m(almuerzo[0]), _m(almuerzo[1])))
    return sorted(fuera)


def huecos(ocup, ventana, desde):
    ini, fin = max(_m(ventana[0]), desde), _m(ventana[1])
    libres, cur = [], ini
    for a, b in ocup:
        if b <= cur or a >= fin:
            continue
        if a > cur:
            libres.append((cur, min(a, fin)))
        cur = max(cur, b)
        if cur >= fin:
            break
    if cur < fin:
        libres.append((cur, fin))
    return [(a, b) for a, b in libres if b - a >= 10]


def colocar(segs, tipo, minstart, tarde):
    orden = [s for s in segs if s[1] > tarde] + [s for s in segs if s[1] <= tarde]
    for a, b in orden:
        for ini in ([max(a, tarde, minstart)] if b > tarde else []) + [max(a, minstart)]:
            if b - ini >= DUR[tipo]:
                i = segs.index((a, b))
                nuevo = []
                if ini - a >= 10:
                    nuevo.append((a, ini))
                if b - (ini + PASO_MIN[tipo]) >= 10:
                    nuevo.append((ini + PASO_MIN[tipo], b))
                segs[i:i + 1] = nuevo
                return ini, ini + DUR[tipo]
    return None


def _galaxia_spans():
    """Bloques que Galaxia planifico en su ultima pasada (por si aun no estan en availability.json)."""
    out = {}
    try:
        for dia, hh, _lid, tipo, _mot in json.load(open(GALAXIA_PLAN)).get("plan") or []:
            a = _m(hh)
            out.setdefault(dia, []).append((a, a + (15 if tipo == "llamada" else 10) + 5))
    except Exception:
        pass
    return out


# ------------------------------------------------------------------ captura de leads (correo WM)
def _bloqueado(ruta):
    d, f = os.path.split(ruta)
    for lock in ("~$" + f, ".~lock." + f + "#"):
        if os.path.exists(os.path.join(d, lock)):
            return "fichero abierto (%s)" % lock
    edad = time.time() - os.path.getmtime(ruta)
    return ("editado hace %d min" % (edad // 60)) if edad < EDICION_MIN else None


def captura(prop, est_p, contactos):
    """Avisos de Idealista y del formulario web de WM para esta propiedad -> eventos nuevos (no escribe)."""
    cap = prop.get("captura") or {}
    terminos = cap.get("gmail") or []
    if not terminos:
        return [], []
    from mail_digest import get_service, _header, _body_text
    from deep_dive import _get_msg
    import galaxia_leads as G          # solo funciones puras: norm_tel, TEL_RE
    cfg = load_config()
    acct = cfg["mail_accounts"]["wm"]
    svc = get_service("wm", acct["email"])
    desde = datetime.date.fromisoformat(est_p.get("captura_ok") or prop.get("creado")) - datetime.timedelta(days=1)
    q = "(%s) after:%s -in:spam -in:trash" % (" OR ".join(terminos), desde.strftime("%Y/%m/%d"))
    vistos = set(est_p.get("msg_vistos") or [])
    resp = svc.users().messages().list(userId="me", q=q, maxResults=60).execute()
    refs = [r.lower() for r in cap.get("idealista_refs") or []]
    titulos = [t.lower() for t in cap.get("web_titulos") or []]
    out, ids = [], []
    for it in resp.get("messages", []):
        if it["id"] in vistos:
            continue
        msg = _get_msg(svc, it["id"])
        time.sleep(0.3)
        ids.append(it["id"])
        hh = msg.get("payload", {}).get("headers", [])
        s = _header(hh, "Subject") or ""
        b = "%s\n%s\n%s" % (s, msg.get("snippet", ""), _body_text(msg.get("payload", {}))[:2500])
        ev = None
        mm = re.search(r"Nuevo mensaje de (.+?) sobre tu inmueble, con ref: ([^,]+)", s)
        if mm and mm.group(2).strip().lower() in refs:
            nombre = mm.group(1).strip()
            t = re.search(re.escape(nombre) + r"\s*-?\s*" + G.TEL_RE, b) or re.search(G.TEL_RE, b.split("Responder desde")[0])
            em = [e for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", b) if not re.search(r"idealista|whymalaga|google|pisos", e)]
            ev = dict(nombre=nombre, tel=G.norm_tel(t.group(1)) if t else "", email=em[0] if em else "",
                      canal="Idealista · mensaje", que="Mensaje vía Idealista (ref %s)" % mm.group(2).strip())
        elif "New message sent by" in s and any(t in b.lower() for t in titulos):
            n = re.search(r"New message sent by (.+?) using", s)
            t = re.search(r"(?:Phone(?: Number)?|Tel[ée]fono)\s*:?\s*([+\d][\d ]{8,15})", b, re.I)
            em = [x for x in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", b) if "whymalaga" not in x]
            ev = dict(nombre=n.group(1) if n else "", tel=G.norm_tel(t.group(1)) if t else "", email=em[0] if em else "",
                      canal="Web WhyMalaga · formulario", que="Formulario web")
        if ev:
            try:
                from email.utils import parsedate_to_datetime
                ev["fecha"] = parsedate_to_datetime(_header(hh, "Date")).astimezone().replace(tzinfo=None)
            except Exception:
                ev["fecha"] = datetime.datetime.now()
            ev["enlace"] = "https://mail.google.com/mail/?authuser=benjamin@whymalaga.com#all/" + msg.get("threadId", "")
            out.append(ev)
    return out, ids


def _archivo_dir(carpeta):
    for n in ("archiv", "archivo", "_archiv"):
        if os.path.isdir(os.path.join(carpeta, n)):
            return os.path.join(carpeta, n)
    os.makedirs(os.path.join(carpeta, "archiv"))           # Reglamento 2.6 (15/12/2026): se crea archiv sin preguntar
    return os.path.join(carpeta, "archiv")


def _foto(wb):
    def v(x):
        return ("AF", x.ref, x.text) if hasattr(x, "text") and hasattr(x, "ref") else x
    return {ws.title: {(c.row, c.column): v(c.value) for row in ws.iter_rows() for c in row if c.value is not None}
            for ws in wb.worksheets}


def anadir(ruta, prop, leads, filas_hist):
    """Solo añade filas. Copia previa, verificacion celda a celda, os.replace."""
    import openpyxl
    wb = openpyxl.load_workbook(ruta)
    antes = _foto(wb)
    wc, wh = wb["Clientes"], wb["Historial"]
    def ultima(ws):
        last = 1
        for r in range(2, ws.max_row + 1):
            if ws.cell(r, 1).value not in (None, "") or ws.cell(r, 2).value not in (None, ""):
                last = r
        return last
    lc, lh = ultima(wc), ultima(wh)
    sigla = prop["sigla"]
    maxid = 0
    for r in range(2, lc + 1):
        m = re.match(re.escape(sigla) + r"-(\d+)", str(wc.cell(r, 1).value or ""))
        if m:
            maxid = max(maxid, int(m.group(1)))
    nuevos, rc, rh = [], lc, lh
    for ev in leads:
        maxid += 1
        rc += 1
        ev["id"] = "%s-%03d" % (sigla, maxid)
        _fila_contacto(wc, rc, dict(id=ev["id"], nombre=ev["nombre"] or "(sin nombre)", tel=G_fmt(ev["tel"]), email=ev["email"],
                                    canal=ev["canal"], primer=ev["fecha"].date().isoformat(), estado="Nuevo",
                                    accion="Llamar", notas="Añadido por el CoS el %s" % datetime.date.today().strftime("%d/%m/%Y"),
                                    enlace=ev.get("enlace")))
        nuevos.append(ev["id"])
        rh += 1
        _fila_historial(wh, rh, dict(fecha=ev["fecha"], id=ev["id"], canal=ev["canal"], quien="Contacto", que=ev["que"],
                                     enlace=ev.get("enlace")))
    for f in filas_hist:
        rh += 1
        _fila_historial(wh, rh, f)
    if rc == lc and rh == lh:
        return {"nuevos": [], "historial": 0}
    carpeta = os.path.dirname(ruta)
    bak = os.path.join(_archivo_dir(carpeta), datetime.datetime.now().strftime("%Y%m%d_%H%M_") + os.path.basename(ruta))
    shutil.copy2(ruta, bak)
    wb.calculation.fullCalcOnLoad = True
    tmp = ruta + ".cos_tmp.xlsx"
    wb.save(tmp)
    despues = _foto(openpyxl.load_workbook(tmp))
    escritas = {("Clientes", r) for r in range(lc + 1, rc + 1)} | {("Historial", r) for r in range(lh + 1, rh + 1)}
    for hoja, celdas in antes.items():
        for (r, c), v in celdas.items():
            if (hoja, r) in escritas:
                continue
            if despues.get(hoja, {}).get((r, c)) != v:
                os.replace(tmp, tmp + ".rechazado")
                raise RuntimeError("verificacion: %s fila %d col %d cambiaria; no se escribe" % (hoja, r, c))
    if os.path.getmtime(ruta) != os.path.getmtime(bak):
        raise RuntimeError("el Excel cambio durante la escritura; no se escribe")
    os.replace(tmp, ruta)
    return {"nuevos": nuevos, "historial": rh - lh, "copia": os.path.basename(bak)}


def G_fmt(d):
    d = re.sub(r"\D", "", d or "")
    return "%s %s %s %s" % (d[:3], d[3:5], d[5:7], d[7:]) if len(d) == 9 else d


# ------------------------------------------------------------------ WhatsApp
def chats(contactos_por_prop, ahora):
    """{clave: {id: bloque}} con los chats de cada contacto (por telefono). Usa galaxia_whatsapp.construir (solo lectura)."""
    import sqlite3
    import whatsapp_triage as wt
    import galaxia_whatsapp as gw
    db = wt._localizar_db()
    if not db:
        return None, "no encuentro la base de WhatsApp Desktop"
    tmp, copia = wt._copia(db)
    out, fallos = {}, {}
    try:
        con = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        lid = gw._lid_map(db)
        for clave, contactos in contactos_por_prop.items():
            leads = [{"lead": c["id"], "nombre": c["nombre"], "telefono_excel": str(c["tel"] or ""), "tel": gw.norm_tel(c["tel"]),
                      "estado": c["estado"], "primer_contacto": ""} for c in contactos]
            salida, fl = gw.construir(con.cursor(), leads, ahora, lid)
            out[clave] = {b["lead"]: b for b in salida if b.get("coincidencia") == "telefono"}
            fallos[clave] = fl
        con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out, fallos


def filas_whatsapp(clave, bloques, est_p, base):
    """Mensajes nuevos (posteriores a base) -> filas de Historial. Rachas de 10 min = una fila."""
    import galaxia31_whatsapp_sync as S
    vistos = set(est_p.get("wa_vistos") or [])
    filas, ids = [], []
    for lid, b in (bloques or {}).items():
        msgs = [m for m in b.get("mensajes") or [] if m["id"] not in vistos]
        pend = [m for m in msgs if datetime.datetime.fromisoformat(m["fecha"]) >= base]
        ids += [m["id"] for m in msgs if datetime.datetime.fromisoformat(m["fecha"]) < base]
        for r in S._rachas(pend):
            filas.append(dict(fecha=r["inicio"].replace(tzinfo=None), id=lid, canal="WhatsApp",
                              quien="Benjamin" if r["quien"] == "Benjamin" else "Contacto",
                              que=S._resumen(r["textos"], r["quien"]),
                              res=S._clasifica(" ".join(r["textos"])) if r["quien"] != "Benjamin" else "", ids=r["ids"]))
    return filas, ids




# ------------------------------------------------------------------ fuente CRM (motor v2, 23/12/2026)
# Para las propiedades con "fuente": "crm" los contactos y el historial salen del CRM Why Malaga (via A,
# crm_conexion.py, solo registros de Benjamin). Mismos pasos, mismo calendario. Las escrituras (leads de la
# captura y WhatsApp) van al CRM como Demand + Opportunity + Interaction, solo en modo real. Nunca se borra.
EST_PROP_CRM = {1: "Descartado", 2: "Aplazado", 3: "Primer contacto", 4: "Primer contacto", 5: "Visita agendada",
                6: "Visita hecha", 7: "Esperando firma", 8: "Mandato firmado", 9: "Mandato firmado", 10: "Descartado"}
EST_OPP_CRM = {1: "Lead", 2: "Visita agendada", 3: "Interesado", 4: "Negociaciones", 5: "Oferta", 6: "Reserva en curso",
               7: "Vendido", 8: "Vendido", 9: "Descartado"}
SEGUIMIENTO_CLI = {"interesado": 3, "negociaciones": 2, "oferta": 2}
PREFIJO = re.compile(r"^\s*\[(\d{1,2}):(\d{2})\]\s*")
QUIEN_RE = re.compile(r"^\s*(Benjamin|Lead|Contacto|Cliente|Propietari[oa]|Agencia|CoS)\s*:\s*", re.I)
_CRM = {}


def _crm():
    if "c" not in _CRM:
        import crm_conexion as cc
        _CRM["c"] = cc.Crm()
    return _CRM["c"]


def _registros(res):
    if isinstance(res, dict) and "records" in res:
        return res["records"] or []
    if isinstance(res, dict) and res.get("id"):
        return [res]
    return res if isinstance(res, list) else []


def _num_estado(s):
    m = re.match(r"\s*(\d+)\.", str(s or ""))
    return int(m.group(1)) if m else 0


def _tags_valor(tags, clave):
    for t in tags or []:
        if str(t).lower().startswith(clave + ":"):
            return str(t).split(":", 1)[1].strip()
    return ""


def interaccion_a_fila(it):
    """Interaction del CRM -> fila de historial del motor (fecha con hora si el resumen la trae, quien, que)."""
    s = str(it.get("summary") or "")
    f = _dt(it.get("date")) or datetime.datetime.min
    m = PREFIJO.match(s)
    if m:
        f = f.replace(hour=int(m.group(1)), minute=int(m.group(2)))
        s = s[m.end():]
    elif it.get("created_date") and f != datetime.datetime.min:
        # 29/12/2026: sin «[HH:MM]» se usa la hora de creacion (Madrid) si es del mismo dia; antes quedaba a las 00:00
        try:
            from zoneinfo import ZoneInfo
            cr = datetime.datetime.fromisoformat(str(it["created_date"]).replace("Z", "")[:19]).replace(tzinfo=datetime.timezone.utc)
            cr = cr.astimezone(ZoneInfo("Europe/Madrid")).replace(tzinfo=None)
            if cr.date() == f.date():
                f = cr
        except Exception:
            pass
    q = QUIEN_RE.match(s)
    if q:
        quien = "Benjamin" if q.group(1).lower() == "benjamin" else ("CoS" if q.group(1).lower() == "cos" else
                                                                  ("Agencia" if q.group(1).lower() == "agencia" else "Contacto"))
        s = s[q.end():]
    else:
        quien = "CoS" if str(it.get("channel") or "") == "Nota" else "Benjamin"
    return dict(fecha=f, canal=str(it.get("channel") or ""), quien=quien, que=s.strip(), res=str(it.get("outcome") or ""),
                next_step=it.get("next_step"), next_step_date=_fecha(it.get("next_step_date")), id=it.get("id"),
                smid=it.get("source_message_id"), creado=str(it.get("created_date") or ""))


def leer_crm(prop, crm=None):
    """(contactos, hist, meta) de una propiedad con fuente crm, en la misma forma que leer() del Excel."""
    crm = crm or _crm()
    pid = (prop.get("crm") or {}).get("id")
    if not pid:
        raise ValueError("falta crm.id en embudos.json")
    p = _registros(crm.llamar("query_property", id=pid))
    if not p:
        raise ValueError("el CRM no devuelve la propiedad %s (¿responsable?)" % pid)
    p = p[0]
    opps = _registros(crm.llamar("query_opportunity", query={"property": pid}, limit=500))
    dem_ids = sorted({o.get("demand") for o in opps if o.get("demand")})
    dems = {}
    for did in dem_ids:
        for d in _registros(crm.llamar("query_demand", id=did)):
            dems[d["id"]] = d
    for d in _registros(crm.llamar("query_demand", query={"interested_properties": pid}, limit=500)):
        dems.setdefault(d["id"], d)
    its = _registros(crm.llamar("query_interaction", query={"related_property": pid}, limit=500))
    contactos, por_registro = [], {}
    # propietario
    pnum = _num_estado(p.get("status"))
    owner = dict(id=p.get("property_id") or "P", nombre=("%s %s" % (p.get("first_name") or "", p.get("last_name") or "")).strip() or "(propietario)",
                 tel=p.get("phone"), email=p.get("email"), prefiere=_n(_tags_valor(p.get("tags"), "prefiere")), canal=p.get("source") or "",
                 origen=p.get("source_detail") or "", perfil="", primer=_fecha(p.get("registration_date")),
                 estado=EST_PROP_CRM.get(pnum, "Primer contacto"), estado_crm=p.get("status"), accion="", proxima=None, visita=None,
                 notas="", rol="propietario", crm_tipo="Property", crm_id=pid, idioma_crm=p.get("language"))
    if pnum == 2:
        owner["accion"] = "aplazado"
    contactos.append(owner)
    por_registro[pid] = owner["id"]
    # clientes: una oportunidad = un contacto; demanda sin oportunidad en esta propiedad = un contacto
    con_opp = set()
    for o in opps:
        d = dems.get(o.get("demand")) or {}
        con_opp.add(o.get("demand"))
        num = _num_estado(o.get("status"))
        cid = o.get("opportunity_id") or ("O-" + o["id"][-6:])
        contactos.append(dict(id=cid, nombre=("%s %s" % (d.get("first_name") or "", d.get("last_name") or "")).strip() or "(sin nombre)",
                              tel=d.get("phone"), email=d.get("email"), prefiere=_n(_tags_valor(d.get("tags"), "prefiere")),
                              canal=d.get("source") or "", origen=d.get("source_detail") or "", perfil=d.get("company") or "",
                              primer=_fecha(o.get("registration_date") or d.get("registration_date")),
                              estado=EST_OPP_CRM.get(num, "Lead"), estado_crm=o.get("status"), accion="", proxima=None,
                              visita=o.get("visit_date"), notas=str(d.get("notes") or "")[:300], rol="cliente",
                              crm_tipo="Opportunity", crm_id=o["id"], demand_id=o.get("demand"), idioma_crm=d.get("language")))
        por_registro[o["id"]] = cid
        if o.get("demand"):
            por_registro.setdefault(o["demand"], cid)
    for did, d in dems.items():
        if did in con_opp:
            continue
        num = _num_estado(d.get("status"))
        cid = d.get("demand_id") or ("D-" + did[-6:])
        contactos.append(dict(id=cid, nombre=("%s %s" % (d.get("first_name") or "", d.get("last_name") or "")).strip() or "(sin nombre)",
                              tel=d.get("phone"), email=d.get("email"), prefiere=_n(_tags_valor(d.get("tags"), "prefiere")),
                              canal=d.get("source") or "", origen=d.get("source_detail") or "", perfil=d.get("company") or "",
                              primer=_fecha(d.get("registration_date")), estado="Descartado" if num in (6, 7) else "Lead",
                              estado_crm=d.get("status"), accion="", proxima=None, visita=None, notas=str(d.get("notes") or "")[:300],
                              rol="cliente", crm_tipo="Demand", crm_id=did, demand_id=did, idioma_crm=d.get("language")))
        por_registro[did] = cid
    # historial
    hist, smids = {}, set()
    for it in its:
        if it.get("source_message_id"):
            smids.add(it["source_message_id"])
        cid = (por_registro.get(it.get("related_opportunity")) or por_registro.get(it.get("related_record"))
               or (owner["id"] if it.get("related_entity") == "Property" else None))
        if not cid:
            continue
        hist.setdefault(cid, []).append(interaccion_a_fila(it))
    por_id = {c["id"]: c for c in contactos}
    for cid, v in hist.items():
        # 23/12/2026: el CRM guarda solo el dia. Con varias interacciones el mismo dia sin hora, manda la ultima creada
        # (antes ganaba el orden de lectura y salio el paso viejo de Lucia: "enviar el enlace", ya enviado).
        v.sort(key=lambda x: (x["fecha"], x.get("creado") or ""))
        conf = [x for x in v if x.get("next_step_date") or x.get("next_step")]
        if conf and cid in por_id:
            u = conf[-1]
            # 29/12/2026: «contestar/escribir/enviar...» ya esta hecho si despues Benjamin escribio a ese contacto
            # (Esperanza: la nota del CoS decia «contestar sobre el precio» y Benjamin contesto a las 11:35)
            if HECHO_SI_ESCRIBE.match(str(u.get("next_step") or "")) and any(
                    x["quien"] == "Benjamin" and x["canal"] in ("WhatsApp", "Email") and x["fecha"] > u["fecha"] for x in v):
                continue
            por_id[cid]["accion"] = (str(u.get("next_step") or "") + (" aplazado" if por_id[cid]["accion"] == "aplazado" else "")).strip()
            por_id[cid]["proxima"] = u.get("next_step_date")
    meta = dict(property=p, pid=pid, smids=smids, n_opps=len(opps), n_dems=len(dems), n_its=len(its))
    return contactos, hist, meta


def firma_crm(prop, crm=None):
    """Huella barata de lo que hay en el CRM para una propiedad: ids y fechas de cambio, sin datos de contacto.
    En las pasadas ligeras, si no cambia (y no hay WhatsApp nuevo) no se relee la propiedad entera."""
    crm = crm or _crm()
    pid = (prop.get("crm") or {}).get("id")
    partes = []
    for t, q in (("query_property", None), ("query_opportunity", {"property": pid}),
                 ("query_demand", {"interested_properties": pid}), ("query_interaction", {"related_property": pid})):
        if q is None:
            regs = _registros(crm.llamar(t, id=pid, fields=["updated_date"]))
        else:
            regs = _registros(crm.llamar(t, query=q, fields=["updated_date"], limit=500))
        partes.append("%s:%d:%s" % (t, len(regs), max([str(x.get("updated_date")) for x in regs] or [""])))
    return hashlib.sha1("|".join(partes).encode()).hexdigest()[:16]


def pais_de(tel, conf):
    tabla = conf.get("pais_por_prefijo") or {}
    s = re.sub(r"[^\d+]", "", str(tel or ""))
    if s.startswith("00"):
        s = "+" + s[2:]
    if not s.startswith("+"):
        return "España"
    d = s[1:]
    for n in (4, 3, 2, 1):
        if d[:n] in tabla:
            return tabla[d[:n]]
    return "España"


RESP_DEFECTO = "benjamin@whymalaga.com"
FECHA_TABLA = {"Property": ("query_property", "update_property"), "Opportunity": ("query_opportunity", "update_opportunity"),
               "Demand": ("query_demand", "update_demand")}


def subir_ultima_interaccion(crm, pendientes):
    """26/12/2026 (Benjamin): el CRM salta con «sin primer contacto» / «sin interaccion» si last_interaction_date esta vacia.
    pendientes = {(entidad, id): fecha}. Solo adelanta la fecha, nunca la retrasa. Devuelve cuantas cambio."""
    n = 0
    for (ent, rid), f in pendientes.items():
        if ent not in FECHA_TABLA or not rid or not f:
            continue
        q, u = FECHA_TABLA[ent]
        reg = _registros(crm.llamar(q, id=rid, fields=["last_interaction_date"]))
        actual = str((reg[0] if reg else {}).get("last_interaction_date") or "")
        if actual >= f.isoformat():
            continue
        crm.llamar(u, escribir=True, id=rid, data={"last_interaction_date": f.isoformat()})
        n += 1
    return n


def _apuntar(pend, ent, rid, f):
    if rid and f and (pend.get((ent, rid)) is None or pend[(ent, rid)] < f):
        pend[(ent, rid)] = f


def escribir_crm_lead(crm, prop, conf, ev, pid, resp=None, pend=None):
    """Lead de la captura -> Demand + Opportunity + Interaction en el CRM. Devuelve el id de la oportunidad.
    23/12/2026: el CRM solo deja ver a Benjamin lo que lleva su email de responsable; sin el, lo escrito queda invisible."""
    resp = resp or RESP_DEFECTO
    nombre = (ev.get("nombre") or "").split()
    tel = ("+" + tel_wa(ev["tel"])) if tel_wa(ev.get("tel")) else ""
    canal = "Idealista" if "idealista" in ev["canal"].lower() else ("Web whymalaga.com" if "web" in ev["canal"].lower() else "Otro")
    dem = crm.llamar("invoke_alta_registro", escribir=True, entity="Demand", data={
        "first_name": nombre[0] if nombre else "(sin nombre)", "last_name": " ".join(nombre[1:]), "phone": tel,
        "email": ev.get("email") or "", "country": pais_de(tel, conf), "source": canal, "source_detail": ev.get("que") or "",
        "status": "1. Lead", "operation": "CompraVenta", "interested_properties": [pid],
        "registration_date": ev["fecha"].date().isoformat(), "original_message": ev.get("enlace") or "",
        "responsible_email": resp})
    dem = (dem.get("body") if isinstance(dem, dict) and "body" in dem else dem) or {}
    did = dem.get("id")
    opp = crm.llamar("invoke_alta_registro", escribir=True, entity="Opportunity", data={
        "demand": did, "property": pid, "type": "CompraVenta", "status": "1. Lead",
        "registration_date": ev["fecha"].date().isoformat(), "responsible_email": resp})
    opp = (opp.get("body") if isinstance(opp, dict) and "body" in opp else opp) or {}
    crm.llamar("create_interaction", escribir=True, date=ev["fecha"].date().isoformat(), channel="Otro" if canal == "Idealista" else "Email",
               contact=ev.get("nombre") or tel, summary="[%s] Lead: %s%s" % (ev["fecha"].strftime("%H:%M"), "Idealista: " if canal == "Idealista" else "", ev.get("que") or ""),
               outcome="Pide información", related_entity="Demand" if did else "Opportunity", related_record=did or opp.get("id"),
               related_opportunity=opp.get("id"), related_property=pid, source_message_id=ev.get("enlace") or "",
               related_responsible_email=resp)
    if pend is not None:
        _apuntar(pend, "Opportunity", opp.get("id"), ev["fecha"].date())
        _apuntar(pend, "Demand", did, ev["fecha"].date())
    return opp.get("id") or did


def escribir_crm_whatsapp(crm, fila, contacto, pid, resp=None, pend=None):
    """Racha de WhatsApp -> Interaction (source_message_id = id del primer mensaje)."""
    resp = resp or RESP_DEFECTO
    quien = "Benjamin" if fila["quien"] == "Benjamin" else ("Propietario" if contacto["rol"] == "propietario" else "Lead")
    rel = {"related_entity": contacto["crm_tipo"], "related_record": contacto["crm_id"], "related_property": pid}
    if contacto["crm_tipo"] == "Opportunity":
        rel["related_opportunity"] = contacto["crm_id"]
        if contacto.get("demand_id"):
            # 29/12/2026: la ficha del cliente en el CRM es la Demand; enlazada a la Opportunity no salia en su historial
            rel.update(related_entity="Demand", related_record=contacto["demand_id"])
    crm.llamar("create_interaction", escribir=True, date=fila["fecha"].date().isoformat(), channel="WhatsApp",
               contact=contacto["nombre"], summary="[%s] %s: %s" % (fila["fecha"].strftime("%H:%M"), quien, fila["que"]),
               source_message_id=fila["ids"][0], related_responsible_email=resp, **rel)
    if pend is not None:
        _apuntar(pend, contacto["crm_tipo"], contacto["crm_id"], fila["fecha"].date())
        if contacto["crm_tipo"] == "Opportunity":
            _apuntar(pend, "Demand", contacto.get("demand_id"), fila["fecha"].date())


# ------------------------------------------------------------------ pasada
def _leer_estado():
    try:
        return json.load(open(ESTADO, encoding="utf-8"))
    except Exception:
        return {}


def _escribir_estado(e):
    tmp = ESTADO + ".tmp"
    json.dump(e, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, ESTADO)


def run(dry=False, ahora=None):
    dry = dry or ("--dry-run" in sys.argv)
    ahora = ahora or datetime.datetime.now()
    hoy = ahora.date()
    try:
        conf = cargar_config()
    except Exception as e:
        return {"ok": False, "motivo": "no leo embudos.json: %s" % e}
    seco_global = conf.get("modo", "seco") != "real"
    nm = ahora.hour * 60 + ahora.minute
    if not dry and not seco_global and not (7 * 60 + 30 <= nm <= 21 * 60 + 30):
        return {"ok": True, "motivo": "fuera de ventana (07:30 a 21:30)"}
    cal = conf.get("calendario") or {}
    cfg = load_config()
    est = _leer_estado()
    est.setdefault("propiedades", {})
    res = {"ok": True, "modo": "seco" if seco_global else "real", "propiedades": {}}

    # 1) leer cada propiedad
    props, quietas = {}, set()   # quietas: saltadas en la ligera; sus bloques siguen contando como ocupados
    for clave, prop in (conf.get("propiedades") or {}).items():
        if not prop.get("activo", True):
            continue
        if prop.get("fuente") == "crm":
            r = {"fuente": "crm"}
            if os.environ.get("EMBUDO_SIN_MAC") and not os.environ.get("EMBUDO_CRM_FALSO"):
                r["aviso"] = "fuente crm: solo se lee desde el Mac"
                res["propiedades"][clave] = r
                continue
            try:
                ep0 = est["propiedades"].setdefault(clave, {})
                if os.environ.get("AICOS_PASADA") == "ligera" and not dry:
                    # 23/12/2026: pasada ligera. Solo se relee si el CRM ha cambiado o hay WhatsApp nuevo de un contacto conocido
                    fi = firma_crm(prop)
                    tels = ep0.get("tels") or {}
                    nuevo_wa = False
                    if tels and fi == ep0.get("firma"):
                        falsos = [dict(id=k, nombre="", tel=v, estado="") for k, v in tels.items()]
                        bloques, _ = chats({clave: falsos}, ahora.astimezone())
                        vistos = set(ep0.get("wa_vistos") or [])
                        base_wa = datetime.datetime.fromisoformat(prop.get("base_whatsapp") or prop.get("creado")).astimezone()
                        nuevo_wa = any(m["id"] not in vistos and datetime.datetime.fromisoformat(m["fecha"]) >= base_wa
                                       for b in ((bloques or {}).get(clave) or {}).values() for m in b.get("mensajes") or [])
                        if not nuevo_wa:
                            r["ligera"] = "sin cambios en el CRM ni WhatsApp nuevo: no se relee"
                            quietas.add(clave)
                            res["propiedades"][clave] = r
                            continue
                    ep0["firma"] = fi
                contactos, hist, meta = leer_crm(prop)
                ep0["tels"] = {c["id"]: str(c["tel"]) for c in contactos if tel_wa(c["tel"])}
                if os.environ.get("AICOS_PASADA") != "ligera" or dry:
                    try:
                        ep0["firma"] = firma_crm(prop)
                    except Exception:
                        pass
            except Exception as e:
                r["aviso"] = "no leo el CRM: %s" % e
                res["propiedades"][clave] = r
                continue
            r.update(crm={k: v for k, v in meta.items() if k.startswith("n_")})
            props[clave] = dict(prop=prop, ruta=None, contactos=contactos, hist=hist, r=r, meta=meta,
                                seco=seco_global or prop.get("modo") == "seco")
            r["fase"] = fase(contactos)
            continue
        ruta = ruta_excel(prop)
        r = {"excel": os.path.basename(ruta) if ruta else None}
        if not ruta or not os.path.exists(ruta):
            r["aviso"] = "no encuentro el Excel (python3 embudo.py --crear %s)" % clave
            res["propiedades"][clave] = r
            continue
        contactos, hist = leer(ruta)
        props[clave] = dict(prop=prop, ruta=ruta, contactos=contactos, hist=hist, r=r,
                            seco=seco_global or prop.get("modo") == "seco")
        r["fase"] = fase(contactos)

    # 2) WhatsApp (solo en el Mac)
    wa, wa_fallos = {}, {}
    if props and not os.environ.get("EMBUDO_SIN_MAC"):
        try:
            vivos = {k: [c for c in v["contactos"] if tel_wa(c["tel"])] for k, v in props.items()}
            wa, wa_fallos = chats(vivos, ahora.astimezone())
            if wa is None:
                res["whatsapp"] = wa_fallos
                wa, wa_fallos = {}, {}
            else:
                tmp = WA_SALIDA + ".tmp"
                json.dump({"generado": ahora.isoformat(timespec="seconds"), "escritor": "embudo.py",
                           "propiedades": {k: list(v.values()) for k, v in wa.items()}, "fallos": wa_fallos},
                          open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                os.replace(tmp, WA_SALIDA)
        except Exception as e:
            res["whatsapp"] = "fallo: %s" % e
            wa = {}

    # 3) captura y sincronia -> Excel (solo añade)
    for clave, P in props.items():
        prop, r, ep = P["prop"], P["r"], est["propiedades"].setdefault(clave, {})
        leads, ids = [], []
        if r["fase"] == 2 and not os.environ.get("EMBUDO_SIN_MAC"):
            try:
                leads, ids = captura(prop, ep, P["contactos"])
            except Exception as e:
                r["captura"] = "fallo: %s" % e
        conocidos = {tel_wa(c["tel"]) for c in P["contactos"] if tel_wa(c["tel"])} | \
                    {str(c["email"] or "").lower() for c in P["contactos"] if c["email"]}
        nuevos = []
        for ev in leads:
            k = tel_wa(ev["tel"]) or ev["email"].lower()
            if k and k in conocidos:
                continue           # ya esta: no se duplica (su mensaje queda en el correo)
            nuevos.append(ev)
            if k:
                conocidos.add(k)
        base = datetime.datetime.fromisoformat(prop.get("base_whatsapp") or prop.get("creado")).astimezone()
        fh, ids_base = filas_whatsapp(clave, wa.get(clave), ep, base)
        r["leads_nuevos"] = [(e["nombre"], tel_fmt(e["tel"])) for e in nuevos]
        if P.get("meta"):
            fh = [f for f in fh if f["ids"][0] not in P["meta"]["smids"]]
        r["filas_whatsapp"] = len(fh)
        if P.get("meta"):
            # fuente crm: escribe en el CRM (solo real); lo escrito se relee para los pasos
            if (nuevos or fh) and not P["seco"]:
                crm, pid, por_id, hechos = _crm(), P["meta"]["pid"], {c["id"]: c for c in P["contactos"]}, 0
                resp = (P["meta"].get("property") or {}).get("responsible_email") or RESP_DEFECTO
                escritos, pend = set(), {}
                try:
                    for ev in nuevos:
                        escribir_crm_lead(crm, prop, conf, ev, pid, resp, pend)
                        hechos += 1
                        if ev.get("enlace"):
                            escritos.add(ev["enlace"])
                    for f in fh:
                        if f["id"] in por_id:
                            escribir_crm_whatsapp(crm, f, por_id[f["id"]], pid, resp, pend)
                            hechos += 1
                            escritos.add(f["ids"][0])
                    ep["wa_vistos"] = sorted(set(ep.get("wa_vistos") or []) | {i for f in fh for i in f["ids"]} | set(ids_base))[-3000:]
                    ep["msg_vistos"] = sorted(set(ep.get("msg_vistos") or []) | set(ids))[-2000:]
                    ep["captura_ok"] = hoy.isoformat()
                    try:
                        r["fecha_ultima_interaccion"] = subir_ultima_interaccion(crm, pend)
                    except Exception as e2:
                        r["fecha_ultima_interaccion"] = "fallo: %s" % e2
                    P["contactos"], P["hist"], P["meta"] = leer_crm(prop)
                    r["escrito_crm"] = hechos
                    invisibles = sorted(escritos - P["meta"]["smids"])
                    if invisibles:
                        # 23/12/2026: el CRM dijo que si pero al releer no esta. Que se vea en el estado y en el log
                        r["escritura"] = "escrito pero no se ve al releer: %d (%s)" % (len(invisibles), ", ".join(invisibles[:5]))
                        log("embudo %s: %s" % (clave, r["escritura"]))
                except Exception as e:
                    r["escritura"] = "fallo en el CRM tras %d escrituras: %s" % (hechos, e)
            elif not P["seco"]:
                ep["wa_vistos"] = sorted(set(ep.get("wa_vistos") or []) | set(ids_base))[-3000:]
                ep["msg_vistos"] = sorted(set(ep.get("msg_vistos") or []) | set(ids))[-2000:]
                ep["captura_ok"] = hoy.isoformat()
            continue
        if (nuevos or fh) and not P["seco"]:
            bl = _bloqueado(P["ruta"])
            if bl:
                r["pospuesto"] = bl
            else:
                try:
                    r["escrito"] = anadir(P["ruta"], prop, nuevos, fh)
                    ep["wa_vistos"] = sorted(set(ep.get("wa_vistos") or []) | {i for f in fh for i in f["ids"]} | set(ids_base))[-3000:]
                    ep["msg_vistos"] = sorted(set(ep.get("msg_vistos") or []) | set(ids))[-2000:]
                    ep["captura_ok"] = hoy.isoformat()
                    P["contactos"], P["hist"] = leer(P["ruta"])
                except Exception as e:
                    r["escritura"] = "fallo: %s" % e
        elif not P["seco"]:
            ep["wa_vistos"] = sorted(set(ep.get("wa_vistos") or []) | set(ids_base))[-3000:]
            ep["msg_vistos"] = sorted(set(ep.get("msg_vistos") or []) | set(ids))[-2000:]
            ep["captura_ok"] = hoy.isoformat()

    # 4) pasos
    pasos = []
    for clave, P in props.items():
        prop, r = P["prop"], P["r"]
        r["pasos"], r["saltados"] = [], {}
        for c in P["contactos"]:
            if r["fase"] == 1 and c["rol"] == "cliente":
                continue       # sin mandato no se trabaja a clientes
            if r["fase"] == 0:
                continue
            bloque = (wa.get(clave) or {}).get(c["id"]) or {}
            h = P["hist"].get(c["id"], [])
            # mensajes del chat ya volcados al Historial no se cuentan dos veces: eventos_de deduplica por dia y texto
            p, mot = paso(c, h, bloque.get("mensajes"), hoy, prop, cal)
            if not p:
                r["saltados"][mot] = r["saltados"].get(mot, 0) + 1
                continue
            ev = eventos_de(c, h, bloque.get("mensajes"))
            # 28/12/2026: idioma del chat (manda el WhatsApp; si no hay, el campo del CRM; si no, espanol)
            msgs = [(m.get("quien"), m.get("texto")) for m in (bloque.get("mensajes") or [])] or \
                   [(e.get("quien"), e.get("que")) for e in ev if str(e.get("canal")) == "WhatsApp"]
            c["idioma"] = idioma_wa.detectar(msgs) or idioma_wa.de_crm(c.get("idioma_crm")) or "es"
            p.update(clave=clave, c=c, eventos=ev, huella=huella(c, p, ev))
            pasos.append(p)
            # 28/12/2026: una llamada o cita con fecha y hora pactadas tiene su propio bloque aunque hoy toque otro paso
            # (Lucia: «No worries at all» abrió un paso de respuesta y la llamada del 30/12 a las 12:00 se quedo sin bloque)
            hm = HORA.search(c.get("accion") or "")
            if p["clase"] != "manual" and hm and c.get("proxima") and c["proxima"] > hoy:
                tipo_f = "llamada" if re.search(r"\b(llam|call|anruf|telefon)", c["accion"], re.I) else p["tipo"]
                q = dict(p, id=c["id"] + "#fija", tipo=tipo_f, due=c["proxima"], minstart=int(hm.group(1)) * 60 + int(hm.group(2)),
                         prio=0, clase="manual", motivo="fecha fijada: %s" % c["accion"][:80])
                q["huella"] = huella(c, q, ev)
                pasos.append(q)

    # 5) calendario
    dias, d = [], (hoy if _lab(hoy) else _prox_lab(hoy))
    while len(dias) < int(cal.get("horizonte_lab", 7)):
        if _lab(d):
            dias.append(d)
        d += datetime.timedelta(days=1)
    try:
        dispo = json.load(open(DISPO))
    except Exception:
        dispo = {}
    gal = _galaxia_spans()
    svc, vivos_ibn = None, []
    escribe_cal = any(not P["seco"] for P in props.values())
    if escribe_cal or not os.environ.get("EMBUDO_SIN_MAC"):
        try:
            svc = _servicio()
            vivos_ibn = ibn_eventos(svc, dias[0], dias[-1])
        except Exception as e:
            res["calendario"] = "sin lectura del calendario IBN (%s)" % e
            svc = None
            if escribe_cal:
                escribe_cal = False
                res["calendario"] += "; no escribo"
    propios = [e for e in vivos_ibn if es_propio(e)]
    # 28/12/2026: si hay una cita pactada (bloque cos_cita de embudo_citas.py) con ese contacto, la cita es el siguiente
    # contacto: no se planifica nada para el antes ni ese mismo dia (si no, salian dos bloques para la misma llamada)
    citas = {}
    for e in vivos_ibn:
        pv = (e.get("extendedProperties") or {}).get("private") or {}
        if pv.get("cos_cita") == "1" and pv.get("cos_cita_lead"):
            d = e.get("start", {}).get("dateTime", "")[:10]
            citas[pv["cos_cita_lead"]] = max(citas.get(pv["cos_cita_lead"], ""), d)
    if citas:
        quedan = []
        for p in pasos:
            d = citas.get("%s:%s" % (p["clave"], p["id"].split("#")[0]))
            if d and p["due"].isoformat() <= d:
                sal = res["propiedades"].setdefault(p["clave"], props[p["clave"]]["r"]).setdefault("saltados", {})
                sal["cita pactada"] = sal.get("cita pactada", 0) + 1
                continue
            quedan.append(p)
        pasos = quedan
    por_contacto = {}
    for e in propios:
        pv = e["extendedProperties"]["private"]
        por_contacto.setdefault((pv.get("embudo"), pv.get("contacto")), []).append(e)
    from config import almuerzo
    alm = almuerzo(cfg) or ("14:00", "15:00")
    tarde = _m(cal.get("tarde_desde", "15:00"))
    maxdia = int(cal.get("max_bloques_dia", 3))
    pend = sorted(pasos, key=lambda p: (p["prio"], p["due"], p["clave"], p["id"]))
    plan, usados = [], set()
    # 28/12/2026: paso con fecha y hora pactadas (p. ej. «llamar a Lucia a las 12:00») va a esa hora ese dia, aunque el dia
    # este ocupado, de viaje, sea festivo o fin de semana: es un compromiso. 29/12: tambien sabado y domingo (la llamada con
    # Lucia del sabado 02/01 acababa el lunes 04/01 a las 13:30). Dentro del horizonte del calendario (dias[-1]).
    for p in [p for p in pend if p["clase"] == "manual" and p["minstart"] and hoy <= p["due"] <= dias[-1]]:
        k = (p["clave"], p["id"])
        if k in usados:
            continue
        dia = p["due"]
        e = next((e for e in vivos_ibn if es_propio(e) and e.get("start", {}).get("dateTime", "").startswith(dia.isoformat())
                  and (e["extendedProperties"]["private"].get("embudo"), e["extendedProperties"]["private"].get("contacto")) == k
                  and _m(e["start"]["dateTime"][11:16]) == p["minstart"]), None)
        plan.append((dia, p["minstart"], p["minstart"] + DUR[p["tipo"]], p, e))
        usados.add(k)
    for dia in dias:
        ventana = jornada(dia, cfg, dispo.get("all_day_events"))
        if not ventana:
            continue
        hoy_p = [p for p in pend if (p["clave"], p["id"]) not in usados and p["due"] <= dia]
        if not hoy_p:
            continue
        extra, mantener = [], {}
        for e in vivos_ibn:
            ini = e.get("start", {}).get("dateTime", "")
            if not ini.startswith(dia.isoformat()) or e.get("transparency") == "transparent":
                continue
            a, b = _m(ini[11:16]), _m(e["end"]["dateTime"][11:16])
            if es_propio(e):
                pv = e["extendedProperties"]["private"]
                if pv.get("embudo") in quietas:
                    extra.append((a, b + 5))
                    continue
                k = (pv.get("embudo"), pv.get("contacto"))
                if any((p["clave"], p["id"]) == k and p["tipo"] == pv.get("tipo") for p in hoy_p):
                    mantener[k] = e
                    extra.append((a, b + 5))
                continue
            extra.append((a, b + 5))
        extra += gal.get(dia.isoformat(), [])
        oc = ocupado(dispo, dia, alm, extra)
        if oc is None:
            continue
        desde = (ahora.hour * 60 + ahora.minute + 10) if dia == hoy else 0
        segs = huecos(oc, ventana, desde)
        cupo = maxdia - len(mantener)
        for p in hoy_p:
            k = (p["clave"], p["id"])
            if k in mantener:
                e = mantener[k]
                plan.append((dia, _m(e["start"]["dateTime"][11:16]), _m(e["end"]["dateTime"][11:16]), p, e))
                usados.add(k)
                continue
            if cupo <= 0:
                continue
            sl = colocar(segs, p["tipo"], p["minstart"], tarde)
            if not sl:
                continue
            cupo -= 1
            plan.append((dia, sl[0], sl[1], p, None))
            usados.add(k)
    sin_sitio = ["%s/%s" % (p["clave"], p["id"]) for p in pasos if (p["clave"], p["id"]) not in usados and p["due"] <= dias[-1]]

    juez = bool(conf.get("texto_juez"))
    creados = actualizados = borrados = llamadas_juez = 0
    detalle = []
    conservar = set()
    for dia, a, b, p, e in sorted(plan, key=lambda x: (x[0], x[1])):
        P = props[p["clave"]]
        prop, c = P["prop"], p["c"]
        seco = P["seco"] or not escribe_cal or svc is None
        previo = ((e or {}).get("extendedProperties") or {}).get("private") or {}
        texto, gui = texto_plantilla(p, c, prop), guion(p, c, prop)
        cache = est.setdefault("textos", {}).get("%s/%s" % (p["clave"], p["id"])) or {}
        if cache.get("huella") == p["huella"] and cache.get("texto"):
            texto, gui = cache["texto"], cache.get("guion") or gui
        elif juez and not seco and llamadas_juez < int(conf.get("juez_max_pasada", 4)):
            llamadas_juez += 1
            dato = texto_juez(p, c, prop, p["eventos"])
            if dato:
                texto, gui = dato["texto"], dato.get("guion") or gui
                est["textos"]["%s/%s" % (p["clave"], p["id"])] = {"huella": p["huella"], "texto": texto, "guion": gui,
                                                                   "ts": ahora.isoformat(timespec="seconds")}
        verbo = "Llamar a" if p["tipo"] == "llamada" else ("Revisar" if p["clase"] == "revision" else "Escribir a")
        titulo = "%s %s %s · %s" % (TITULO, verbo, c["nombre"].split(" ")[0].title() or c["id"], prop.get("corto") or prop["nombre"])
        desc = descripcion(p, c, prop, p["eventos"], texto, gui, P["ruta"])
        loc = ("tel:+" + tel_wa(c["tel"])) if tel_wa(c["tel"]) else ""
        detalle.append(dict(dia=dia.isoformat(), hora=_hhmm(a), titulo=titulo, motivo=p["motivo"],
                            accion="mantener" if e and previo.get("huella") == p["huella"] else ("actualizar" if e else "crear"),
                            texto=texto, propiedad=p["clave"]))
        if e:
            conservar.add(e["id"])
        if seco:
            continue
        priv = {MARCA: "1", "embudo": p["clave"], "contacto": p["id"], "tipo": p["tipo"], "huella": p["huella"]}
        if e:
            if previo.get("huella") != p["huella"] or e.get("summary") != titulo:
                svc.events().patch(calendarId=CALENDAR, eventId=e["id"], body={
                    "summary": titulo, "description": desc, "location": loc,
                    "extendedProperties": {"private": priv}}).execute()
                actualizados += 1
            continue
        body = {"summary": titulo, "description": desc, "location": loc,
                "start": {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(a)), "timeZone": "Europe/Madrid"},
                "end": {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(b)), "timeZone": "Europe/Madrid"},
                "transparency": "opaque" if cal.get("ocupado", True) else "transparent",
                "extendedProperties": {"private": priv}}
        svc.events().insert(calendarId=CALENDAR, body=body).execute()
        creados += 1
    # bloques propios futuros que ya no tocan (solo de propiedades en real): se retiran. Lo pasado no se toca.
    ahora_iso = ahora.strftime("%Y-%m-%dT%H:%M")
    for e in propios:
        pv = e["extendedProperties"]["private"]
        P = props.get(pv.get("embudo"))
        if e["id"] in conservar or not P or P["seco"] or not escribe_cal or svc is None:
            continue
        if e.get("start", {}).get("dateTime", "")[:16] <= ahora_iso:
            continue
        svc.events().delete(calendarId=CALENDAR, eventId=e["id"]).execute()
        borrados += 1

    for clave, P in props.items():
        P["r"]["pasos"] = [x for x in detalle if x["propiedad"] == clave]
        res["propiedades"][clave] = P["r"]
    res.update(planificados=len(plan), creados=creados, actualizados=actualizados, borrados=borrados,
               sin_sitio=sin_sitio, llamadas_juez=llamadas_juez)
    est.update(generado=ahora.isoformat(timespec="seconds"), resultado=res)
    if not dry:
        _escribir_estado(est)
        log("embudo: %s" % json.dumps({k: v for k, v in res.items() if k != "propiedades"}, ensure_ascii=False))
    return res



# ------------------------------------------------------------------ ordenes de Benjamin (skill /nueva-promocion)
# 16/12/2026 (Benjamin): "todo el mundo sabe exactamente lo que hay que hacer y donde hay que actualizarlo".
# El estado de una propiedad o de un contacto se apunta en UN sitio: el Excel del embudo (hasta que llegue el CRM).
# Cualquier chat lo cambia con una orden: con Mac, `python3 embudo.py --orden '<json>'`; sin Mac, un fichero
# {"tipo": "embudo", ...} en todo_deltas/remotos/ que remotos.py entrega aqui. Las ordenes escriben aunque el
# motor este en seco (el modo solo frena lo automatico). Mismas barreras: copia previa, verificacion celda a celda.
CAMPOS_ESTADO = {"estado": "Estado", "accion": "Próxima acción", "fecha_proxima": "Fecha próxima",
                 "visita": "Visita (dd/mm/aaaa hh:mm)", "prefiere": "Prefiere"}


class Pospuesto(Exception):
    pass


def _buscar(wb, o):
    """(hoja, fila) del contacto por id, telefono, email o nombre unico. None si no esta."""
    tel, em, nom = tel_wa(o.get("telefono") or o.get("tel")), str(o.get("email") or "").lower().strip(), _n(o.get("nombre"))
    cand = []
    for hoja in ("Propietario", "Clientes"):
        ws = wb[hoja]
        for r in range(2, ws.max_row + 1):
            v = [ws.cell(r, c + 1).value for c in range(len(COLS))]
            if not v[0]:
                continue
            if o.get("id") and str(v[0]).strip() == str(o["id"]).strip():
                return hoja, r
            if (tel and tel_wa(v[2]) == tel) or (em and str(v[3] or "").lower().strip() == em):
                return hoja, r
            if nom and _n(v[1]) == nom:
                cand.append((hoja, r))
    if not o.get("id") and not tel and not em and len(cand) == 1:
        return cand[0]
    if len(cand) > 1:
        raise ValueError("hay %d contactos con ese nombre: da el id o el teléfono" % len(cand))
    return None


def _guardar_cambios(ruta, cambio):
    """cambio(wb) -> (celdas_permitidas {(hoja,fila,col)}, filas_nuevas {(hoja,fila)}, resultado)."""
    import openpyxl
    if not os.path.exists(ruta):
        raise ValueError("no existe el Excel %s" % ruta)
    bl = _bloqueado(ruta)
    if bl:
        raise Pospuesto(bl)
    wb = openpyxl.load_workbook(ruta)
    antes = _foto(wb)
    permitidas, nuevas, res = cambio(wb)
    carpeta = os.path.dirname(ruta)
    bak = os.path.join(_archivo_dir(carpeta), datetime.datetime.now().strftime("%Y%m%d_%H%M%S_") + os.path.basename(ruta))
    shutil.copy2(ruta, bak)
    wb.calculation.fullCalcOnLoad = True
    tmp = ruta + ".cos_tmp.xlsx"
    wb.save(tmp)
    despues = _foto(openpyxl.load_workbook(tmp))
    for hoja, celdas in antes.items():
        for (r, c), v in celdas.items():
            if (hoja, r) in nuevas or (hoja, r, c) in permitidas:
                continue
            if despues.get(hoja, {}).get((r, c)) != v:
                os.replace(tmp, tmp + ".rechazado")
                raise RuntimeError("verificacion: %s fila %d col %d cambiaria; no se escribe" % (hoja, r, c))
    if os.path.getmtime(ruta) != os.path.getmtime(bak):
        raise RuntimeError("el Excel cambio durante la escritura; no se escribe")
    os.replace(tmp, ruta)
    res["copia"] = os.path.basename(bak)
    return res


def _ultima_fila(ws):
    last = 1
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value not in (None, "") or ws.cell(r, 2).value not in (None, ""):
            last = r
    return last


def _nuevo_id(wb, hoja, sigla):
    ws = wb[hoja]
    pat = re.compile((r"P-(\d+)" if hoja == "Propietario" else re.escape(sigla) + r"-(\d+)"))
    mx = 0
    for r in range(2, ws.max_row + 1):
        m = pat.match(str(ws.cell(r, 1).value or ""))
        if m:
            mx = max(mx, int(m.group(1)))
    return ("P-%d" % (mx + 1)) if hoja == "Propietario" else "%s-%03d" % (sigla, mx + 1)


def aplicar_orden(o):
    """Orden de Benjamin. op: alta | lead | contacto | estado ("accion" es la proxima accion del contacto). Devuelve dict; lanza Pospuesto si el Excel esta ocupado."""
    acc = str(o.get("op") or "").lower()
    if acc == "alta":
        return _alta(o)
    conf = cargar_config()
    clave = o.get("propiedad")
    prop = (conf.get("propiedades") or {}).get(clave)
    if not prop:
        raise ValueError("propiedad desconocida: %s (claves: %s)" % (clave, ", ".join(conf.get("propiedades") or {})))
    ruta = ruta_excel(prop)
    ahora = datetime.datetime.now().replace(second=0, microsecond=0)
    fecha = _dt(o.get("fecha")) or ahora

    if acc == "lead":
        def cambio(wb):
            hoja = "Propietario" if o.get("rol") == "propietario" else "Clientes"
            ya = _buscar(wb, {k: o.get(k) for k in ("telefono", "email")}) if (o.get("telefono") or o.get("email")) else None
            wh = wb["Historial"]
            if ya:
                lid = wb[ya[0]].cell(ya[1], 1).value
                rh = _ultima_fila(wh) + 1
                _fila_historial(wh, rh, dict(fecha=fecha, id=lid, canal=o.get("canal") or "", quien="Contacto",
                                             que="Vuelve a entrar: " + str(o.get("que") or o.get("canal") or "")))
                return set(), {("Historial", rh)}, {"ok": True, "id": lid, "ya_estaba": True}
            ws = wb[hoja]
            r = _ultima_fila(ws) + 1
            lid = _nuevo_id(wb, hoja, prop["sigla"])
            _fila_contacto(ws, r, dict(id=lid, nombre=o.get("nombre") or "(sin nombre)", tel=tel_fmt(o.get("telefono")) if tel_wa(o.get("telefono")) else o.get("telefono"),
                                       email=o.get("email"), prefiere=o.get("prefiere"), canal=o.get("canal"), origen=o.get("origen"),
                                       perfil=o.get("perfil"), primer=fecha.date().isoformat(),
                                       estado=o.get("estado") or ("Primer contacto" if hoja == "Propietario" else "Nuevo"),
                                       accion=o.get("accion"), proxima=o.get("fecha_proxima"), notas=o.get("notas")))
            rh = _ultima_fila(wh) + 1
            _fila_historial(wh, rh, dict(fecha=fecha, id=lid, canal=o.get("canal") or "", quien=o.get("quien") or "Contacto",
                                         que=o.get("que") or "Alta del contacto"))
            return set(), {(hoja, r), ("Historial", rh)}, {"ok": True, "id": lid, "hoja": hoja}
        return _guardar_cambios(ruta, cambio)

    if acc == "contacto":
        def cambio(wb):
            pos = _buscar(wb, o)
            if not pos:
                raise ValueError("no encuentro al contacto: da id, teléfono o nombre exacto")
            lid = wb[pos[0]].cell(pos[1], 1).value
            wh = wb["Historial"]
            rh = _ultima_fila(wh) + 1
            _fila_historial(wh, rh, dict(fecha=fecha, id=lid, canal=o.get("canal") or "", quien=o.get("quien") or "Benjamin",
                                         que=o.get("que") or "", res=o.get("resultado")))
            return set(), {("Historial", rh)}, {"ok": True, "id": lid}
        return _guardar_cambios(ruta, cambio)

    if acc == "estado":
        def cambio(wb):
            pos = _buscar(wb, o)
            if not pos:
                raise ValueError("no encuentro al contacto: da id, teléfono o nombre exacto")
            hoja, r = pos
            ws = wb[hoja]
            lid = ws.cell(r, 1).value
            perm, cambios = set(), []
            for k, col in CAMPOS_ESTADO.items():
                if k not in o:
                    continue
                v = o[k]
                if k == "estado":
                    validos = ESTADOS_PROP if hoja == "Propietario" else ESTADOS_CLI
                    m = [e for e in validos if _n(e) == _n(v)]
                    if not m:
                        raise ValueError("estado no válido en %s: %s (válidos: %s)" % (hoja, v, ", ".join(validos)))
                    v = m[0]
                if k == "fecha_proxima" and v:
                    v = _fecha(v)
                c = C[col] + 1
                antes = ws.cell(r, c).value
                ws.cell(r, c, v)
                perm.add((hoja, r, c))
                cambios.append("%s: %s → %s" % (col, antes if antes not in (None, "") else "vacío", v if v not in (None, "") else "vacío"))
            if o.get("nota"):
                c = C["Notas"] + 1
                previo = str(ws.cell(r, c).value or "")
                ws.cell(r, c, (previo + " | " if previo else "") + "[%s] %s" % (fecha.strftime("%d/%m"), o["nota"]))
                perm.add((hoja, r, c))
                cambios.append("nota añadida")
            if not cambios:
                raise ValueError("la orden no cambia nada")
            wh = wb["Historial"]
            rh = _ultima_fila(wh) + 1
            _fila_historial(wh, rh, dict(fecha=fecha, id=lid, canal=o.get("canal") or "Anotación", quien="CoS",
                                         que=(o.get("que") + ". " if o.get("que") else "") + "; ".join(cambios),
                                         res=o.get("resultado")))
            return perm, {("Historial", rh)}, {"ok": True, "id": lid, "cambios": cambios}
        return _guardar_cambios(ruta, cambio)

    raise ValueError("op desconocida: %s (alta, lead, contacto, estado)" % acc)


def _alta(o):
    """Propiedad nueva: entrada en embudos.json (copia previa) y Excel desde la plantilla. Nunca inventa la carpeta."""
    for k in ("clave", "nombre", "sigla", "carpeta", "fase_inicial"):
        if not o.get(k):
            raise ValueError("falta %s" % k)
    conf = cargar_config()
    if o["clave"] in (conf.get("propiedades") or {}):
        raise ValueError("ya existe la propiedad %s" % o["clave"])
    if not any(os.path.isdir(os.path.join(r, o["carpeta"])) for r in RAICES_WM):
        raise ValueError("no existe la carpeta %s en Benjamin Shared: no la creo (S6/S7)" % o["carpeta"])
    hoy = datetime.date.today()
    fase_ini = int(o["fase_inicial"])
    props = [dict(p, id="P-%d" % (i + 1), estado=p.get("estado") or ("Mandato firmado" if fase_ini == 2 else "Primer contacto"),
                  tel=tel_fmt(p.get("telefono")) if tel_wa(p.get("telefono")) else p.get("telefono"), primer=p.get("primer") or hoy.isoformat())
             for i, p in enumerate(o.get("propietarios") or [])]
    prop = {"activo": True, "nombre": o["nombre"], "corto": o.get("corto") or o["nombre"], "sigla": o["sigla"].upper(), "ws": "WM",
            "tipo": o.get("tipo") or "", "carpeta": o["carpeta"],
            "excel": o.get("excel") or "%s_%s_Embudo.xlsx" % (hoy.strftime("%Y%m%d"), re.sub(r"\W+", "", o["nombre"].title())),
            "fase_inicial": fase_ini, "creado": hoy.isoformat(), "base_whatsapp": "%sT00:00:00+01:00" % hoy.isoformat(),
            "objeto": o.get("objeto") or o["nombre"], "captura": o.get("captura") or {"gmail": []},
            "aviso_propietario_dias": o.get("aviso_propietario_dias"), "reglas": o.get("reglas") or [],
            "semilla": {"Propietario": props, "Historial": [dict(fecha=datetime.datetime.now().replace(second=0, microsecond=0).isoformat(),
                                                                 id="P-%d" % (i + 1), canal="Anotación", quien="CoS",
                                                                 que="Alta de la propiedad en el embudo (fase %d)" % fase_ini)
                                                            for i in range(len(props))]}}
    ruta = ruta_excel(prop)
    crear_excel(ruta, prop, prop["semilla"])
    archivo = os.path.join(AICOS_ROOT, "9_Archivo", hoy.strftime("%Y-%m"))
    if os.path.isdir(archivo):
        shutil.copy2(CONFIG, os.path.join(archivo, datetime.datetime.now().strftime("%Y%m%d_%H%M%S_") + "embudos_ANTES_alta.json"))
    conf = cargar_config()          # releer justo antes de escribir (trampa 3)
    conf.setdefault("propiedades", {})[o["clave"]] = prop
    tmp = CONFIG + ".tmp"
    json.dump(conf, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG)
    return {"ok": True, "clave": o["clave"], "excel": ruta, "fase": fase_ini}

if __name__ == "__main__":
    if "--orden" in sys.argv:
        try:
            arg = sys.argv[sys.argv.index("--orden") + 1]
            if arg.startswith("@"):
                arg = open(arg[1:], encoding="utf-8").read()
            print(json.dumps(aplicar_orden(json.loads(arg)), ensure_ascii=False, default=str))
        except Pospuesto as e:
            print(json.dumps({"ok": False, "pospuesto": str(e)}, ensure_ascii=False))
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            sys.exit(1)
    elif "--plantilla" in sys.argv:
        print(crear_excel(sys.argv[sys.argv.index("--plantilla") + 1]))
    elif "--crear" in sys.argv:
        clave = sys.argv[sys.argv.index("--crear") + 1]
        prop = cargar_config()["propiedades"][clave]
        print(crear_excel(ruta_excel(prop), prop, prop.get("semilla")))
    else:
        out = run()
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
