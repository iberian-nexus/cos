#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""galaxia31_llamadas.py v2 — 04/11/2026 (orden de Benjamin: ruta de contacto fija).

Cada lead activo de Galaxia 31 tiene SIEMPRE su siguiente paso en el calendario de IBN.
El script lee el Excel de leads (SOLO LECTURA), calcula el siguiente paso de cada lead segun
la RUTA de abajo y lo coloca en el hueco libre de los proximos dias laborables.

RUTA DE CONTACTO (distinto dias en los que Benjamin ya ha tocado al lead: n)
  n=0  Lead nuevo        llamada + WhatsApp de presentacion, el mismo dia o el siguiente laborable
  n=1  sin respuesta     llamada +1 dia laborable
  n=2                    llamada +2 dias laborables
  n=3                    llamada +3 dias laborables
  n=4                    ULTIMO MENSAJE ("¿sigues interesado? si no, cierro tu solicitud") +4 dias
  n>=5                   REVISION (25/11/2026, orden de Benjamin): si pasan 5 dias sin ninguna actividad anotada
                         (ni tuya ni del lead), bloque 'Revisar' para volver a contactar o cerrar. Se repite hasta que lo anotes.
                         Nunca se descarta solo. Los leads con fecha fija futura (p. ej. Alicia 14/12) quedan fuera: manda su fecha.
  Visita agendada        WhatsApp de confirmacion el laborable anterior (tarde) + llamada el laborable siguiente
  Respuesta del lead sin contestar         llamada HOY (prioridad maxima)
  Sin telefono           el paso es un mensaje (Idealista), nunca llamada
  Manual                 si 'Fecha prox.' es posterior al ultimo toque de Benjamin, manda esa fecha
                         ("a partir de las HH:MM" / "HH:MM" en la accion fija la hora minima)
  Se salta               estado cerrado (Descartado, Pre-reserva, Reserva firme, Visita hecha) y acciones
                         marcadas como aplazado / lista de espera / tras las elecciones / sin accion

BLOQUES MANUALES (26/11/2026, orden de Benjamin): si el lead ya tiene un bloque propio hecho a mano (sin la marca
  cos_llamada) hoy o en el futuro, el script NO crea otro para ese lead: manda el de Benjamin (lo movio o lo creo
  el, p. ej. un reintento). Nunca dos bloques del mismo lead por el mismo motivo. Los bloques manuales no se tocan.

COLOCACION
  Hasta 6 llamadas por dia (1 por cada 30 min libres), tarde primero (desde 15:00). Mensajes de 10 min.
  Horizonte 7 laborables; lo que no cabe pasa al dia siguiente. Respeta jornada, comida, desplazamientos.

ESCRITURA
  SOLO calendario IBN, prefijo ⏳, OCUPADO (orden de Benjamin 03/11), marca privada cos_llamada=1.
  Solo borra bloques propios (marca o titulo '⏳ 📞' / '⏳ 💬'); nunca eventos ajenos ni los del timebox.
