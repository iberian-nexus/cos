#!/usr/bin/env python3
"""AI-CoS — Registro y limpieza de los borradores que deja el propio CoS (13/11/2026).

Decision de Benjamin (13/11/2026, excepcion a S3): el Medico revisa cada noche
los borradores abiertos de EPH, WM y NEX que creo el CoS y que Benjamin NO ha
tocado, y decide borrar / reescribir / dejar. "No tocado" se prueba con una
huella (sha256) del borrador tomada al crearlo y comparada justo antes de
borrar o reescribir. Si no coincide, o no hay huella, no se toca.

Piezas:
- registrar(svc, cuenta, res, origen, task_id): lo llaman deep_dive._draft y
  mail_triage tras drafts().create. Relee el borrador de Gmail y guarda su
  huella en 00_Global/borradores_cos.json (escritor unico: este modulo).
- run(): etapa "borradores" del pipeline (cada 2 h). Por cada borrador abierto
  del registro: existe, intacto (huella igual) y que ha pasado en su hilo
  despues de crearlo. Escribe 00_Global/borradores_cos_estado.json, que es lo
  que lee el Medico (no tiene tokens de Gmail ni ve WM/NEX).
- job {"type":"borrar_borrador","account":"eph|wm|nex","draft_id","hash",
       "motivo","evidencia"}: lo procesa deep_dive. Solo borra si el borrador
  esta en el registro y la huella actual == hash. Antes de borrar guarda el
  texto entero en 9_Archivo/00_Global_archiv/borradores_cos_retirados.jsonl.
- job draft con "reemplaza": {"draft_id","hash"}: reescritura. deep_dive
  comprueba la huella ANTES de crear el nuevo; si no coincide no crea nada.
  Si coincide, crea el nuevo (con su huella) y retira el viejo igual que arriba.
- 29/12/2026 (Benjamin): una vez al dia run() retira solo los borradores del CoS intactos cuyo
  hilo Benjamin ya contesto DESPUES de crearse el borrador. Misma via que el job: comprueba la
  huella justo antes y guarda el texto entero en borradores_cos_retirados.jsonl.
La huella cubre asunto, destinatarios (to/cc) y texto: cambiar cualquiera de
las tres cuenta como "tocado". Nunca envia nada (S1)."""
import datetime, hashlib, json, os, re, time

from config import AICOS_ROOT, log

G = os.path.join(AICOS_ROOT, "00_Global")
REGISTRO = os.path.join(G, "borradores_cos.json")
ESTADO = os.path.join(G, "borradores_cos_estado.json")
RETIRADOS = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global_archiv", "borradores_cos_retirados.jsonl")  # D9
CADA_HORAS = 2          # la etapa run() solo trabaja cada 2 h
MAX_POR_PASADA = 250
DIAS_OLVIDO = 30        # desaparecidos/retirados salen del registro a los 30 dias
_FALTA = re.compile(r"\[FALTA[^\]]*\]", re.I)

# 27/11/2026 (sesion con Benjamin): la etapa daba 403 "Quota exceeded" en TODOS
# los borradores NEX en cada pasada, mientras EPH y WM pasaban. Es el tope POR
# MINUTO de Gmail [Probable: el texto llegaba cortado]: la etapa mail lee el buzon NEX justo antes y lo agota. La
# creacion de borradores no estaba afectada, solo esta comprobacion. Cura en el
# modulo comun gmail_cuota.py: pausas y reintentos. Si una cuenta sigue en cuota
# tras el reintento, se salta el resto de esa cuenta en esta pasada (no se
# insiste) y el error sale completo, no cortado a 160 caracteres.
from gmail_cuota import ejecutar as _exec, es_cuota as _es_cuota


def _motivo(e):
    resp = getattr(e, "resp", None)
    if resp is not None and hasattr(e, "reason"):
        return "HTTP %s: %s" % (getattr(resp, "status", "?"), str(e.reason)[:300])
    return str(e)[:400]


def _ahora():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _leer(path, defecto):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return defecto


def _escribir(path, datos):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _reg():
    r = _leer(REGISTRO, None) or {}
    r.setdefault("version", 1)
    r.setdefault("borradores", {})
    return r


def _norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _addrs(s):
    return ",".join(sorted(x.strip().lower() for x in re.findall(r"[\w.+'-]+@[\w.-]+", s or "")))


