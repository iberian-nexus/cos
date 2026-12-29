#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""llm.py — el unico sitio del rail que pide un juicio a un modelo.

02/12/2026 (rediseño, D7, paso 1). Hasta hoy este modulo llamaba a la API de
Anthropic con la clave antigua de ~/.aicos/anthropic_key, que ya no existe
(02/10/2026: el juicio paso al Scan). Ahora pasa por el juez del programa nuevo
(~/cos, cos.juez): `claude -p` con el credito mensual de API del plan Max, la
clave de ~/.aicos/clave_credito_api solo para ese proceso, cada llamada
apuntada en la base (tabla llm_uso) y el tope de 80 $ al mes con su escalera.
Version anterior: _archiv/llm_261202_ANTES.py.

LA INTERFAZ NO CAMBIA (mail_triage y clickup_ingress no notan la diferencia):
  disponible()            -> hay juez y no esta cortado por tope
  presupuesto_restante()  -> llamadas que quedan hoy
  preguntar_json(...)     -> (dato, None) o (None, motivo). Nunca lanza.

ESCALERA (cos.json -> juez.escalera, gasto del mes contra tope_mes_usd):
  aviso (50 %)            -> sigue igual; el aviso lo da `cos estado`
  filtro_estricto (60 %)  -> el tope de llamadas al dia baja a TOPE_DIA_ESTRICTO
  haiku (75 %)            -> ademas, clasificar (ClickUp) va con modelo_clasificar
  programado (100 %, o un error de credito)
                          -> no se llama: disponible() es False y el juicio
                             vuelve al Scan (juez = "scan" en config.json)
