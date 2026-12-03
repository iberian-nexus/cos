#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clickup_karteileichen.py — las tarjetas que NADIE toca. 20/09/2026.

EL AGUJERO QUE TAPA (lo encontro Benjamin, no yo):
  clickup_ingress pregunta a ClickUp por lo modificado desde la ultima pasada
  (date_updated_gt). Una tarjeta que nadie toca NUNCA aparece en esa consulta.
  Es decir: justo las tarjetas paradas —las que motivaron todo esto— eran
  invisibles por construccion. Medido el 20/09/2026: de 52 tarjetas abiertas
  asignadas a Benjamin, 40 estaban vencidas; la mas antigua ('Brief inicial
  recibido') llevaba 107 dias sin que nadie la tocara.

QUE HACE: una vez al dia (no cada 30 minutos: estas tarjetas precisamente NO
cambian) se trae TODAS las abiertas asignadas a Benjamin —no solo las
modificadas— y las reparte en tres cestas. Escribe un informe y nada mas.

QUE NO HACE, A PROPOSITO:
  · No escribe en ClickUp. Decision de Benjamin del 20/09: de momento esto vive
    solo en su Tablero. Poner un comentario en la tarjeta lo verian Xavier y el
    equipo, y eso es presion visible sobre tarjetas compartidas; se revisa en
    dos semanas con datos, no antes.
  · No cierra nada. Cerrar lo que el CoS ya dio por hecho lo INTENTA
    clickup_sync; si el job no se aplica, el propio sync lo deja en
    clickup_jobs/revisar/ a las dos horas. Aqui la cesta "el CoS ya las dio por
    hechas" es informativa: dice lo que deberia pasar, no lo que ya paso.
"""
import json, os, datetime, urllib.request

AICOS_ROOT = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS")
if not os.path.isdir(AICOS_ROOT):
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")

GLOBAL  = os.path.join(AICOS_ROOT, "00_Global")
TODO    = os.path.join(GLOBAL, "master_todo.json")
INFORME = os.path.join(GLOBAL, "clickup_karteileichen.json")

API        = "https://api.clickup.com/api/v2"
WORKSPACE  = "9015492016"
BENJAMIN   = "106653698"
DIAS_QUIETA = 14          # sin tocar: a partir de aqui cuenta como parada

CERRADOS = {"complete", "completado", "completed", "done", "cerrado", "closed",
            "finalizado", "terminado", "cancelado", "cancelled"}

try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "config.json")) as _f:
        _cu = (json.load(_f).get("clickup") or {})
    WORKSPACE = str(_cu.get("workspace") or WORKSPACE)
    BENJAMIN  = str(_cu.get("usuario_benjamin") or BENJAMIN)
    DIAS_QUIETA = int(_cu.get("dias_tarjeta_quieta") or DIAS_QUIETA)
except Exception:
    pass


def _token():
    t = os.environ.get("CLICKUP_TOKEN")
    if t:
        return t.strip()
    p = os.path.expanduser("~/.aicos/clickup_token")
    if os.path.exists(p):
        with open(p) as f:
            return f.read().strip()
    return None


def _get(path, token):
    req = urllib.request.Request(API + path, headers={"Authorization": token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _escribir(ruta, obj):
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


def _dias(ms, ahora):
    try:
        return (ahora - datetime.datetime.fromtimestamp(int(ms) / 1000)).days
    except Exception:
        return None


def run():
    token = _token()
    if not token:
        return {"ok": False, "motivo": "sin token de ClickUp"}

    ahora = datetime.datetime.now()
    hoy = ahora.date().isoformat()
    previo = {}
    try:
        with open(INFORME) as f:
            previo = json.load(f)
    except Exception:
        pass
    # Una vez al dia basta. Estas tarjetas no cambian: repetirlo cada media hora
    # solo gasta llamadas.
    if previo.get("dia") == hoy and not os.environ.get("AICOS_FORZAR_KARTEILEICHEN"):
        return {"ok": True, "saltado": "ya calculado hoy",
                "paradas": previo.get("resumen", {}).get("paradas", 0)}

    abiertas, pagina = [], 0
    while pagina < 10:
        try:
            d = _get("/team/%s/task?assignees[]=%s&include_closed=false&subtasks=true"
                     "&order_by=updated&page=%d" % (WORKSPACE, BENJAMIN, pagina), token)
        except Exception as e:
            return {"ok": False, "motivo": "no se pudo consultar ClickUp: %s" % e}
        lote = d.get("tasks") or []
        abiertas.extend(lote)
        if len(lote) < 100:
            break
        pagina += 1

    # Por si el filtro de la API deja pasar alguna ya cerrada.
    abiertas = [t for t in abiertas
                if str((t.get("status") or {}).get("status", "")).lower() not in CERRADOS]

    try:
        with open(TODO) as f:
            tareas = (json.load(f).get("tasks") or [])
    except Exception:
        tareas = []
    por_cid = {(t.get("clickup_id") or "").strip(): t
               for t in tareas if (t.get("clickup_id") or "").strip()}

    cerrada_en_cos, paradas, al_dia = [], [], []
    for tc in abiertas:
        cid = str(tc.get("id"))
        venc  = _dias(tc.get("due_date"), ahora)
        quiet = _dias(tc.get("date_updated"), ahora)
        t = por_cid.get(cid)
        fila = {
            "clickup_id": cid,
            "titulo": tc.get("name"),
            "estado": (tc.get("status") or {}).get("status"),
            "lista": (tc.get("list") or {}).get("name"),
            "prioridad": (tc.get("priority") or {}).get("priority"),
            "dias_vencida": venc if (venc or 0) > 0 else 0,
            "dias_sin_tocar": quiet if quiet is not None else -1,
            "enlace": "si" if t is not None else "NO",
            "url": tc.get("url"),
        }
        if t is not None:
            fila["tarea_cos"] = t.get("id")
            fila["estado_cos"] = t.get("estado")
            if t.get("estado") == "done":
                # El Tablero la da por hecha y la tarjeta sigue abierta.
                cerrada_en_cos.append(fila)
                continue

        # La v1 mandaba TODA tarjeta sin enlace a su propia cesta ANTES de mirar
        # si estaba parada. Como hoy ninguna tarea del Tablero lleva clickup_id,
        # el titular "paradas" habria salido 0 con 40 tarjetas vencidas debajo:
        # el informe habria mentido justo en el numero por el que existe.
        # El eje principal es el estancamiento; el enlace es un atributo.
        if fila["dias_vencida"] > 0 or (quiet is not None and quiet >= DIAS_QUIETA):
            paradas.append(fila)
        else:
            al_dia.append(fila)

    orden = lambda f: (-f["dias_vencida"], -f["dias_sin_tocar"])
    for _l in (cerrada_en_cos, paradas, al_dia):
        _l.sort(key=orden)
    sin_enlace = [f for f in paradas + al_dia + cerrada_en_cos if f["enlace"] == "NO"]

    informe = {
        "dia": hoy,
        "generado": ahora.isoformat(timespec="seconds"),
        "umbral_dias_sin_tocar": DIAS_QUIETA,
        "resumen": {"abiertas": len(abiertas),
                    "cerradas_en_el_cos": len(cerrada_en_cos),
                    "sin_enlace": len(sin_enlace),
                    "paradas": len(paradas),
                    "paradas_sin_enlace": sum(1 for f in paradas if f["enlace"] == "NO"),
                    "al_dia": len(al_dia)},
        "paradas": paradas,
        "sin_enlace": sin_enlace,
        "cerradas_en_el_cos": cerrada_en_cos,
    }
    _escribir(INFORME, informe)
    return {"ok": True, **informe["resumen"]}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=1))
