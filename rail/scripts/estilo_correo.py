#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""estilo_correo.py — como escribe Benjamin y un aviso suave cuando un borrador suena a maquina.
21/12/2026 (Benjamin, chat): «se nota mucho que contesta la IA».

  · para_dossier(idioma): guia, tendencias y ejemplos escritos a mano por el, de
    2_Ajustes/estilo_correo.json. Sustituye a las 12 reglas sueltas aprendidas.
  · hilos_con_borrador_cos(): hilos donde hubo borrador del CoS. Lo enviado en ellos
    no sirve de ejemplo: casi siempre es el texto del CoS, y el juez se imitaba a si mismo.
  · revisar(cuerpo): señales de tono automatico con peso. Solo si la suma llega al
    umbral devuelve un aviso. NUNCA bloquea ni reescribe: una formula suelta no cuenta
    (decision de Benjamin: «tiene que ser flexible»).
"""
import json, os, re

from config import AICOS_ROOT, log

AJUSTE = os.path.join(AICOS_ROOT, "2_Ajustes", "estilo_correo.json")
REG = os.path.join(AICOS_ROOT, "00_Global", "borradores_cos.json")
RETIRADOS = os.path.join(AICOS_ROOT, "9_Archivo", "00_Global_archiv", "borradores_cos_retirados.jsonl")


def cargar():
    try:
        with open(AJUSTE, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log("estilo_correo: no pude leer %s (%s)" % (AJUSTE, e))
        return {}


def para_dossier(idioma=None, aj=None):
    aj = aj if aj is not None else cargar()
    ej = aj.get("ejemplos") or []
    if idioma:
        mismos = [e for e in ej if e.get("idioma") == idioma]
        ej = mismos + [e for e in ej if e.get("idioma") != idioma][:2]
    return {"guia": aj.get("guia") or [], "tendencias": aj.get("tendencias") or [],
            "ejemplos_escritos_por_el": [e.get("texto", "") for e in ej][:6]}


def hilos_con_borrador_cos():
    hilos = set()
    try:
        with open(REG, encoding="utf-8") as f:
            for e in (json.load(f).get("borradores") or {}).values():
                if e.get("thread_id"):
                    hilos.add(e["thread_id"])
    except Exception as e:
        log("estilo_correo: no pude leer borradores_cos.json (%s)" % e)
    try:
        with open(RETIRADOS, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    t = json.loads(ln).get("thread_id")
                except Exception:
                    continue
                if t:
                    hilos.add(t)
    except Exception:
        pass
    return hilos


# ------------------------------------------------------------------ revision suave
_SALUDO = re.compile(r"^\s*(hola|hi|hello|hallo|dear|buenos d[ií]as|buenas tardes)\b", re.I)
_DESPEDIDA = re.compile(r"^\s*(un saludo|saludos|muchas gracias|gracias|abrazo|un abrazo|best|"
                        r"kind regards|thanks|thank you|viele gr|beste gr|liebe gr|benjamin)\b", re.I)
_DATO = re.compile(r"[\d€%@]|https?://")
SEÑALES = {
    "raya": (re.compile(r"\S\s[–—]\s\S"), "raya en medio de frase"),
    "saludo_dos_puntos": (re.compile(r"^\s*(Hola|Hi|Hallo|Dear),\s+[^\n,:]{1,40}:\s*$", re.M),
                          "saludo «Hola, X:»"),
    "apertura_gracias_por": (None, "abre agradeciendo lo recibido"),
    "dos_puntos_anuncio": (None, "varios «X: y» que anuncian"),
    "explica_por_que": (re.compile(r"te cuento por qu[eé]|para que lo tengas|para que no te pille|"
                                   r"to be clear|just so you know|solo quiero tenerlo|"
                                   r"\bpor cierto\b|\bby the way\b|übrigens", re.I),
                        "explica por qué lo dice o mete un «por cierto»"),
    "frases_sueltas": (None, "varias frases de una a tres palabras"),
    "largo": (None, "largo para un correo suyo"),
}


def _lineas_cuerpo(cuerpo):
    ls = [l for l in (cuerpo or "").splitlines()]
    ls = [l for l in ls if not l.strip().startswith(("[FALTA", "[REVISAR"))]
    while ls and not ls[-1].strip():
        ls.pop()
    # fuera la despedida y lo que va debajo
    for i in range(len(ls) - 1, max(-1, len(ls) - 5), -1):
        if _DESPEDIDA.match(ls[i]):
            ls = ls[:i]
            break
    return ls


def revisar(cuerpo, aj=None):
    """(puntos, [motivos]) y un aviso solo si puntos >= umbral. Nunca lanza."""
    try:
        aj = aj if aj is not None else cargar()
        rv = aj.get("revision") or {}
        umbral = float(rv.get("umbral", 3))
        pesos = rv.get("pesos") or {}
        texto = cuerpo or ""
        ls = _lineas_cuerpo(texto)
        sin_saludo = [l for l in ls if l.strip() and not _SALUDO.match(l)]
        prosa = "\n".join(l for l in sin_saludo if not re.match(r"^\s*(\d+\.-|\d+[.)]|[-•·*]|\.-)\s", l))
        hits = []
        for k in ("raya", "saludo_dos_puntos", "explica_por_que"):
            rx, mot = SEÑALES[k]
            if rx.search("\n".join(ls)):
                hits.append(k)
        if sin_saludo and re.match(r"^\s*(muchas )?(gracias por|thanks for|thank you for|danke für|vielen dank für)",
                                   sin_saludo[0], re.I):
            hits.append("apertura_gracias_por")
        anuncios = [m for m in re.finditer(r"[a-záéíóúñüäöß]{3,}: [a-záéíóúñüäöß]", prosa, re.I)
                    if not _DATO.search(prosa[m.end() - 1:m.end() + 25])]
        if len(anuncios) >= 2:
            hits.append("dos_puntos_anuncio")
        frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", prosa) if f.strip()]
        cortas = [f for f in frases if len(f.split()) <= 3 and not _DATO.search(f)]
        if len(cortas) >= 2:
            hits.append("frases_sueltas")
        numerado = re.search(r"^\s*(\d+\.-|\d+[.)])\s", texto, re.M)
        if len(prosa.split()) > 160 and not numerado:
            hits.append("largo")
        puntos = sum(float(pesos.get(k, 1)) for k in hits)
        aviso = None
        if puntos >= umbral:
            aviso = ("Estilo: puede sonar a borrador automático (%s). Solo un aviso; "
                     "si te vale así, envíalo." % ", ".join(SEÑALES[k][1] for k in hits))
        return puntos, hits, aviso
    except Exception as e:
        log("estilo_correo: revision fallida (%s)" % e)
        return 0, [], None
