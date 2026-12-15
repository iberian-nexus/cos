#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""borrador_mime.py — construye el MIME de TODO borrador que el CoS deja en Gmail.
24/09/2026.

POR QUE EXISTE:
  Hasta hoy los borradores nacian como text/plain (MIMEText "plain"). Gmail abre
  un borrador text/plain en "Modo texto sin formato" y, AL ENVIAR, lo corta a
  ~70 caracteres con saltos de linea duros. El correo llega con frases partidas
  por la mitad, sin firma: se nota a la legua que no lo escribio Benjamin a
  mano. Pasó el 24/09 con los correos a Xavi y a Jorge Garcia: el borrador
  tenia lineas de 300 caracteres; lo enviado, cortes a 70 — incluso en las
  frases que Benjamin habia tecleado el mismo.

  La cura: multipart/alternative con parte HTML. Gmail abre el borrador en modo
  normal, no corta nada, y ademas se anade la firma de la cuenta (la misma que
  pone Gmail) leida de la configuracion sendAs.

Uso comun para mail_triage.py y deep_dive.py (jobs de borrador). Un solo sitio.
"""
import base64, html, mimetypes
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email import encoders

_FIRMAS = {}   # cache por servicio/cuenta dentro de la pasada


# 15/12/2026 (Benjamin): toda respuesta del CoS va a TODOS los del correo al que
# contesta, como el boton «Responder a todos» de Gmail. Antes el triaje la mandaba
# solo al remitente (Medico 08/12) y el job draft solo a lo que trajera el job.
_MIAS = {}

def mis_direcciones(svc, extra=()):
    """Direcciones propias de la cuenta (principal y alias sendAs), en minusculas.
    Si Gmail no las da, al menos las de `extra`."""
    k = id(svc)
    if k not in _MIAS:
        s = set()
        try:
            r = svc.users().settings().sendAs().list(userId="me").execute()
            s |= {(x.get("sendAsEmail") or "").strip().lower() for x in r.get("sendAs", []) or []}
        except Exception:
            pass
        try:
            s.add((svc.users().getProfile(userId="me").execute().get("emailAddress") or "").strip().lower())
        except Exception:
            pass
        s.discard("")
        _MIAS[k] = s
    return _MIAS[k] | {e.strip().lower() for e in extra if e}


def _cab(hh, nombre):
    for h in hh or []:
        if (h.get("name") or "").lower() == nombre.lower():
            return h.get("value") or ""
    return ""


def responder_a_todos(hh, mias, to=None, cc=None):
    """(to, cc) de «Responder a todos» a partir de las cabeceras `hh` del mensaje
    al que se contesta (formato de la API de Gmail). Lo que ya trae el borrador
    (`to`, `cc`) se queda donde esta; se anade el resto sin repetir y sin las
    direcciones propias. Si el mensaje es de Benjamin, se contesta a sus
    destinatarios; si no, al remitente (o su Reply-To) mas los Para, y los Cc en copia."""
    from email.utils import getaddresses
    mias = {m.lower() for m in mias or ()}
    def lista(x):
        return [] if not x else ([x] if isinstance(x, str) else [v for v in x if v])
    remite = getaddresses([_cab(hh, "From")])
    es_mio = any((a or "").strip().lower() in mias for _, a in remite)
    base_to = getaddresses([_cab(hh, "To")]) if es_mio else \
        getaddresses([_cab(hh, "Reply-To") or _cab(hh, "From"), _cab(hh, "To")])
    base_cc = getaddresses([_cab(hh, "Cc")])
    vistos = set(mias)
    out_to, out_cc = [], []
    def meter(dest, pares):
        for n, a in pares:
            a = (a or "").strip()
            if "@" not in a or a.lower() in vistos:
                continue
            vistos.add(a.lower())
            n = (n or "").replace('"', "").strip()
            dest.append('"%s" <%s>' % (n, a) if n else a)
    meter(out_to, getaddresses(lista(to)))
    meter(out_cc, getaddresses(lista(cc)))
    meter(out_to, base_to)
    meter(out_cc, base_cc)
    return out_to, out_cc


def firma_html(svc):
    """Firma HTML de la direccion principal de la cuenta, tal como la tiene
    configurada Gmail. Si no se puede leer (permiso, red), cadena vacia: el
    borrador sale sin firma, nunca con una inventada."""
    k = id(svc)
    if k in _FIRMAS:
        return _FIRMAS[k]
    sig = ""
    try:
        r = svc.users().settings().sendAs().list(userId="me").execute()
        for s in r.get("sendAs", []) or []:
            if s.get("isPrimary") or s.get("isDefault"):
                sig = s.get("signature") or ""
                break
    except Exception:
        sig = ""
    _FIRMAS[k] = sig
    return sig


def texto_a_html(texto):
    """Texto plano -> HTML al estilo de Gmail: un <div> por linea, lineas vacias
    como <br>. Nada de <p> con margenes raros, nada de estilos propios: que se
    vea igual que si Benjamin lo hubiera tecleado en Gmail."""
    partes = []
    for ln in (texto or "").split("\n"):
        partes.append("<div>%s</div>" % html.escape(ln) if ln.strip() else "<div><br></div>")
    return '<div dir="ltr">%s</div>' % "".join(partes)


def _direcciones(x):
    """30/11/2026: codifica solo el nombre visible (RFC 2047) y deja la direccion
    en ASCII. Antes, un nombre con tilde o Ñ hacia que Python codificara la
    cabecera entera, direccion incluida, y Gmail devolvia "Invalid To header"."""
    from email.utils import getaddresses, formataddr
    lista = [x] if isinstance(x, str) else list(x)
    return ", ".join(formataddr((n, a)) for n, a in getaddresses(lista) if a)


def construir(texto, para=None, asunto="", cc=None, in_reply_to="", references="",
              firma="", adjuntos=None, como_bytes=False):
    """Devuelve el 'raw' en base64url listo para drafts().create.

    COS-20261014-S5: adjuntos = [(nombre, bytes)] opcional. Sin adjuntos el MIME
    es identico al de antes (multipart/alternative). Con adjuntos se envuelve en
    multipart/mixed: [alternative(texto, html), adjunto1, ...].
    como_bytes=True devuelve el mensaje RFC 822 en bytes (para subida media)."""
    alt = MIMEMultipart("alternative")
    msg = MIMEMultipart("mixed") if adjuntos else alt
    if para:
        msg["To"] = _direcciones(para)
    if cc:
        msg["Cc"] = _direcciones(cc)
    msg["Subject"] = asunto or ""
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = ((references or "") + " " + in_reply_to).strip()
    cuerpo_html = texto_a_html(texto)
    if firma:
        cuerpo_html += ('<br><div dir="ltr" class="gmail_signature" '
                        'data-smartmail="gmail_signature">%s</div>' % firma)
    # Orden MIME: primero la alternativa pobre, al final la preferida.
    alt.attach(MIMEText(texto or "", "plain", "utf-8"))
    alt.attach(MIMEText(cuerpo_html, "html", "utf-8"))
    if adjuntos:
        msg.attach(alt)
        for nombre, datos in adjuntos:
            tipo = mimetypes.guess_type(nombre)[0] or "application/octet-stream"
            mayor, menor = tipo.split("/", 1)
            parte = MIMEBase(mayor, menor)
            parte.set_payload(datos)
            encoders.encode_base64(parte)
            parte.add_header("Content-Disposition", "attachment", filename=nombre)
            msg.attach(parte)
    if como_bytes:
        return msg.as_bytes()
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()
