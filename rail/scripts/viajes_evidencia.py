#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""viajes_evidencia.py — asociación desplazamiento → oportunidad → evidencia.

Para qué. El anexo mensual de justificación de viajes tiene que acreditar el MOTIVO
DE NEGOCIO de cada desplazamiento. La factura prueba el gasto, no para qué fue. Este
script recoge, por día, toda la evidencia citable que existe en el sistema y la
empareja con las oportunidades vivas del pipeline.

Dos principios, aprendidos a base de romperlos:

 1. **Nunca inferir el motivo.** Si no hay evidencia, `estado: sin_evidencia`. Un
    anexo que rellena huecos a ojo es una prueba fabricada.
 2. **"No hay prueba" no es lo mismo que "no pude mirar".** Cada fuente declara en
    `fuentes_leidas` si se leyó y qué trajo. Es la L20, que ya se coló una vez en
    este mismo anexo.

Y una regla de publicación: **referencias, nunca contenido**. Ni un snippet. El
anexo acaba en una unidad compartida a la que entra la asesoría externa.

El registro de oportunidades NO es propio: es ClickUp. Los códigos O26xxx ya dan
nombre a las carpetas del Drive y a los hilos de correo; una taxonomía paralela
sería una segunda lista que mantener.
"""
import json, os, re, datetime, unicodedata, urllib.request, glob
from email.utils import parsedate_to_datetime

try:
    from config import AICOS_ROOT, log
except Exception:
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")
    def log(m): print(m)

G          = os.path.join(AICOS_ROOT, "00_Global")
HIST       = os.path.join(G, "calendar_historico.json")
CORREO     = os.path.join(G, "evidencia_correo.jsonl")
REUNIONES  = os.path.join(G, "reuniones_index.json")
OPORT      = os.path.join(G, "clickup_oportunidades.json")
CANDIDATOS = os.path.join(G, "viajes_candidatos.json")
SALIDA     = os.path.join(G, "viajes_evidencia.json")
ASOC_DIR   = os.path.join(G, "viajes_asociaciones")

VENTANA_DIAS   = 60
# Remitentes que NO acreditan nada: son el sistema hablando consigo mismo. Un
# "[Overdue] ARAMARK" de ClickUp no prueba que hubiera un viaje a ver a Aramark.
_AUTOMATICOS = ("notifications@tasks.clickup.com", "noreply", "no-reply", "donotreply",
                "mailer-daemon", "calendar-notification@google.com", "drive-shares-dm-noreply")   # el artefacto cubre 60 dias; el calendario solo llega a 45
CORREO_MARGEN  = 3    # un correo de +/-3 dias acredita el viaje (regla de la contable)
WORKSPACE_EPH  = "9015492016"
LISTAS_OPORTUNIDAD = ("pipeline", "cuentas calientes", "operating partners",
                      "alianzas estrategicas", "facility management", "supermercados",
                      "convenience", "travel retail", "areas de servicio", "hospitality",
                      "cafeterias", "retail automatizado")

_RUIDO = set("""de la el los las un una y o a en para con por del al que re fwd rv sobre
benjamin bartsch com org net gmail hotmail outlook ephemerallgroup ephemerall energy
group grupo iberian nexus whymalaga www http https reunion meeting llamada nota
proyecto oferta propuesta datos correo mail asunto""".split())


def _norm(t):
    t = unicodedata.normalize("NFD", str(t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]", " ", t)


def _tokens(t, n=5):
    """Tokens DISTINTIVOS. El umbral alto y la lista de ruido no son cosmetica: con
    tokens cortos y genericos el emparejamiento da 52 falsos positivos de 67 (medido
    el 11/09 con el autocierre). Un nombre propio distingue; 'datos' no."""
    return {w for w in _norm(t).split() if len(w) >= n and w not in _RUIDO}


def _fecha(s):
    if not s: return None
    try:
        return parsedate_to_datetime(s).date()
    except Exception:
        try: return datetime.date.fromisoformat(str(s)[:10])
        except Exception: return None


# ───────────────────────── fuentes ─────────────────────────

_RE_COD = re.compile(r"^O\d{5}_", re.I)
_LISTAS_CRM = ("cuentas calientes", "operating partners", "alianzas estrategicas",
               "facility management", "supermercados", "cafeterias", "travel retail",
               "convenience", "areas de servicio", "retail automatizado", "hospitality")

def _es_oportunidad(nombre, lista):
    """En 04.01_Pipeline conviven la OPORTUNIDAD (`O26033_A3_EE_ES_JGARCIA_MADRIDEJOS`)
    y sus subtareas ("Decidir tipologia de aseos"). Solo la primera es oportunidad: las
    subtareas tienen nombres genericos que emparejarian con cualquier cosa. En las
    listas de CRM, en cambio, cada tarea ES una cuenta."""
    n = str(nombre or "")
    if _RE_COD.match(n.strip()): return True
    return any(k in _norm(lista) for k in _LISTAS_CRM)


def _oportunidades(fuentes):
    """Oportunidades vivas de ClickUp. Se leen con el mismo token que clickup_push y
    se cachean: si hoy no hay red, se usa la foto de ayer y se dice."""
    tok = os.environ.get("CLICKUP_TOKEN")
    if not tok:
        p = os.path.expanduser("~/.aicos/clickup_token")
        if os.path.exists(p):
            with open(p) as f: tok = f.read().strip()
    ops = []
    if tok:
        try:
            req = urllib.request.Request(
                "https://api.clickup.com/api/v2/team/%s/task?subtasks=true&include_closed=false"
                % WORKSPACE_EPH)
            req.add_header("Authorization", tok)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            for t in data.get("tasks", []):
                lista = str((t.get("list") or {}).get("name") or "")
                if not _es_oportunidad(t.get("name"), lista):
                    continue
                ops.append({"oportunidad_id": t.get("id"),
                            "oportunidad_codigo": t.get("name"),
                            "lista": lista, "ws": "EPH",
                            "estado_clickup": (t.get("status") or {}).get("status")})
            with open(OPORT, "w") as f:
                json.dump({"generado": datetime.datetime.now().isoformat(timespec="seconds"),
                           "workspace": WORKSPACE_EPH, "oportunidades": ops}, f,
                          ensure_ascii=False, indent=1)
            fuentes["clickup"] = {"ok": True, "oportunidades": len(ops), "origen": "api"}
        except Exception as e:
            fuentes["clickup"] = {"ok": False, "motivo": "la API no respondio (%s)" % e}
            ops = []
    else:
        fuentes["clickup"] = {"ok": False, "motivo": "sin token en ~/.aicos/clickup_token"}
    if not ops and os.path.exists(OPORT):
        try:
            c = json.load(open(OPORT))
            ops = c.get("oportunidades", [])
            fuentes["clickup"] = {"ok": True, "oportunidades": len(ops),
                                  "origen": "cache del %s" % c.get("generado")}
        except Exception:
            pass
    for o in ops:
        o["_tok"] = _tokens(o["oportunidad_codigo"], 4)
    return ops


def _evidencias(desde, fuentes):
    """Todo lo citable, con su fecha. Cada pieza trae de donde sale."""
    ev = []
    # calendario
    if os.path.exists(HIST):
        try:
            h = json.load(open(HIST))
            for e in h.get("eventos", []):
                d = _fecha(e.get("start"))
                if not d or d < desde: continue
                ev.append({"fecha": d, "tipo": "calendario",
                           "texto": " ".join(str(e.get(k) or "") for k in ("titulo", "location", "calendario")),
                           "referencia": "evento «%s»%s (calendario %s)" % (
                               e.get("titulo") or "sin título",
                               (", ubicación " + e["location"]) if e.get("location") else "",
                               e.get("calendario") or "?"),
                           "origen_evidencia": "calendar_historico.json"})
            fuentes["calendar_historico"] = {"ok": True, "eventos": len(h.get("eventos", [])),
                                             "campos_extra": h.get("campos_extra", []),
                                             "days_back": h.get("days_back")}
        except Exception as e:
            fuentes["calendar_historico"] = {"ok": False, "motivo": str(e)}
    else:
        fuentes["calendar_historico"] = {"ok": False,
            "motivo": "el fichero aun no existe; lo genera calendar_export en el Mac"}
    # correo acumulado
    if os.path.exists(CORREO):
        n = auto = 0
        try:
            with open(CORREO) as f:
                for ln in f:
                    try: m = json.loads(ln)
                    except Exception: continue
                    n += 1
                    d = _fecha(m.get("fecha"))
                    if not d or d < desde: continue
                    if any(a in str(m.get("con") or "").lower() for a in _AUTOMATICOS):
                        auto += 1; continue
                    ev.append({"fecha": d, "tipo": "correo",
                               "texto": "%s %s" % (m.get("con"), m.get("asunto")),
                               "margen": CORREO_MARGEN,
                               "referencia": "correo %s %s, asunto «%s» (%s)" % (
                                   "a" if m.get("direccion") == "enviado" else "de",
                                   str(m.get("con"))[:60], m.get("asunto"),
                                   d.strftime("%d/%m")),
                               "origen_evidencia": m.get("buzon")})
            fuentes["evidencia_correo"] = {"ok": True, "lineas": n,
                                           "descartados_automaticos": auto}
        except Exception as e:
            fuentes["evidencia_correo"] = {"ok": False, "motivo": str(e)}
    else:
        fuentes["evidencia_correo"] = {"ok": False, "motivo": "acumulador aun vacio"}
    # reuniones grabadas
    if os.path.exists(REUNIONES):
        try:
            r = json.load(open(REUNIONES))
            ts = r.get("transcripciones", [])
            for t in ts:
                fn = t.get("fichero", "")
                m = re.match(r"(\d{8})_(\d{4})_(.+)\.md$", fn)
                if not m: continue
                d = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
                if d < desde: continue
                ev.append({"fecha": d, "tipo": "reunion",
                           "texto": m.group(3).replace("_", " "),
                           "referencia": "grabación «%s» transcrita el %s" % (
                               m.group(3).replace("_", " "), d.strftime("%d/%m/%Y")),
                           "origen_evidencia": "00_Global/reuniones/" + fn})
            fuentes["reuniones"] = {"ok": True, "transcripciones": len(ts)}
        except Exception as e:
            fuentes["reuniones"] = {"ok": False, "motivo": str(e)}
    else:
        fuentes["reuniones"] = {"ok": False, "motivo": "reuniones_index.json ausente"}
    return ev


# ───────────────────────── emparejamiento ─────────────────────────

def _asociar(ev, ops):
    """Empareja evidencia con oportunidad por tokens DISTINTIVOS compartidos.
    Una grabación o un correo con la contraparte = evidencia DURA. El resto, indicio:
    se publica igual pero como `sin_evidencia`, para que alguien lo confirme."""
    dias = {}
    for e in ev:
        et = _tokens(e["texto"], 4)
        if not et: continue
        for o in ops:
            com = et & o["_tok"]
            if not com: continue
            dura = e["tipo"] in ("reunion", "correo") or len(com) >= 2
            d = e["fecha"].isoformat()
            clave = (d, o["oportunidad_id"])
            a = dias.setdefault(clave, {
                "oportunidad_id": o["oportunidad_id"],
                "oportunidad_codigo": o["oportunidad_codigo"],
                "oportunidad_nombre": o["oportunidad_codigo"],
                "ws": o.get("ws", "EPH"),
                "confianza": "indicio", "estado": "sin_evidencia",
                "coincidencias": sorted(com), "evidencias": []})
            a["evidencias"].append({k: (v.isoformat() if isinstance(v, datetime.date) else v)
                                    for k, v in e.items() if k != "texto"})
            a["coincidencias"] = sorted(set(a["coincidencias"]) | com)
            if dura:
                a["confianza"] = "dura"; a["estado"] = "documentado"
    out = {}
    for (d, _), a in dias.items():
        out.setdefault(d, []).append(a)
    return out


def _fusionar_manuales(dias):
    """Asociaciones confirmadas a mano (Benjamin con OK, o el Scan). Un fichero, un
    escritor: los sueltos entran aqui, el canonico lo escribe solo este script."""
    if not os.path.isdir(ASOC_DIR): return 0
    n = 0
    for fn in sorted(glob.glob(os.path.join(ASOC_DIR, "*.json"))):
        try:
            j = json.load(open(fn))
        except Exception:
            continue
        for a in j.get("asociaciones", []):
            d = a.get("fecha")
            if not d: continue
            lista = dias.setdefault(d, [])
            ya = [x for x in lista if x["oportunidad_id"] == a.get("oportunidad_id")]
            if ya:
                ya[0].update({k: v for k, v in a.items() if k != "fecha"})
            else:
                lista.append({k: v for k, v in a.items() if k != "fecha"})
            n += 1
    return n


def _ventana(dias):
    """Para cada dia, las oportunidades con evidencia DURA en [D-3, D+3].

    Existe porque el correo al cliente casi nunca es del minuto del trayecto: se
    escribe la vispera o al volver. Benjamin lo dijo con el viaje del 12/09 — la
    prueba de Madridejos son los correos a Jorge del 11. Sin esta ventana el
    artefacto seria literal y, siendo literal, inutil."""
    duras = {}
    for d, lista in dias.items():
        for a in lista:
            if a["confianza"] != "dura": continue
            duras.setdefault(d, []).append((a["oportunidad_id"], a["oportunidad_codigo"]))
    out = {}
    fechas = sorted({f for f in dias})
    for d in fechas:
        base = datetime.date.fromisoformat(d)
        acc = {}
        for off in range(-CORREO_MARGEN, CORREO_MARGEN + 1):
            od = (base + datetime.timedelta(days=off)).isoformat()
            for oid, cod in duras.get(od, []):
                e = acc.setdefault(oid, {"oportunidad_codigo": cod, "dias_evidencia": []})
                e["dias_evidencia"].append(od)
        if acc:
            for e in acc.values(): e["dias_evidencia"] = sorted(set(e["dias_evidencia"]))
            out[d] = acc
    return out


def _indice(dias):
    """Indice inverso oportunidad -> fechas con evidencia. Es lo que permite al anexo
    resolver un viaje del dia D mirando la ventana [D-3, D+3] sin tener que recorrer
    el fichero entero."""
    idx = {}
    for d, lista in dias.items():
        for a in lista:
            e = idx.setdefault(a["oportunidad_id"], {
                "oportunidad_codigo": a["oportunidad_codigo"],
                "ws": a["ws"], "fechas": [], "fechas_dura": []})
            e["fechas"].append(d)
            if a["confianza"] == "dura": e["fechas_dura"].append(d)
    for e in idx.values():
        e["fechas"] = sorted(set(e["fechas"]), reverse=True)
        e["fechas_dura"] = sorted(set(e["fechas_dura"]), reverse=True)
    return idx


def run():
    hoy = datetime.date.today()
    desde = hoy - datetime.timedelta(days=VENTANA_DIAS)
    fuentes = {}
    ops = _oportunidades(fuentes)
    ev = _evidencias(desde, fuentes)
    dias = _asociar(ev, ops)
    n_man = _fusionar_manuales(dias)
    out = {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "ventana": {"desde": desde.isoformat(), "hasta": hoy.isoformat()},
        "contrato": ("referencias citables, nunca contenido; sin evidencia -> "
                     "sin_evidencia; ver fuentes_leidas antes de dar algo por ausente"),
        "fuentes_leidas": fuentes,
        "dias": [{"fecha": d, "asociaciones": sorted(a, key=lambda x: x["confianza"])}
                 for d, a in sorted(dias.items(), reverse=True)],
        "por_oportunidad": _indice(dias),
        "acreditacion_ventana": _ventana(dias),
        "nota_ventana": ("La evidencia se indexa por SU PROPIA fecha. Un viaje del dia D "
                         "se acredita con evidencia en [D-%d, D+%d]: el correo a un cliente "
                         "suele ser de la vispera o del dia siguiente, no del minuto del "
                         "trayecto. Ese cruce lo hace quien tiene el TripLog, que es quien "
                         "sabe que dias hubo desplazamiento." % (CORREO_MARGEN, CORREO_MARGEN)),
    }
    with open(SALIDA, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(CANDIDATOS, "w") as f:
        json.dump({"generado": out["generado"], "oportunidades": len(ops),
                   "evidencias": len(ev), "fuentes_leidas": fuentes}, f,
                  ensure_ascii=False, indent=1)
    log("viajes_evidencia: %d dia(s) con asociacion, %d evidencia(s), %d oportunidad(es), %d manual(es)"
        % (len(dias), len(ev), len(ops), n_man))
    return {"dias": len(dias), "evidencias": len(ev), "oportunidades": len(ops)}


if __name__ == "__main__":
    run()
