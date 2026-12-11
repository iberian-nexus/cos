"""Frontera entre empresas (S4 nueva, D3 y D6, 01/12/2026).

1. La empresa la decide el ORIGEN, nunca el modelo: buzón, calendario, notas de Meet
   de una cuenta, ClickUp o una marca de Benjamin (Excel de WhatsApp, confirmación en Hoy).
2. Sin origen que la diga (grabación propia, voz, chat, WhatsApp sin marcar): None,
   y la tarea nace "sin confirmar" y sin tarjeta (regla del 19/11, L85).
3. Antes de crear una tarjeta: control de nombres exclusivos de NEX y WM.
4. Destino compartido con terceros: el filtro de nombres RETIENE. Destino que solo ve
   Benjamin: el filtro AVISA y deja pasar.
"""
import re, unicodedata

ORIGENES_CON_CUENTA = ("correo", "calendario", "gemini", "borrador")
ORIGENES_SIN_EMPRESA = ("grabacion", "voz", "chat", "whatsapp_sin_marcar")


def _n(s):
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()


def empresa_por_origen(origen, cuenta=None, marcada=None, cfg=None):
    """Devuelve 'EPH', 'WM', 'NEX' o None (sin confirmar)."""
    if marcada in ("EPH", "WM", "NEX"):
        return marcada                      # la marcó Benjamin
    if origen == "clickup":
        return "EPH"                        # en ClickUp solo vive EPH
    if origen in ORIGENES_CON_CUENTA and cuenta and cfg:
        return cfg["cuentas"].get(cuenta)
    return None


def nombres_ajenos(texto, empresa, cfg):
    """Nombres exclusivos de OTRA empresa que aparecen en el texto."""
    t = _n(texto)
    # 11/12/2026: palabra completa. Con 'in', "Mila" saltaba en "familia" o "similar".
    return [n for ws, lista in cfg["exclusivos"].items() if ws != empresa
            for n in lista if re.search(r"(?<![a-z0-9])" + re.escape(_n(n)) + r"(?![a-z0-9])", t)]


def puede_crear_tarjeta(tarea, cfg):
    """(True, motivo) solo si la tarea es EPH por origen y no nombra a NEX ni a WM."""
    ws = tarea.get("ws")
    if tarea.get("ws_sin_confirmar") or ws is None:
        return False, "empresa sin confirmar: espera la confirmación de Benjamin en Hoy"
    if ws != "EPH":
        return False, "en ClickUp solo entra EPH (es %s)" % ws
    texto = " ".join(str(tarea.get(k) or "") for k in ("titulo", "siguiente_accion", "nota", "nota_cos"))
    ajenos = nombres_ajenos(texto, "EPH", cfg)
    if ajenos:
        return False, "nombra a otra empresa: %s" % ", ".join(ajenos)
    return True, "EPH por origen y sin nombres de otra empresa"


def decision_entrega(texto, empresa, destino, cfg):
    """'pasa', 'avisa' o 'retiene' para una entrega de documento."""
    ajenos = nombres_ajenos(texto, empresa, cfg)
    if not ajenos:
        return "pasa", []
    return ("retiene" if destino in cfg["destinos_compartidos"] else "avisa"), ajenos
