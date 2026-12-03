#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""galaxia31_whatsapp_sync.py — WhatsApp -> Historial del Excel de leads (05/11/2026).

Lee WS_WhyMalaga/galaxia_whatsapp.json (escritor unico: galaxia_whatsapp.py) y anade al
Historial las filas de los mensajes NUEVOS. Solo anade filas; nunca cambia una celda existente.
Ultimo contacto y Nº interacc. de 'Leads' son formulas sobre Historial: se actualizan solos.

Reglas
  - Dedup por ID de mensaje de WhatsApp (estado: WS_WhyMalaga/galaxia31_whatsapp_estado.json).
  - Primera pasada = linea base: todo mensaje anterior a BASE se da por visto sin escribir
    (el Excel ya los recoge a mano). Despues solo entra lo posterior.
  - Mensajes seguidos del mismo remitente (<=10 min entre ellos) = UNA fila.
  - Coincidencia 'nombre' (no confirmada) no escribe nada: va al informe.
  - Los leads en estado cerrado (Descartado, Pre-reserva, Reserva firme) no se escriben ni se informan.
  - Resultado de las filas del lead: 'cortesia' | 'posible descarte' | 'requiere respuesta'
    (heuristica; los cambios de estado los decide Benjamin, nunca el script).
  - Mismas salvaguardas que galaxia_leads: no escribe si el Excel esta abierto o editado hace <15 min,
    copia en archivo/, verificacion celda a celda y restauracion si algo difiere.
