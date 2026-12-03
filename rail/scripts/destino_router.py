#!/usr/bin/env python3
"""AI-CoS — Router determinista de destino de entregables (21/08/2026).

PROBLEMA QUE RESUELVE (medido el 21/08): de 15 jobs de build recientes, 3 traían
destino="raiz", 10 traían destino=None y solo 1 una clave real; de 12 sidecars de la
cola, 9 traían "raiz". Resultado: casi todo el material aterrizaba en el PRIMER NIVEL
del Drive del cliente. Además `destino=None` en un job de build resolvía a la raíz EN
SILENCIO (deliver_path(ws, None) == root), sin quedar constancia de que nadie eligió.

PRINCIPIO: un documento MAL archivado es peor que uno sin archivar — en el Inbox se ve
y se archiva; en la subcarpeta equivocada se pierde. Por eso el router es CONSERVADOR:
solo enruta con señales inequívocas y, ante la duda, manda al Inbox. Nunca a la raíz.

CONTRATO:
 · destino = clave válida de deliver_map  -> se respeta SIEMPRE (lo explícito manda).
 · destino = "raiz" | None | ""            -> se intenta inferir del nombre del fichero;
                                              si no hay match claro -> "inbox".
 · destino = clave inventada               -> NO lo toca este router: sigue yendo a
                                              error/ (S7). Un contrato roto debe verse.
 · "raiz" deja de significar "primer nivel". Para eso ahora hay que pedirlo explícito
   con la clave "root_forzado" (no mapeada a propósito: no debería hacer falta).
"""
import os, re

INBOX = "inbox"

# Reglas ORDENADAS: primera que casa, gana. Deliberadamente estrictas — si dudas, Inbox.
REGLAS = {
    "eph": [
        (r"\b(deck|one[\-_ ]?pager|pitch)\b", "decks"),
        (r"\b(nda|mou|loi|contrato|acuerdo[\-_ ]?marco)\b", "partner_notes"),
        (r"(cuenta[\-_ ]?explotacion|p&l|business[\-_ ]?case|presupuesto|capex|financ)", "financiero"),
        (r"\b(oferta|propuesta[\-_ ]?comercial|quotation|pricing)\b", "ofertas"),
        (r"(mapa[\-_ ]?mercado|mercado|cpos?|oportunidad|competid|leads|gtm)", "gtm"),
        (r"(definicion[\-_ ]?producto|producto|matriz[\-_ ]?de[\-_ ]?producto|specs?|especificac)", "producto"),
        (r"(modelo[\-_ ]?negocio|business[\-_ ]?model|partnership|modelo[\-_ ]?de)", "modelo_negocio"),
        (r"\b(weekly|acta|reporting|status[\-_ ]?report|onboarding)\b", "management"),
        (r"(caso[\-_ ]?exito|case[\-_ ]?stud|project[\-_ ]?reference)", "referencias"),
        (r"\b(estrategia|strategy|roadmap)\b", "estrategia"),
    ],
    "wm": [
        (r"(galaxia|puerto[\-_ ]?de[\-_ ]?la[\-_ ]?torre|listing|inmueble|ficha[\-_ ]?del)", "listings"),
        (r"\b(crm|lead)\b", "crm"),
        (r"\b(contrato|template|promotor)\b", "contratos"),
        (r"\b(partner|proveedor)\b", "partners"),
        (r"\b(colaborador)\b", "colaboradores"),
        (r"(marketing|campana|campaña|instagram|post[\-_ ]|argumentario)", "marketing"),
    ],
    "nexus": [],   # NEXUS no tiene subdestinos mapeados todavia
}


def _norm(s):
    """minusculas, sin acentos y con los separadores convertidos en ESPACIO.
    Lo ultimo es imprescindible: '_' es caracter de palabra para el regex, asi que
    \\bnda\\b NO casa dentro de 'ChargeSafe_NDA_Decision' si no se sustituye antes."""
    s = str(s or "").lower()
    for a, b in (("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ü","u")):
        s = s.replace(a, b)
    s = re.sub(r"[._\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def inferir(ws, nombre):
    """Devuelve (clave_destino | None, regla_que_caso | None). Solo señales claras."""
    n = _norm(nombre)
    for patron, clave in REGLAS.get(str(ws).lower(), []):
        if re.search(patron, n):
            return clave, patron
    return None, None


def resolver(ws, destino, nombre, destinos_validos=None):
    """Resuelve el destino final. Devuelve (destino_final, motivo_legible).

    destinos_validos: iterable de claves mapeadas para ese ws (para no inventar).
    """
    ws = str(ws or "").lower()
    validos = set(destinos_validos or [])
    d = destino if destino is None else str(destino).strip()

    # 1) explicito y valido -> se respeta
    if d and d not in ("raiz", "null", "") and (not validos or d in validos):
        return d, "destino explicito"

    # 2) clave inventada -> no la tocamos: que falle y se vea (S7)
    if d and d not in ("raiz", "null", "") and validos and d not in validos:
        return d, "destino no mapeado (se deja fallar a proposito, S7)"

    # 3) raiz/None -> inferir
    clave, patron = inferir(ws, nombre)
    if clave and (not validos or clave in validos):
        return clave, "inferido del nombre (%s)" % patron
    if INBOX in validos or not validos:
        return INBOX, "sin match claro -> Inbox (nunca la raiz)"
    return None, "sin inbox mapeado -> raiz (revisar deliver_map)"