def leer_borrador(svc, draft_id):
    """Borrador tal como esta HOY en Gmail -> dict con huella, o None si ya no
    existe (enviado o borrado por Benjamin)."""
    from mail_digest import _header, _cuerpo
    try:
        d = _exec(svc.users().drafts().get(userId="me", id=draft_id, format="full"))
    except Exception as e:
        if "404" in str(e) or "not found" in str(e).lower():
            return None
        raise
    msg = d.get("message") or {}
    pl = msg.get("payload") or {}
    hh = pl.get("headers") or []
    asunto = _header(hh, "Subject") or ""
    to, cc = _header(hh, "To") or "", _header(hh, "Cc") or ""
    texto, _ = _cuerpo(pl)
    base = "\n".join([_norm(asunto), _addrs(to), _addrs(cc), _norm(texto)])
    return {"draft_id": draft_id, "message_id": msg.get("id"), "thread_id": msg.get("threadId"),
            "hash": hashlib.sha256(base.encode("utf-8")).hexdigest(),
            "asunto": asunto, "para": to, "cc": cc, "texto": texto}


def registrar(svc, cuenta, res, origen, task_id=None):
    """Tras drafts().create. Nunca rompe la creacion: si falla, se loguea y el
    borrador queda sin huella (y por tanto el Medico no lo tocara nunca)."""
    try:
        did = (res or {}).get("id")
        if not did:
            return None
        b = leer_borrador(svc, did)
        if not b:
            return None
        r = _reg()
        r["borradores"][did] = {
            "draft_id": did, "cuenta": cuenta, "thread_id": b["thread_id"],
            "message_id": b["message_id"], "hash": b["hash"], "asunto": b["asunto"],
            "para": b["para"], "creado": _ahora(), "origen": origen,
            "task_id": task_id, "faltas": len(_FALTA.findall(b["texto"])), "estado": "abierto"}
        _escribir(REGISTRO, r)
        return b["hash"]
    except Exception as e:
        log("borradores_cos: no pude registrar %s/%s (%s)" % (cuenta, (res or {}).get("id"), e))
        return None


def _retirar(svc, cuenta, b_actual, entrada, motivo, evidencia, sustituto=None):
    """Guarda el texto entero y borra el borrador de Gmail. Solo se llama con la
    huella ya comprobada."""
    os.makedirs(os.path.dirname(RETIRADOS), exist_ok=True)
    with open(RETIRADOS, "a") as f:
        f.write(json.dumps({"fecha": _ahora(), "cuenta": cuenta, "draft_id": b_actual["draft_id"],
                            "thread_id": b_actual["thread_id"], "asunto": b_actual["asunto"],
                            "para": b_actual["para"], "cc": b_actual["cc"], "texto": b_actual["texto"],
                            "creado": entrada.get("creado"), "origen": entrada.get("origen"),
                            "motivo": motivo, "evidencia": evidencia, "sustituido_por": sustituto},
                           ensure_ascii=False) + "\n")
    svc.users().drafts().delete(userId="me", id=b_actual["draft_id"]).execute()
    r = _reg()
    e = r["borradores"].get(b_actual["draft_id"])
    if e:
        e.update(estado="retirado", retirado=_ahora(), motivo=motivo, sustituido_por=sustituto)
        _escribir(REGISTRO, r)


def comprobar(svc, cuenta, draft_id, hash_esperado):
    """(ok, motivo, borrador_actual, entrada). ok solo si el borrador es del CoS
    (esta en el registro, misma cuenta), existe y su huella == hash_esperado ==
    huella guardada al crearlo."""
    r = _reg()
    e = r["borradores"].get(draft_id)
    if not e or e.get("cuenta") != cuenta:
        return False, "no es un borrador registrado del CoS en %s" % cuenta, None, e
    if e.get("estado") != "abierto":
        return False, "ya %s" % e.get("estado"), None, e
    b = leer_borrador(svc, draft_id)
    if not b:
        e.update(estado="desaparecido", desaparecido=_ahora())
        _escribir(REGISTRO, r)
        return False, "ya no existe en Gmail (enviado o borrado por Benjamin)", None, e
    if b["hash"] != e.get("hash"):
        e.update(intacto=False, tocado_visto=_ahora())
        _escribir(REGISTRO, r)
        return False, "huella distinta: Benjamin lo ha tocado, no se toca", b, e
    if not hash_esperado or hash_esperado != b["hash"]:
        return False, "el job no trae la huella vigente (copiala de borradores_cos_estado.json)", b, e
    return True, "intacto", b, e


def job_borrar(svc, job):
    cuenta = job["account"]
    ok, motivo, b, e = comprobar(svc, cuenta, job.get("draft_id"), job.get("hash"))
    if not ok:
        return "borrar_borrador NO: %s (%s)" % (motivo, job.get("draft_id"))
    _retirar(svc, cuenta, b, e, job.get("motivo") or "", job.get("evidencia") or "")
    return "borrar_borrador OK: %s %s «%s» (%s)" % (cuenta, b["draft_id"], b["asunto"][:60],
                                                    (job.get("motivo") or "")[:80])


