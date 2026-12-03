"""AI-CoS — Gmail: pausa y reintento ante el tope de cuota POR MINUTO (27/11/2026).

Por que existe: pipeline.log tenia ~117.000 errores 403 "Quota exceeded for quota
metric 'Total Query Cost' and limit 'Units per minute per user'" (proyecto
581254479688). Casi todos de mail_digest (preguntas sin respuesta y cuerpos de
enviados), que lee el buzon de golpe y agota el minuto. Detras caian
mail_triage (no podia leer los hilos NEX, asi que no salian borradores NEX) y
borradores_cos (🔴 en Salud). Cada error se logueaba y se seguia: el digest
salia incompleto sin avisar.

El tope es por minuto y se recupera solo. Por eso: esperar y reintentar, con
esperas que suman mas de un minuto. Cualquier otro error se lanza igual que
antes. Si tras el ultimo reintento sigue en cuota, tambien se lanza (no se
esconde nada). Antes ya lo curaron por su cuenta deep_dive (01/10) y
notas_gemini (25/11); este modulo es el sitio comun para lo demas.
"""
import time

from config import log

ESPERAS = (10, 25, 45)   # segundos; suman 80 > ventana de 60


def es_cuota(e):
    resp = getattr(e, "resp", None)
    st = str(getattr(resp, "status", "")) if resp is not None else ""
    txt = (str(getattr(e, "reason", "")) + " " + str(e)).lower()
    if st and st not in ("403", "429"):
        return False
    return ("ratelimitexceeded" in txt or "rate limit exceeded" in txt
            or "quota exceeded" in txt)


def ejecutar(req, que=""):
    """req.execute() con reintento ante cuota. `que` solo sirve para el log."""
    for i in range(len(ESPERAS) + 1):
        try:
            return req.execute()
        except Exception as e:
            if not es_cuota(e) or i == len(ESPERAS):
                raise
            log("gmail_cuota: tope por minuto%s, espero %ss (reintento %d/%d)"
                % ((" en " + que) if que else "", ESPERAS[i], i + 1, len(ESPERAS)))
            time.sleep(ESPERAS[i])
