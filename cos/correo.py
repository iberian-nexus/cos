"""Archivo local de correo (02/12/2026, petición de Benjamin).

Por qué: los chats solo alcanzan el buzón de EPH (el conector de Gmail) y los digests
solo guardan unos días. Preguntar por algo viejo de WM o de IBN no tenía respuesta.

Qué hace:
  - Guarda en ~/.aicos/correo.sqlite los correos de las tres cuentas del último año
    (config correo.dias), con su texto. Base aparte de cos.sqlite: el correo se puede
    volver a bajar de Gmail, así que no entra en la copia diaria a Drive.
  - Carga inicial poco a poco: lista los ids (páginas de 500) y baja un lote por
    pasada completa, más grande de noche. Con pausa entre descargas: el tope de Gmail
    es por minuto (L86). Después solo baja lo nuevo.
  - Búsqueda por job: {"type": "buscar_correo", "consulta": "Torrecillas",
    "cuentas": ["eph", "wm", "nex"], "desde": "2026-01-01", "max_hilos": 20}
    deja en 00_Global/_traidos/ un .md con los hilos, una sección por cuenta (S4).
  - Nunca escribe en Gmail. Solo lee.
Compatible con Python 3.9.
"""
import datetime
import html
import json
import os
import re
import sqlite3
import sys
import time
import base64

from cos import config as cos_config, rutas