def _hilo(svc, thread_id, desde_iso, mi):
    """Que ha pasado en el hilo despues de crear el borrador (sin borradores)."""
    from mail_digest import _header
    out = {"mensajes_despues": 0, "enviados_benjamin_despues": 0, "ultimo_de": "", "ultima_fecha": ""}
    if not thread_id:
        return out
    try:
        desde = datetime.datetime.fromisoformat(desde_iso)
    except Exception:
        return out
    th = _exec(svc.users().threads().get(userId="me", id=thread_id, format="metadata",
                                         metadataHeaders=["From", "Date"]))
    for m in th.get("messages") or []:
        if "DRAFT" in (m.get("labelIds") or []):
            continue
        cuando = datetime.datetime.fromtimestamp(int(m.get("internalDate", 0)) / 1000)
        if cuando <= desde:
            continue
        de = _header(m.get("payload", {}).get("headers", []), "From") or ""
        out["mensajes_despues"] += 1
        if mi.lower() in de.lower():
            out["enviados_benjamin_despues"] += 1
        out["ultimo_de"], out["ultima_fecha"] = de, cuando.isoformat(timespec="seconds")
    return out



# 29/12/2026 (L91, Benjamin): un borrador que ofrece huecos de agenda caduca con ellos.
# Hueco = dia/mes seguido en la misma linea de una hora H:MM. Una fecha anterior a la
# creacion del borrador es una referencia (un acta, un correo), no un hueco.
_MESES = {m: i for i, ms in enumerate((
    ("enero", "january", "januar"), ("febrero", "february", "februar"), ("marzo", "march", "märz"),
    ("abril", "april"), ("mayo", "may", "mai"), ("junio", "june", "juni"), ("julio", "july", "juli"),
    ("agosto", "august"), ("septiembre", "september"), ("octubre", "october", "oktober"),
    ("noviembre", "november"), ("diciembre", "december", "dezember")), 1) for m in ms}
_FECHA = re.compile(r"(?<![\d/.,])(\d{1,2})(?:/(\d{1,2})(?:/\d{2,4})?|\.(\d{1,2})\.(?:\d{4})?|\.? (?:de |of )?(%s)\b)(?!\d)"
                    r"|\b(%s) (\d{1,2})\b(?!:)" % ("|".join(_MESES), "|".join(_MESES)), re.I)
_HORA = re.compile(r"(?<![\d:])([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d|[:.]\d| ?[€%])")


def huecos_propuestos(texto, creado):
    """Lista de (texto 'DD/MM HH:MM', fin del hueco) que ofrece el cuerpo del borrador."""
    try:
        creado = datetime.datetime.fromisoformat(str(creado))
    except ValueError:
        return []
    cuerpo = re.split(r"─{5,}", texto or "")[-1]   # fuera el bloque de aviso del CoS
    out = []
    for linea in cuerpo.split("\n"):
        ms = list(_FECHA.finditer(linea))
        for i, m in enumerate(ms):
            tramo = linea[m.end():ms[i + 1].start() if i + 1 < len(ms) else len(linea)][:60]
            horas = [(int(h), int(mi)) for h, mi in _HORA.findall(tramo)][:2]
            if not horas:
                continue
            dia = int(m.group(1) or m.group(6))
            mes = int(m.group(2) or m.group(3) or 0) or _MESES[(m.group(4) or m.group(5)).lower()]
            anio = creado.year + (1 if creado.month >= 11 and mes <= 2 else 0)
            try:
                fin = datetime.datetime(anio, mes, dia, *max(horas))
            except ValueError:
                continue
            if fin >= creado:
                out.append(("%02d/%02d %02d:%02d" % (dia, mes, fin.hour, fin.minute), fin))
    return out


def caducados(ahora=None):
    """Borradores abiertos con algun hueco ya pasado; primero los que no tienen ninguno vivo."""
    ahora = ahora or datetime.datetime.now()
    filas = []
    for b in (_leer(ESTADO, {}) or {}).get("abiertos") or []:
        hs = huecos_propuestos(b.get("texto"), b.get("creado"))
        pas = [h for h in hs if h[1] < ahora]
        if pas:
            filas.append({"cuenta": b.get("cuenta"), "thread_id": b.get("thread_id"), "asunto": b.get("asunto"),
                          "para": b.get("para"), "creado": b.get("creado"),
                          "ultimo": max(h[1] for h in hs), "pasados": len(pas), "vivos": len(hs) - len(pas)})
    filas.sort(key=lambda f: (f["vivos"] > 0, f["ultimo"]))
    return filas


