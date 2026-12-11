"""Espejo de ClickUp en SOMBRA (D3, 01/12/2026). Construido el 02/12/2026.

D3: para las tareas EPH con tarjeta, ClickUp es el registro y el CoS las refleja por su ID.
Este modulo NO escribe nada: ni en ClickUp, ni en la base, ni en master_todo.json.
Compara lo que hay en ClickUp con lo que tiene el CoS y deja un informe de lo que el
espejo HARIA. Benjamin lo revisa y, con su OK, el espejo pasa a mandar y se retira el
puente viejo (clickup_ingress, clickup_sync).

Reglas que ya estan decididas y que el espejo respeta:
- Solo el workspace de EPH (lo garantiza la consulta; la frontera vive en cos.reglas.frontera).
- Las tarjetas de expediente O.../P... y las de cuenta no son tareas (20/11/2026).
- Conflicto de estado: gana ClickUp (20/09/2026).
"""
import json, os, re, unicodedata
from datetime import datetime, timedelta

RE_EXPEDIENTE = re.compile(r"^\s*[OP]\d{5}(?!\d)")    # O26031_A3_... tambien (el _ no corta \b)
# Estados de embudo comercial: la tarjeta es una cuenta, no una tarea (23/09/2026)
EMBUDO = ("contacted", "development", "new lead", "qualified", "lead")
# 03/12/2026: en la lista INBOX ACCIONES de Xavi "stand by" es de tipo done, pero significa
# en espera. El primer informe en sombra habria cerrado 27 tareas vivas por esto.
ESPERA = ("stand by", "on hold", "en espera", "waiting")
CERRADOS_COS = ("done", "cancelled", "archived")
# estado de ClickUp (en minusculas) -> estado del CoS
MAPA = {"in progress": "in_progress", "en progreso": "in_progress", "en curso": "in_progress",
        "stand by": "waiting",
        "on hold": "waiting", "en espera": "waiting", "waiting": "waiting", "stand by": "waiting"}


def _n(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^\s*(\[[^\]]{1,20}\]\s*)+", "", s)          # [ACTA], [MAIL]...
    return set(re.findall(r"[a-z0-9]{4,}", s))


def cerrada_en_clickup(tarjeta):
    st = tarjeta.get("status") or {}
    if str(st.get("status") or "").lower() in ESPERA:
        return False
    return str(st.get("type") or "").lower() in ("closed", "done")


def es_cuenta(tarjeta):
    return str((tarjeta.get("status") or {}).get("status") or "").lower() in EMBUDO


def estado_cos_desde(tarjeta):
    """Estado que el espejo pondria en el CoS, o None si no hay equivalencia clara."""
    if cerrada_en_clickup(tarjeta):
        return "done"
    return MAPA.get(str((tarjeta.get("status") or {}).get("status") or "").lower())


def comparar(tarjetas, tareas, ignoradas=()):
    """tarjetas: dicts de la API de ClickUp (asignadas a Benjamin, workspace EPH).
    tareas: tareas del CoS (master_todo.json). ignoradas: ids de tarjeta ya decididos como
    'no es tarea'. Devuelve el informe de lo que el espejo haria."""
    ign = set(str(i) for i in ignoradas)
    por_tarjeta = {}
    for t in tareas:
        cid = str(t.get("clickup_id") or "").strip()
        if cid:
            por_tarjeta.setdefault(cid, []).append(t)
    abiertas_cos = [t for t in tareas if t.get("estado") not in CERRADOS_COS]
    r = {"crear": [], "cerrar_en_cos": [], "cambiar_estado": [], "expedientes": [],
         "ignoradas": [], "tarjeta_en_varias_tareas": [], "tarea_sin_tarjeta_visible": [],
         "eph_sin_tarjeta": [], "posibles_duplicados_en_clickup": [], "sin_cambios": 0}
    vistas = set()
    for c in tarjetas:
        cid = str(c.get("id")); vistas.add(cid)
        nombre = c.get("name") or ""
        if RE_EXPEDIENTE.match(nombre) or es_cuenta(c):
            r["expedientes"].append({"tarjeta": cid, "nombre": nombre}); continue
        ts = por_tarjeta.get(cid, [])
        if len(ts) > 1:
            r["tarjeta_en_varias_tareas"].append({"tarjeta": cid, "tareas": [t["id"] for t in ts]})
        if not ts:
            if cid in ign:
                r["ignoradas"].append({"tarjeta": cid, "nombre": nombre})
            elif not cerrada_en_clickup(c):
                r["crear"].append({"tarjeta": cid, "nombre": nombre,
                                   "estado_clickup": (c.get("status") or {}).get("status"),
                                   "url": c.get("url")})
            continue
        t = ts[0]
        abierta = t.get("estado") not in CERRADOS_COS
        if cerrada_en_clickup(c) and abierta:
            r["cerrar_en_cos"].append({"tarea": t["id"], "tarjeta": cid, "titulo": t.get("titulo")})
            continue
        nuevo = estado_cos_desde(c)
        if nuevo == "waiting" and t.get("estado") in ("postponed", "later"):
            nuevo = None        # aparcada en el CoS y en stand by en ClickUp: es lo mismo
        if {nuevo, t.get("estado")} == {"waiting", "in_progress"}:
            nuevo = None        # 11/12/2026: clickup_sync los trata como equivalentes (ruido)
        if abierta and nuevo and nuevo != t.get("estado"):
            r["cambiar_estado"].append({"tarea": t["id"], "de": t.get("estado"), "a": nuevo,
                                        "tarjeta": cid})
        else:
            r["sin_cambios"] += 1
    for t in abiertas_cos:
        if t.get("ws") != "EPH":
            continue
        cid = str(t.get("clickup_id") or "").strip()
        if not cid:
            r["eph_sin_tarjeta"].append({"tarea": t["id"], "titulo": t.get("titulo")})
        elif cid not in vistas:
            r["tarea_sin_tarjeta_visible"].append({"tarea": t["id"], "tarjeta": cid,
                                                   "titulo": t.get("titulo")})
    abiertas_cu = [c for c in tarjetas if not cerrada_en_clickup(c) and not es_cuenta(c)
                   and not RE_EXPEDIENTE.match(c.get("name") or "")]
    def _sin_proyecto(x, y):
        # "Iberdrola bp pulse · Go/no-go" y "Iberdrola bp pulse · Firma": mismo proyecto,
        # pasos distintos. Se compara lo que va detras del prefijo comun.
        pa, pb = str(x.get("name") or ""), str(y.get("name") or "")
        if " · " in pa and " · " in pb and pa.split(" · ")[0] == pb.split(" · ")[0]:
            return _n(pa.split(" · ", 1)[1]), _n(pb.split(" · ", 1)[1])
        return _n(pa), _n(pb)
    for i, a in enumerate(abiertas_cu):
        for b in abiertas_cu[i + 1:]:
            A, B = _sin_proyecto(a, b)
            if A and B and len(A & B) / min(len(A), len(B)) >= 0.7:
                r["posibles_duplicados_en_clickup"].append(
                    {"a": str(a.get("id")), "b": str(b.get("id")),
                     "nombres": [a.get("name"), b.get("name")]})
    return r