BASE = os.path.join(rutas.LOCAL, "correo.sqlite")
ESQUEMA = """
CREATE TABLE IF NOT EXISTS correos (
    cuenta TEXT NOT NULL, msg_id TEXT NOT NULL, thread_id TEXT, fecha TEXT,
    de TEXT, para TEXT, cc TEXT, asunto TEXT, cuerpo TEXT, etiquetas TEXT,
    adjuntos TEXT, guardado TEXT,
    PRIMARY KEY (cuenta, msg_id));
CREATE INDEX IF NOT EXISTS correos_hilo ON correos (cuenta, thread_id);
CREATE INDEX IF NOT EXISTS correos_fecha ON correos (fecha);
CREATE TABLE IF NOT EXISTS pendientes (cuenta TEXT NOT NULL, msg_id TEXT NOT NULL,
    PRIMARY KEY (cuenta, msg_id));
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT);
"""
FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS correos_fts USING fts5(
    asunto, de, para, cuerpo, content='correos', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS correos_ai AFTER INSERT ON correos BEGIN
    INSERT INTO correos_fts (rowid, asunto, de, para, cuerpo)
    VALUES (new.rowid, new.asunto, new.de, new.para, new.cuerpo); END;
CREATE TRIGGER IF NOT EXISTS correos_ad AFTER DELETE ON correos BEGIN
    INSERT INTO correos_fts (correos_fts, rowid, asunto, de, para, cuerpo)
    VALUES ('delete', old.rowid, old.asunto, old.de, old.para, old.cuerpo); END;
"""


def conectar(ruta=None):
    if ruta is None:
        if not rutas.es_el_mac():
            raise RuntimeError("El archivo de correo solo se abre en el Mac (L39).")
        ruta = BASE
    if ruta != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(ruta)), mode=0o700, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(ESQUEMA)
    try:
        con.executescript(FTS)
    except sqlite3.OperationalError:
        pass                                   # sin FTS5: la búsqueda va por LIKE
    return con


def tiene_fts(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'correos_fts'").fetchone())


def _estado(con, clave, valor=None):
    if valor is None:
        r = con.execute("SELECT valor FROM estado WHERE clave = ?", (clave,)).fetchone()
        return r[0] if r else None
    con.execute("INSERT OR REPLACE INTO estado (clave, valor) VALUES (?, ?)", (clave, str(valor)))


# ------------------------------------------------------------------ lectura de un mensaje
def _cabecera(headers, nombre):
    for h in headers or []:
        if str(h.get("name", "")).lower() == nombre.lower():
            return h.get("value") or ""
    return ""


def _b64(data):
    try:
        return base64.urlsafe_b64decode((data or "") + "===").decode("utf-8", errors="replace")
    except Exception:
        return ""


def _partes(payload):
    yield payload
    for p in payload.get("parts") or []:
        for q in _partes(p):
            yield q


def texto(payload):
    """Texto plano del mensaje: text/plain si lo hay; si no, el html sin etiquetas."""
    planos, htmls = [], []
    for p in _partes(payload or {}):
        mime = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if not data or p.get("filename"):
            continue
        if mime == "text/plain":
            planos.append(_b64(data))
        elif mime == "text/html":
            htmls.append(_b64(data))
    if planos:
        return "\n".join(planos).strip()
    if htmls:
        t = re.sub(r"(?is)<(script|style).*?</\1>", " ", "\n".join(htmls))
        t = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", t)
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", t)).strip()
    return ""


def fila(cuenta, msg, max_cuerpo=20000):
    pl = msg.get("payload") or {}
    hh = pl.get("headers") or []
    ms = int(msg.get("internalDate") or 0)
    fecha = datetime.datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds") if ms else None
    adj = [p.get("filename") for p in _partes(pl) if p.get("filename")]
    return {"cuenta": cuenta, "msg_id": msg["id"], "thread_id": msg.get("threadId"), "fecha": fecha,
            "de": _cabecera(hh, "From"), "para": _cabecera(hh, "To"), "cc": _cabecera(hh, "Cc"),
            "asunto": _cabecera(hh, "Subject"), "cuerpo": texto(pl)[:max_cuerpo],
            "etiquetas": ",".join(msg.get("labelIds") or []),
            "adjuntos": json.dumps(adj, ensure_ascii=False) if adj else None,
            "guardado": datetime.datetime.now().isoformat(timespec="seconds")}


def guardar(con, f):
    campos = list(f)
    con.execute("INSERT OR IGNORE INTO correos (%s) VALUES (%s)" % (", ".join(campos), ", ".join("?" * len(campos))),
                [f[k] for k in campos])
    con.execute("DELETE FROM pendientes WHERE cuenta = ? AND msg_id = ?", (f["cuenta"], f["msg_id"]))


# ------------------------------------------------------------------ carga
def _nuevos(con, cuenta, ids):
    """Los ids que no están ni guardados ni pendientes."""
    fuera = []
    for i in ids:
        if not con.execute("SELECT 1 FROM correos WHERE cuenta = ? AND msg_id = ?", (cuenta, i)).fetchone() \
                and not con.execute("SELECT 1 FROM pendientes WHERE cuenta = ? AND msg_id = ?", (cuenta, i)).fetchone():
            fuera.append(i)
    return fuera


def listar(con, svc, cuenta, cc, ejecutar):
    """Apunta en pendientes los ids que faltan. El listado inicial (un año) sigue por
    páginas entre pasadas; terminado, cada pasada solo mira los dos últimos días."""
    completo = _estado(con, "listado_completo:" + cuenta) == "1"
    q = ("newer_than:2d " if completo else "newer_than:%dd " % cc["dias"]) + cc["excluir"]
    token = None if completo else _estado(con, "listado_token:" + cuenta)
    paginas, apuntados = (1 if completo else cc["paginas_por_pasada"]), 0
    for _ in range(paginas):
        kw = {"userId": "me", "q": q, "maxResults": 500}
        if token:
            kw["pageToken"] = token
        r = ejecutar(svc.users().messages().list(**kw), "cos_correo")
        ids = [m["id"] for m in r.get("messages") or []]
        nuevos = _nuevos(con, cuenta, ids)
        con.executemany("INSERT OR IGNORE INTO pendientes (cuenta, msg_id) VALUES (?, ?)",
                        [(cuenta, i) for i in nuevos])
        apuntados += len(nuevos)
        token = r.get("nextPageToken")
        if not completo:
            _estado(con, "listado_token:" + cuenta, token or "")
        if not token:
            if not completo:
                _estado(con, "listado_completo:" + cuenta, "1")
                _estado(con, "listado_fin:" + cuenta, datetime.datetime.now().isoformat(timespec="seconds"))
            break
    return apuntados


def bajar(con, svc, cuenta, lote, cc, ejecutar, dormir=time.sleep):
    ids = [r[0] for r in con.execute("SELECT msg_id FROM pendientes WHERE cuenta = ? LIMIT ?", (cuenta, lote))]
    hechos, perdidos = 0, 0
    for i in ids:
        try:
            msg = ejecutar(svc.users().messages().get(userId="me", id=i, format="full"), "cos_correo")
        except Exception as e:
            if "404" in str(e) or "not found" in str(e).lower():
                con.execute("DELETE FROM pendientes WHERE cuenta = ? AND msg_id = ?", (cuenta, i))
                perdidos += 1
                continue
            raise
        guardar(con, fila(cuenta, msg, cc["max_cuerpo"]))
        hechos += 1
        if cc["pausa_s"]:
            dormir(cc["pausa_s"])
    return hechos, perdidos


def recuento(con, cuenta):
    g = con.execute("SELECT COUNT(*), MIN(fecha), MAX(fecha) FROM correos WHERE cuenta = ?", (cuenta,)).fetchone()
    p = con.execute("SELECT COUNT(*) FROM pendientes WHERE cuenta = ?", (cuenta,)).fetchone()[0]
    return {"guardados": g[0], "desde": (g[1] or "")[:10], "hasta": (g[2] or "")[:10], "pendientes": p,
            "listado_completo": _estado(con, "listado_completo:" + cuenta) == "1"}


def _lote(cc, ahora, ligera):
    if ligera:
        return 20
    h = ahora.strftime("%H:%M")
    return cc["lote_noche"] if cc["noche_desde"] <= h < cc["noche_hasta"] else cc["lote_dia"]


def _legado(carpeta_scripts=None):
    carpeta = carpeta_scripts or rutas.drive(rutas.LEGADO["scripts"])
    if carpeta not in sys.path:
        sys.path.insert(0, carpeta)
    import mail_digest
    from gmail_cuota import ejecutar
    from config import load_config
    return mail_digest, ejecutar, load_config


def pasada(con=None, carpeta_scripts=None, ahora=None, cfg=None, servicios=None, ejecutar=None,
           dormir=time.sleep):
    """Una pasada del pipeline. En las ligeras solo lo nuevo de los dos últimos días."""
    ahora = ahora or datetime.datetime.now()
    cfg = cfg or cos_config.cargar()
    ligera = os.environ.get("AICOS_PASADA") == "ligera"
    if servicios is None:
        md, ejecutar, load_config = _legado(carpeta_scripts)
        cuentas = load_config()["mail_accounts"]
        servicios = {k: md.get_service(k, a["email"]) for k, a in cuentas.items() if md.token_listo(k)}
    ejecutar = ejecutar or (lambda req, que="": req.execute())
    propia = con is None
    con = con or conectar()
    try:
        return _pasada(con, servicios, cfg["correo"], ahora, ligera, ejecutar, dormir)
    finally:
        if propia:
            con.close()


def _pasada(con, servicios, cc, ahora, ligera, ejecutar, dormir=time.sleep):
    out, errores = {"ok": True}, []
    for cuenta, svc in servicios.items():
        try:
            if ligera and _estado(con, "listado_completo:" + cuenta) != "1":
                pass                                    # el listado inicial, solo en completas
            else:
                listar(con, svc, cuenta, cc, ejecutar)
            hechos, perdidos = bajar(con, svc, cuenta, _lote(cc, ahora, ligera), cc, ejecutar, dormir)
            r = recuento(con, cuenta)
            out[cuenta] = "%d guardados (%s a %s), %d pendientes%s, +%d" % (
                r["guardados"], r["desde"] or "-", r["hasta"] or "-", r["pendientes"],
                "" if r["listado_completo"] else ", listado sin terminar", hechos)
        except Exception as e:
            errores.append("%s: %s" % (cuenta, e))
    if errores:
        out.update(ok=False, motivo="; ".join(errores)[:300])
    return out


# ------------------------------------------------------------------ búsqueda
def _consulta_fts(consulta):
    palabras = [w for w in re.findall(r"[\w@.\-]+", consulta, re.UNICODE) if len(w) > 1]
    return " ".join('"%s"' % w.replace('"', "") for w in palabras), palabras


def buscar(con, consulta, cuentas=None, desde=None, max_hilos=20):
    """{cuenta: [hilo, ...]}; cada hilo = lista de mensajes por fecha. Hilos más recientes primero."""
    q, palabras = _consulta_fts(consulta)
    if not palabras:
        return {}
    filtros, args = [], []
    if cuentas:
        filtros.append("c.cuenta IN (%s)" % ",".join("?" * len(cuentas)))
        args += list(cuentas)
    if desde:
        filtros.append("c.fecha >= ?")
        args.append(desde)
    donde = (" AND " + " AND ".join(filtros)) if filtros else ""
    if tiene_fts(con):
        sql = ("SELECT DISTINCT c.cuenta, c.thread_id, MAX(c.fecha) f FROM correos_fts "
               "JOIN correos c ON c.rowid = correos_fts.rowid WHERE correos_fts MATCH ?%s "
               "GROUP BY c.cuenta, c.thread_id ORDER BY f DESC LIMIT ?" % donde)
        hilos = con.execute(sql, [q] + args + [max_hilos]).fetchall()
    else:
        like = " AND ".join("(c.asunto LIKE ? OR c.de LIKE ? OR c.para LIKE ? OR c.cuerpo LIKE ?)"
                            for _ in palabras)
        largs = []
        for w in palabras:
            largs += ["%" + w + "%"] * 4
        sql = ("SELECT c.cuenta, c.thread_id, MAX(c.fecha) f FROM correos c WHERE %s%s "
               "GROUP BY c.cuenta, c.thread_id ORDER BY f DESC LIMIT ?" % (like, donde))
        hilos = con.execute(sql, largs + args + [max_hilos]).fetchall()
    out = {}
    for h in hilos:
        msgs = [dict(r) for r in con.execute(
            "SELECT * FROM correos WHERE cuenta = ? AND thread_id = ? ORDER BY fecha", (h[0], h[1]))]
        out.setdefault(h[0], []).append(msgs)
    return out


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")[:40] or "busqueda"


def informe(con, job, resultado, ahora=None, max_cuerpo=1500):
    ahora = ahora or datetime.datetime.now()
    lin = ["# Búsqueda en el archivo de correo: «%s»" % job.get("consulta"), "",
           "_%s · archivo local del Mac, solo lectura. Los textos van recortados a %d caracteres; "
           "el hilo entero se trae con un job traer_correo y su thread_id._" % (
               ahora.strftime("%d/%m/%Y %H:%M"), max_cuerpo), ""]
    for cuenta in job.get("cuentas") or sorted({r[0] for r in con.execute("SELECT DISTINCT cuenta FROM correos")}):
        r = recuento(con, cuenta)
        hilos = resultado.get(cuenta) or []
        lin.append("## Cuenta %s: %d hilo(s)" % (cuenta, len(hilos)))
        lin.append("_Archivo: %d correos del %s al %s%s._" % (
            r["guardados"], r["desde"] or "-", r["hasta"] or "-",
            "" if r["listado_completo"] and not r["pendientes"] else
            ", carga inicial sin terminar (%d pendientes): puede faltar algo" % r["pendientes"]))
        lin.append("")
        for msgs in hilos:
            lin.append("### %s" % (msgs[-1]["asunto"] or "(sin asunto)"))
            lin.append("thread_id `%s` · %d mensaje(s)" % (msgs[0]["thread_id"], len(msgs)))
            for m in msgs:
                lin.append("")
                lin.append("**%s · %s → %s**" % ((m["fecha"] or "")[:16].replace("T", " "), m["de"], m["para"]))
                if m.get("adjuntos"):
                    lin.append("Adjuntos: " + ", ".join(json.loads(m["adjuntos"])))
                cuerpo = (m["cuerpo"] or "").strip()
                lin.append("")
                lin.append(cuerpo[:max_cuerpo] + (" […]" if len(cuerpo) > max_cuerpo else ""))
            lin.append("")
    return "\n".join(lin) + "\n"


def procesar_job(job, carpeta_salida, con=None, ahora=None):
    """Job buscar_correo -> fichero .md en carpeta_salida. Devuelve la ruta."""
    ahora = ahora or datetime.datetime.now()
    if not str(job.get("consulta") or "").strip():
        raise ValueError("buscar_correo sin 'consulta'")
    propia = con is None
    con = con or conectar()
    try:
        cuentas = job.get("cuentas") or None
        res = buscar(con, job["consulta"], cuentas, job.get("desde"), int(job.get("max_hilos") or 20))
        os.makedirs(carpeta_salida, exist_ok=True)
        ruta = os.path.join(carpeta_salida, "%s_busqueda_correo_%s.md" % (
            ahora.strftime("%Y%m%d_%H%M"), _slug(job["consulta"])))
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            f.write(informe(con, job, res, ahora))
        os.replace(ruta + ".tmp", ruta)
        return {"fichero": os.path.basename(ruta), "hilos": sum(len(v) for v in res.values())}
    finally:
        if propia:
            con.close()
