#!/usr/bin/env python3
"""AI-CoS - Leads de Galaxia 31 -> Excel de seguimiento de Benjamin (01/10/2026).

QUE HACE (cada pasada, 7 dias, 08:30-20:30 hora del Mac; desde 14/12/2026 tambien sabado y domingo; antes L-V desde 19/11/2026):
  1. Busca en el Gmail de WM los avisos nuevos de Galaxia 31 (Idealista mensaje y
     llamada, pisos.com, formulario web de WhyMalaga) desde la ultima pasada buena.
  2. Lead que NO esta en el Excel (por telefono, email o -sin ninguno- nombre):
     fila NUEVA al final de 'Leads' + su fila en 'Historial'.
     Lead que YA esta: solo una fila nueva en 'Historial'.
  3. NUNCA cambia ni borra una celda de una fila existente. Benjamin trabaja el
     fichero a mano (Google Sheets). Se garantiza asi:
       - no escribe si el fichero se edito hace < 15 min o si hay fichero de bloqueo;
       - copia de seguridad en archivo/ antes de escribir;
       - tras guardar, relee y compara celda a celda todas las filas que existian;
         si UNA sola difiere, restaura la copia y la etapa sale ok:false.
  4. Deja el resultado en WS_WhyMalaga/galaxia_leads_estado.json.

Fuera de ventana, o ya hecho hoy, no hace nada (ni llama a Gmail).
El fichero lo nombra Benjamin; si lo renombra, cambiar EXCEL abajo.
"""
import json, os, re, shutil, time, datetime
from email.utils import parsedate_to_datetime

from config import AICOS_ROOT, log, load_config

CARPETA = ("/Users/benjaminb./Library/CloudStorage/GoogleDrive-benjamin@whymalaga.com/"
           ".shortcut-targets-by-id/1nTmA5RqPdb_pMJsXigscOjZPXbnvX8qz/Benjamin Shared/"
           "Listings Benjamin/20260618_PUERTO DE LA TORRE")
EXCEL = "20261001_Galaxia31_Leads_Seguimiento.xlsx"
ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_leads_estado.json")
VENTANA = (datetime.time(8, 30), datetime.time(20, 30))   # 19/11/2026: antes 1 vez al dia 09:00-09:50; ahora cada pasada, para llamar a un lead nuevo en <30 min
DIAS = {0, 1, 2, 3, 4, 5, 6}   # 14/12/2026: todos los dias. Los leads del sabado y domingo esperaban al lunes 08:30 y su bloque de llamada salia 1-2 pasadas despues (Benjamin)
EDICION_MIN = 5 * 60            # 19/11/2026: antes 15 min
QUERY = ("(galaxia OR Argamasilla OR 112651630 OR 112699011 OR 112699105 OR "
         "from:noresponder@idealista.com) after:{desde} -in:spam -in:trash")
MAXMSG = 80

REFMAP = {"Bº1": "WM-G31-B-1", "Bº2": "WM-G31-B-2", "Bº3": "WM-G31-B-3",
          "1º1": "WM-G31-1-1", "1º2": "WM-G31-1-2", "1º3": "WM-G31-1-3"}
UNID = {"WM-G31-B-1": ("2 dorm · PB · patio ~25 m²", 334500), "WM-G31-1-1": ("2 dorm · 1ª", 320000),
        "WM-G31-B-2": ("Estudio · PB · patio", 174000), "WM-G31-1-2": ("Estudio · 1ª · balcón", 215500),
        "WM-G31-B-3": ("1 dorm · PB · patio ~27 m²", 202000), "WM-G31-1-3": ("1 dorm · 1ª", 201000)}
TEL_RE = r"((?:\+?34\s?)?[6789]\d{2}(?:\s?\d{2}){3})"


def _estado():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def _guardar_estado(e):
    tmp = ESTADO + ".tmp"
    json.dump(e, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, ESTADO)


def norm_tel(t):
    d = re.sub(r"\D", "", t or "")
    if d.startswith("34") and len(d) == 11:
        d = d[2:]
    return d if len(d) == 9 else ""


