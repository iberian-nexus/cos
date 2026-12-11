"""Configuración del programa (fase 1). Una sola puerta: `cargar()`.

Orden, de menos a más prioridad:
  1. POR_DEFECTO (este fichero): el programa arranca aunque falte todo lo demás.
  2. config/cos.json (en git): lo que vale para el sistema.
  3. ~/.aicos/cos.local.json (fuera de git y de Drive): lo que solo vale en este Mac.
Los secretos no pasan por aquí: viven en ~/.aicos y los lee quien los usa.
`validar()` devuelve la lista de errores en castellano. Una configuración con errores
no se usa: `cargar()` lanza ErrorDeConfiguracion con todos a la vez.
Compatible con Python 3.9.
"""
import copy
import json
import os
import re

from cos import rutas

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHERO = os.path.join(REPO, "config", "cos.json")
FICHERO_LOCAL = os.path.join(rutas.LOCAL, "cos.local.json")
FICHERO_FRONTERA = os.path.join(REPO, "config", "frontera.json")

WS = ("EPH", "WM", "NEX", "COS", "TRD", "PERSONAL")
ESTADOS = ("inbox", "next", "in_progress", "waiting", "review", "later", "postponed",
           "done", "cancelled")
ESTADOS_ABIERTOS = ("inbox", "next", "in_progress", "waiting", "review", "later", "postponed")
PRIORIDADES = ("Critical", "High", "Normal", "Low")
NIVELES = ("aviso", "filtro_estricto", "haiku", "programado")
AUTH = ("plan", "credito_api")

POR_DEFECTO = {
    "juez": {
        "auth": "credito_api",          # D7: crédito mensual de API, nunca los límites del plan
        "modelo": "sonnet",
        "modelo_clasificar": "haiku",
        "tope_mes_usd": 80,
        "escalera": [
            {"desde": 0.5, "nivel": "aviso"},
            {"desde": 0.6, "nivel": "filtro_estricto"},
            {"desde": 0.75, "nivel": "haiku"},
            {"desde": 1.0, "nivel": "programado"},
        ],
        "reserva_diaria": "13:00",
        "timeout_s": 180,
    },
    "base": {"copia_carpeta": "maquina", "copias_a_conservar": 14},
    "whatsapp": {
        "lista_blanca": os.path.join("2_Ajustes", "WhatsApp_Chats.xlsx"),   # D9 (11/12/2026)
        "ws_validos": ["EPH", "WM", "NEX"],
        "contexto_previo": 20,
        "equivalencias": {},
    },
    # Archivo de correo (02/12/2026): las tres cuentas, un año, en ~/.aicos/correo.sqlite.
    "correo": {
        "dias": 365,
        "excluir": "-in:spam -in:trash -in:draft -category:promotions -category:social",
        "lote_dia": 100,          # correos bajados por cuenta en cada pasada completa
        "lote_noche": 400,        # idem entre noche_desde y noche_hasta
        "noche_desde": "00:00",
        "noche_hasta": "07:00",
        "paginas_por_pasada": 20, # listado inicial: páginas de 500 ids por cuenta y pasada
        "pausa_s": 0.2,           # entre descargas: el tope de Gmail es por minuto (L86)
        "max_cuerpo": 20000,
    },
}


class ErrorDeConfiguracion(Exception):
    pass


def _fundir(base, encima):
    """Funde dicts por clave. Listas y valores sueltos se sustituyen enteros."""
    for k, v in encima.items():
        if k.startswith("_"):
            continue                      # "_nota" y similares son comentarios
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _fundir(base[k], v)
        else:
            base[k] = copy.deepcopy(v)
    return base


def _leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict):
        raise ErrorDeConfiguracion("%s no es un objeto JSON" % ruta)
    return d


