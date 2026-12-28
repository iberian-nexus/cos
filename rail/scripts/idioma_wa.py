"""idioma_wa.py (28/12/2026): idioma de un WhatsApp segun la conversacion. Lo usan embudo.py y galaxia31_llamadas.py.

Por que existe: en Reyezuelo Benjamin escribe en ingles a una clienta y el calendario le proponia el mensaje en espanol
(los dos motores exigian que el texto empezara por "Hola" y el de Galaxia pedia espanol siempre).
Regla: manda el idioma de los ultimos WhatsApp (los de Benjamin pesan el doble: es el idioma que el ha elegido);
si no hay chat o no esta claro, el campo de idioma del CRM; si tampoco, espanol.
"""
import re

PAL = {
    "es": set("hola gracias que de la el los las y por para con una un te tu muy bien parcela vivienda quieres puedes cuando mañana saludos si es".split()),
    "en": set("hi hello thanks thank you the and for with your we is are let us any just know have look at of to me it this".split()),
    "de": set("hallo danke und die der das mit für ist wir sie ihr gerne ich nicht auf wie viele grüße bitte schon noch".split()),
}
NOMBRE = {"es": "español de España (tuteo)", "en": "inglés", "de": "alemán (Sie, salvo que el chat ya tutee)"}
SALUDO = {"es": "Hola", "en": "Hi", "de": "Hallo"}
SALUDOS_OK = ("Hola", "Buenos", "Buenas", "Hi", "Hello", "Dear", "Good", "Hallo", "Guten", "Liebe", "Lieber", "Moin", "Servus")
CRM = {"español": "es", "espanol": "es", "spanish": "es", "inglés": "en", "ingles": "en", "english": "en",
       "alemán": "de", "aleman": "de", "german": "de", "deutsch": "de"}


def _puntos(texto):
    pal = re.findall(r"[a-záéíóúñäöüß]+", (texto or "").lower())
    return {k: sum(1 for w in pal if w in v) for k, v in PAL.items()}


def detectar(mensajes, defecto=None):
    """mensajes: [(quien, texto)] en orden. Mira los 6 ultimos. Devuelve 'es'|'en'|'de' o defecto."""
    tot = {k: 0 for k in PAL}
    for quien, t in list(mensajes)[-6:]:
        peso = 2 if str(quien).lower() == "benjamin" else 1
        for k, v in _puntos(t).items():
            tot[k] += v * peso
    mejor = max(tot, key=tot.get)
    resto = sorted(tot.values())[-2]
    if tot[mejor] >= 3 and tot[mejor] >= 1.5 * max(resto, 1):
        return mejor
    return defecto


def de_crm(valor):
    return CRM.get(str(valor or "").strip().lower())


def empieza_bien(t):
    return bool(t) and t.lstrip().startswith(SALUDOS_OK)