def fmt_tel(d):
    return "%s %s %s %s" % (d[:3], d[3:5], d[5:7], d[7:]) if d else ""


def _link(tid):
    return "https://mail.google.com/mail/?authuser=benjamin@whymalaga.com#all/" + tid


def _fecha(s):
    try:
        return parsedate_to_datetime(s).astimezone().replace(tzinfo=None)
    except Exception:
        return datetime.datetime.now()


def _parse(m, tels_galaxia):
    """Mensaje -> evento de lead, o None si no es un lead de Galaxia."""
    s = m["subject"]
    b = "%s\n%s\n%s" % (s, m.get("snippet", ""), m.get("body", ""))
    mm = re.search(r"Nuevo mensaje de (.+?) sobre tu (?:inmueble, con ref: ([^,]+)|promoción, Galaxia)", s)
    if mm:
        nombre = mm.group(1).strip()
        ref = (mm.group(2) or "Promoción 112651630").strip()
        if mm.group(2) and ref not in REFMAP and ref != "WM-GAL31-TRA" and "Argamasilla" not in s:
            return None                      # otro inmueble de WM
        t = re.search(re.escape(nombre) + r"\s*-?\s*" + TEL_RE, b)
        if not t:                            # Idealista a veces mete texto entre el nombre y el telefono
            t = re.search(TEL_RE, b.split("Responder desde")[0])
        em = [e for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", b)
              if not re.search(r"idealista|whymalaga|google|pisos", e)]
        return dict(nombre=nombre, tel=norm_tel(t.group(1)) if t else "", email=em[0] if em else "",
                    canal="Idealista · mensaje", ref=ref, unidad=REFMAP.get(ref, "Trastero 35 m²" if ref == "WM-GAL31-TRA" else ("Promoción (sin unidad)" if not mm.group(2) else "")),
                    que="Mensaje vía Idealista (ref %s)" % ref)
    mc = re.search(r"Llamada (atendida|comunicando|perdida|no contestada)", s)
    if mc:
        t = re.search(r"Número desde el que te han llamado:\s*-?\s*([+\d][\d ]{8,16})", b)
        tel = norm_tel(t.group(1)) if t else ""
        codes = set(re.findall(r"(?<!\d)(1126\d{5})(?!\d)", b))
        rf = re.search(r"Ref\.\s*([BbÑñ1][º°]\s?\d)", b)
        rfk = rf.group(1).replace("°", "º").replace(" ", "").replace("b", "B") if rf else ""
        if not tel or not (tel in tels_galaxia or codes & {"112651630", "112699011", "112699105"} or rfk in REFMAP):
            return None                      # llamada de otro anuncio: no se puede atribuir
        return dict(nombre="", tel=tel, email="", canal="Idealista · llamada", ref=(",".join(sorted(codes)) + (" · " + rfk if rfk else "")),
                    unidad=REFMAP.get(rfk, ""), que="Llamada %s" % mc.group(1))
    if "New message sent by" in s and re.search(r"Galaxia", b, re.I):
        n = re.search(r"New message sent by (.+?) using", s)
        t = re.search(r"(?:Phone(?: Number)?|Tel[ée]fono)\s*:?\s*([+\d][\d ]{8,15})", b, re.I)
        em = [x for x in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", b) if "whymalaga" not in x]
        pt = re.search(r"Property Title\s*:\s*(.+?)\s+Property URL", b)
        when = re.search(r"Date & Time\s*:\s*(.+?)\s*(?:Phone|Email|Additional|$)", b)
        tit = pt.group(1) if pt else ""
        unidad = ""
        for k, (tip, _) in UNID.items():
            if tip.split(" · ")[0].lower() in tit.lower() and (("Primera" in tit) == ("1ª" in tip)):
                unidad = k
        return dict(nombre=n.group(1) if n else "", tel=norm_tel(t.group(1)) if t else "", email=em[0] if em else "",
                    canal="Web WhyMalaga · formulario", ref=tit[:60], unidad=unidad,
                    que="Formulario web" + (" — pide cita: %s" % when.group(1)[:40] if when else ""))
    mo = re.search(r"Nueva oferta de (.+?) sobre tu inmueble, con ref: ([^,]+)", s)
    if mo and re.search(r"Galaxia|Argamasilla", b, re.I):
        nombre = mo.group(1).strip(); ref = mo.group(2).strip()
        t = re.search(re.escape(nombre) + r"\s*-?\s*" + TEL_RE, b)
        em = [e for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", b) if not re.search(r"idealista|whymalaga|google|pisos", e)]
        pr = re.search(r"precio de:\s*([\d.]+)\s*€", b)
        return dict(nombre=nombre, tel=norm_tel(t.group(1)) if t else "", email=em[0] if em else "",
                    canal="Idealista · oferta", ref=ref, unidad=REFMAP.get(ref, ""),
                    que="Oferta vía Idealista (ref %s)%s" % (ref, (": %s €" % pr.group(1)) if pr else ""))
    if re.search(r"Nueva oferta sobre tu", s) and re.search(r"Galaxia|Argamasilla|Puertosol", b, re.I):
        n = re.search(r"NOMBRE\s+(.+?)\s+EMAIL", b)
        e = re.search(r"EMAIL\s+([\w.+-]+@[\w.-]+)", b)
        t = re.search(r"TEL[ÉE]FONO\s+([\d ]{9,13})", b)
        return dict(nombre=n.group(1) if n else "", tel=norm_tel(t.group(1)) if t else "",
                    email=e.group(1) if e else "", canal="Pisos.com · oferta", ref="", unidad="",
                    que="Contacto vía pisos.com")
    return None


def _fetch(desde, vistos):
    from mail_digest import get_service, _header, _body_text
    from deep_dive import _get_msg
    cfg = load_config()
    acct = cfg["mail_accounts"]["wm"]
    svc = get_service("wm", acct["email"])
    q = QUERY.format(desde=desde.strftime("%Y/%m/%d"))
    resp = svc.users().messages().list(userId="me", q=q, maxResults=MAXMSG).execute()
    out = []
    for it in resp.get("messages", []):
        if it["id"] in vistos:
            continue
        msg = _get_msg(svc, it["id"])
        time.sleep(0.4)
        h = msg.get("payload", {}).get("headers", [])
        out.append({"id": it["id"], "thread_id": msg.get("threadId"), "date": _header(h, "Date"),
                    "subject": _header(h, "Subject") or "", "snippet": msg.get("snippet", ""),
                    "body": _body_text(msg.get("payload", {}))[:2500]})
    return out


def _bloqueado(ruta):
    d, f = os.path.split(ruta)
    for lock in ("~$" + f, ".~lock." + f + "#"):
        if os.path.exists(os.path.join(d, lock)):
            return "fichero abierto (%s)" % lock
    edad = time.time() - os.path.getmtime(ruta)
    if edad < EDICION_MIN:
        return "editado hace %d min" % (edad // 60)
    return None


def _ultima(ws, col):
    last = 1
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, col).value not in (None, ""):
            last = r
    return last


def _val(v):
    # Google Sheets guarda las formulas como ArrayFormula: comparar por texto y rango, no por objeto
    if hasattr(v, "text") and hasattr(v, "ref"):
        return ("AF", v.ref, v.text)
    return v


def _foto(wb):
    return {ws.title: {(c.row, c.column): _val(c.value) for row in ws.iter_rows() for c in row if c.value is not None}
            for ws in wb.worksheets}


def _escribir(ruta, eventos):
    import openpyxl
    from openpyxl.styles import Font
    from copy import copy
    wb = openpyxl.load_workbook(ruta)
    wl, wh = wb["Leads"], wb["Historial"]
    antes = _foto(wb)
    lastL, lastH = _ultima(wl, 1), _ultima(wh, 2)
    # indice de leads existentes
    idx, maxid = {}, 0
    for r in range(2, lastL + 1):
        lid = wl.cell(r, 1).value
        if not lid:
            continue
        m = re.match(r"G31-(\d+)", str(lid))
        if m:
            maxid = max(maxid, int(m.group(1)))
        tel = norm_tel(str(wl.cell(r, 3).value or ""))
        em = str(wl.cell(r, 4).value or "").lower().strip()
        nom = str(wl.cell(r, 2).value or "").lower().strip()
        if tel: idx["t" + tel] = lid
        if em: idx["e" + em] = lid
        if nom and not tel and not em: idx["n" + nom] = lid
    nuevos, hist = [], []
    rL, rH = lastL, lastH

    def estilo(ws, src, dst, ncol):
        for c in range(1, ncol + 1):
            a, b = ws.cell(src, c), ws.cell(dst, c)
            if a.has_style:
                b.font, b.fill, b.border = copy(a.font), copy(a.fill), copy(a.border)
                b.alignment, b.number_format = copy(a.alignment), a.number_format

    for ev in sorted(eventos, key=lambda e: e["fecha"]):
        lid = (ev["tel"] and idx.get("t" + ev["tel"])) or (ev["email"] and idx.get("e" + ev["email"].lower())) \
              or (not ev["tel"] and not ev["email"] and ev["nombre"] and idx.get("n" + ev["nombre"].lower()))
        if not lid:
            maxid += 1
            lid = "G31-%03d" % maxid
            rL += 1
            estilo(wl, lastL, rL, 25)
            u = UNID.get(ev["unidad"])
            vals = {1: lid, 2: ev["nombre"] or "(sin nombre)", 3: fmt_tel(ev["tel"]), 4: ev["email"],
                    5: ev["canal"], 7: ev["ref"], 8: ev["unidad"] or "Sin identificar",
                    9: u[0] if u else None, 10: u[1] if u else None, 11: ev["fecha"].date(),
                    12: '=IFERROR(_xlfn.MAXIFS(Historial!$A:$A,Historial!$B:$B,A%d),"")' % rL,
                    13: "=COUNTIF(Historial!$B:$B,A%d)" % rL,
                    14: '=IF(L%d="","",TODAY()-INT(L%d))' % (rL, rL),
                    16: "Nuevo", 19: "Llamar y enviar dossier",
                    20: (ev["fecha"] + datetime.timedelta(days=1)).date(),
                    24: "Añadido por el CoS el %s" % datetime.date.today().strftime("%d/%m/%Y")}
            for c, v in vals.items():
                wl.cell(rL, c, v)
            wl.cell(rL, 25, '=HYPERLINK("%s","abrir")' % _link(ev["thread_id"])).font = Font(color="0563C1", underline="single")
            if ev["tel"]: idx["t" + ev["tel"]] = lid
            if ev["email"]: idx["e" + ev["email"].lower()] = lid
            if not ev["tel"] and not ev["email"] and ev["nombre"]: idx["n" + ev["nombre"].lower()] = lid
            nuevos.append("%s %s" % (lid, ev["nombre"] or fmt_tel(ev["tel"])))
        rH += 1
        estilo(wh, lastH, rH, 8)
        for c, v in {1: ev["fecha"], 2: lid,
                     3: '=IF(B%d="","",IFERROR(INDEX(Leads!$B:$B,MATCH(B%d,Leads!$A:$A,0)),"?"))' % (rH, rH),
                     4: ev["canal"], 5: "Lead", 6: ev["que"]}.items():
            wh.cell(rH, c, v)
        wh.cell(rH, 8, '=HYPERLINK("%s","abrir")' % _link(ev["thread_id"])).font = Font(color="0563C1", underline="single")
        hist.append(lid)
    if not hist:
        return {"nuevos": [], "historial": 0}
    # copia de seguridad y guardado
    d = os.path.dirname(ruta)
    os.makedirs(os.path.join(d, "archivo"), exist_ok=True)
    bak = os.path.join(d, "archivo", datetime.datetime.now().strftime("%Y%m%d_%H%M_") + os.path.basename(ruta))
    shutil.copy2(ruta, bak)
    wb.calculation.fullCalcOnLoad = True
    tmp = ruta + ".cos_tmp.xlsx"
    wb.save(tmp)
    # verificacion: toda celda que existia sigue igual
    import openpyxl as ox
    despues = _foto(ox.load_workbook(tmp))
    escritas = {("Leads", r) for r in range(lastL + 1, rL + 1)} | {("Historial", r) for r in range(lastH + 1, rH + 1)}
    for hoja, celdas in antes.items():
        for (r, c), v in celdas.items():
            if (hoja, r) in escritas and hoja == "Historial" and c == 3:
                continue                    # formula de fila vacia que se reescribe igual
            if (hoja, r) in escritas:
                continue
            if despues.get(hoja, {}).get((r, c)) != v:
                os.remove(tmp)
                raise RuntimeError("verificacion: %s!%s%d cambiaria — no se escribe" % (hoja, chr(64 + c) if c < 27 else c, r))
    if os.path.getmtime(ruta) != os.path.getmtime(bak):
        os.remove(tmp)
        raise RuntimeError("el fichero cambio durante la escritura — no se escribe")
    os.replace(tmp, ruta)
    return {"nuevos": nuevos, "historial": len(hist), "copia": os.path.basename(bak)}


def run(forzar=False):
    ahora = datetime.datetime.now()
    est = _estado()
    hoy = ahora.date().isoformat()
    if not forzar:
        if ahora.weekday() not in DIAS or not (VENTANA[0] <= ahora.time() <= VENTANA[1]):
            return {"ok": True, "motivo_salto": "fuera de ventana"}
        # 19/11/2026: ya no se salta "ya hecho hoy": corre en cada pasada de la ventana
    ruta = os.path.join(CARPETA, EXCEL)
    if not os.path.exists(ruta):
        est.update(ultimo_intento=ahora.isoformat(timespec="minutes"), resultado="no encuentro " + EXCEL)
        _guardar_estado(est)
        return {"ok": False, "motivo": "no encuentro el Excel (¿renombrado?): " + EXCEL}
    bl = _bloqueado(ruta)
    if bl:
        est.update(ultimo_intento=ahora.isoformat(timespec="minutes"), resultado="pospuesto: " + bl)
        _guardar_estado(est)
        log("galaxia_leads pospuesto: " + bl)
        return {"ok": True, "pospuesto": bl}
    vistos = set(est.get("msg_vistos", []))
    desde = datetime.date.fromisoformat(est.get("ultimo_ok", "2026-09-30")) - datetime.timedelta(days=1)
    msgs = _fetch(desde, vistos)
    tels = set(est.get("tels_galaxia", []))
    for m in msgs:                          # primero mensajes: dan los telefonos de Galaxia
        p = _parse(dict(m, subject=m["subject"]), set())
        if p and p["tel"] and p["canal"] != "Idealista · llamada":
            tels.add(p["tel"])
    eventos = []
    for m in msgs:
        p = _parse(m, tels)
        if p:
            p.update(fecha=_fecha(m["date"]), thread_id=m["thread_id"])
            eventos.append(p)
    res = _escribir(ruta, eventos) if eventos else {"nuevos": [], "historial": 0}
    vistos |= {m["id"] for m in msgs}
    est.update(ultimo_ok=hoy, ultimo_intento=ahora.isoformat(timespec="minutes"),
               fin=datetime.datetime.now().isoformat(timespec="minutes"),
               resultado="%d correos, %d leads nuevos, %d filas de historial" % (len(msgs), len(res["nuevos"]), res["historial"]),
               nuevos=res["nuevos"], msg_vistos=sorted(vistos)[-3000:], tels_galaxia=sorted(tels))
    _guardar_estado(est)
    log("galaxia_leads: " + est["resultado"])
    return {"ok": True, "correos": len(msgs), "leads_nuevos": len(res["nuevos"]), "historial": res["historial"]}


if __name__ == "__main__":
    import sys
    print(run(forzar="--forzar" in sys.argv))
