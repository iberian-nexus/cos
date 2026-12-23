#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""crm_conexion.py — prueba del acceso del Mac al CRM Why Malaga (Base44). 23/12/2026.

PRUEBA. Lee; escribe solo si quien llama pasa escribir=True (create/update de las tablas del embudo, nunca borrar). No es etapa de la pasada. Se ejecuta a mano, en la Terminal del Mac:

    cd "$HOME/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS/scripts"
    ~/.aicos/venv/bin/python crm_conexion.py autorizar <direccion del CRM>
        abre el navegador, Benjamin entra con SU usuario y acepta. Vale la direccion de la app
        (https://....base44.app) o la de la conexion que figura en los conectores de Claude
    ~/.aicos/venv/bin/python crm_conexion.py probar
        lee sin navegador (renueva el permiso si ha caducado)

Usa la misma conexion App MCP que Claude, con una autorizacion propia del Mac (OAuth con PKCE).
Token en ~/.aicos/tokens/crm_wm.json (0600). Nunca se imprime ni sale del Mac.
Barrera: llamar() solo admite herramientas de LECTURA. Crear, editar y borrar se rechazan aqui.
"""
import base64, hashlib, http.server, json, os, re, secrets, sys, time, urllib.parse, webbrowser

import requests

URL = ""          # la da Benjamin al autorizar; luego se lee del fichero del token
TOKEN = os.path.expanduser("~/.aicos/tokens/crm_wm.json")
PUERTO = 8765
VUELTA = "http://127.0.0.1:%d/callback" % PUERTO
VERSION = "2025-06-18"
LECTURA = re.compile(r"^(query_[a-z]+|invoke_consultar_cartera|invoke_servicios_comercial)$")
# 23/12/2026: escritura para el motor. Nunca delete_ (S3). Solo las tablas del embudo; ajustes y listas, nunca.
ESCRITURA = re.compile(r"^((create|update)_(property|demand|opportunity|interaction|commercialtask|improvement)|invoke_alta_registro)$")


class Fallo(Exception):
    pass


def _host_ok(url):
    """Solo se habla con Base44 o con el propio dominio de la app, y siempre por https."""
    p, app = urllib.parse.urlparse(url), urllib.parse.urlparse(URL).hostname
    h = p.hostname or ""
    if p.scheme != "https" or not (h == app or h.endswith((".base44.com", ".base44.app")) or h == "base44.com"):
        raise Fallo("direccion inesperada, no sigo: %s://%s" % (p.scheme, h))
    return url


def _json(url):
    try:
        r = requests.get(_host_ok(url), timeout=20, allow_redirects=False)
        return r.json() if r.status_code == 200 else None
    except ValueError:
        return None


def descubrir():
    """Localiza el servidor de permisos: aviso 401 del servidor y, si no, las rutas estandar."""
    p = urllib.parse.urlparse(URL)
    raiz = "%s://%s" % (p.scheme, p.netloc)
    r = requests.post(_host_ok(URL), json=_msg("initialize", _ini()), headers=_cab(), timeout=20)
    m = re.search(r'resource_metadata="?([^",\s]+)', r.headers.get("WWW-Authenticate", ""))
    rutas = ([m.group(1)] if m else []) + [raiz + "/.well-known/oauth-protected-resource" + p.path,
                                           raiz + "/.well-known/oauth-protected-resource"]
    rec = next((d for d in map(_json, rutas) if d), {})
    emisor = (rec.get("authorization_servers") or [raiz])[0].rstrip("/")
    e = urllib.parse.urlparse(emisor)
    base = "%s://%s" % (e.scheme, e.netloc)
    for u in (base + "/.well-known/oauth-authorization-server" + e.path,
              emisor + "/.well-known/oauth-authorization-server",
              base + "/.well-known/openid-configuration" + e.path):
        meta = _json(u)
        if meta and meta.get("token_endpoint"):
            ambitos = list(rec.get("scopes_supported") or [])
            # 23/12/2026: sin 'offline' algunos servidores no dan refresh_token (app.base44.com lo anuncia)
            if ambitos and "offline" in (meta.get("scopes_supported") or []) and "offline" not in ambitos:
                ambitos.append("offline")
            return meta, rec.get("resource") or URL, ambitos
    raise Fallo("no encuentro el servidor de permisos (respuesta inicial: HTTP %s)" % r.status_code)


def _guardar(d):
    os.makedirs(os.path.dirname(TOKEN), exist_ok=True)
    tmp = TOKEN + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    os.replace(tmp, TOKEN)


def _pedir_token(d, datos):
    datos["client_id"] = d["client_id"]
    if d.get("client_secret"):
        datos["client_secret"] = d["client_secret"]
    r = requests.post(_host_ok(d["token_endpoint"]), data=datos, timeout=20, allow_redirects=False)
    if r.status_code != 200:
        try:
            motivo = r.json().get("error", "")
        except ValueError:
            motivo = ""
        raise Fallo("Base44 no da el permiso: HTTP %s %s" % (r.status_code, motivo))
    t = r.json()
    d["access_token"] = t["access_token"]
    d["refresh_token"] = t.get("refresh_token") or d.get("refresh_token")
    d["caduca"] = time.time() + t["expires_in"] if t.get("expires_in") else None
    _guardar(d)
    return d


def autorizar():
    meta, recurso, ambitos = descubrir()
    if not meta.get("registration_endpoint"):
        raise Fallo("el servidor no admite registrar programas nuevos: por esta via hace falta Borja")
    reg = requests.post(_host_ok(meta["registration_endpoint"]), timeout=20, json={
        "client_name": "CoS Mac de Benjamin", "redirect_uris": [VUELTA],
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none"})
    if reg.status_code not in (200, 201):
        raise Fallo("el servidor no acepta registrar este programa: HTTP %s %s" % (reg.status_code, reg.text[:200]))
    cli = reg.json()
    verif = secrets.token_urlsafe(64)
    reto = base64.urlsafe_b64encode(hashlib.sha256(verif.encode()).digest()).rstrip(b"=").decode()
    estado, vuelta = secrets.token_urlsafe(24), {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            bueno = u.path == "/callback" and secrets.compare_digest(q.get("state", ""), estado)
            if bueno:
                vuelta.update(q)
            self.send_response(200 if bueno else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Listo. Vuelve a la Terminal.".encode() if bueno else b"")

        def log_message(self, *a):
            pass

    q = {"response_type": "code", "client_id": cli["client_id"], "redirect_uri": VUELTA, "state": estado,
         "code_challenge": reto, "code_challenge_method": "S256", "resource": recurso}
    if ambitos:
        q["scope"] = " ".join(ambitos)
    ir = _host_ok(meta["authorization_endpoint"])
    ir += ("&" if "?" in ir else "?") + urllib.parse.urlencode(q)
    with http.server.HTTPServer(("127.0.0.1", PUERTO), H) as srv:
        srv.timeout = 5
        print("Se abre el navegador. Entra con benjamin@whymalaga.com y acepta.")
        webbrowser.open(ir)
        fin = time.time() + 300
        while not vuelta and time.time() < fin:
            srv.handle_request()
    if not vuelta.get("code"):
        raise Fallo("sin autorizacion: %s" % (vuelta.get("error") or "han pasado 5 minutos"))
    d = {"url": URL, "client_id": cli["client_id"], "client_secret": cli.get("client_secret"),
         "token_endpoint": meta["token_endpoint"], "resource": recurso, "autorizado": time.time()}
    _pedir_token(d, {"grant_type": "authorization_code", "code": vuelta["code"], "redirect_uri": VUELTA,
                     "code_verifier": verif, "resource": recurso})
    print("Autorizado. Se puede renovar sin navegador: %s" % ("SI" if d["refresh_token"] else "NO"))


def _direccion(txt):
    """La direccion de la app pasa a la de su conexion: <app>/api/mcp (formato de la documentacion)."""
    txt = txt.strip()
    p = urllib.parse.urlparse(txt if "://" in txt else "https://" + txt)
    if p.scheme != "https" or not p.hostname or "." not in p.hostname:
        raise Fallo("esa direccion no vale: tiene que empezar por https://")
    if p.hostname.endswith("base44.com") and "/api/" not in p.path:
        raise Fallo("esa es la web de Base44: hace falta la direccion del CRM")
    ruta = p.path.rstrip("/") if p.path.rstrip("/").endswith("/mcp") else "/api/mcp"
    return "https://%s%s" % (p.netloc, ruta)


def _token():
    global URL
    if not os.path.exists(TOKEN):
        raise Fallo("falta autorizar: crm_conexion.py autorizar <direccion>")
    with open(TOKEN) as f:
        d = json.load(f)
    URL = d["url"]
    if d.get("caduca") and d["caduca"] < time.time() + 60:
        d = _renovar(d)
    return d


def _renovar(d):
    if not d.get("refresh_token"):
        raise Fallo("el permiso ha caducado y no se puede renovar solo: hay que autorizar otra vez")
    print("Permiso caducado: lo renuevo sin navegador.")
    return _pedir_token(d, {"grant_type": "refresh_token", "refresh_token": d["refresh_token"],
                            "resource": d["resource"]})


def _msg(metodo, params, n=1):
    m = {"jsonrpc": "2.0", "method": metodo, "params": params}
    if n:
        m["id"] = n
    return m


def _ini():
    return {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {"name": "cos-mac", "version": "0.1"}}


def _cab(d=None, sesion=None, version=None):
    h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if d:
        h["Authorization"] = "Bearer " + d["access_token"]
    if sesion:
        h["Mcp-Session-Id"] = sesion
    if version:
        h["MCP-Protocol-Version"] = version
    return h


class Crm:
    def __init__(self):
        self.d, self.sesion, self.version, self.n = _token(), None, None, 1
        res = self._post("initialize", _ini())
        self.version = res.get("protocolVersion", VERSION)
        self._post("notifications/initialized", {}, aviso=True)

    def _post(self, metodo, params, aviso=False):
        self.n += 1
        for intento in (1, 2):
            r = requests.post(_host_ok(URL), json=_msg(metodo, params, None if aviso else self.n), timeout=60,
                              headers=_cab(self.d, self.sesion, self.version), allow_redirects=False)
            if r.status_code == 401 and intento == 1:
                self.d = _renovar(self.d)
                continue
            break
        if r.status_code >= 300:
            raise Fallo("%s: HTTP %s" % (metodo, r.status_code))
        self.sesion = r.headers.get("Mcp-Session-Id") or self.sesion
        if aviso:
            return {}
        r.encoding = "utf-8"
        if "event-stream" in r.headers.get("Content-Type", ""):
            bloques = ["\n".join(l[5:].lstrip() for l in b.splitlines() if l.startswith("data:"))
                       for b in re.split(r"\r?\n\r?\n", r.text)]
            todos = [json.loads(b) for b in bloques if b]
            m = next((x for x in todos if x.get("id") == self.n), None)
        else:
            m = r.json()
        if not m or "error" in m:
            raise Fallo("%s: %s" % (metodo, (m or {}).get("error", "sin respuesta")))
        return m["result"]

    def herramientas(self):
        t, cur = [], None
        while True:
            res = self._post("tools/list", {"cursor": cur} if cur else {})
            t += [x["name"] for x in res.get("tools", [])]
            cur = res.get("nextCursor")
            if not cur:
                return t

    def llamar(self, nombre, escribir=False, **args):
        """Lectura siempre. Escritura solo con escribir=True y dentro de ESCRITURA. Borrar, nunca."""
        if not (LECTURA.match(nombre) or (escribir and ESCRITURA.match(nombre))):
            raise Fallo("bloqueado: %s no esta permitido%s" % (nombre, "" if escribir else " (solo lectura)"))
        res = self._post("tools/call", {"name": nombre, "arguments": args})
        if res.get("isError"):
            raise Fallo("%s: %s" % (nombre, str(res.get("content"))[:200]))
        if res.get("structuredContent"):
            return res["structuredContent"]
        return json.loads(res["content"][0]["text"])


def sonda(direccion):
    """Sin autorizar nada: que servidor de permisos usa el CRM y que admite (registro, renovacion, codigo de dispositivo)."""
    global URL
    URL = _direccion(direccion)
    meta, recurso, ambitos = descubrir()
    print("Conexion: %s\nRecurso: %s\nEmisor: %s" % (URL, recurso, meta.get("issuer")))
    print("Registro de programas: %s" % ("SI" if meta.get("registration_endpoint") else "NO"))
    print("Renovacion sin navegador: %s" % ("SI" if "refresh_token" in (meta.get("grant_types_supported") or []) else "NO o no lo dice"))
    print("Codigo de dispositivo: %s" % ("SI" if meta.get("device_authorization_endpoint") or "urn:ietf:params:oauth:grant-type:device_code" in (meta.get("grant_types_supported") or []) else "NO"))
    print("Ambitos que pediria: %s" % " ".join(ambitos or []))


def probar():
    c = Crm()
    h = c.herramientas()
    print("Conectado sin navegador. Herramientas: %d" % len(h))
    for t in ("query_listoption", "query_property", "query_demand", "query_opportunity"):
        if t not in h:
            print("  %s: no esta en la conexion" % t)
            continue
        print("  %s: lectura correcta, %s registros (tope pedido: 5)" % (t, c.llamar(t, limit=5).get("count")))
    print("  modulo de mejoras en la conexion: %s" % ("SI" if "query_improvement" in h else "NO"))
    print("  escritura disponible: %s" % ", ".join(sorted(x for x in h if ESCRITURA.match(x))))
    print("Autorizado hace %.1f horas. No se ha escrito nada en el CRM." % ((time.time() - c.d["autorizado"]) / 3600))


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if len(a) == 2 and a[0] == "autorizar":
            URL = _direccion(a[1])
            print("Conexion: %s" % URL)
            autorizar()
            probar()
        elif len(a) == 2 and a[0] == "sonda":
            sonda(a[1])
        elif a == ["probar"]:
            probar()
        elif len(a) == 3 and a[0] == "escribir":
            # 23/12/2026: una escritura con la barrera ESCRITURA. a[1] = herramienta, a[2] = JSON con los argumentos
            with open(a[2], encoding="utf-8") as f:
                args = json.load(f)
            args = {k: v for k, v in args.items() if not k.startswith("_")}
            res = Crm().llamar(a[1], escribir=True, **args)
            print("ESCRITO con %s:" % a[1])
            print(json.dumps(res, ensure_ascii=False, indent=1)[:3000])
        elif a == ["renovar"]:
            # 23/12/2026: fuerza la renovacion ya, para no esperar a que caduque el permiso
            d = _token()
            _renovar(d)
            print("Renovado sin navegador. Ahora pruebo la lectura con el permiso nuevo.")
            probar()
        else:
            sys.exit("uso: crm_conexion.py sonda <direccion del CRM> | autorizar <direccion del CRM> | probar | renovar | escribir <herramienta> <fichero.json>")
    except (Fallo, requests.RequestException) as e:
        sys.exit("NO FUNCIONA: %s" % e)
