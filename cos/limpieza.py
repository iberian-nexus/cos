"""Limpieza en SOMBRA (D4, S3 nueva). Construido el 02/12/2026.

Recorre las carpetas de la maquina, clasifica cada fichero con cos.reglas.caducidad y deja
un informe de lo que se BORRARIA o ARCHIVARIA. No borra ni mueve nada. Con el OK de
Benjamin sobre el informe se activa la ejecucion (fase posterior).

Los audios de reuniones solo se borrarian con una transcripcion que haya pasado el control
de calidad (L57). Ese control aun no existe como dato: hasta entonces cuentan como
'mantener' y salen aparte como candidatos.
"""
import json, os, re
from datetime import datetime
from cos.reglas import caducidad

# S3 nueva, decisión 1 de Benjamin del 12/12/2026 («B con 12»): lo que lleva doce meses en
# 9_Archivo/<AAAA-MM>/limpieza_D4/ se borra. Solo esa carpeta. El mes de entrada es el de
# la carpeta, no la fecha del fichero (al moverlo conserva la suya).
MESES_BORRADO = 12
_EN_LIMPIEZA = re.compile(r"^(\d{4})-(\d{2})$")

# (carpeta relativa a AI-CoS, tipo de caducidad, recursivo)
CARPETAS = (
    ("00_Global/_traidos", "traido", False),
    ("00_Global/todo_deltas/applied", "cola_procesada", False),
    ("00_Global/clickup_jobs/applied", "cola_procesada", False),
    ("scripts/jobs/done", "cola_procesada", False),
    ("00_Global/deliver_queue/done", "cola_procesada", False),
)
INFORMES = ("_Medico_Parte", "_COS_Auditoria_Sistema_")
AUDIO = ("5_Reuniones/procesado", (".m4a", ".mp3", ".wav", ".webm"))   # D9 (11/12/2026)


def _ficheros(base, recursivo):
    if not os.path.isdir(base):
        return
    if recursivo:
        for r, _, fs in os.walk(base):
            for f in fs:
                yield os.path.join(r, f)
    else:
        for f in os.listdir(base):
            p = os.path.join(base, f)
            if os.path.isfile(p):
                yield p


def inventario(raiz, ahora=None):
    ahora = ahora or datetime.now()
    filas = []

    def edad(p):
        return (ahora - datetime.fromtimestamp(os.path.getmtime(p))).days

    for rel, tipo, rec in CARPETAS:
        for p in _ficheros(os.path.join(raiz, rel), rec):
            if os.path.basename(p).startswith("."):
                continue
            filas.append((p, tipo, edad(p)))
    for r, ds, fs in os.walk(raiz):
        ds[:] = [d for d in ds if d not in ("9_Archivo", ".git", "node_modules")]
        for f in fs:
            p = os.path.join(r, f)
            if ".bak" in f:
                filas.append((p, "bak", edad(p)))
            elif any(x in f for x in INFORMES) and "/archiv" not in p:
                filas.append((p, "informe_sistema", edad(p)))
    candidatos_audio = []
    for p in _ficheros(os.path.join(raiz, AUDIO[0]), False):
        if p.lower().endswith(AUDIO[1]):
            e = edad(p)
            filas.append((p, "audio_reunion", e))
            if e >= caducidad.AUDIO_DIAS:
                candidatos_audio.append(p)
    res = {"borrar": [], "archivar": [], "mantener": 0}
    bytes_borrar = 0
    for p, tipo, e in filas:
        a = caducidad.accion(tipo, e, transcripcion_valida=False)
        if a == "mantener":
            res["mantener"] += 1
            continue
        res[a].append({"ruta": os.path.relpath(p, raiz), "tipo": tipo, "edad_dias": e})
        if a == "borrar":
            bytes_borrar += os.path.getsize(p)
    res["mb_borrar"] = round(bytes_borrar / 1e6, 1)
    res["audios_candidatos_sin_control"] = [os.path.relpath(p, raiz) for p in candidatos_audio]
    return res