COSTE: se paga por juicio, no por pasada. Un correo o una tarjeta se juzga una
vez (quien llama sella el resultado). Un juicio que falla dos veces con el
mismo dossier no se reintenta en 24 h (FALLOS): una pasada cada 10 minutos no
puede convertir un dossier roto en un gasto continuo.
"""
import datetime
import hashlib
import json
import os
import sys

COS = os.path.expanduser("~/cos")
LOCAL = os.path.expanduser("~/.aicos")
USO = os.path.join(LOCAL, "llm_uso.json")
FALLOS = os.path.join(LOCAL, "llm_fallos.json")
# Compatibilidad: clickup_ingress todavia escribe MODELO desde config.json.
# Ya no manda: el modelo sale de cos.json (juez.modelo / juez.modelo_clasificar).
MODELO = os.environ.get("AICOS_LLM_MODELO", "")
TOPE_DIA = int(os.environ.get("AICOS_LLM_TOPE_DIA", "200"))
TOPE_DIA_ESTRICTO = int(os.environ.get("AICOS_LLM_TOPE_DIA_ESTRICTO", "70"))  # 29/12/2026 (Benjamin): 40 -> 70; el tope de 80 $/mes no cambia
MAX_FALLOS = 2


# ------------------------------------------------------------ enlace con ~/cos
def _modulos():
    """(config, db, juez) del programa nuevo, o None."""
    if not os.path.isdir(COS):
        return None
    if COS not in sys.path:
        sys.path.insert(0, COS)
    try:
        from cos import config as cc, db, juez
        return cc, db, juez
    except Exception:
        return None


def _abrir():
    """(cfg, con, juez) o lanza. `con` hay que cerrarlo. Las pruebas lo sustituyen."""
    m = _modulos()
    if m is None:
        raise RuntimeError("no puedo cargar el programa de ~/cos")
    cc, db, juez = m
    cfg = cc.cargar()
    return cfg, db.conectar(), juez


def _nivel(cfg, con, juez):
    try:
        return juez.estado(con, cfg).get("nivel")
    except Exception:
        return None


# ------------------------------------------------------------ contadores locales
def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _guardar(ruta, d):
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, ruta)
    except Exception:
        pass


def _uso_hoy():
    hoy = datetime.date.today().isoformat()
    d = _leer(USO)
    if d.get("dia") != hoy:
        d = {"dia": hoy, "llamadas": 0, "coste_usd": 0.0}
    return d


def _huella(sistema, usuario):
    return hashlib.sha1((sistema + "\x00" + usuario).encode("utf-8")).hexdigest()[:16]


def _fallos_vivos():
    lim = (datetime.datetime.now() - datetime.timedelta(hours=24)).isoformat(timespec="seconds")
    d = _leer(FALLOS)
    return {k: v for k, v in d.items() if isinstance(v, dict) and v.get("ultimo", "") >= lim}


def _apuntar_fallo(h, motivo):
    d = _fallos_vivos()
    e = d.get(h) or {"veces": 0}
    e["veces"] = int(e.get("veces", 0)) + 1
    e["ultimo"] = datetime.datetime.now().isoformat(timespec="seconds")
    e["motivo"] = str(motivo)[:200]
    d[h] = e
    _guardar(FALLOS, d)


def _tope_para(nivel):
    return TOPE_DIA_ESTRICTO if nivel in ("filtro_estricto", "haiku") else TOPE_DIA


# ------------------------------------------------------------ interfaz
def disponible():
    """Hay juez: ~/cos carga, existe `claude`, la clave esta (si auth=credito_api)
    y el mes no esta cortado por tope o por error de credito."""
    try:
        cfg, con, juez = _abrir()
    except Exception:
        return False
    try:
        if not juez.localizar():
            return False
        if cfg["juez"].get("auth") == "credito_api" and not os.path.exists(juez.CLAVE_CREDITO):
            return False
        return _nivel(cfg, con, juez) != "programado"
    finally:
        con.close()


def presupuesto_restante():
    try:
        cfg, con, juez = _abrir()
    except Exception:
        return 0
    try:
        nivel = _nivel(cfg, con, juez)
    finally:
        con.close()
    if nivel == "programado":
        return 0
    return max(0, _tope_para(nivel) - _uso_hoy().get("llamadas", 0))


def _extraer_json(txt):
    txt = (txt or "").strip()
    if txt.startswith("```"):
        txt = txt.split("\n", 1)[-1]
        if txt.rstrip().endswith("```"):
            txt = txt.rstrip()[:-3]
    i, j = txt.find("{"), txt.rfind("}")
    if i < 0 or j < i:
        return None, "el modelo no devolvio JSON: %s" % txt[:160]
    try:
        return json.loads(txt[i:j + 1]), None
    except Exception as e:
        return None, "JSON ilegible del modelo (%s): %s" % (e, txt[i:j + 1][:160])


def preguntar_json(sistema, usuario, max_tokens=700, esquema_pista=None,
                   proposito="rail", clasificar=False):
    """Una pregunta, una respuesta JSON. Devuelve (dato, None) o (None, motivo).

    max_tokens se acepta por compatibilidad: `claude -p` no tiene ese limite.
    clasificar=True: juicio corto de clasificacion (ClickUp); desde el escalon
    'haiku' va con juez.modelo_clasificar. Nunca lanza.
    """
    h = _huella(sistema, usuario)
    previo = _fallos_vivos().get(h)
    if previo and int(previo.get("veces", 0)) >= MAX_FALLOS:
        return None, "fallo %d veces con este mismo dossier en 24 h; no se reintenta (%s)" % (
            previo["veces"], previo.get("motivo", ""))
    try:
        cfg, con, juez = _abrir()
    except Exception as e:
        return None, "juez no disponible (%s)" % e
    try:
        nivel = _nivel(cfg, con, juez)
        if nivel == "programado":
            return None, "tope mensual del juez alcanzado: vuelve al Scan"
        uso = _uso_hoy()
        if uso.get("llamadas", 0) >= _tope_para(nivel):
            return None, "tope diario de llamadas alcanzado (%d, nivel %s)" % (_tope_para(nivel), nivel)
        prompt = usuario
        if esquema_pista:
            prompt += "\n\nResponde SOLO con un objeto JSON con esta forma:\n" + esquema_pista
        j = cfg["juez"]
        modelo = j.get("modelo_clasificar") if (clasificar and nivel == "haiku") else None
        r = juez.llamar(prompt, proposito, cfg, con=con, modelo=modelo or j.get("modelo"),
                        perfil="minimo", sistema=sistema)
    except Exception as e:
        _apuntar_fallo(h, e)
        return None, "el juez fallo (%s)" % e
    finally:
        try:
            con.close()
        except Exception:
            pass
    if r.get("tipo_error") == "tope":
        return None, "el juez se corta por tope o credito (%s)" % (r.get("error") or "")[:160]
    uso["llamadas"] = uso.get("llamadas", 0) + 1
    uso["coste_usd"] = round(float(uso.get("coste_usd", 0.0)) + float(r.get("coste_usd") or 0.0), 4)
    _guardar(USO, uso)
    if not r.get("ok"):
        _apuntar_fallo(h, r.get("error"))
        return None, "el juez no respondio (%s: %s)" % (r.get("tipo_error"), (r.get("error") or "")[:160])
    dato, motivo = _extraer_json(r.get("texto"))
    if dato is None:
        _apuntar_fallo(h, motivo)
    return dato, motivo


if __name__ == "__main__":
    print(json.dumps({"disponible": disponible(), "restante_hoy": presupuesto_restante(),
                      "uso_hoy": _uso_hoy()}, ensure_ascii=False, indent=1))
