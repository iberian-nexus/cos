#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notas_gemini.py — las notas de Google Meet (Gemini) entran solas en reuniones/entrada/.
29/09/2026. OK de Benjamin el 29/09/2026.

POR QUE EXISTE:
  Las reuniones por Meet no dejan audio: Gemini manda un correo "Notas: <titulo>"
  desde gemini-notes@google.com con el resumen y los "Pasos siguientes" por persona.
  Ese correo no llegaba nunca a 00_Global/reuniones/, asi que la reunion no existia
  para el CoS: ni protocolo, ni tareas, ni borradores. Caso real: llamada del 28/09
  10:00 con David Grifols y Oscar (La Pinza) — "[Benjamin] Enviar NDA" se perdio.

QUE HACE:
  Por cada cuenta con token (eph, wm, nex) busca correos de gemini-notes@google.com
  de los ultimos DIAS dias, y por cada uno que no haya visto antes escribe un .md en
  reuniones/entrada/. La etapa "reuniones" (reuniones_transcribe.py) lo indexa tal
  cual en la misma pasada, como ya hace con las notas de Gemini que Benjamin dejaba
  a mano (p. ej. Toppings Salads 17/09).

  - Unico escritor de su sello: 00_Global/notas_gemini_estado.json (ids ya volcados).
  - En reuniones/entrada/ solo CREA ficheros nuevos; nunca toca ni borra nada (S3).
  - Workspace: el nombre lleva la cuenta de origen (_eph/_wm/_nex) para no mezclar (S4).
  - Nunca envia, nunca marca como leido, nunca modifica el buzon.