def _resumen_md(r, generado, n_tarjetas):
    L = ["# Espejo de ClickUp en sombra (D3)", "",
         "Generado %s. Informe de control: desde el 11/12/2026 el espejo esta activo en clickup_ingress (altas sin modelo) y clickup_sync aplica los estados; aqui sale lo que aun no cuadra. %d tarjetas de EPH asignadas a Benjamin."
         % (generado, n_tarjetas), "",
         "| Lo que haría el espejo | Casos |", "|---|---|"]
    for k, txt in (("crear", "Crear tarea en el CoS para una tarjeta nueva"),
                   ("cerrar_en_cos", "Cerrar en el CoS (la tarjeta está cerrada)"),
                   ("cambiar_estado", "Cambiar el estado del CoS al de ClickUp"),
                   ("tarea_sin_tarjeta_visible", "Tarea con tarjeta que ya no está asignada a Benjamin o no existe"),
                   ("eph_sin_tarjeta", "Tarea EPH sin tarjeta"),
                   ("tarjeta_en_varias_tareas", "Una tarjeta enlazada a varias tareas"),
                   ("posibles_duplicados_en_clickup", "Posibles tarjetas duplicadas en ClickUp"),
                   ("expedientes", "Expedientes O/P y cuentas del embudo (no son tareas, no se tocan)"),
                   ("ignoradas", "Tarjetas ya decididas como no tarea")):
        L.append("| %s | %d |" % (txt, len(r[k])))
    L.append("| Sin cambios | %d |" % r["sin_cambios"])
    for k in ("crear", "cerrar_en_cos", "cambiar_estado", "tarea_sin_tarjeta_visible",
              "tarjeta_en_varias_tareas", "posibles_duplicados_en_clickup", "eph_sin_tarjeta"):
        if r[k]:
            L += ["", "## " + k, ""] + ["- " + json.dumps(x, ensure_ascii=False) for x in r[k][:60]]
    return "\n".join(L) + "\n"


def pasada(token, get, workspace, usuario, ruta_master, carpeta_salida, ignoradas=(),
           ahora=None, dias_cerradas=30):
    """Trae las tarjetas (abiertas y cerradas en los ultimos dias), compara y escribe el
    informe en carpeta_salida/espejo_clickup_sombra.{json,md}. No escribe nada mas."""
    ahora = ahora or datetime.now()
    desde = int((ahora - timedelta(days=dias_cerradas)).timestamp() * 1000)
    tarjetas, vistos = [], set()
    for q in ("include_closed=false", "include_closed=true&date_updated_gt=%d" % desde):
        for pagina in range(20):
            d = get("/team/%s/task?assignees[]=%s&subtasks=true&%s&page=%d"
                    % (workspace, usuario, q, pagina), token)
            lote = d.get("tasks") or []
            for c in lote:
                if str(c.get("id")) not in vistos:
                    vistos.add(str(c.get("id"))); tarjetas.append(c)
            if len(lote) < 100:
                break
    with open(ruta_master, encoding="utf-8") as f:
        m = json.load(f)
    tareas = m.get("tasks") or m.get("tareas") or []
    r = comparar(tarjetas, tareas, ignoradas)
    generado = ahora.isoformat(timespec="seconds")
    r_out = dict(r, generado=generado, tarjetas=len(tarjetas), modo="sombra")
    os.makedirs(carpeta_salida, exist_ok=True)
    for nombre, txt in (("espejo_clickup_sombra.json", json.dumps(r_out, ensure_ascii=False, indent=1)),
                        ("espejo_clickup_sombra.md", _resumen_md(r, generado, len(tarjetas)))):
        tmp = os.path.join(carpeta_salida, nombre + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(txt)
        os.replace(tmp, os.path.join(carpeta_salida, nombre))
    return {"ok": True, "modo": "sombra", "tarjetas": len(tarjetas),
            **{k: len(v) for k, v in r.items() if isinstance(v, list)}}