"""
import os, re, sys, json, shutil, datetime

from config import AICOS_ROOT, log
import galaxia_leads as G

FUENTE = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia_whatsapp.json")
ESTADO = os.path.join(AICOS_ROOT, "WS_WhyMalaga", "galaxia31_whatsapp_estado.json")
BASE = "2026-11-05T00:00:00+01:00"
RACHA_MIN = 10
CERRADOS = {"descartado", "pre-reserva", "reserva firme"}
CORTESIA = re.compile(r"^(?:\W|\b(?:ok|vale|perfecto|genial|gracias|muchas gracias|igualmente|de nada|hola|buenas|"
                      r"buenos d[ií]as|buenas tardes|as[ií] quedamos|estamos en contacto|un saludo|saludos|"
                      r"hasta (?:luego|pronto|el \w+)|entendido|recibido|ya me dices)\b|\s)+$", re.I)
NEGATIVO = re.compile(r"(no gracias|no me interesa|no estoy interesad|ya no|pisos no|no quiero|no busco|"
                      r"no lo veo|cambi[oó] de opini[oó]n|changed (her|his) mind|not interested|"
                      r"ahora mismo no|por ahora no|no por ahora)", re.I)


def _est():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def _clasifica(texto):
    t = (texto or "").strip()
    if NEGATIVO.search(t):
        return "posible descarte"
    if "?" in t or "¿" in t:
        return "requiere respuesta"
    sin = re.sub(r"[!¡.,;:]+", " ", t).strip().lower()
    if CORTESIA.match(sin) or t.startswith("[sin texto"):
        return "cortesia"
    return "requiere respuesta"


def _rachas(msgs):
    out = []
    for m in msgs:
        f = datetime.datetime.fromisoformat(m["fecha"])
        if out and out[-1]["quien"] == m["quien"] and (f - out[-1]["fin"]).total_seconds() <= RACHA_MIN * 60:
            out[-1]["textos"].append(m["texto"])
            out[-1]["fin"] = f
            out[-1]["ids"].append(m["id"])
        else:
            out.append(dict(quien=m["quien"], inicio=f, fin=f, textos=[m["texto"]], ids=[m["id"]]))
    return out


def _resumen(textos, quien):
    t = " / ".join(x.replace("\n", " ").strip() for x in textos if x)
    t = re.sub(r"\s+", " ", t)
    return ("WhatsApp: " if quien == "Lead" else "WhatsApp enviado: ") + (t[:300] + ("…" if len(t) > 300 else ""))


def run(dry=False):
    dry = dry or ("--dry-run" in sys.argv)
    try:
        src = json.load(open(FUENTE))
    except Exception as e:
        return {"ok": False, "motivo": "no leo " + FUENTE + ": " + str(e)}
    est = _est()
    vistos = set(est.get("vistos", []))
    base = datetime.datetime.fromisoformat(BASE)
    primera = not est.get("inicializado")
    ruta = None
    for c in (G.CARPETA, os.path.expanduser("~/mnt/Benjamin Shared/Listings Benjamin/20260618_PUERTO DE LA TORRE")):
        if os.path.exists(os.path.join(c, G.EXCEL)):
            ruta = os.path.join(c, G.EXCEL)
            break
    if not ruta:
        return {"ok": False, "motivo": "no encuentro el Excel"}
    import openpyxl
    wb0 = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    estados = {str(r[0]): str(r[15] or "").strip().lower() for r in wb0["Leads"].iter_rows(min_row=2, values_only=True) if r and r[0]}
    wb0.close()

    nuevos, informe, por_lead = [], [], {}
    if src.get("aviso"):
        informe.append("AVISO del fichero de WhatsApp: %s" % src["aviso"])
    for L in src.get("leads", []):
        lid = L["lead"]
        ids_lead = [m["id"] for m in L["mensajes"]]
        # huecos: ya teniamos mensajes de este lead y ninguno aparece ahora
        if vistos & set(ids_lead) == set() and any(i in vistos for i in est.get("por_lead", {}).get(lid, [])) and L["mensajes"]:
            informe.append("%s: posible hueco entre pasadas, revisar a mano" % lid)
        if L.get("coincidencia") != "telefono":
            informe.append("%s %s: chat por nombre, no confirmado (no escribo)" % (lid, L["nombre"]))
            continue
        pendientes = []
        for m in L["mensajes"]:
            if m["id"] in vistos:
                continue
            if datetime.datetime.fromisoformat(m["fecha"]) < base:
                vistos.add(m["id"])      # linea base: el Excel ya lo recoge
                continue
            pendientes.append(m)
        por_lead[lid] = ids_lead
        if not pendientes:
            continue
        if estados.get(lid, "") in CERRADOS:
            for m in pendientes:
                vistos.add(m["id"])
            continue
        for r in _rachas(pendientes):
            res = _clasifica(" ".join(r["textos"])) if r["quien"] == "Lead" else None
            nuevos.append(dict(lid=lid, nombre=L["nombre"], fecha=r["inicio"].replace(tzinfo=None), quien=r["quien"],
                               que=_resumen(r["textos"], r["quien"]), res=res, ids=r["ids"]))

    for f in src.get("fallos", []):
        if f.get("motivo") == "@lid" or f.get("motivo") == "teléfono distinto":
            informe.append("%s %s: %s" % (f["lead"], f["nombre"], f["motivo"]))

    res = dict(ok=True, filas=len(nuevos), informe=informe, primera=primera,
               detalle=[(n["lid"], n["fecha"].strftime("%d/%m %H:%M"), n["quien"], n["res"], n["que"][:90]) for n in nuevos])
    if dry:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return res
    if nuevos:
        bl = G._bloqueado(ruta)
        if bl:
            res.update(ok=True, pospuesto=bl, filas=0)
            return res
        _escribir(ruta, nuevos)
        for n in nuevos:
            vistos.update(n["ids"])
    est.update(inicializado=True, vistos=sorted(vistos)[-3000:], por_lead=por_lead,
               ultima=datetime.datetime.now().isoformat(timespec="minutes"), resultado=json.dumps(res, ensure_ascii=False))
    json.dump(est, open(ESTADO, "w"), ensure_ascii=False, indent=1)
    log("galaxia31_whatsapp_sync: %d filas" % len(nuevos))
    return res


def _escribir(ruta, nuevos):
    import openpyxl
    from copy import copy
    wb = openpyxl.load_workbook(ruta)
    wh = wb["Historial"]
    antes = G._foto(wb)
    last = G._ultima(wh, 2)
    r = last
    for n in sorted(nuevos, key=lambda x: x["fecha"]):
        r += 1
        for c in range(1, 9):
            a, b = wh.cell(last, c), wh.cell(r, c)
            if a.has_style:
                b.font, b.fill, b.border = copy(a.font), copy(a.fill), copy(a.border)
                b.alignment, b.number_format = copy(a.alignment), a.number_format
        for c, v in {1: n["fecha"], 2: n["lid"],
                     3: '=IF(B%d="","",IFERROR(INDEX(Leads!$B:$B,MATCH(B%d,Leads!$A:$A,0)),"?"))' % (r, r),
                     4: "WhatsApp", 5: n["quien"] if n["quien"] == "Lead" else "Benjamin",
                     6: n["que"], 7: n["res"]}.items():
            wh.cell(r, c, v)
    d = os.path.dirname(ruta)
    os.makedirs(os.path.join(d, "archivo"), exist_ok=True)
    bak = os.path.join(d, "archivo", datetime.datetime.now().strftime("%Y%m%d_%H%M_") + os.path.basename(ruta))
    shutil.copy2(ruta, bak)
    wb.calculation.fullCalcOnLoad = True
    tmp = ruta + ".cos_tmp.xlsx"
    wb.save(tmp)
    import openpyxl as ox
    despues = G._foto(ox.load_workbook(tmp))
    for hoja, celdas in antes.items():
        for (rr, c), v in celdas.items():
            if hoja == "Historial" and rr > last:
                continue
            if despues.get(hoja, {}).get((rr, c)) != v:
                os.remove(tmp)
                raise RuntimeError("verificacion: %s fila %d col %d cambiaria — no se escribe" % (hoja, rr, c))
    if os.path.getmtime(ruta) != os.path.getmtime(bak):
        os.remove(tmp)
        raise RuntimeError("el Excel cambio durante la escritura — no se escribe")
    os.replace(tmp, ruta)


if __name__ == "__main__":
    run()