"""
import os, re, sys, json, base64, datetime, time

from config import AICOS_ROOT, AICOS_LOCAL, load_config, log
from mail_digest import get_service, token_listo, _header, _body_text

# 01/10/2026: el correo de Gemini es solo el RESUMEN. La transcripcion completa
# vive en el Google Doc "Notas de Gemini" que el correo enlaza (pestaña
# "Transcripcion"). Se trae por la API de Drive con un token APARTE por cuenta
# (drive_<cuenta>.json, solo lectura): el token de correo no se toca.
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
TOKENS_DIR = os.path.join(AICOS_LOCAL, "tokens")
CLIENT_SECRET = os.path.join(AICOS_LOCAL, "client_secret.json")
_RE_DOC = re.compile(r"docs\.google\.com/document/d/([A-Za-z0-9_-]{20,})")


class DriveSinAutorizar(Exception):
    pass


def _drive_service(key, interactivo=False):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    ruta = os.path.join(TOKENS_DIR, "drive_%s.json" % key)
    cred = Credentials.from_authorized_user_file(ruta, DRIVE_SCOPES) if os.path.exists(ruta) else None
    if not cred or not cred.valid:
        if cred and cred.expired and cred.refresh_token:
            cred.refresh(Request())
        elif not interactivo:
            raise DriveSinAutorizar("drive sin autorizar para la cuenta %s" % key)
        else:
            from google_auth_oauthlib.flow import InstalledAppFlow
            cred = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, DRIVE_SCOPES).run_local_server(
                port=0, prompt="select_account")
        os.makedirs(TOKENS_DIR, exist_ok=True)
        with open(ruta, "w") as f:
            f.write(cred.to_json())
        os.chmod(ruta, 0o600)
    return build("drive", "v3", credentials=cred, cache_discovery=False)


def _doc_id(payload):
    """El enlace al Doc va en la parte HTML del correo ("Notas de Gemini")."""
    pila = [payload or {}]
    while pila:
        p = pila.pop()
        pila.extend(p.get("parts") or [])
        data = (p.get("body") or {}).get("data")
        if data and str(p.get("mimeType", "")).startswith("text/"):
            try:
                txt = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            except Exception:
                continue
            m = _RE_DOC.search(txt)
            if m:
                return m.group(1)
    return None


def _exportar(dsvc, doc_id):
    """Markdown (lo mismo que 'Descargar > Markdown'); si no, texto plano."""
    for mime in ("text/markdown", "text/plain"):
        try:
            raw = dsvc.files().export(fileId=doc_id, mimeType=mime).execute()
            txt = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            if txt.strip():
                return txt
        except Exception as e:
            ultimo = e
    raise ultimo


def _motivo(e):
    resp = getattr(e, "resp", None)
    if resp is not None and hasattr(e, "reason"):
        return "HTTP %s — %s" % (getattr(resp, "status", "?"), e.reason)
    return str(e)[:400]

# Cura del medico 25/11/2026: el tope POR MINUTO de la API de Gmail (403/429
# "Quota exceeded ... per minute" / rateLimitExceeded) salta en la pasada de
# las ~02:20, cuando varias etapas leen Gmail a la vez (24/11 y 25/11). Es
# transitorio: un reintento tras una pausa corta basta. Si el reintento
# tambien falla, el error sigue saliendo como antes (no se esconde nada).
_PAUSA_CUOTA = 25


def _es_cuota_minuto(e):
    resp = getattr(e, "resp", None)
    st = str(getattr(resp, "status", "")) if resp is not None else ""
    txt = (str(getattr(e, "reason", "")) + " " + str(e)).lower()
    return st in ("403", "429") and ("per minute" in txt or "ratelimitexceeded" in txt
                                     or "rate limit exceeded" in txt)


def _exec(req):
    try:
        return req.execute()
    except Exception as e:
        if not _es_cuota_minuto(e):
            raise
        time.sleep(_PAUSA_CUOTA)
        return req.execute()

REMITENTE = "gemini-notes@google.com"
DIAS = 7
ENTRADA = os.path.join(AICOS_ROOT, "00_Global", "reuniones", "entrada")
ESTADO = os.path.join(AICOS_ROOT, "00_Global", "notas_gemini_estado.json")

# El pie de Gemini no aporta nada y confunde a quien extrae tareas.
_CORTE = re.compile(r"\n(¿Te ha resultado útil|Was this helpful|Google LLC, 1600)", re.I)


def _slug(txt, n=60):
    txt = re.sub(r"^(Notas|Notes)\s*:\s*", "", txt or "", flags=re.I)
    txt = re.sub(r"[^\w\s-]", "", txt, flags=re.U).strip()
    return re.sub(r"\s+", "_", txt)[:n] or "reunion"


def _leer_estado():
    try:
        with open(ESTADO) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"vistos": []}


def _guardar_estado(est):
    tmp = ESTADO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(est, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ESTADO)


def run():
    cfg = load_config()
    est = _leer_estado()
    vistos = set(est.get("vistos", []))
    completas = set(est.get("completas", []))      # msg ids con transcripcion completa ya volcada
    sin_doc = set(est.get("sin_doc", []))          # correos sin enlace a Doc (nada que traer)
    nuevos, errores, pendientes = [], [], []
    os.makedirs(ENTRADA, exist_ok=True)
    for key, acct in cfg["mail_accounts"].items():
        if not token_listo(key):
            continue
        try:
            svc = get_service(key, acct["email"])
            r = _exec(svc.users().messages().list(
                userId="me", q="from:%s newer_than:%dd" % (REMITENTE, DIAS),
                maxResults=20))
            dsvc, dsvc_err = None, None
            for m in r.get("messages", []) or []:
                if m["id"] in completas or (m["id"] in vistos and m["id"] in sin_doc):
                    continue
                msg = _exec(svc.users().messages().get(userId="me", id=m["id"], format="full"))
                h = msg.get("payload", {}).get("headers", [])
                asunto = _header(h, "Subject")
                ts = datetime.datetime.fromtimestamp(int(msg.get("internalDate", "0")) / 1000)
                base = "%s_%s_%s_gemini" % (ts.strftime("%Y%m%d_%H%M"), _slug(asunto), key)
                doc = _doc_id(msg.get("payload", {}))

                # (a) el Doc completo, si se puede
                completo, motivo = None, None
                if not doc:
                    motivo = "el correo no enlaza ningun Doc"
                    sin_doc.add(m["id"])
                else:
                    try:
                        if dsvc is None and dsvc_err is None:
                            try:
                                dsvc = _drive_service(key)
                            except Exception as e:
                                dsvc_err = e
                        if dsvc_err is not None:
                            raise dsvc_err
                        completo = _exportar(dsvc, doc)
                    except Exception as e:
                        motivo = _motivo(e)
                if completo:
                    trans = bool(re.search(r"transcripci[oó]n|transcript", completo, re.I))
                    ya_resumen = m["id"] in vistos
                    nombre = base + ("_completa.md" if ya_resumen else ".md")
                    ruta = os.path.join(ENTRADA, nombre)
                    if not os.path.exists(ruta):
                        with open(ruta, "w") as f:
                            f.write("# %s\n\n- Origen: Google Doc de Gemini https://docs.google.com/document/d/%s (cuenta %s, %s)\n"
                                    "- Reunion: %s\n- Hilo Gmail del aviso: %s\n\n"
                                    "> Documento COMPLETO de Gemini: notas%s. Transcripcion automatica de terceros: "
                                    "los nombres y las cifras pueden llevar error.\n%s\n---\n\n%s\n"
                                    % (asunto, doc, key, acct["email"], ts.strftime("%d/%m/%Y %H:%M"),
                                       msg.get("threadId"),
                                       " + transcripcion" if trans else " (SIN pestaña de transcripcion: en Meet no se activo «Transcribir»)",
                                       ("> Completa el resumen ya procesado `%s.md`: lo que ya salio de alli (tareas, cierres) NO se duplica; "
                                        "busca aqui lo que el resumen no traia.\n" % base) if ya_resumen else "",
                                       completo.strip()))
                        nuevos.append(nombre)
                    completas.add(m["id"]); vistos.add(m["id"])
                    continue

                # (b) sin Doc completo: el resumen del correo, como hasta ahora, una sola vez
                if m["id"] not in vistos:
                    cuerpo = _CORTE.split(_body_text(msg.get("payload", {})) or "")[0].strip()
                    if not cuerpo:
                        errores.append("%s: cuerpo vacio" % m["id"])
                        continue
                    ruta = os.path.join(ENTRADA, base + ".md")
                    if not os.path.exists(ruta):
                        with open(ruta, "w") as f:
                            f.write("# %s\n\n- Origen: correo de %s en la cuenta %s (%s)\n"
                                    "- Recibido: %s\n- Hilo Gmail: %s\n\n"
                                    "> Notas automaticas de Gemini: RESUMEN, no transcripcion (%s). "
                                    "Los nombres y las cifras pueden llevar error.\n\n---\n\n%s\n"
                                    % (asunto, REMITENTE, key, acct["email"],
                                       ts.strftime("%d/%m/%Y %H:%M"), msg.get("threadId"),
                                       "la transcripcion completa llegara sola cuando se pueda leer el Doc" if doc else motivo,
                                       cuerpo))
                        nuevos.append(base + ".md")
                    vistos.add(m["id"])
                if doc:
                    pendientes.append("%s (%s): %s" % (base, key, motivo))
        except Exception as e:
            errores.append("%s: %s" % (key, _motivo(e)))
    est["vistos"] = sorted(vistos)[-500:]
    est["completas"] = sorted(completas)[-500:]
    est["sin_doc"] = sorted(sin_doc)[-500:]
    est["pendientes"] = pendientes
    est["ultima"] = datetime.datetime.now().isoformat(timespec="seconds")
    _guardar_estado(est)
    if nuevos:
        log("notas_gemini: %d nuevas -> %s" % (len(nuevos), ", ".join(nuevos)))
    # Un Doc que no se puede leer es un fallo VISIBLE: llega al Tablero via
    # diagnostico.py con lo que hay que hacer (activar API / autorizar).
    if pendientes:
        motivos = sorted({p.split(": ", 1)[-1] for p in pendientes})
        errores.append("transcripcion completa sin traer en %d reunion(es): %s" % (len(pendientes), " | ".join(motivos)[:400]))
    return {"ok": not errores, "nuevas": nuevos, "errores": errores,
            "error": "; ".join(errores)[:600] if errores else None}


if __name__ == "__main__":
    # Autorizar UNA cuenta para leer los Docs de Gemini (una vez, a mano):
    #   AICOS_DRIVE_AUTORIZAR=1 ~/.aicos/venv/bin/python notas_gemini.py eph
    if os.environ.get("AICOS_DRIVE_AUTORIZAR"):
        key = sys.argv[1] if len(sys.argv) > 1 else "eph"
        svc = _drive_service(key, interactivo=True)
        about = svc.about().get(fields="user(emailAddress)").execute()
        print(json.dumps({"ok": True, "cuenta": key, "autorizado": about["user"]["emailAddress"],
                          "siguiente": "la proxima pasada (<=30 min) trae las transcripciones completas de los ultimos %d dias" % DIAS},
                         ensure_ascii=False, indent=1))
    else:
        print(json.dumps(run(), ensure_ascii=False, indent=1))