"""
import os, re, sys, json, datetime
import idioma_wa
import html as _html
from urllib.parse import quote as _quote

from config import load_config, AICOS_ROOT, log, jornada

SELLO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia31_llamadas_estado.json")
LEADS_ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_leads_estado.json")
DISPO = os.path.join(AICOS_ROOT, "00_Global", "availability.json")
EXCEL = "20261001_Galaxia31_Leads_Seguimiento.xlsx"
CARPETAS = [
    "/Users/benjaminb./Library/CloudStorage/GoogleDrive-benjamin@whymalaga.com/"
    ".shortcut-targets-by-id/1nTmA5RqPdb_pMJsXigscOjZPXbnvX8qz/Benjamin Shared/"
    "Listings Benjamin/20260618_PUERTO DE LA TORRE",
    os.path.expanduser("~/mnt/Benjamin Shared/Listings Benjamin/20260618_PUERTO DE LA TORRE"),
]
CALENDAR = "benjamin@iberian-nexus.com"
MARCA = "⏳"
DUR = {"llamada": 15, "mensaje": 10}
PASO = {"llamada": 20, "mensaje": 15}
HUECO_POR_LLAMADA = 30
MAX_LLAMADAS = 6
MAX_MENSAJES = 4
HORIZONTE = 7                      # dias laborables
TARDE_DESDE = 15 * 60
# 14/12/2026 (Benjamin): ventana de tarde-noche solo para llamadas y mensajes de leads (no para reuniones)
VENTANA_NOCHE = ("19:00", "20:30")
# Huecos que Benjamin abre a mano para bloques de leads (anula lo ocupado en esa franja). Caducan solos con la fecha.
HUECOS_EXTRA = {"2026-12-16": [("12:00", "13:00")]}
HORA_MIN, HORA_MAX = 7 * 60 + 30, 21 * 60 + 30
GAPS = {1: 1, 2: 2, 3: 3, 4: 4}    # dias laborables desde el ultimo toque
REVISION_DIAS = 5                  # dias naturales sin actividad anotada -> bloque de revision
CERRADOS = {"descartado", "reserva firme", "visita hecha"}   # 14/12/2026: "pre-reserva" sale: tiene revision a los 2 dias (Benjamin)
SKIP = re.compile(r"(aplazado|lista de espera|tras las elecciones|ella te avisa|sin acci[oó]n|esperar[aá]? ella)", re.I)
ES_MENSAJE = re.compile(r"^\s*(último mensaje|ultimo mensaje|mensaje|seguimiento por whatsapp|escribir)", re.I)
HORA = re.compile(r"(\d{1,2}):(\d{2})")
OFICINA = "Plaza de la Marina, 2, planta 4ª, puerta D, 29015 Málaga"


def _m(hhmm):
    h, m = str(hhmm).split(":")[:2]
    return int(h) * 60 + int(m)


def _hhmm(mins):
    return "%02d:%02d" % (mins // 60, mins % 60)


def _fecha(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    try:
        return datetime.date.fromisoformat(str(v)[:10])
    except Exception:
        return None


def _laborable(d):
    return d.weekday() < 5


def _suma_lab(d, n):
    while n > 0:
        d += datetime.timedelta(days=1)
        if _laborable(d):
            n -= 1
    return d


def _prev_lab(d):
    d -= datetime.timedelta(days=1)
    while not _laborable(d):
        d -= datetime.timedelta(days=1)
    return d


def _prox_lab(d):
    while not _laborable(d):
        d += datetime.timedelta(days=1)
    return d


def _ruta_excel():
    for c in CARPETAS:
        p = os.path.join(c, EXCEL)
        if os.path.exists(p):
            return p
    return None


def _leer(ruta):
    import openpyxl
    wb = openpyxl.load_workbook(ruta, read_only=True, data_only=False)
    L = list(wb["Leads"].iter_rows(values_only=True))
    Hh = list(wb["Historial"].iter_rows(values_only=True))
    wb.close()
    hist = {}
    for r in Hh[1:]:
        if r and r[0] and r[1]:
            hist.setdefault(str(r[1]), []).append(
                dict(fecha=r[0], canal=r[3], quien=str(r[4] or ""), que=r[5], res=r[6]))
    for v in hist.values():
        v.sort(key=lambda x: x["fecha"] if isinstance(x["fecha"], datetime.datetime) else datetime.datetime.min)
    leads = []
    for r in L[1:]:
        if not r or not r[0] or not str(r[0]).startswith("G31"):
            continue
        leads.append(dict(
            id=str(r[0]), nombre=r[1], tel=r[2], canal=r[4], ref=r[6], unidad=r[7], tipo=r[8],
            precio=r[9], primer=_fecha(r[10]), estado=r[15], accion=r[18] or "",
            proxima=_fecha(r[19]), visita=r[21], notas=r[23] or "", correo=r[24]))
    return leads, hist


def _tel_ok(t):
    return len(re.sub(r"\D", "", str(t or ""))) >= 9


def _fecha_visita(v):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(v or ""))
    if not m:
        return None, 0
    d = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    h = HORA.search(str(v))
    return d, (int(h.group(1)) * 60 + int(h.group(2))) if h else 0


def _paso(l, h, hoy):
    """Siguiente paso del lead o (None, motivo)."""
    est = str(l["estado"] or "").strip().lower()
    acc = str(l["accion"] or "")
    if est in CERRADOS or est.startswith("descartado"):   # 16/12/2026: "Descartado de momento" tambien es cerrado (Beatriz volvia por la regla de aplazados)
        return None, "cerrado"
    # el ultimo mensaje del lead es un posible descarte ("no estoy interesada"): sin paso hasta que Benjamin decida
    ult_lead = next((x for x in reversed(h) if x["quien"].strip().lower() == "lead"), None)
    if ult_lead and str(ult_lead.get("res") or "").strip().lower() == "posible descarte":
        return None, "posible descarte"
    if SKIP.search(acc):
        # 14/12/2026 (Benjamin): "si no hay noticias en 2 dias, la cita reaparece". Un aplazado con fecha vencida (Alicia: "tras las
        # elecciones", fecha 03/12) o sin fecha y 14 dias callado vuelve al embudo. Antes quedaba aparcado para siempre.
        _act = [_fecha(x["fecha"]) for x in h if _fecha(x["fecha"])]
        _ult = max(_act) if _act else None
        _vencido = bool(l["proxima"] and l["proxima"] <= hoy)
        _callado = bool(not l["proxima"] and _ult and (hoy - _ult).days >= 14)
        if not (_vencido or _callado):
            return None, "aplazado"
    toques = [x for x in h if x["quien"].strip().lower() not in ("lead", "agencia", "none", "")]
    dias = sorted({_fecha(x["fecha"]) for x in toques if _fecha(x["fecha"])})
    n = len(dias)
    ultimo = dias[-1] if dias else None
    tel = _tel_ok(l["tel"])
    base = dict(id=l["id"], n=n, ultimo=ultimo)

    # 1) el lead escribio despues de nuestro ultimo toque
    if (n and h and h[-1]["quien"].strip().lower() == "lead" and _fecha(h[-1]["fecha"]) and _fecha(h[-1]["fecha"]) > ultimo
            and str(h[-1].get("res") or "").strip().lower() not in ("cortesia", "posible descarte")):
        return dict(base, tipo="llamada" if tel else "mensaje", due=hoy, minstart=0, prio=0, motivo="respuesta del lead sin contestar"), None

    # 2) visita agendada con fecha
    if est == "visita agendada":
        vd, vh = _fecha_visita(l["visita"])
        if vd:
            if vd >= hoy:
                due = _prev_lab(vd)
                if due < hoy:
                    due = hoy
                if ultimo and ultimo >= due:
                    return None, "visita confirmada"
                return dict(base, tipo="mensaje", due=due, minstart=16 * 60, prio=1, motivo="confirmar visita %s" % vd.strftime("%d/%m"), visita=vd, vhora=vh), None
            due = _prox_lab(vd + datetime.timedelta(days=1))
            if ultimo and ultimo > vd:
                return None, "visita seguida"
            return dict(base, tipo="llamada" if tel else "mensaje", due=max(due, hoy), minstart=0, prio=1, motivo="post visita %s" % vd.strftime("%d/%m")), None

    # 3) manual: fecha proxima posterior al ultimo toque
    minstart = 0
    hm = HORA.search(acc)
    if hm and l["proxima"] and l["proxima"] < hoy:
        hm = None        # 14/12/2026: Ana Gema quedo 5 dias sin bloque por "bloque 18:55" de un dia pasado (minstart 18:55 no cabia)
    if hm:
        minstart = int(hm.group(1)) * 60 + int(hm.group(2))
    if l["proxima"] and (not ultimo or l["proxima"] > ultimo):
        tipo = "mensaje" if (ES_MENSAJE.search(acc) or not tel) else "llamada"
        return dict(base, tipo=tipo, due=max(l["proxima"], hoy), minstart=minstart, prio=0 if hm else 2, motivo="fecha fijada"), None

    # 3b) pre-reserva (14/12/2026): sin cadencia de reintentos; si pasan 2 dias sin actividad anotada, revision
    if est == "pre-reserva":
        act = [_fecha(x["fecha"]) for x in h if _fecha(x["fecha"])]
        ult_act = max(act) if act else (ultimo or hoy)
        due = max(_prox_lab(ult_act + datetime.timedelta(days=2)), hoy)
        return dict(base, tipo="mensaje", due=due, minstart=0, prio=2, revision=True, prereserva=True, ult_act=ult_act,
                    motivo="pre-reserva: 2 días sin actividad anotada"), None

    # 4) ruta
    if n >= 5:
        act = [_fecha(x["fecha"]) for x in h if _fecha(x["fecha"])]
        ult_act = max(act) if act else (ultimo or hoy)
        due = max(_prox_lab(ult_act + datetime.timedelta(days=REVISION_DIAS)), hoy)
        return dict(base, tipo="mensaje", due=due, minstart=minstart, prio=3, revision=True, ult_act=ult_act,
                    motivo="revisión: %d días sin actividad anotada" % REVISION_DIAS), None
    if n == 0:
        due = _prox_lab(max(hoy, l["primer"] or hoy))
        return dict(base, tipo="llamada" if tel else "mensaje", due=due, minstart=minstart, prio=0, motivo="lead nuevo: llamada y WhatsApp de presentacion"), None
    due = _suma_lab(ultimo, GAPS[n])
    tipo = "mensaje" if (n == 4 or not tel) else "llamada"
    return dict(base, tipo=tipo, due=max(due, hoy), minstart=minstart, prio=3,
                motivo="ultimo mensaje" if n == 4 else "reintento %d" % n), None


def _es_tra(l):
    return "trastero" in (str(l.get("unidad") or "") + " " + str(l.get("ref") or "")).lower() or "-tra" in str(l.get("ref") or "").lower()


def _unidad_corta(l):
    u = str(l["unidad"] or l["ref"] or "").replace("WM-G31-", "")
    return u or "promoción"


ENTREGA = " Si objeta el plazo: entrega prevista a finales de 2028; la reserva de 5.500 € cuenta dentro del 30 %% al inicio de obra y el 70 %% se paga a la entrega; el precio queda fijado hoy."


def _guion(p, l):
    if p.get("revision") or _es_tra(l):
        return _guion0(p, l)
    return _guion0(p, l) + (ENTREGA.replace("%%", "%") if p["motivo"].startswith(("confirmar", "post", "respuesta")) is False else "")


def _guion0(p, l):
    t, n, mot = p["tipo"], p["n"], p["motivo"]
    if p.get("prereserva"):
        f = p.get("ult_act")
        return ("Pre-reserva sin actividad anotada desde el %s. Pregunta cómo va (banco, documentación, dudas) y fija el siguiente paso. "
                "Si ya hablaste con esta persona, cuéntamelo en el chat y lo anoto." % (f.strftime("%d/%m") if f else "?"))
    if p.get("revision"):
        f = p.get("ult_act")
        return ("Sin actividad anotada desde el %s. Decide: volver a contactar (llamada o WhatsApp) o cerrarlo como Descartado. "
                "Si ya hablaste con esta persona, cuéntamelo en el chat y lo anoto." % (f.strftime("%d/%m") if f else "?"))
    if _es_tra(l) and not mot.startswith(("confirmar", "post", "respuesta")):
        if n == 0:
            return ("Presentación: soy Benjamin, de Why Malaga. Trastero de 35 m² en Puerto de la Torre, 40.000 €. "
                    "Pregunta para qué lo necesita (almacén, negocio) y cuándo puede ver el plano en la oficina. "
                    "Si no contesta, WhatsApp con 'llámame cuando puedas'. No hables de la cooperativa ni del plazo de entrega salvo que lo pregunte.")
        return ("Reintento %d sobre el trastero de 35 m². Pregunta para qué lo necesita y ofrécele ver el plano en la oficina. "
                "No hables de la cooperativa ni del plazo de entrega salvo que lo pregunte." % n)
    if mot.startswith("confirmar visita"):
        return "Confirma por WhatsApp la visita y manda la dirección: %s. A las %s." % (OFICINA, _hhmm(p.get("vhora", 0)) if p.get("vhora") else "hora acordada")
    if mot.startswith("post visita"):
        return "Pregunta qué le pareció. Objetivo: cerrar siguiente paso (reserva o dudas)."
    if mot.startswith("respuesta"):
        return "El lead ha escrito después de tu último toque. Contesta hoy."
    if p["tipo"] == "mensaje" and n == 4:
        return "Cierre suave: pregunta ligera si sigue interesado y deja la puerta abierta. Sin tono de último aviso. Después no se programa más."
    if n == 0:
        return "Presentación: soy Benjamin, de Why Malaga. Promoción de 6 viviendas nuevas, precio de coste, licencia concedida, algunas reservadas. Objetivo: cita en la oficina. Si no contesta, WhatsApp con tu teléfono y 'llámame cuando puedas'."
    return "Reintento %d. Si no contesta, WhatsApp breve con tu teléfono y escasez (algunas reservadas). No menciones 'cooperativa' hasta que quiera cita. Reserva de 5.500 €, que cuenta dentro del 30 %% al inicio de obra. 70 %% a la entrega, a finales de 2028. Los 5.000 € de la cooperativa no se mencionan hasta que quiera cita." % n


TEL_BENJAMIN = "660 588 816"


# 16/12/2026 (Benjamin): "si cambia algo solo avisa que habia cambio, pero no cambia el mensaje".
# El texto de WhatsApp del bloque ya no sale de una plantilla por tipo de paso: lo escribe el juez del raiL
# (llm.py, el mismo de whatsapp_triage) con el historial del Excel y el chat delante, y se rehace cuando cambia
# la "huella" del lead. Si el juez no esta disponible o el texto no pasa la validacion, queda la plantilla de siempre.
import hashlib
MSG_ESTADO = os.path.join(AICOS_ROOT, "00_Global", "galaxia_mensajes_estado.json")   # lo escribe SOLO este script
VERSION_MSG = "2"
MAX_LLM_PASADA = 4
_MSG = {}          # lead -> texto que _wa_si_no_contesta debe devolver mientras se monta una descripcion
_LLM = {"ok": None, "llamadas": 0}

SISTEMA_MSG = (
    "Eres el asistente de Benjamin Bartsch (WhyMalaga). Escribes UN WhatsApp que el enviara a un lead de la promocion "
    "Galaxia 31 (Puerto de la Torre, Malaga). Recibes el estado del lead, el paso que Benjamin va a dar hoy, su historial "
    "en el Excel y el chat de WhatsApp. El mensaje tiene que encajar con lo que ya se hablo: si Benjamin acaba de contestar "
    "sus preguntas o el lead dijo que contestaria, no repitas informacion ni preguntes lo que ya sabes. Si el paso es una "
    "llamada, el texto es el WhatsApp que se manda si no contesta (breve; pide cuando llamar o ofrece una hora). Si el paso "
    "es un mensaje, es el seguimiento. En el idioma en que se habla en su chat de WhatsApp (sin chat, espanol de Espana); en espanol, tuteo. De una a tres frases cortas, cercano, empieza por el saludo de ese idioma ('Hola <nombre>,', 'Hi <name>,', 'Hallo <Name>,'). "
    "Sin guiones en medio de frase, sin 'con calma', sin enumeraciones de tres, sin 'no es X, sino Y', sin cierres de cartel. "
    "Nunca suena a ultimatum: jamas escribas 'una ultima vez', 'ultimo mensaje', 'no te escribo mas' ni nada parecido, tampoco en el cuarto o quinto toque; "
    "se retoma con una pregunta ligera y se deja la puerta abierta. "
    "No inventes datos, fechas ni condiciones que no esten en lo que recibes. Condiciones ofrecidas de palabra y no confirmadas "
    "por escrito (como 20 % + 10 % o 20 % + 80 %) solo se mencionan si ya aparecen en un mensaje que Benjamin envio. "
    "Reglas fijas de Benjamin: ")
ESQUEMA_MSG = '{"texto": "el WhatsApp listo para enviar"}'


def _reglas_galaxia():
    try:
        import whatsapp_triage as _wt
        return list(_wt.REGLAS_GALAXIA)
    except Exception:
        return ["No decir 'cooperativa' hasta que el lead quiera cita.", "Decir 'algunas reservadas', en plural.",
                "Precios sin IVA, sin escribir '+ IVA'. No poner el telefono de Benjamin.",
                "Si ya hubo contacto, no volver a presentarse."]


def _huella_lead(l, h, wl, p):
    msgs = (wl or {}).get("mensajes") or []
    um = msgs[-1] if msgs else {}
    uh = h[-1] if h else {}
    base = "|".join(str(x) for x in (VERSION_MSG, l.get("estado"), l.get("accion"), l.get("proxima"),
                                     p["tipo"] if p else "", p["n"] if p else "", uh.get("fecha"), uh.get("quien"), len(h),
                                     um.get("fecha"), um.get("quien"), len(msgs)))
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


def _dossier_msg(p, l, h, wl):
    msgs = (wl or {}).get("mensajes") or []
    return {"hoy": datetime.date.today().isoformat(),
            "lead": {"nombre": str(l["nombre"] or "").split(" ")[0].title(), "unidad": _unidad_corta(l),
                     "precio_sin_iva": l["precio"], "estado": l["estado"], "proxima_accion": l["accion"],
                     "notas": str(l["notas"] or "")[:600]},
            "paso_de_hoy": {"tipo": p["tipo"], "intento": p["n"], "motivo": p["motivo"]},
            "historial_excel": [{"fecha": str(x["fecha"])[:16], "canal": x.get("canal"), "quien": x["quien"],
                                 "que": str(x.get("que") or "")[:300], "resultado": x.get("res")} for x in h[-12:]],
            "chat_whatsapp": [{"fecha": str(m.get("fecha"))[:16], "quien": m.get("quien"),
                               "texto": str(m.get("texto") or "")[:300]} for m in msgs[-14:]]}


def _valida_msg(t, chat_txt):
    if not t or not (20 <= len(t) <= 520) or not idioma_wa.empieza_bien(t):  # 28/12/2026: tambien Hi/Hallo (leads en ingles o aleman)
        return False
    bajo = t.lower()
    if "\u2014" in t or "\u2013" in t or "+ iva" in bajo or "con calma" in bajo or "660 588 816" in t or "660588816" in t:
        return False
    if re.search(r"(ultima vez|\u00faltima vez|ultimo mensaje|\u00faltimo mensaje|ultima oportunidad|\u00faltima oportunidad|no te escribo m|no volver\u00e9 a escribir|no te escribir\u00e9|ultim\u00e1tum|ultimatum)", bajo):
        return False
    if "cooperativa" in bajo and "cooperativa" not in chat_txt:
        return False
    return True


def _estado_msg():
    try:
        return json.load(open(MSG_ESTADO, encoding="utf-8"))
    except Exception:
        return {}


def _guardar_msg(d):
    tmp = MSG_ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, MSG_ESTADO)


def _mensaje(p, l, h, wl, hu, permitir=True):
    """(texto, estable). estable=True: sale del juez o de la cache con la misma huella. False: plantilla de reserva."""
    est = _estado_msg()
    c = est.get(l["id"]) or {}
    if c.get("huella") == hu and c.get("texto"):
        return c["texto"], True
    plantilla = _wa_si_no_contesta(p, l)
    if not permitir or _LLM["llamadas"] >= MAX_LLM_PASADA:
        return plantilla, False
    try:
        import llm
        if _LLM["ok"] is None:
            _LLM["ok"] = bool(llm.disponible() and llm.presupuesto_restante() > 12)  # 29/12/2026: deja reserva para las citas
        if not _LLM["ok"]:
            return plantilla, False
        _LLM["llamadas"] += 1
        sistema = SISTEMA_MSG + " | ".join(_reglas_galaxia())
        dato, motivo = llm.preguntar_json(sistema, json.dumps(_dossier_msg(p, l, h, wl), ensure_ascii=False, default=str),
                                          max_tokens=600, esquema_pista=ESQUEMA_MSG, proposito="whatsapp")
    except Exception as e:
        log("galaxia31_llamadas: mensaje por conversacion fallo (%s)" % e)
        return plantilla, False
    texto = str((dato or {}).get("texto") or "").strip()
    chat_txt = " ".join(str(m.get("texto") or "").lower() for m in ((wl or {}).get("mensajes") or []))
    if not _valida_msg(texto, chat_txt):
        log("galaxia31_llamadas: %s sin texto valido del juez (%s); queda la plantilla" % (l["id"], motivo or "no pasa la validacion"))
        return plantilla, False
    est[l["id"]] = {"huella": hu, "texto": texto, "ts": datetime.datetime.now().isoformat(timespec="seconds")}
    try:
        _guardar_msg(est)
    except Exception as e:
        log("galaxia31_llamadas: no pude guardar la cache de mensajes (%s)" % e)
    return texto, True


def _titulo_bloque(p, l):
    icono = "\U0001F4DE" if p["tipo"] == "llamada" else "\U0001F4AC"
    verbo = "Llamar a" if p["tipo"] == "llamada" else ("Revisar" if p.get("revision") else "Escribir a")
    return "%s %s %s %s \u00b7 %s" % (MARCA, icono, verbo, str(l["nombre"]).split(" ")[0].title(), _unidad_corta(l))



def _wa_si_no_contesta(p, l):
    if _MSG.get(l.get("id")):
        return _MSG[l["id"]]
    t = _wa_raw(p, l)
    i = t.find(", ")
    if t and not t.startswith(t[:i] + ", soy") and i > 0 and i + 2 < len(t):
        t = t[:i + 2] + t[i + 2].lower() + t[i + 3:]
        if t[i + 2] == "¿" and i + 3 < len(t):
            t = t[:i + 3] + t[i + 3].lower() + t[i + 4:]
    return t.strip()


def _wa_raw(p, l):
    """Texto de WhatsApp listo para pegar si la llamada no tiene respuesta (solo bloques de llamada)."""
    nom = str(l["nombre"] or "").split(" ")[0].title()
    if not nom or nom.lower().startswith(("señora", "senora", "llamada", "nombre")):
        hola = "Hola"
    else:
        hola = "Hola %s" % nom
    mot = p["motivo"]
    # Presentacion solo si aun no has escrito ni hablado con esta persona (regla de Benjamin 19/11)
    pres = ", soy Benjamin, de Why Malaga." if p["n"] == 0 and not mot.startswith("post visita") else ","
    if p.get("revision"):
        cosa = "el trastero de 35 m² de Puerto de la Torre" if _es_tra(l) else "Puerto de la Torre"
        return "%s%s ¿Sigues interesado en %s? Si ya no te encaja, dímelo sin problema." % (hola, pres, cosa)
    if _es_tra(l) and not mot.startswith(("confirmar", "post", "respuesta")):
        if p["tipo"] == "llamada" and (p["n"] == 0 or mot.startswith("lead nuevo")):
            return ("%s%s Te he llamado por tu mensaje sobre el trastero de 35 m² de Puerto de la Torre. "
                    "Llámame cuando puedas o dime a qué hora te va bien y te llamo yo." % (hola, pres))
        if p["tipo"] == "llamada":
            return ("%s%s Te he intentado llamar por el trastero de 35 m² de Puerto de la Torre. "
                    "¿Te va bien que te llame hoy o prefieres otra hora?" % (hola, pres))
        return ("%s%s ¿Pudiste mirar la información del trastero de 35 m²? Si te encaja, te cuento las condiciones "
                "y puedes ver el plano en la oficina." % (hola, pres))
    if p["tipo"] != "llamada":
        # bloque de mensaje: seguimiento por WhatsApp, sin "te he llamado"
        if mot.startswith("confirmar visita"):
            return ("%s%s Te escribo para confirmar la visita. ¿Sigue yéndote bien? "
                    "Si prefieres moverla, dime otro día." % (hola, pres))
        return ("%s%s ¿Pudiste mirar la información que te mandé de Puerto de la Torre? "
                "Si alguna vivienda te encaja, te explico cómo funciona la reserva. Algunas ya están reservadas. "
                "" % (hola, pres))
    if mot.startswith("post visita"):
        return ("%s%s Te he llamado para saber qué te pareció la visita. "
                "¿Cuándo te va bien que hablemos?" % (hola, pres))
    if p["n"] == 0 or mot.startswith("lead nuevo"):
        # texto de Benjamin 26/11/2026 para mensajes nuevos: canal y vivienda del lead, sin plazos ni licencia
        canal = " en Idealista" if "idealista" in str(l.get("canal") or "").lower() else ""
        tipo = str(l.get("tipo") or "").lower()
        if "dormitorio" in tipo:
            obj = "el piso de %s en Puerto de la Torre" % tipo.replace("dormitorios", "dormitorios").strip()
        elif "estudio" in tipo:
            obj = "el estudio en Puerto de la Torre"
        else:
            obj = "la promoción de Puerto de la Torre"
        return ("%s%s Te he llamado por tu mensaje%s sobre %s. "
                "Llámame cuando puedas o dime a qué hora te va bien y te llamo yo." % (hola, pres, canal, obj))
    return ("%s%s Te he intentado llamar por la promoción de Puerto de la Torre. "
            "Quedan pocas viviendas libres, algunas ya están reservadas. ¿Te va bien que te llame hoy o prefieres otra hora? "
            "" % (hola, pres))


WA_FUENTE = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_whatsapp.json")


def _wa():
    try:
        return {x["lead"]: x for x in json.load(open(WA_FUENTE)).get("leads", [])}
    except Exception:
        return {}


def _fuentes(l, wa):
    """Que ve y que NO ve el sistema de este lead (para que Benjamin sepa si debe comprobar algo a mano)."""
    if not _tel_ok(l["tel"]):
        w = "WhatsApp: sin teléfono en el Excel, no veo ningún chat"
    elif l["id"] in wa:
        x = wa[l["id"]]
        w = "WhatsApp: veo el chat, último mensaje %s de %s" % ((x.get("ultimo_fecha") or "")[:10], x.get("ultimo_quien"))
    else:
        w = "WhatsApp: sin mensajes recientes o sin chat"
    idea = " · Idealista: no veo lo que tú contestas allí" if "idealista" in str(l["canal"] or "").lower() else ""
    return "Lo que veo: %s%s · Llamadas y emails: solo si me los cuentas. Si ya lo contactaste por otro canal, dímelo antes de llamar." % (w, idea)


def _brief(p, l, hist, wa=None, sin_hist=False):
    wa = wa or {}
    pr = l["precio"]
    precio = ("{:,.0f}".format(pr).replace(",", ".") + " €") if isinstance(pr, (int, float)) else ""
    lin = ["%s · %s" % (l["nombre"], l["tel"] or "sin teléfono (solo Idealista)"),
           "Unidad: %s%s%s" % (_unidad_corta(l), (" · " + str(l["tipo"])) if l["tipo"] else "", (" · " + precio) if precio else ""),
           "Estado: %s%s · contactos tuyos: %d" % (l["estado"], (" · lead desde %s" % l["primer"].strftime("%d/%m")) if l["primer"] else "", p["n"]),
           "Motivo: " + p["motivo"],
           "Guion: " + _guion(p, l)]
    wat = _wa_si_no_contesta(p, l)
    if wat:
        # el texto va al principio, en su propio bloque, para copiar y pegar sin buscarlo
        lin = [("WhatsApp si no contesta (copia y pega):" if p["tipo"] == "llamada" else "WhatsApp sugerido (copia y pega):"), wat, ""] + lin
    h = [] if sin_hist else hist[-4:]
    if h:
        lin.append("Historial:")
        for x in h:
            f = x["fecha"].strftime("%d/%m") if isinstance(x["fecha"], datetime.datetime) else ""
            lin.append("- %s %s · %s%s" % (f, x["quien"], (x["que"] or "")[:110], (" → " + str(x["res"])[:60]) if x["res"] else ""))
    if l["notas"]:
        lin.append("Notas: " + str(l["notas"])[:240])
    m = re.search(r'HYPERLINK\("([^"]+)"', str(l["correo"] or ""))
    if m:
        lin.append("Correo: " + m.group(1))
    lin.append(_fuentes(l, wa))
    lin.append("Excel: %s · máx. %d min. Luego cuéntame el resultado en el chat y lo anoto." % (l["id"], DUR[p["tipo"]]))
    return "\n".join(lin)


def _ocupado(dispo, dia, almuerzo, extra):
    fecha = dia.isoformat()
    fuera = []
    for ev in dispo.get("all_day_events", []) or []:
        s = json.dumps(ev, ensure_ascii=False)
        if fecha in s and re.search(r"(vacacion|urlaub|festivo|feiertag|holiday|libre|viaje|reise|✈)", s, re.I):
            return None
    for b in dispo.get("busy_blocks", []):
        if not str(b.get("start", "")).startswith(fecha):
            continue
        if re.match(r"^\u23f3 (\U0001F4DE|\U0001F4AC)", b.get("titulo") or ""):
            continue            # bloques de llamada propios: no ocupan hueco (los que se mantienen se reponen aparte)
        if (b.get("titulo") or "").strip().endswith("?"):
            continue            # evento tentativo ("Notar?"): no bloquea bloques de leads (14/12/2026)
        if b.get("all_day"):
            return None
        ini, fin = _m(b["start"][11:16]), _m(b["end"][11:16])
        loc = (b.get("location") or "").strip()
        if loc and not re.match(r"^(https?://|meet\.|zoom\.|teams\.)", loc, re.I):
            ini -= 30
            fin += 30
        else:
            fin += 10
        fuera.append((max(0, ini), fin))
    if almuerzo:
        fuera.append((_m(almuerzo[0]), _m(almuerzo[1])))
    fuera.extend(extra)
    for ea, eb in HUECOS_EXTRA.get(fecha, []):
        ea, eb = _m(ea), _m(eb)
        corte = []
        for x, y in fuera:
            if y <= ea or x >= eb:
                corte.append((x, y))
                continue
            if x < ea:
                corte.append((x, ea))
            if y > eb:
                corte.append((eb, y))
        fuera = corte
    return sorted(fuera)


def _huecos(ocupado, ventana, desde):
    ini, fin = max(_m(ventana[0]), desde), _m(ventana[1])
    libres, cur = [], ini
    for a, b in ocupado:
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


def _orden_pref(libres):
    pm, am = [], []
    for a, b in libres:
        if b > TARDE_DESDE:
            pm.append((max(a, TARDE_DESDE), b))
        if a < TARDE_DESDE:
            am.append((a, min(b, TARDE_DESDE)))
    return [s for s in pm + am if s[1] - s[0] >= 10]


def _colocar(segs, tipo, minstart):
    dur, paso = DUR[tipo], PASO[tipo]
    for i, (a, b) in enumerate(segs):
        ini = max(a, minstart)
        if b - ini >= dur:
            nuevo = []
            if ini - a >= 10:
                nuevo.append((a, ini))
            if b - (ini + paso) >= 10:
                nuevo.append((ini + paso, b))
            segs[i:i + 1] = nuevo
            return ini, ini + dur
    return None


# 11/12/2026 (Benjamin): "los mensajes de WhatsApp deberian tener un enlace para que se abra solo" y
# "un repaso de lo que ha pasado con el cliente unos 20-30 min. antes de la entrada en el calendario".
# El enlace es wa.me con el texto ya escrito: abre el chat, nunca envia. Con enlace, la descripcion va en HTML.
def _tel_wa(t):
    if re.search(r"err[oó]ne|sin tel|no v[aá]lid", str(t or ""), re.I):
        return ""
    d = re.sub(r"\D", "", str(t or ""))
    if len(d) == 9:
        d = "34" + d
    return d if len(d) >= 11 else ""


def _loc_tel(l):
    """Campo Ubicacion del bloque: tel:+<numero>, para llamar con un toque (orden de Benjamin 16/12/2026)."""
    tel = _tel_wa(l.get("tel"))
    return "tel:+%s" % tel if tel else ""


def _wa_link(l, texto):
    tel = _tel_wa(l.get("tel"))
    if not tel or not texto:
        return ""
    return "https://wa.me/%s?text=%s" % (tel, _quote(texto))


def _desc_html(desc, l, texto):
    """Descripcion del bloque en texto plano (Calendario de macOS no lee HTML). Con telefono y texto, arriba:
    1) enlace que abre el chat con el mensaje ya escrito (URL completa, sola en su linea) y 2) enlace corto
    solo al chat, por si la URL larga se corta. El texto va justo debajo, para copiar y pegar."""
    tel = _tel_wa(l.get("tel"))
    if not tel or not texto:
        return desc
    return ("\u25b6 WhatsApp con el mensaje ya escrito:\n%s\n\u25b6 Solo el chat (si el de arriba se corta): https://wa.me/%s\n\n%s"
            % (_wa_link(l, texto), tel, desc))


def _repaso(l, h, wa_l, ahora, creado):
    """Lo que ha pasado con el lead: una sola linea de tiempo (Excel + chat de WhatsApp), la mas reciente primero, sin repetidos."""
    lin = ["REPASO (%s)" % ahora.strftime("%d/%m %H:%M"),
           "Estado: %s · próxima acción: %s%s" % (l["estado"], str(l["accion"] or "sin anotar")[:160],
                                                  (" (%s)" % l["proxima"].strftime("%d/%m")) if l.get("proxima") else "")]
    ev = []
    for x in h:
        f = x["fecha"] if isinstance(x["fecha"], datetime.datetime) else None
        ev.append((f, "%s %s" % (x.get("canal") or "", x["quien"]), str(x.get("que") or "").replace("\n", " / ")[:140],
                   str(x["res"])[:50] if x.get("res") else ""))
    msgs = (wa_l or {}).get("mensajes") or []
    for m in msgs:
        try:
            f = datetime.datetime.fromisoformat(m["fecha"]).replace(tzinfo=None)
        except Exception:
            f = None
        ev.append((f, "WhatsApp %s" % m.get("quien"), str(m.get("texto") or "").replace("\n", " / ")[:170], ""))
    vistos, lista = set(), []
    for f, quien, txt, res in sorted(ev, key=lambda e: e[0] or datetime.datetime.min, reverse=True):
        limpio = re.sub(r"^(whatsapp enviado|whatsapp|mensaje)\s*:\s*", "", txt.strip(), flags=re.I)
        clave = (f.strftime("%d/%m") if f else "", re.sub(r"\W+", "", limpio.lower())[:40])
        if clave in vistos:
            continue
        vistos.add(clave)
        lista.append("· %s %s: %s%s" % (f.strftime("%d/%m %H:%M") if f else "", quien.strip(), txt, (" → " + res) if res else ""))
    lin.append("Lo último primero:")
    lin += lista[:8]
    ult = max([f for f, _, _, _ in ev if f] or [None], key=lambda f: f or datetime.datetime.min) if ev else None
    if msgs and msgs[-1].get("quien") == "Lead":
        lin.append("⚠ El último mensaje del chat es del lead: mira si ya lo contestaste.")
    if creado and ult and ult > creado:
        lin.append("⚠ Hay actividad nueva desde que se creó este bloque (%s). Comprueba que el paso sigue valiendo." % creado.strftime("%d/%m %H:%M"))
    return "\n".join(lin)


def _html_a_plano(desc):
    """Descripcion HTML antigua (16/12/2026) a texto plano con enlace corto al chat."""
    m = re.match(r'\s*<a href="https://wa\.me/(\d+)\?text=[^"]*">[^<]*</a>(?:<br>)*', desc or "")
    if not m:
        return None
    resto = (desc or "")[m.end():]
    resto = re.sub(r"<br\s*/?>", "\n", resto)
    resto = _html.unescape(re.sub(r"<[^>]+>", "", resto))
    return "\u25b6 Abrir el chat de WhatsApp: https://wa.me/%s\n\n%s" % (m.group(1), resto)


def _migrar_html(ahora):
    """Bloques propios de los proximos 21 dias: descripcion HTML a texto plano y Ubicacion = tel:+<numero> (numero sacado del enlace wa.me)."""
    svc = _servicio()
    hoy = ahora.date()
    n = 0
    for ev in _propios(svc, hoy, hoy + datetime.timedelta(days=21)):
        desc = ev.get("description") or ""
        body = {}
        nuevo = _html_a_plano(desc)
        if nuevo:
            body["description"] = nuevo
            desc = nuevo
        m = re.search(r"wa\.me/(\d{11,})", desc)
        if m and (ev.get("location") or "") != "tel:+" + m.group(1):
            body["location"] = "tel:+" + m.group(1)
        if body:
            svc.events().patch(calendarId=CALENDAR, eventId=ev["id"], body=body).execute()
            n += 1
    return n


def _refrescar_proximos(ahora):
    """Bloques propios de lead de los proximos 2 dias. Se reescribe la descripcion (y el titulo si cambia el tipo de paso):
    a) unos 20-30 min antes de la hora, una vez (marca privada 'repaso' = su hora de inicio);
    b) en cuanto cambia la huella del lead (estado, accion, historial o chat), con el mensaje rehecho sobre la conversacion.
    No borra ni mueve bloques."""
    from zoneinfo import ZoneInfo
    svc = _servicio()
    r = svc.events().list(calendarId=CALENDAR, timeMin=ahora.astimezone().isoformat(),
                          timeMax=(ahora + datetime.timedelta(days=2)).astimezone().isoformat(),
                          singleEvents=True, maxResults=100).execute()
    propios = []
    for ev in r.get("items", []):
        priv = (ev.get("extendedProperties", {}).get("private", {}) or {})
        ini = ev.get("start", {}).get("dateTime", "")
        if priv.get("cos_llamada") != "1" or not priv.get("lead") or not ini:
            continue
        mins = (datetime.datetime.fromisoformat(ini).replace(tzinfo=None) - ahora).total_seconds() / 60
        propios.append((mins, ev, priv, ini))
    if not propios:
        return 0
    ruta = _ruta_excel()
    if not ruta:
        return 0
    leads, hist = _leer(ruta)
    wa = _wa()
    por_id = {l["id"]: l for l in leads}
    hoy = ahora.date()
    n = 0
    for mins, ev, priv, ini in sorted(propios, key=lambda x: x[0]):
        l = por_id.get(priv["lead"])
        if not l:
            continue
        h = hist.get(l["id"], [])
        wl = wa.get(l["id"])
        p, mot = _paso(l, h, hoy)
        hu = _huella_lead(l, h, wl, p)
        toca_repaso = 3 < mins <= 36 and priv.get("repaso") != ini
        cambio = priv.get("huella") != hu
        if not (toca_repaso or cambio):
            continue
        try:
            creado = datetime.datetime.fromisoformat(ev["created"].replace("Z", "+00:00")).astimezone(
                ZoneInfo("Europe/Madrid")).replace(tzinfo=None)
        except Exception:
            creado = None
        rep = _repaso(l, h, wl, ahora, creado)
        estable = True
        if p:
            texto, estable = _mensaje(p, l, h, wl, hu)
            _MSG[l["id"]] = texto
            try:
                desc = _brief(p, l, h, wa, sin_hist=True) + "\n\n" + rep
                if not estable:
                    desc = "\u26a0 Texto de plantilla: el juez no estaba disponible. L\u00e9elo antes de enviar, puede no encajar con la conversaci\u00f3n.\n" + desc
            finally:
                _MSG.pop(l["id"], None)
        else:
            texto = ""
            desc = ("\u26a0 El Excel ya no pide este paso (%s). Si es as\u00ed, puedes borrar el bloque.\n\n" % mot) + rep + \
                   "\n\nExcel: %s" % l["id"]
        priv2 = dict(priv)
        if toca_repaso:
            priv2["repaso"] = ini
        if estable:
            priv2["huella"] = hu
        body = {"description": _desc_html(desc, l, texto), "location": _loc_tel(l), "extendedProperties": {"private": priv2}}
        if p and p["tipo"] != priv.get("tipo"):
            body["summary"] = _titulo_bloque(p, l)
            priv2["tipo"] = p["tipo"]
        if body["description"] == (ev.get("description") or "") and priv2 == priv and "summary" not in body:
            continue
        svc.events().patch(calendarId=CALENDAR, eventId=ev["id"], body=body).execute()
        n += 1
    return n


def _servicio():
    import timebox
    return timebox._servicio()


def _iso_local(d, hh=0, mm=0):
    from zoneinfo import ZoneInfo
    return datetime.datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo("Europe/Madrid")).isoformat()


def _propios(svc, desde, hasta):
    items, tok = [], None
    while True:
        r = svc.events().list(calendarId=CALENDAR, timeMin=_iso_local(desde), timeMax=_iso_local(hasta + datetime.timedelta(days=1)),
                              singleEvents=True, maxResults=250, pageToken=tok).execute()
        items += r.get("items", [])
        tok = r.get("nextPageToken")
        if not tok:
            break
    out = []
    for ev in items:
        priv = (ev.get("extendedProperties", {}).get("private", {}) or {})
        titulo = ev.get("summary", "")
        if priv.get("cos_llamada") == "1" or re.match(r"^⏳ (\U0001F4DE|\U0001F4AC)", titulo):
            out.append(ev)
    return out


def _tipo_ev(ev):
    t = ev.get("summary", "")
    return "mensaje" if "\U0001F4AC" in t else "llamada"


def _norm(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).strip().lower()


def _lead_ev(ev, por_nombre):
    lid = (ev.get("extendedProperties", {}).get("private", {}) or {}).get("lead")
    if lid:
        return lid
    m = re.search(r"(?:Llamar a|Escribir a|Revisar) ([^·]+)", ev.get("summary", ""))
    if m:
        return por_nombre.get(_norm(m.group(1)))      # None si el nombre es ambiguo (Jesus/Jesús, Patricia)
    return None


def _lead_desc(ev):
    m = re.search(r"Excel: (G31-\d+)", ev.get("description") or "")
    return m.group(1) if m else None


def _es_marcado(ev):
    return (ev.get("extendedProperties", {}).get("private", {}) or {}).get("cos_llamada") == "1"


def _manuales(propios, por_nombre, hoy):
    """{lead: [eventos]} de bloques propios SIN marca (hechos a mano) de hoy en adelante."""
    out = {}
    for ev in propios:
        if _es_marcado(ev):
            continue
        lid = _lead_ev(ev, por_nombre) or _lead_desc(ev)
        if lid and ev.get("start", {}).get("dateTime", "")[:10] >= hoy.isoformat():
            out.setdefault(lid, []).append(ev)
    return out


def run(dry=False):
    dry = dry or ("--dry-run" in sys.argv)
    forzar = bool(os.environ.get("AICOS_LLAMADAS_AHORA"))
    ahora = datetime.datetime.now()
    hoy = ahora.date()
    cfg = load_config()
    if not forzar:
        if ahora.weekday() >= 5:
            return {"ok": True, "motivo": "fin de semana"}
        nm = ahora.hour * 60 + ahora.minute
        if not (HORA_MIN <= nm <= HORA_MAX):
            return {"ok": True, "motivo": "fuera de ventana"}
    if not dry:
        try:
            nmig = _migrar_html(ahora)
            if nmig:
                log("galaxia31_llamadas: %d bloque(s) pasados de HTML a texto plano" % nmig)
        except Exception as e:
            log("galaxia31_llamadas: migracion HTML fallo (%s)" % e)
        try:
            nrep = _refrescar_proximos(ahora)
            if nrep:
                log("galaxia31_llamadas: %d bloque(s) con repaso al dia" % nrep)
        except Exception as e:
            log("galaxia31_llamadas: repaso previo fallo (%s)" % e)
    ruta = _ruta_excel()
    if not ruta:
        return {"ok": False, "motivo": "no encuentro " + EXCEL}
    est = {}
    try:
        est = json.load(open(SELLO))
    except Exception:
        pass
    try:
        ls = json.load(open(LEADS_ESTADO))
    except Exception:
        ls = {}
    if not forzar and ls.get("ultimo_ok") != hoy.isoformat() and ahora.hour < 11:
        return {"ok": True, "motivo": "espero a la sincronizacion de leads"}
    mt = os.path.getmtime(ruta)
    if not forzar:
        if est.get("dia") == hoy.isoformat() and est.get("mtime") == mt:
            return {"ok": True, "motivo": "sin cambios en el Excel"}
        if (ahora.timestamp() - mt) < 300:
            return {"ok": True, "motivo": "Excel recien editado, espero"}

    leads, hist = _leer(ruta)
    wa = _wa()
    por_id = {l["id"]: l for l in leads}
    cuenta = {}
    for l in leads:
        if l["nombre"]:
            k = _norm(str(l["nombre"]).split(" ")[0])
            cuenta.setdefault(k, []).append(l["id"])
    por_nombre = {k: v[0] for k, v in cuenta.items() if len(v) == 1}      # nombres repetidos: sin cruce por titulo
    pasos, enfriados, saltados = [], [], {}
    for l in leads:
        p, mot = _paso(l, hist.get(l["id"], []), hoy)
        if p:
            pasos.append(p)
        else:
            saltados[mot] = saltados.get(mot, 0) + 1
            if mot == "enfriado":
                enfriados.append(l["id"])

    # Regla 16/11: "lead nuevo" es el que aun no tiene ningun toque tuyo, tenga o no fecha fijada en el Excel
    # (la sincronizacion de leads escribe la fecha, y antes eso lo sacaba de la regla de las 24 h).
    for p in pasos:
        p["nuevo"] = (p["n"] == 0 and p["tipo"] == "llamada")
        if p["nuevo"]:
            p["prio"] = 0

    dias = []
    d = _prox_lab(hoy) if not _laborable(hoy) else hoy
    while len(dias) < HORIZONTE:
        if _laborable(d):
            dias.append(d)
        d += datetime.timedelta(days=1)

    svc, propios = None, []
    if not dry:
        svc = _servicio()
        propios = _propios(svc, dias[0], dias[-1])
    exist = {}
    for ev in propios:
        lid = _lead_ev(ev, por_nombre)
        if lid:
            exist.setdefault(lid, []).append(ev)

    try:
        dispo = json.load(open(DISPO))
    except Exception:
        dispo = {}
    from config import almuerzo
    alm = almuerzo(cfg) or ("14:00", "15:00")

    manuales = _manuales(propios, por_nombre, hoy)
    if manuales:
        pasos = [p for p in pasos if p["id"] not in manuales]
    # 01/01/2027 (igual que embudo.py, 28/12): con una cita pactada (bloque cos_cita de galaxia31_citas.py) no se planifica
    # otro paso de ese lead antes de la cita ni ese dia: evita dos bloques para la misma visita o llamada.
    citas = {}
    if svc is not None:
        try:
            r = svc.events().list(calendarId=CALENDAR, timeMin=_iso_local(dias[0]), timeMax=_iso_local(dias[-1] + datetime.timedelta(days=15)),
                                  privateExtendedProperty="cos_cita=1", singleEvents=True, maxResults=250).execute()
            for ev in r.get("items", []):
                pv = (ev.get("extendedProperties", {}).get("private", {}) or {})
                d0 = ev.get("start", {}).get("dateTime", "")[:10]
                if pv.get("cos_cita_lead") and d0:
                    citas[pv["cos_cita_lead"]] = max(citas.get(pv["cos_cita_lead"], ""), d0)
        except Exception as e:
            log("galaxia31_llamadas: no leo las citas (%s)" % e)
    if citas:
        pasos = [p for p in pasos if not (citas.get(p["id"]) and p["due"].isoformat() <= citas[p["id"]])]
    pendientes = sorted(pasos, key=lambda p: (p["prio"], p["due"], -(p["n"]), p["id"]))
    plan, usados = [], set()
    # 01/01/2027 (igual que embudo.py, 29/12): fecha y hora fijadas van a esa hora ese dia aunque sea fin de semana,
    # festivo, viaje u ocupado (la llamada con Lucia del sabado 02/01 acababa el lunes). Dentro del horizonte.
    for p in pendientes:
        if p["motivo"] == "fecha fijada" and p["minstart"] and hoy <= p["due"] <= dias[-1]:
            ev = next((ev for ev in exist.get(p["id"], []) if ev["start"].get("dateTime", "")[:10] == p["due"].isoformat()
                       and _m(ev["start"]["dateTime"][11:16]) == p["minstart"]), None)
            plan.append((p["due"], p["minstart"], p["minstart"] + DUR[p["tipo"]], p, ev))
            usados.add(p["id"])
    for dia in dias:
        ventana = jornada(dia, cfg)
        if not ventana:
            continue
        pend_hoy = [p for p in pendientes if p["id"] not in usados and p["due"] <= dia]
        if not pend_hoy:
            continue
        # bloques propios que ya existen ese dia ocupan hueco (y se respetan si el paso sigue valiendo)
        spans, mantener = [], {}
        for p in pend_hoy:
            for ev in exist.get(p["id"], []):
                if ev["start"].get("dateTime", "")[:10] == dia.isoformat() and _tipo_ev(ev) == p["tipo"]:
                    a, b = _m(ev["start"]["dateTime"][11:16]), _m(ev["end"]["dateTime"][11:16])
                    mantener[p["id"]] = ev
                    spans.append((a, b + 5))
        ocup = _ocupado(dispo, dia, alm, spans)
        if ocup is None:
            continue
        desde = (ahora.hour * 60 + ahora.minute + 10) if dia == hoy else 0
        segs = _orden_pref(_huecos(ocup, ventana, desde)) + _huecos(ocup, VENTANA_NOCHE, max(desde, _m(ventana[1])))
        hueco = sum(b - a for a, b in segs)
        cupo_ll = min(MAX_LLAMADAS - sum(1 for p in pend_hoy if p["id"] in mantener and p["tipo"] == "llamada"), hueco // HUECO_POR_LLAMADA)
        cupo_ms = MAX_MENSAJES
        # primero los que ya tienen bloque ese dia, luego por prioridad
        orden = [p for p in pend_hoy if p["id"] in mantener] + [p for p in pend_hoy if p["id"] not in mantener]
        for p in orden:
            if p["id"] in mantener:
                ev = mantener[p["id"]]
                plan.append((dia, _m(ev["start"]["dateTime"][11:16]), _m(ev["end"]["dateTime"][11:16]), p, ev))
                usados.add(p["id"])
                continue
            if p["tipo"] == "llamada":
                if cupo_ll <= 0:
                    continue
            elif cupo_ms <= 0:
                continue
            sl = _colocar(segs, p["tipo"], p["minstart"])
            if not sl:
                continue
            if p["tipo"] == "llamada":
                cupo_ll -= 1
            else:
                cupo_ms -= 1
            plan.append((dia, sl[0], sl[1], p, None))
            usados.add(p["id"])
        # Regla 12/11: un lead nuevo se llama en las primeras 24 h. Si no cupo, se alarga la jornada hasta 19:30
        # y, si aun asi no hay sitio, se mueve un reintento (no un lead nuevo ni una respuesta del lead).
        if dia in dias[:2]:
            for p in [q for q in pend_hoy if q["id"] not in usados and q.get("nuevo")]:
                ext = _huecos(ocup, (ventana[0], "19:30"), max(desde, _m(ventana[1])))
                sl = _colocar(ext, "llamada", p["minstart"])
                if not sl:
                    # desalojar el reintento ya planificado ese dia con menor prioridad
                    # 21/12/2026: un lead nuevo (Nacho) quedo para dos dias despues porque solo se desalojaban llamadas
                    # de prio >= 2 y el hueco lo tenian dos mensajes y dos respuestas de lead. Ahora se desaloja cualquier
                    # paso con prio >= 1 (mensaje o llamada, nunca una respuesta del lead ni otro lead nuevo) cuyo hueco
                    # alcance para la llamada sin pisar el siguiente bloque. El desalojado vuelve a planificarse otro dia.
                    def _cabe(x):
                        sig = [y[1] for y in plan if y[0] == dia and y[1] > x[1]]
                        return x[1] + DUR["llamada"] <= (min(sig) if sig else 24 * 60) and x[3]["minstart"] <= x[1]
                    cand = [x for x in plan if x[0] == dia and x[3]["prio"] >= 1
                            and not x[3].get("nuevo") and _cabe(x)]
                    if not cand:
                        continue
                    x = max(cand, key=lambda y: (y[3]["prio"], y[3]["tipo"] == "mensaje", y[3]["due"]))
                    plan.remove(x)
                    usados.discard(x[3]["id"])
                    if x[4]:
                        mantener.pop(x[3]["id"], None)
                    sl = (x[1], x[1] + DUR["llamada"])
                plan.append((dia, sl[0], sl[1], p, None))
                usados.add(p["id"])

    sin_sitio = [p["id"] for p in pasos if p["id"] not in usados and p["due"] <= dias[-1]]
    borrados = creados = 0
    if not dry:
        conservar = {ev["id"] for *_, ev in plan if ev}
        ahora_min = ahora.hour * 60 + ahora.minute
        for ev in propios:
            if ev["id"] in conservar:
                continue
            if not _es_marcado(ev):
                # bloque sin marca (hecho por el conector): solo se borra si su lead esta cerrado o dijo que no
                lid = _lead_ev(ev, por_nombre) or _lead_desc(ev)
                l = por_id.get(lid) if lid else None
                if not l or _paso(l, hist.get(lid, []), hoy)[1] not in ("cerrado", "posible descarte"):
                    continue
            ini = ev["start"].get("dateTime", "")
            if ini[:10] < hoy.isoformat() or (ini[:10] == hoy.isoformat() and _m(ini[11:16]) <= ahora_min):
                continue   # lo pasado y lo ya empezado no se toca
            svc.events().delete(calendarId=CALENDAR, eventId=ev["id"]).execute()
            borrados += 1
    resumen = []
    for dia, a, b, p, ev in sorted(plan, key=lambda x: (x[0], x[1])):
        l = por_id[p["id"]]
        icono = "\U0001F4DE" if p["tipo"] == "llamada" else "\U0001F4AC"
        verbo = "Llamar a" if p["tipo"] == "llamada" else ("Revisar" if p.get("revision") else "Escribir a")
        titulo = "%s %s %s %s · %s" % (MARCA, icono, verbo, str(l["nombre"]).split(" ")[0].title(), _unidad_corta(l))
        resumen.append((dia.isoformat(), _hhmm(a), p["id"], p["tipo"], p["motivo"]))
        if dry:
            print(dia.strftime("%a %d/%m"), _hhmm(a), "-", _hhmm(b), titulo, "|", p["motivo"])
            continue
        if ev:
            continue
        h_l = hist.get(l["id"], [])
        hu = _huella_lead(l, h_l, wa.get(l["id"]), p)
        texto_m, estable_m = _mensaje(p, l, h_l, wa.get(l["id"]), hu)
        _MSG[l["id"]] = texto_m
        try:
            brief_m = _brief(p, l, hist.get(p["id"], []), wa)
            if not estable_m:
                brief_m = "\u26a0 Texto de plantilla: el juez no estaba disponible. L\u00e9elo antes de enviar, puede no encajar con la conversaci\u00f3n.\n" + brief_m
            desc_m = _desc_html(brief_m, l, _wa_si_no_contesta(p, l))
        finally:
            _MSG.pop(l["id"], None)
        priv_m = {"cos_llamada": "1", "lead": p["id"], "tipo": p["tipo"]}
        if estable_m:
            priv_m["huella"] = hu
        body = {"summary": titulo, "description": desc_m,
                "location": _loc_tel(l),
                "start": {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(a)), "timeZone": "Europe/Madrid"},
                "end": {"dateTime": "%sT%s:00" % (dia.isoformat(), _hhmm(b)), "timeZone": "Europe/Madrid"},
                "extendedProperties": {"private": priv_m}}
        svc.events().insert(calendarId=CALENDAR, body=body).execute()
        creados += 1
    res = dict(ok=True, manuales=sorted(manuales), planificados=len(plan), creados=creados, borrados=borrados, sin_sitio=sin_sitio,
               enfriados=enfriados, saltados=saltados)
    if dry:
        print(json.dumps(res, ensure_ascii=False))
        if "--brief" in sys.argv and plan:
            dia, a, b, p, ev = plan[0]
            print(_brief(p, por_id[p["id"]], hist.get(p["id"], []), wa))
        return res
    est.update(dia=hoy.isoformat(), mtime=mt, resultado=json.dumps(res, ensure_ascii=False), plan=resumen)
    json.dump(est, open(SELLO, "w"), ensure_ascii=False, indent=1)
    log("galaxia31_llamadas v2: %s" % json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    run()
