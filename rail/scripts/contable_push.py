#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contable_push.py — el contable propone, el Mac escribe los libros.

El problema que resuelve. Los libros (`Libros_Contables_IBN_2026.xlsx`,
`Cuentas_IBN_2026.xlsx`) los mantenia la tarea contable cuando corria EN EL MAC.
Desde el 31/08 corre en la nube y su conector de Drive CREA pero NO EDITA: si
intentara actualizarlos generaria `... (1).xlsx`, y en dos semanas habria cinco
versiones y ninguna canonica. Copiar a mano tampoco vale — su propio informe del
31/08 lo dijo: "cualquier copia manual nace caducada".

Reparto (el mismo que ClickUp): la sesion deja un fichero de trabajo con ops
declarativas; este script las aplica sobre el xlsx canonico de Drive, valida lo que
puede validar y rechaza el resto con su motivo.

CANONICO: la copia de Drive, en `Contabilidad/2026/Libros contables/`. La carpeta
local de `~/Documents/Claude/Projects/...` deja de ser la verdad — dos copias vivas
del mismo libro es exactamente la Ley 1 rota.

Lo que NO hace, nunca: crear ni borrar hojas, borrar filas, tocar formulas, escribir
en otro fichero que no sea uno de los dos libros. Y antes de cada escritura, copia
de seguridad fechada en `archiv/`.
"""
import json, os, shutil, datetime, glob, re as _re

try:
    from config import AICOS_ROOT, log
except Exception:
    AICOS_ROOT = os.path.expanduser("~/mnt/AI-CoS")
    def log(m): print(m)

_DRIVE = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Unidades compartidas/Contabilidad/2026/Libros contables")
if not os.path.isdir(_DRIVE):
    _DRIVE = os.path.expanduser(
        "~/mnt/GoogleDrive-benjamin@iberian-nexus.com/Unidades compartidas/Contabilidad/2026/Libros contables")

LIBROS    = _DRIVE
JOBS      = os.path.join(AICOS_ROOT, "00_Global", "contable_jobs")
APLICADOS = os.path.join(JOBS, "applied")
RECHAZOS  = os.path.join(JOBS, "rechazados")
LOG_MD    = os.path.join(AICOS_ROOT, "00_Global", "contable_push_log.md")

# ── LA FRONTERA ────────────────────────────────────────────────────────────
FICHEROS_PERMITIDOS = {"Libros_Contables_IBN_2026.xlsx", "Cuentas_IBN_2026.xlsx"}
# Solo se anaden filas a registros de verdad. En PyG, Balance o Libro Mayor las
# cifras salen de otras hojas: anadir una fila ahi no es registrar, es falsear.
HOJAS_APPEND = {"Facturas Recibidas", "Facturas Emitidas", "Libro Diario"}
OPS = {"append_fila", "set_celda", "append_nota"}
MAX_OPS = 40


def _backup(ruta):
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    d = os.path.join(LIBROS, "archiv")
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, "%s_%s" % (ts, os.path.basename(ruta)))
    shutil.copy2(ruta, dst)
    return dst


def _fila_totales(ws):
    """Devuelve la fila de TOTALES si existe: se inserta SIEMPRE por encima."""
    for r in range(ws.max_row, max(ws.max_row - 6, 1) - 1, -1):
        for c in range(1, min(ws.max_column, 12) + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and v.strip().upper().startswith("TOTALES"):
                return r
    return None


_RE_SUM = _re.compile(r"^=\s*SUM\(\s*([A-Z]{1,3})(\d+)\s*:\s*([A-Z]{1,3})(\d+)\s*\)\s*$", _re.I)

def _estirar_sumas(ws, fila_totales, fila_nueva):
    """openpyxl inserta la fila pero NO toca las formulas: el `=SUM(J2:J32)` de la
    fila de TOTALES se queda corto y la factura recien anadida NO suma. Detectado en
    la prueba del 12/09 — es el tipo de fallo que no da error y descuadra un libro
    contable en silencio. Aqui se extiende el rango de cada SUM que termine justo
    antes de la fila nueva."""
    for c in range(1, ws.max_column + 1):
        v = ws.cell(fila_totales, c).value
        if not isinstance(v, str): continue
        m = _RE_SUM.match(v)
        if not m: continue
        col1, f1, col2, f2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        if f2 >= fila_nueva or f2 != fila_nueva - 1: continue
        ws.cell(fila_totales, c, "=SUM(%s%d:%s%d)" % (col1, f1, col2, fila_nueva))


def _aplicar(wb, op):
    hoja = op.get("hoja")
    if hoja not in wb.sheetnames:
        return "la hoja '%s' no existe (hay: %s)" % (hoja, ", ".join(wb.sheetnames))
    ws = wb[hoja]
    tipo = op.get("op")

    if tipo == "append_fila":
        if hoja not in HOJAS_APPEND:
            return ("no se anaden filas a '%s': es una hoja calculada. Solo %s"
                    % (hoja, ", ".join(sorted(HOJAS_APPEND))))
        vals = op.get("valores")
        if not isinstance(vals, list) or not vals:
            return "append_fila sin lista `valores`"
        if len(vals) > ws.max_column:
            return "la fila trae %d valores y la hoja tiene %d columnas" % (len(vals), ws.max_column)
        tot = _fila_totales(ws)
        destino = tot if tot else ws.max_row + 1
        if tot:
            ws.insert_rows(tot)
        for i, v in enumerate(vals, 1):
            ws.cell(destino, i, v)
        if tot:
            _estirar_sumas(ws, tot + 1, destino)
        return None

    if tipo == "set_celda":
        f, c = op.get("fila"), op.get("columna")
        if not isinstance(f, int) or not isinstance(c, int):
            return "set_celda necesita `fila` y `columna` numericas"
        if f < 1 or f > ws.max_row or c < 1 or c > ws.max_column:
            return "celda (%s,%s) fuera de la hoja (%dx%d)" % (f, c, ws.max_row, ws.max_column)
        if "valor_esperado_actual" not in op:
            return ("falta `valor_esperado_actual`: sin el no se puede saber si la celda "
                    "cambio desde que la leiste")
        actual = ws.cell(f, c).value
        esp = op["valor_esperado_actual"]
        if str(actual) != str(esp):
            return ("la celda (%s,%s) vale %r y esperabas %r — alguien la cambio, "
                    "no la piso" % (f, c, actual, esp))
        ws.cell(f, c, op.get("valor"))
        return None

    if tipo == "append_nota":
        f, c = op.get("fila"), op.get("columna")
        txt = op.get("texto")
        if not txt: return "append_nota sin `texto`"
        if not isinstance(f, int) or not isinstance(c, int):
            return "append_nota necesita `fila` y `columna`"
        prev = ws.cell(f, c).value or ""
        ws.cell(f, c, (str(prev) + ("\n" if prev else "") + str(txt)))
        return None

    return "op '%s' no permitida (solo %s)" % (tipo, ", ".join(sorted(OPS)))


# ── ADDENDA DEL REGISTRO ───────────────────────────────────────────────────
# El conector de Drive CREA pero no SOBRESCRIBE. La sesion contable, que corre en
# la nube desde el 31/08, no puede actualizar `registro_facturas_2026.json`: deja
# un `YYYYMMDD_Registro_Addendum.json` al lado. Nadie lo fusionaba. El 13/09 habia
# dos addenda sin aplicar (07/09 y 12/09) y el registro seguia en la factura del
# 21/08. Aqui se cierra: el Mac es el unico escritor del registro, igual que de
# los xlsx.
REGISTRO   = "registro_facturas_2026.json"
LISTAS_REG = ("recibidas", "emitidas", "no_facturas")
MARCADOR   = "contable_addenda_aplicados.json"


def _clave_dedup(x):
    return (x.get("drive_file_id")
            or "%s|%s|%s" % (x.get("num_factura"), x.get("fecha_expedicion") or x.get("fecha"),
                             x.get("importe") or x.get("total")))


def _merge_addenda():
    """Fusiona los addenda pendientes en el registro. Idempotente por dos vias:
    un marcador con los ficheros ya aplicados, y dedup por drive_file_id."""
    import glob
    ruta_reg = os.path.join(LIBROS, REGISTRO)
    if not os.path.exists(ruta_reg):
        return {"addenda": 0, "error": "no existe %s" % REGISTRO}
    ruta_marc = os.path.join(AICOS_ROOT, "00_Global", MARCADOR)
    try:
        aplicados = set(json.load(open(ruta_marc)))
    except Exception:
        aplicados = set()

    # 09/11/2026 (parche del 13/10, NEX-CONT-PUSH-PATCH13): el glob coge tambien los
    # addenda de correcciones (*_Registro_Addendum_Correcciones*.json, *_Correccion.json).
    pend = sorted(f for f in glob.glob(os.path.join(LIBROS, "*_Registro_Addendum*.json"))
                  if os.path.basename(f) not in aplicados)
    if not pend:
        return {"addenda": 0}

    reg = json.load(open(ruta_reg, encoding="utf-8"))
    vistos = {l: {_clave_dedup(x) for x in (reg.get(l) or [])} for l in LISTAS_REG}
    resumen, tocado = [], False

    for ruta in pend:
        fn = os.path.basename(ruta)
        try:
            ad = json.load(open(ruta, encoding="utf-8"))
        except Exception as e:
            resumen.append("%s: ilegible (%s)" % (fn, e)); continue
        n = {l: 0 for l in LISTAS_REG}; dup = 0
        for lista in LISTAS_REG:
            for x in (ad.get(lista + "_nuevas") or []):
                k = _clave_dedup(x)
                if k in vistos[lista]:
                    dup += 1; continue
                reg.setdefault(lista, []).append(x); vistos[lista].add(k); n[lista] += 1
        # Canal de correcciones (regla del 13/10): localiza la entrada por `localizar_por`
        # (dict campo->valor, se exigen todos) o por `drive_file_id`, y fija `campos_nuevos`.
        # Idempotente (valores absolutos). Si no hay EXACTAMENTE una entrada destino, no
        # toca nada y lo deja en el resumen para revisar a mano.
        nc = {l: 0 for l in LISTAS_REG}; sin_destino = []
        for lista in LISTAS_REG:
            for c in (ad.get("correcciones_" + lista) or []):
                crit = c.get("localizar_por") or ({"drive_file_id": c.get("drive_file_id")}
                                                  if c.get("drive_file_id") else None)
                if not crit or not isinstance(c.get("campos_nuevos"), dict):
                    sin_destino.append("%s: sin criterio o sin campos_nuevos" % (c.get("num_factura") or c.get("documento") or "?"))
                    continue
                hits = [e for e in (reg.get(lista) or []) if all(e.get(k) == v for k, v in crit.items())]
                if len(hits) != 1:
                    sin_destino.append("%s (%s): %d entradas encontradas" % (
                        c.get("num_factura") or c.get("documento") or "?", lista, len(hits)))
                    continue
                cambio = False
                for k, v in c["campos_nuevos"].items():
                    if hits[0].get(k) != v:
                        hits[0][k] = v; cambio = True
                if cambio:
                    nc[lista] += 1; tocado = True
        if any(nc.values()):
            resumen.append("%s: correcciones aplicadas %d recibidas, %d emitidas, %d no_facturas"
                           % (fn, nc["recibidas"], nc["emitidas"], nc["no_facturas"]))
        if sin_destino:
            resumen.append("%s: correcciones SIN DESTINO UNICO (REVISAR A MANO): %s" % (fn, "; ".join(sin_destino)))
        for r in (ad.get("_reglas_nuevas") or []):
            if r not in (reg.get("_reglas") or []):
                reg.setdefault("_reglas", []).append(r); tocado = True
        # _recurrentes_notas: dict {proveedor: nota} -> se anexa al detalle del que exista
        huerfanas = []
        for prov, nota in (ad.get("_recurrentes_notas") or {}).items():
            for e in (reg.get("_recurrentes") or []):
                if e.get("proveedor") == prov:
                    if nota not in (e.get("detalle") or ""):
                        e["detalle"] = (e.get("detalle") or "") + "\n" + nota
                        tocado = True
                    break
            else:
                huerfanas.append(prov)
        if huerfanas:
            resumen.append("%s: notas de recurrentes sin proveedor en _recurrentes (REVISAR A MANO): %s"
                           % (fn, ", ".join(huerfanas)))
        if any(n.values()) or dup:
            tocado = True
            resumen.append("%s: +%d recibidas, +%d emitidas, +%d no_facturas (%d duplicadas ignoradas)"
                           % (fn, n["recibidas"], n["emitidas"], n["no_facturas"], dup))
        aplicados.add(fn)

    if tocado:
        _backup(ruta_reg)
        tmp = ruta_reg + ".tmp"
        json.dump(reg, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, ruta_reg)
    os.makedirs(os.path.dirname(ruta_marc), exist_ok=True)
    json.dump(sorted(aplicados), open(ruta_marc, "w"), ensure_ascii=False, indent=1)
    for r in resumen:
        log("contable_push (registro): " + r)
    return {"addenda": len(pend), "detalle": resumen}



# ── CIERRE MENSUAL (25/09/2026) ────────────────────────────────────────────
# El primer sabado de cada mes la Revision Contable (nube) deja en contable_jobs/
# un `YYYYMMDD_HHMM_cierre_mensual.json` con los NUMEROS del mes cerrado. Aqui:
#   1. se valida,
#   2. el punto del mes entra en `cierres_historial.json` (upsert por mes),
#   3. render_cierre.py dibuja el PDF en Contabilidad/<año>/Cierres mensuales/.
# Si ya habia un PDF de ese mes, el anterior pasa a archiv/ (nunca se borra, S3).
# El historial es lo que alimenta los graficos: el modelo NO reconstruye meses
# pasados, solo aporta el suyo. Carpeta aprobada por Benjamin el 23/09/2026.
CIERRE_SUF   = "_cierre_mensual.json"
HISTORIAL    = "cierres_historial.json"
CARPETA_CIERRES = "Cierres mensuales"
_DATOS_OBLIG = ("mes_txt", "entidad", "banco_hasta", "alertas", "kpis", "balance", "pyg_ytd",
                "pyg_mes", "tesoreria_detalle", "fiscal", "pendientes")
_SERIE_OBLIG = ("gastos_categoria", "ingresos", "patrimonio_neto")
_ETQ = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _dir_cierres(anio):
    # LIBROS = .../Contabilidad/2026/Libros contables -> .../Contabilidad/<anio>/Cierres mensuales
    return os.path.join(os.path.dirname(os.path.dirname(LIBROS)), str(anio), CARPETA_CIERRES)


def _validar_cierre(job):
    errs = []
    mes = job.get("mes") or ""
    if not _re.match(r"^20\d\d-(0[1-9]|1[0-2])$", mes):
        errs.append("`mes` debe ser YYYY-MM (llego %r)" % mes)
    d, s = job.get("datos") or {}, job.get("serie") or {}
    faltan = [k for k in _DATOS_OBLIG if k not in d]
    if faltan: errs.append("faltan en `datos`: " + ", ".join(faltan))
    if not isinstance(d.get("balance"), dict) or not {"activo", "pasivo"} <= set(d.get("balance") or {}):
        errs.append("`datos.balance` necesita `activo` y `pasivo`")
    if len(d.get("kpis") or []) > 16: errs.append("mas de 16 KPIs (%d)" % len(d["kpis"]))
    faltan = [k for k in _SERIE_OBLIG if k not in s]
    if faltan: errs.append("faltan en `serie`: " + ", ".join(faltan))
    for k, v in (s.get("gastos_categoria") or {}).items():
        if not isinstance(v, (int, float)): errs.append("gastos_categoria[%s] no es numero" % k)
    for k, v in (s.get("tesoreria") or {}).items():
        if not isinstance(v, (int, float)): errs.append("tesoreria[%s] no es numero" % k)
    return errs


def _cargar_series(anio):
    """Series del año y del anterior (para que enero tenga historia)."""
    out = []
    for a in (anio - 1, anio):
        p = os.path.join(_dir_cierres(a), HISTORIAL)
        if os.path.exists(p):
            out += json.load(open(p, encoding="utf-8")).get("series") or []
    return out


def _procesar_cierres():
    import glob
    pend = sorted(glob.glob(os.path.join(JOBS, "*" + CIERRE_SUF)))
    if not pend:
        return {"cierres": 0}
    hechos, fallos = [], []
    for ruta_job in pend:
        fn = os.path.basename(ruta_job)
        errs = []
        try:
            job = json.load(open(ruta_job, encoding="utf-8"))
        except Exception as e:
            job, errs = {}, ["json ilegible (%s)" % e]
        if not errs:
            errs = _validar_cierre(job)
        pdf = None
        if not errs:
            try:
                import render_cierre  # necesita matplotlib en ~/.aicos/venv
            except ImportError as e:
                errs.append("no puedo dibujar: %s. Instalar con ~/.aicos/venv/bin/pip install matplotlib" % e)
        if not errs:
            mes = job["mes"]; anio, m = int(mes[:4]), int(mes[5:])
            dcar = _dir_cierres(anio)
            try:
                os.makedirs(os.path.join(dcar, "archiv"), exist_ok=True)
                # 1) historial: upsert del punto del mes
                ph = os.path.join(dcar, HISTORIAL)
                hist = json.load(open(ph, encoding="utf-8")) if os.path.exists(ph) else {"series": []}
                if os.path.exists(ph):
                    shutil.copy2(ph, os.path.join(dcar, "archiv", "%s_%s" % (
                        datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), HISTORIAL)))
                punto = dict(job["serie"]); punto["mes"] = mes
                punto.setdefault("etiqueta", _ETQ[m - 1])
                hist["series"] = [x for x in hist.get("series", []) if x.get("mes") != mes] + [punto]
                hist["series"].sort(key=lambda x: x["mes"])
                tmp = ph + ".tmp"
                json.dump(hist, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                os.replace(tmp, ph)
                # 2) version anterior del PDF de ese mes -> archiv/
                tag = "_IBN_Cierre_Mensual_%s%02d.pdf" % (anio, m)
                for viejo in glob.glob(os.path.join(dcar, "*" + tag)):
                    shutil.move(viejo, os.path.join(dcar, "archiv", os.path.basename(viejo)))
                # 3) render
                pdf = os.path.join(dcar, datetime.date.today().strftime("%Y%m%d") + tag)
                render_cierre.render(job["datos"], pdf, _cargar_series(anio))
                hechos.append(os.path.basename(pdf))
                log("contable_push: cierre %s -> %s" % (mes, pdf))
            except Exception as e:
                errs.append("fallo al generar el cierre (%s)" % e)
        destino = RECHAZOS if errs else APLICADOS
        try:
            os.makedirs(destino, exist_ok=True)
            shutil.move(ruta_job, os.path.join(destino, fn))
            if errs:
                with open(os.path.join(RECHAZOS, fn + ".motivo.txt"), "w") as f:
                    f.write("\n".join(errs))
        except Exception as e:
            log("contable_push: no pude archivar %s (%s)" % (fn, e))
        if errs:
            fallos.append((fn, "; ".join(errs)))
            log("contable_push: cierre RECHAZADO %s — %s" % (fn, "; ".join(errs)))
    try:
        with open(LOG_MD, "a") as f:
            f.write("\n## %s (cierre mensual)\n" % datetime.datetime.now().isoformat(timespec="seconds"))
            for h in hechos: f.write("- PDF generado: %s\n" % h)
            for fn, msg in fallos: f.write("- RECHAZADO %s — %s\n" % (fn, msg))
    except Exception:
        pass
    return {"cierres": len(hechos), "cierres_rechazados": len(fallos)}


def run():
    res_add = {}
    try:
        res_add = _merge_addenda()
    except Exception as e:
        log("contable_push: fallo fusionando addenda del registro (%s)" % e)
        res_add = {"addenda": -1, "error": str(e)[:200]}
    os.makedirs(JOBS, exist_ok=True)
    os.makedirs(APLICADOS, exist_ok=True)
    os.makedirs(RECHAZOS, exist_ok=True)
    try:
        res_cierre = _procesar_cierres()
    except Exception as e:
        log("contable_push: fallo en el cierre mensual (%s)" % e)
        res_cierre = {"cierres": -1, "error": str(e)[:200]}
    # los jobs de cierre ya se movieron; lo que queda son jobs de libros (xlsx)
    pend = sorted(f for f in os.listdir(JOBS) if f.endswith(".json") and not f.endswith(CIERRE_SUF))
    if not pend:
        return {"jobs": 0, "registro": res_add, "cierre": res_cierre}
    try:
        import openpyxl
    except ImportError:
        log("contable_push: falta openpyxl, no toco nada")
        return {"jobs": len(pend), "error": "sin_openpyxl"}

    hechos, fallos = [], []
    for fn in pend:
        ruta_job = os.path.join(JOBS, fn)
        try:
            with open(ruta_job) as f: job = json.load(f)
        except Exception as e:
            fallos.append((fn, "json ilegible (%s)" % e)); continue
        fichero = job.get("fichero")
        ops = job.get("ops") or []
        errs = []
        if fichero not in FICHEROS_PERMITIDOS:
            errs.append("fichero '%s' no permitido (solo %s)" % (fichero, ", ".join(sorted(FICHEROS_PERMITIDOS))))
        elif not ops:
            errs.append("job sin ops")
        elif len(ops) > MAX_OPS:
            errs.append("%d ops: el tope es %d" % (len(ops), MAX_OPS))
        ruta = os.path.join(LIBROS, fichero or "")
        if not errs and not os.path.exists(ruta):
            errs.append("no encuentro %s en %s" % (fichero, LIBROS))
        if not errs:
            bak = None
            try:
                bak = _backup(ruta)
                wb = openpyxl.load_workbook(ruta)
                for i, op in enumerate(ops, 1):
                    e = _aplicar(wb, op)
                    if e: errs.append("op %d (%s): %s" % (i, op.get("op"), e))
                if errs:
                    # TODO O NADA: un libro a medio aplicar es peor que uno sin tocar
                    wb.close()
                else:
                    wb.save(ruta)
                    hechos.append({"fichero": fichero, "ops": len(ops), "backup": os.path.basename(bak)})
                    log("contable_push: %s <- %d op(s) aplicadas (copia en archiv/%s)"
                        % (fichero, len(ops), os.path.basename(bak)))
            except Exception as e:
                errs.append("fallo al escribir (%s)" % e)
                if bak and os.path.exists(bak):
                    try:
                        shutil.copy2(bak, ruta)
                        errs.append("restaurada la copia previa")
                    except Exception: pass
        destino = RECHAZOS if errs else APLICADOS
        try:
            shutil.move(ruta_job, os.path.join(destino, fn))
            if errs:
                with open(os.path.join(RECHAZOS, fn + ".motivo.txt"), "w") as f:
                    f.write("\n".join(errs))
        except Exception as e:
            log("contable_push: no pude archivar %s (%s)" % (fn, e))
        if errs:
            fallos.append((fn, "; ".join(errs)))
            for e in errs: log("contable_push: RECHAZADO %s — %s" % (fn, e))

    ts = datetime.datetime.now()
    try:
        with open(LOG_MD, "a") as f:
            f.write("\n## %s\n" % ts.isoformat(timespec="seconds"))
            for h in hechos:
                f.write("- %s: %d op(s) · copia previa en archiv/%s\n" % (h["fichero"], h["ops"], h["backup"]))
            for fn, m in fallos:
                f.write("- RECHAZADO %s — %s\n" % (fn, m))
    except Exception as e:
        log("contable_push: no pude escribir el log (%s)" % e)
    log("contable_push: %d job(s) aplicados, %d rechazados" % (len(hechos), len(fallos)))
    return {"aplicados": len(hechos), "rechazados": len(fallos), "registro": res_add, "cierre": res_cierre}


if __name__ == "__main__":
    run()