def retirar_contestados(abiertos, svcs):
    """Retira los intactos cuyo hilo ya tiene un envio de Benjamin posterior al borrador.
    Devuelve (ids retirados, errores). Un fallo en uno no para el resto."""
    fuera, errores = [], []
    for f in abiertos:
        h = f.get("hilo") or {}
        svc = svcs.get(f.get("cuenta"))
        if not f.get("intacto") or not h.get("enviados_benjamin_despues") or svc is None:
            continue
        try:
            ok, motivo, b, e = comprobar(svc, f["cuenta"], f["draft_id"], f.get("hash"))
            if not ok:
                continue
            _retirar(svc, f["cuenta"], b, e, "Benjamin contestó en el mismo hilo después del borrador",
                     "limpieza diaria: %s envío(s) suyos después del %s" % (
                         h["enviados_benjamin_despues"], str(f.get("creado"))[:16]))
            fuera.append(f["draft_id"])
        except Exception as ex:
            errores.append("retirar %s %s: %s" % (f.get("cuenta"), f.get("draft_id"), _motivo(ex)))
    return fuera, errores


def run():
    from config import load_config
    from mail_digest import get_service, token_listo
    est = _leer(ESTADO, {}) or {}
    try:
        ult = datetime.datetime.fromisoformat(est.get("generado", ""))
        if (datetime.datetime.now() - ult).total_seconds() < CADA_HORAS * 3600:
            return {"ok": True, "saltado": "ultima pasada %s" % est.get("generado")}
    except Exception:
        pass
    cfg = load_config()
    r = _reg()
    hoy = datetime.datetime.now()
    # olvido: lo cerrado hace mas de 30 dias sale del registro
    for did, e in list(r["borradores"].items()):
        cerrado = e.get("retirado") or e.get("desaparecido")
        if e.get("estado") != "abierto" and cerrado:
            try:
                if (hoy - datetime.datetime.fromisoformat(cerrado)).days > DIAS_OLVIDO:
                    r["borradores"].pop(did)
            except Exception:
                pass
    abiertos, errores, svcs, n = [], [], {}, 0
    en_cuota = set()   # cuentas que siguen en cuota tras el reintento
    for did, e in sorted(r["borradores"].items(), key=lambda kv: kv[1].get("creado", "")):
        if e.get("estado") != "abierto":
            continue
        if n >= MAX_POR_PASADA:
            break
        cuenta = e.get("cuenta")
        if cuenta in en_cuota:
            continue
        acct = cfg.get("mail_accounts", {}).get(cuenta)
        if not acct or not token_listo(cuenta):
            errores.append("%s: cuenta sin token" % cuenta)
            continue
        try:
            svc = svcs.get(cuenta) or get_service(cuenta, acct["email"])
            svcs[cuenta] = svc
            b = leer_borrador(svc, did)
            n += 1
            if not b:
                e.update(estado="desaparecido", desaparecido=_ahora())
                continue
            intacto = b["hash"] == e.get("hash")
            e["intacto"] = intacto
            fila = {k: e.get(k) for k in ("draft_id", "cuenta", "thread_id", "asunto", "para",
                                          "creado", "origen", "task_id")}
            fila.update(intacto=intacto, hash=b["hash"] if intacto else None,
                        faltas=len(_FALTA.findall(b["texto"])),
                        texto=b["texto"][:3000], texto_truncado=len(b["texto"]) > 3000,
                        hilo=_hilo(svc, b["thread_id"], e.get("creado", ""), acct["email"]))
            abiertos.append(fila)
        except Exception as ex:
            errores.append("%s %s: %s" % (cuenta, did, _motivo(ex)))
            if _es_cuota(ex):
                en_cuota.add(cuenta)
    _escribir(REGISTRO, r)
    # limpieza diaria (29/12/2026): despues de guardar el registro, porque _retirar lo relee
    hoy_iso, retirados = datetime.date.today().isoformat(), []
    limpieza = est.get("limpieza") or {}
    if limpieza.get("dia") != hoy_iso:
        retirados, err = retirar_contestados(abiertos, svcs)
        errores += err
        abiertos = [a for a in abiertos if a["draft_id"] not in retirados]
        limpieza = {"dia": hoy_iso, "retirados": len(retirados)}
    _escribir(ESTADO, {"limpieza": limpieza, "generado": _ahora(), "nota": "Lo escribe borradores_cos.py (etapa borradores). "
                       "Solo los borradores del CoS con huella. hash=null -> tocado por Benjamin: no se toca.",
                       "abiertos": abiertos, "errores": errores})
    return {"ok": not errores, "abiertos": len(abiertos),
            "intactos": sum(1 for a in abiertos if a["intacto"]),
            "retirados_hoy": limpieza.get("retirados", 0),
            "error": ("; ".join(errores[:4]) if errores else None)}


if __name__ == "__main__":
    print(run())
