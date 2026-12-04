#!/usr/bin/env python3
"""cos/reglas/cierre.py: politica unica de cierre automatico (rediseño del CoS, fase 1, 01/12/2026).

Por que existe (L87, auditoria del 01/12/2026): en noviembre el autocierre de tablero.py
cerro en falso 6 de 19 tareas, 4 con tarjeta de ClickUp. La regla cerraba al ver un envio
de Benjamin en el hilo, sin mirar que pedia la tarea. El Medico la parcheo cuatro veces,
un caso cada noche. Esta regla mira el VERBO de la tarea.

Decision (funcion pura, sin ficheros ni red, para poder probarla):
  - Si la tarea pide algo de un tercero, decidir, coordinar, o tiene varias partes
    (recibir, pedir, esperar, aclarar, falta, constitucion, firmar...) -> "waiting".
  - Con tarjeta de ClickUp: nunca cierra el rail; la cierra el Medico (04/12/2026, opcion A).
  - Sin tarjeta: solo cierra un verbo de envio puro (enviar, reenviar, mandar, remitir,
    responder, contestar, entregar). La produccion propia pasa a waiting (04/12/2026).
  - Lo que no se reconoce -> "waiting". Equivocarse hacia waiting cuesta un cierre manual;
    equivocarse hacia done es una tarea perdida.

Medido con los 19 autocierres reales de noviembre: 0 de 6 falsos cierran, 8 de 13
legitimos siguen cerrando (tests/test_regla_cierre.py). Los demas quedan en waiting con
la cita del envio, y los cierra el Medico por contexto o Benjamin.

Fuente unica. scripts/regla_cierre.py del pipeline actual solo la importa desde aqui.
Compatible con Python 3.9 (venv del Mac).
"""
import re
import unicodedata

DONE = "done"
WAITING = "waiting"

# Raices, sin tildes. Coinciden al principio de palabra.
_ESPERA = (
    "recib", "esper", "pedir", "pide", "pida", "solicit", "consegu", "obten", "falta",
    "aclar", "decid", "decisi", "coordin", "negoci", "firma", "constituc", "confirm",
    "llamad", "reunion", "quedar", "seguimiento", "cerrar con", "cerrar acuerdo",
    "acordar", "valid", "aprob", "revisar con", "preguntar", "reclam", "cobrar", "pagar",
    "transferen",
)
_ENVIO = ("enviar", "enviarle", "enviarles", "envia", "reenviar", "reenvia", "mandar",
          "mandarle", "remitir", "responder", "responde", "contestar", "contesta",
          "entregar", "entrega")
_PRODUCCION = ("crear", "preparar", "actualizar", "redactar", "elaborar", "hacer",
               "documento", "lista", "listado", "informe", "resumen", "presentacion",
               "diapositiva", "recuento", "calculo", "analisis", "ejecutar")
_RE_ESPERA_TRAS_ENVIO = re.compile(r"\b(despues|luego)[,.]?\s+esperar\b")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii")
    return " " + re.sub(r"[^a-z0-9]+", " ", s.lower()).strip() + " "


def _tiene(texto, raices):
    return any((" " + r) in texto for r in raices)


def decidir(titulo, siguiente_accion="", tiene_clickup=False):
    """Devuelve (estado, motivo). estado es DONE o WAITING."""
    t = _norm(titulo)
    sa = _norm(siguiente_accion)
    if _RE_ESPERA_TRAS_ENVIO.search(sa):
        return WAITING, "la siguiente accion anuncia una espera tras el envio"
    if _tiene(t, _ESPERA):
        return WAITING, "la tarea depende de un tercero o tiene varias partes"
    if tiene_clickup:
        # 04/12/2026 (Benjamin, opcion A de COS-20261201-S2): lo que ve Xavi no lo
        #     cierra el rail. Una tarea con tarjeta solo la cierra el Medico por contexto.
        return WAITING, "con tarjeta de ClickUp la cierra solo el Medico"
    if _tiene(t, _ENVIO):
        return DONE, "la tarea era enviar y el envio esta hecho"
    # 04/12/2026 (opcion A): producir algo propio ya no cierra por un envio en el hilo.
    #     El envio prueba que algo salio, no que fuera lo que pedia la tarea.
    return WAITING, "el rail solo cierra tareas de envio; el resto lo confirma el Medico"