def validar(cfg):
    """Lista de errores. Vacía = configuración válida."""
    e = []
    j = cfg.get("juez") or {}
    if j.get("auth") not in AUTH:
        e.append("juez.auth tiene que ser 'plan' o 'credito_api' (es %r)" % j.get("auth"))
    for k in ("modelo", "modelo_clasificar"):
        if not isinstance(j.get(k), str) or not j.get(k):
            e.append("juez.%s falta" % k)
    tope = j.get("tope_mes_usd")
    if not isinstance(tope, (int, float)) or isinstance(tope, bool) or tope <= 0:
        e.append("juez.tope_mes_usd tiene que ser un número mayor que 0")
    esc = j.get("escalera")
    if not isinstance(esc, list) or not esc:
        e.append("juez.escalera falta")
    else:
        previo = 0
        for p in esc:
            if (not isinstance(p, dict) or p.get("nivel") not in NIVELES
                    or not isinstance(p.get("desde"), (int, float))):
                e.append("juez.escalera: peldaño mal formado %r" % (p,))
                continue
            if p["desde"] <= previo:
                e.append("juez.escalera: los peldaños tienen que subir (%s)" % p["desde"])
            previo = p["desde"]
        if not e and esc[-1]["nivel"] != "programado":
            e.append("juez.escalera: el último peldaño tiene que ser 'programado' (D7)")
    if not re.fullmatch(r"[0-2]\d:[0-5]\d", str(j.get("reserva_diaria") or "")):
        e.append("juez.reserva_diaria tiene que ser HH:MM")
    if not isinstance(j.get("timeout_s"), int) or j.get("timeout_s", 0) <= 0:
        e.append("juez.timeout_s tiene que ser un entero mayor que 0")
    b = cfg.get("base") or {}
    if b.get("copia_carpeta") not in rutas.CARPETAS:
        e.append("base.copia_carpeta tiene que ser una carpeta de rutas.CARPETAS")
    if not isinstance(b.get("copias_a_conservar"), int) or b.get("copias_a_conservar", 0) < 1:
        e.append("base.copias_a_conservar tiene que ser un entero de 1 o más")
    w = cfg.get("whatsapp") or {}
    if not set(w.get("ws_validos") or []) <= {"EPH", "WM", "NEX"} or not w.get("ws_validos"):
        e.append("whatsapp.ws_validos solo admite EPH, WM y NEX")
    eq = w.get("equivalencias")
    if not isinstance(eq, dict) or any(not isinstance(v, list) for v in eq.values()):
        e.append("whatsapp.equivalencias tiene que ser {jid: [jid, ...]}")
    c = cfg.get("correo") or {}
    for k in ("dias", "lote_dia", "lote_noche", "paginas_por_pasada", "max_cuerpo"):
        if not isinstance(c.get(k), int) or isinstance(c.get(k), bool) or c.get(k) < 1:
            e.append("correo.%s tiene que ser un entero de 1 o más" % k)
    return e


def cargar(fichero=None, local=None):
    """Configuración fundida y validada. `fichero` y `local` solo los cambian los tests."""
    cfg = copy.deepcopy(POR_DEFECTO)
    fichero = FICHERO if fichero is None else fichero
    local = FICHERO_LOCAL if local is None else local
    for ruta in (fichero, local):
        if ruta and os.path.exists(ruta):
            try:
                _fundir(cfg, _leer(ruta))
            except ValueError as ex:
                raise ErrorDeConfiguracion("%s no es JSON válido: %s" % (ruta, ex))
    errores = validar(cfg)
    if errores:
        raise ErrorDeConfiguracion("Configuración no válida:\n- " + "\n- ".join(errores))
    return cfg


def frontera(fichero=None):
    """Cuentas y nombres exclusivos por empresa (D3, D6). Lo edita Benjamin."""
    d = _leer(FICHERO_FRONTERA if fichero is None else fichero)
    for k in ("cuentas", "exclusivos", "destinos_compartidos"):
        if k not in d:
            raise ErrorDeConfiguracion("frontera.json: falta '%s'" % k)
    return d