def aplicar(raiz, r, ahora=None, audios=True):
    """D4 activo (11/12/2026, decisión de Benjamin): nada se borra (S3 vigente). Lo que
    caducó (borrar y archivar) y los audios de más de AUDIO_DIAS días se MUEVEN a
    9_Archivo/<AAAA-MM>/limpieza_D4/<ruta relativa>. Cada movimiento queda en
    00_Global/limpieza_aplicada.jsonl (D9: 00_Global absorbió 4_Maquina). Devuelve (movidos, errores)."""
    ahora = ahora or datetime.now()
    destino_base = os.path.join(raiz, "9_Archivo", ahora.strftime("%Y-%m"), "limpieza_D4")
    rutas = [x["ruta"] for x in r["borrar"] + r["archivar"]]
    if audios:
        rutas += list(r.get("audios_candidatos_sin_control") or [])
    movidos, errores = 0, []
    log = os.path.join(raiz, "00_Global", "limpieza_aplicada.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "a", encoding="utf-8") as lg:
        for rel in rutas:
            if rel.startswith("9_Archivo") or ".." in rel.split(os.sep):
                continue
            src = os.path.join(raiz, rel)
            if not os.path.isfile(src):
                continue
            dst = os.path.join(destino_base, rel)
            if os.path.exists(dst):
                base, ext = os.path.splitext(dst)
                dst = "%s_%s%s" % (base, ahora.strftime("%H%M%S"), ext)
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                os.replace(src, dst)
                movidos += 1
                lg.write(json.dumps({"fecha": ahora.isoformat(timespec="seconds"), "de": rel,
                                     "a": os.path.relpath(dst, raiz)}, ensure_ascii=False) + "\n")
            except OSError as e:
                errores.append("%s: %s" % (rel, e))
    return movidos, errores


def caducados_del_archivo(raiz, ahora=None, meses=MESES_BORRADO):
    """Ficheros de 9_Archivo/<AAAA-MM>/limpieza_D4/ cuya carpeta de mes cumplió `meses`
    meses completos. La carpeta 2026-12 vence el 01/01/2028: así ningún fichero se borra
    con menos de doce meses dentro. Devuelve rutas relativas a `raiz`."""
    ahora = ahora or datetime.now()
    base = os.path.join(raiz, "9_Archivo")
    out = []
    if not os.path.isdir(base):
        return out
    mes_actual = ahora.year * 12 + ahora.month
    for nombre in sorted(os.listdir(base)):
        m = _EN_LIMPIEZA.match(nombre)
        if not m:
            continue
        if mes_actual - (int(m.group(1)) * 12 + int(m.group(2))) <= meses:
            continue
        carpeta = os.path.join(base, nombre, "limpieza_D4")
        if not os.path.isdir(carpeta) or os.path.islink(carpeta):
            continue
        for r, ds, fs in os.walk(carpeta):
            ds[:] = [d for d in ds if not os.path.islink(os.path.join(r, d))]
            for f in fs:
                p = os.path.join(r, f)
                if os.path.isfile(p) and not os.path.islink(p):
                    out.append(os.path.relpath(p, raiz))
    return out


def borrar_caducados(raiz, ahora=None, meses=MESES_BORRADO):
    """Borra lo que devuelve `caducados_del_archivo` y lo apunta en limpieza_aplicada.jsonl.
    Es el único borrado del CoS. Comprueba otra vez la ruta de cada fichero antes de
    borrarlo: fuera de 9_Archivo/<AAAA-MM>/limpieza_D4/ no borra nada. Devuelve
    (borrados, errores)."""
    ahora = ahora or datetime.now()
    borrados, errores = 0, []
    rutas = caducados_del_archivo(raiz, ahora, meses)
    if not rutas:
        return 0, []
    log = os.path.join(raiz, "00_Global", "limpieza_aplicada.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "a", encoding="utf-8") as lg:
        for rel in rutas:
            partes = rel.split(os.sep)
            if (len(partes) < 4 or partes[0] != "9_Archivo" or not _EN_LIMPIEZA.match(partes[1])
                    or partes[2] != "limpieza_D4" or ".." in partes):
                continue
            try:
                os.remove(os.path.join(raiz, rel))
                borrados += 1
                lg.write(json.dumps({"fecha": ahora.isoformat(timespec="seconds"), "borrado": rel,
                                     "motivo": "%d meses en limpieza_D4" % meses},
                                    ensure_ascii=False) + "\n")
            except OSError as e:
                errores.append("%s: %s" % (rel, e))
    return borrados, errores


def pasada(raiz, carpeta_salida, ahora=None, activo=False):
    ahora = ahora or datetime.now()
    r = inventario(raiz, ahora)
    r["generado"] = ahora.isoformat(timespec="seconds")
    r["modo"] = "activo" if activo else "sombra"
    if activo:
        r["movidos"], r["errores"] = aplicar(raiz, r, ahora)
        r["borrados_12m"], _err = borrar_caducados(raiz, ahora)
        r["errores"] = r["errores"] + _err
    else:
        r["borraria_12m"] = len(caducados_del_archivo(raiz, ahora))
    por_tipo = {}
    for x in r["borrar"]:
        por_tipo[x["tipo"]] = por_tipo.get(x["tipo"], 0) + 1
    md = ["# Limpieza en sombra (D4)", "",
          ("Generado %s. Modo activo desde el 11/12/2026: %d ficheros movidos a 9_Archivo/<mes>/limpieza_D4 y %d borrados por llevar más de %d meses en esa carpeta (registro en limpieza_aplicada.jsonl)." % (r["generado"], r.get("movidos", 0), r.get("borrados_12m", 0), MESES_BORRADO)
           if activo else "Generado %s. Solo informe: no se ha borrado ni movido nada." % r["generado"]), "",
          "| Acción | Ficheros |", "|---|---|"]
    for t, n in sorted(por_tipo.items()):
        md.append("| Borraría (%s) | %d |" % (t, n))
    md.append("| Archivaría (informes de más de %d días) | %d |" % (caducidad.INFORMES_A_ARCHIVO, len(r["archivar"])))
    md.append("| Mantiene | %d |" % r["mantener"])
    md += ["", "Espacio que se liberaría: %s MB." % r["mb_borrar"],
           "Audios de más de %d días que esperan el control de calidad de su transcripción: %d."
           % (caducidad.AUDIO_DIAS, len(r["audios_candidatos_sin_control"]))]
    os.makedirs(carpeta_salida, exist_ok=True)
    for nombre, txt in (("limpieza_sombra.json", json.dumps(r, ensure_ascii=False, indent=1)),
                        ("limpieza_sombra.md", "\n".join(md) + "\n")):
        tmp = os.path.join(carpeta_salida, nombre + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(txt)
        os.replace(tmp, os.path.join(carpeta_salida, nombre))
    if activo:
        return {"ok": not r["errores"], "modo": "activo", "movidos": r["movidos"],
                "borrados_12m": r["borrados_12m"], "errores": r["errores"][:5]}
    return {"ok": True, "modo": "sombra", "borraria": len(r["borrar"]),
            "archivaria": len(r["archivar"]), "mb": r["mb_borrar"]}
