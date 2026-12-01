"""WhatsApp como entrada del CoS (S9, 01/12/2026). Sustituirá a whatsapp_triage.py.

Qué cambia respecto al script viejo, y por qué (caso Robin Callegari):
  - El viejo no guardaba nada: releía la base de WhatsApp en cada pasada, 54 mensajes
    como mucho y una sola sesión por identificador (fetchone). Aquí cada mensaje de un
    chat incluido se GUARDA en la base del CoS la primera vez que se ve, y ya no depende
    de lo que WhatsApp Desktop conserve en local.
  - Una persona puede tener varias sesiones (identificador nuevo @lid y teléfono
    @s.whatsapp.net). Se leen TODAS las sesiones de cada identificador y las que
    Benjamin haya confirmado como la misma persona (config whatsapp.equivalencias).
    Unir por parecido de nombre no se hace sola: el diagnóstico propone, Benjamin confirma.
  - El dossier lleva toda la conversación desde la última respuesta de Benjamin, más
    unos mensajes anteriores de contexto.
Lo que no cambia: la lista blanca la lleva Benjamin en WhatsApp_Chats.xlsx y lo que no
está en ella no se lee nunca. La base de WhatsApp se copia y se abre la copia en solo
lectura. Nunca se envía nada (S1).
Compatible con Python 3.9.
"""
import glob
import os
import shutil
import sqlite3
import tempfile
import unicodedata
from datetime import datetime, timedelta, timezone

from cos import db

APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
CONTENEDORES = os.path.join("~", "Library", "Group Containers", "*[Ww]hats[Aa]pp*")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())


def fecha(v):
    """Segundos desde 2001 -> ISO local. Valores basura -> None."""
    try:
        f = float(v)
        if not 0 < f < 3.2e9:
            return None
        return (APPLE_EPOCH + timedelta(seconds=f)).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        return None


def localizar():
    hits = glob.glob(os.path.join(os.path.expanduser(CONTENEDORES), "ChatStorage.sqlite"))
    return hits[0] if hits else None


def copia_lectura(ruta):
    """Copia la base con su -wal/-shm a una carpeta temporal. (carpeta, ruta de la copia)."""
    tmp = tempfile.mkdtemp(prefix="cos_wa_")
    for suf in ("", "-wal", "-shm"):
        if os.path.exists(ruta + suf):
            shutil.copy2(ruta + suf, os.path.join(tmp, "c.sqlite" + suf))
    return tmp, os.path.join(tmp, "c.sqlite")


def _columnas(cur, tabla):
    return [r[1] for r in cur.execute("PRAGMA table_info(%s)" % tabla)]


def _tablas(cur):
    return [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]


# ------------------------------------------------------------------ lista blanca
def lista_blanca(ruta, ws_validos=("EPH", "WM", "NEX")):
    """{jid: {chat, ws, tipo}} de WhatsApp_Chats.xlsx. Solo incluir = si con ws válido."""
    from openpyxl import load_workbook
    wb = load_workbook(ruta, read_only=True, data_only=True)
    try:
        filas = list(wb["Chats"].iter_rows(values_only=True))
    finally:
        wb.close()
    cab = [str(c or "").strip().lower() for c in filas[0]]
    out = {}
    for r in filas[1:]:
        d = dict(zip(cab, list(r) + [None] * (len(cab) - len(r))))
        jid = str(d.get("jid") or "").strip()
        w = str(d.get("ws") or "").strip().upper()
        if _norm(d.get("incluir")) != "si" or w not in ws_validos or not jid:
            continue
        out[jid] = {"chat": str(d.get("chat") or jid).strip(), "ws": w, "tipo": str(d.get("tipo") or "")}
    return out


# ------------------------------------------------------------------ lectura
def sesiones(cur, jid):
    """TODAS las sesiones con ese identificador (el script viejo tomaba solo una)."""
    return [r[0] for r in cur.execute(
        "SELECT Z_PK FROM ZWACHATSESSION WHERE ZCONTACTJID = ? ORDER BY Z_PK", (jid,))]


def mensajes(cur, pk_sesion, nombre_chat="", es_grupo=False):
    """Todos los mensajes de una sesión, del más antiguo al más nuevo. Sin tope.

    Autor: en un chat de persona, el nombre del chat. En un grupo, el nombre del miembro
    (agenda, nombre de perfil o su número). ZWAMESSAGE.ZPUSHNAME no se usa: en la base
    real del 01/12 trae una cadena codificada (p. ej. «CMPR/9UG…»), no un nombre.
    """
    cm = _columnas(cur, "ZWAMESSAGE")
    tablas = _tablas(cur)
    autor = "''"
    union = ""
    if es_grupo and "ZGROUPMEMBER" in cm and "ZWAGROUPMEMBER" in tablas:
        cg = _columnas(cur, "ZWAGROUPMEMBER")
        partes = ["NULLIF(g.%s, '')" % c for c in ("ZCONTACTNAME", "ZFIRSTNAME") if c in cg]
        union = "LEFT JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER"
        if ("ZWAPROFILEPUSHNAME" in tablas and "ZMEMBERJID" in cg
                and {"ZJID", "ZPUSHNAME"} <= set(_columnas(cur, "ZWAPROFILEPUSHNAME"))):
            partes.append("NULLIF(p.ZPUSHNAME, '')")
            union += " LEFT JOIN ZWAPROFILEPUSHNAME p ON p.ZJID = g.ZMEMBERJID"
        if "ZMEMBERJID" in cg:
            partes.append("g.ZMEMBERJID")
        autor = "COALESCE(%s, '')" % ", ".join(partes) if partes else "''"
    tipo = "m.ZMESSAGETYPE" if "ZMESSAGETYPE" in cm else "0"
    titulo = "NULL"
    if "ZMEDIAITEM" in cm and "ZWAMEDIAITEM" in tablas and "ZTITLE" in _columnas(cur, "ZWAMEDIAITEM"):
        titulo = "mi.ZTITLE"
        union += " LEFT JOIN ZWAMEDIAITEM mi ON mi.Z_PK = m.ZMEDIAITEM"
    out = []
    for pk, yo, f, texto, t, a, adj in cur.execute(
            "SELECT m.Z_PK, m.ZISFROMME, m.ZMESSAGEDATE, m.ZTEXT, %s, %s, %s FROM ZWAMESSAGE m %s "
            "WHERE m.ZCHATSESSION = ? ORDER BY m.ZMESSAGEDATE, m.Z_PK" % (tipo, autor, titulo, union),
            (pk_sesion,)):
        if t == 6:                      # aviso de sistema del grupo, no es un mensaje
            continue
        iso = fecha(f)
        if iso is None:
            continue
        txt = (texto or "").strip()
        if yo:
            quien = "Benjamin"
        elif es_grupo:
            quien = str(a).split("@")[0] if a else "?"
        else:
            quien = nombre_chat
        out.append({"pk": pk, "fecha": iso, "de_benjamin": bool(yo), "autor": quien,
                    "texto": txt or None, "sin_texto": not txt, "tipo": t,
                    "adjunto": (str(adj).strip() or None) if adj else None})
    return out


# ------------------------------------------------------------------ guardar
def guardar(con, chat_id, jid, info, lista):
    """Guarda lo que aún no estaba. Devuelve cuántos mensajes nuevos entran."""
    ahora = db.ahora()
    nuevos = 0
    with db.transaccion(con):
        con.execute("INSERT INTO wa_chats (jid, chat_id, nombre, ws, tipo) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(jid) DO UPDATE SET chat_id = excluded.chat_id, nombre = excluded.nombre, "
                    "ws = excluded.ws, tipo = excluded.tipo",
                    (jid, chat_id, info.get("chat"), info["ws"], info.get("tipo")))
        for m in lista:
            c = con.execute(
                "INSERT OR IGNORE INTO wa_mensajes (chat_id, jid, pk, fecha, de_benjamin, autor, texto, "
                "sin_texto, guardado, tipo, adjunto) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (chat_id, jid, m["pk"], m["fecha"], 1 if m["de_benjamin"] else 0, m["autor"],
                 m["texto"], 1 if m["sin_texto"] else 0, ahora, m.get("tipo"), m.get("adjunto")))
            nuevos += c.rowcount
            if not c.rowcount:            # ya estaba: se completan datos derivados, el texto no se toca
                con.execute("UPDATE wa_mensajes SET tipo = COALESCE(tipo, ?), adjunto = COALESCE(adjunto, ?), "
                            "autor = ? WHERE jid = ? AND pk = ? AND (tipo IS NULL OR autor IS NOT ? "
                            "OR (adjunto IS NULL AND ? IS NOT NULL))",
                            (m.get("tipo"), m.get("adjunto"), m["autor"], jid, m["pk"], m["autor"],
                             m.get("adjunto")))
    return nuevos


def sincronizar(con, cfg, raiz_drive, ruta_db=None):
    """Lee los chats de la lista blanca y guarda sus mensajes. Devuelve el recuento."""
    ruta_db = ruta_db or localizar()
    if not ruta_db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop"}
    w = cfg["whatsapp"]
    blancos = lista_blanca(os.path.join(raiz_drive, w["lista_blanca"]), tuple(w["ws_validos"]))
    try:
        tmp, copia = copia_lectura(ruta_db)
    except PermissionError:
        return {"ok": False, "motivo": "macOS no deja leer ChatStorage.sqlite (falta Acceso total al disco)"}
    res = {"ok": True, "chats": 0, "sesiones": 0, "mensajes_nuevos": 0, "sin_sesion": []}
    try:
        wa = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        cur = wa.cursor()
        for jid, info in blancos.items():
            encontrado = False
            for j in [jid] + list(w["equivalencias"].get(jid, [])):
                for pk in sesiones(cur, j):
                    encontrado = True
                    res["sesiones"] += 1
                    res["mensajes_nuevos"] += guardar(con, jid, j, info, mensajes(
                        cur, pk, info["chat"], es_grupo=jid.endswith("@g.us")))
            if encontrado:
                res["chats"] += 1
            else:
                res["sin_sesion"].append(info["chat"])
        wa.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res["mensajes_guardados"] = con.execute("SELECT COUNT(*) FROM wa_mensajes").fetchone()[0]
    return res


# ------------------------------------------------------------------ dossier
def conversacion(con, chat_id, previo=20):
    """Toda la conversación desde la última respuesta de Benjamin, y `previo` mensajes
    anteriores de contexto. Las sesiones de la misma persona salen unidas y en orden."""
    filas = [dict(f) for f in con.execute(
        "SELECT fecha, de_benjamin, autor, texto, sin_texto, tipo, adjunto, jid, pk FROM wa_mensajes "
        "WHERE chat_id = ? ORDER BY fecha, n", (chat_id,))]
    ultimo_mio = max([i for i, m in enumerate(filas) if m["de_benjamin"]] or [-1])
    desde = max(0, ultimo_mio - previo + 1) if ultimo_mio >= 0 else 0
    return filas[desde:], sum(1 for m in filas[ultimo_mio + 1:] if not m["de_benjamin"])


# ------------------------------------------------------------------ exportación para los chats
# 01/12/2026 (S9): una sesión de chat no pudo sacar el correo que Robin mandó por WhatsApp
# porque lo único legible en Drive era el veredicto del Scan, que cita solo el último
# mensaje. Las sesiones (con o sin Mac) no llegan a ~/.aicos: necesitan una copia legible.
# Un fichero por empresa (S4), en su WS_, sobrescrito en cada pasada, en markdown porque
# el conector de Drive no lee .json (L68 del inventario).
EXPORT_NOMBRE = "whatsapp_conversaciones.md"
EXPORT_DIAS = 60
EXPORT_MINIMO = 40


def _linea(m):
    hora = m["fecha"][8:10] + "/" + m["fecha"][5:7] + " " + m["fecha"][11:16]
    if m["texto"]:
        cuerpo = " ".join(m["texto"].split())
    else:
        cuerpo = "[adjunto%s%s, el CoS no lo puede leer]" % (
            (" «%s»" % m["adjunto"]) if m.get("adjunto") else "",
            (" tipo %s" % m["tipo"]) if m.get("tipo") is not None else "")
    return "- %s · %s: %s" % (hora, m["autor"] or "?", cuerpo)


def exportar(con, raiz, dias=EXPORT_DIAS, minimo=EXPORT_MINIMO, ahora=None):
    """Escribe WS_<empresa>/whatsapp_conversaciones.md. Devuelve {empresa: chats}.

    Por chat: todo lo de los últimos `dias` días y, si eso da menos de `minimo`
    mensajes, los `minimo` últimos. Un chat solo va al fichero de su empresa.
    """
    from cos import rutas
    ahora = ahora or datetime.now()
    limite = (ahora - timedelta(days=dias)).isoformat(timespec="seconds")
    chats = con.execute("SELECT DISTINCT chat_id, nombre, ws FROM wa_chats WHERE chat_id = jid").fetchall()
    por_ws = {}
    for chat_id, nombre, ws in chats:
        filas = [dict(f) for f in con.execute(
            "SELECT fecha, autor, texto, sin_texto, tipo, adjunto FROM wa_mensajes "
            "WHERE chat_id = ? ORDER BY fecha, n", (chat_id,))]
        if not filas:
            continue
        recientes = [m for m in filas if m["fecha"] >= limite]
        if len(recientes) < minimo:
            recientes = filas[-minimo:]
        por_ws.setdefault(ws, []).append((filas[-1]["fecha"], nombre or chat_id, len(filas), recientes))
    hechos = {}
    for ws, carpeta in rutas.WORKSPACES.items():
        destino = os.path.join(raiz, carpeta)
        if not os.path.isdir(destino):
            continue                          # S7: sin carpeta no se inventa una
        lista = sorted(por_ws.get(ws, []), reverse=True)
        L = ["# WhatsApp · %s" % ws, "",
             "Generado %s por el programa cos (~/cos, cos/whatsapp.py) desde la base del CoS. "
             "Se sobrescribe en cada pasada: no lo edites. Solo chats de WhatsApp_Chats.xlsx con ws = %s. "
             "Por chat, los últimos %d días (o los %d últimos mensajes si hay menos). "
             "Lo que es adjunto se nombra, no se lee." % (ahora.strftime("%d/%m/%Y %H:%M"), ws, dias, minimo), ""]
        for ultimo, nombre, total, mensajes in lista:
            L += ["## %s" % nombre, "",
                  "%d mensajes guardados; aquí %d, desde el %s." % (
                      total, len(mensajes), mensajes[0]["fecha"][:10]), ""]
            L += [_linea(m) for m in mensajes] + [""]
        if not lista:
            L.append("_Sin chats de esta empresa en la base._")
        ruta = os.path.join(destino, EXPORT_NOMBRE)
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
        os.replace(tmp, ruta)
        hechos[ws] = len(lista)
    return hechos


def pasada(raiz=None, ruta_base=None, ruta_db=None, cfg=None):
    """Lo que corre en cada pasada del pipeline: guardar y exportar. Nunca lanza."""
    from cos import config, db, rutas
    try:
        cfg = cfg or config.cargar()
        raiz = raiz or rutas.DRIVE_AICOS
        con = db.conectar(ruta_base)
        try:
            r = sincronizar(con, cfg, raiz, ruta_db=ruta_db)
            if r.get("ok"):
                r["exportados"] = exportar(con, raiz)
                r["sin_sesion"] = len(r.get("sin_sesion") or [])
            return r
        finally:
            con.close()
    except Exception as e:
        return {"ok": False, "motivo": "%s: %s" % (type(e).__name__, e)}


# ------------------------------------------------------------------ parejas @lid <-> teléfono
def telefonos_de(carpeta, lids):
    """{lid: [jid de teléfono]} según la agenda de WhatsApp (ContactsV2.sqlite).

    No depende del nombre del contacto. Tolerante con el esquema: busca la fila por la
    columna ZLID y toma de ella cualquier valor con forma de identificador de teléfono.
    Devuelve también las columnas de la tabla, para saber qué había si no encuentra nada.
    """
    ruta = os.path.join(carpeta, "ContactsV2.sqlite")
    out = {"columnas": [], "parejas": {}}
    if not os.path.exists(ruta):
        return out
    tmp, copia = copia_lectura(ruta)
    try:
        x = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        cur = x.cursor()
        if "ZWAADDRESSBOOKCONTACT" not in _tablas(cur):
            return out
        cols = _columnas(cur, "ZWAADDRESSBOOKCONTACT")
        out["columnas"] = cols
        if "ZLID" not in cols:
            return out
        for lid in lids:
            numero = lid.split("@")[0]
            hallados = []
            for fila in cur.execute("SELECT * FROM ZWAADDRESSBOOKCONTACT WHERE ZLID IN (?, ?)",
                                    (lid, numero)):
                for col, v in zip(cols, fila):
                    if not isinstance(v, str) or col in ("ZLID", "ZLIDHASH"):
                        continue
                    v = v.strip()
                    if v.endswith("@s.whatsapp.net"):
                        hallados.append(v)
                    elif col in ("ZWHATSAPPID", "ZPHONENUMBER"):
                        digitos = "".join(ch for ch in v if ch.isdigit())
                        if len(digitos) >= 8:
                            hallados.append(digitos + "@s.whatsapp.net")
            if hallados:
                out["parejas"][lid] = sorted(set(hallados))
        x.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ------------------------------------------------------------------ diagnóstico
def diagnostico(blancos, ruta_db=None, detalle_de=("robin",)):
    """Solo metadatos: recuentos, fechas y nombres de columnas. Nunca el texto de un
    mensaje. Responde a las dos hipótesis de S9:
      H1 la historia vive en otra sesión de la misma persona (teléfono frente a @lid);
      H2 WhatsApp Desktop solo guarda en local una parte del historial."""
    ruta_db = ruta_db or localizar()
    if not ruta_db:
        return {"ok": False, "motivo": "no encuentro la base de WhatsApp Desktop"}
    out = {"ok": True, "base": os.path.basename(os.path.dirname(ruta_db)), "ficheros": [],
           "columnas_con_lid": {}}
    carpeta = os.path.dirname(ruta_db)
    try:
        tmp, copia = copia_lectura(ruta_db)
    except PermissionError:
        return {"ok": False, "motivo": "macOS no deja leer ChatStorage.sqlite (falta Acceso total al disco)"}
    try:
        # ¿Guarda WhatsApp en algún sitio la pareja identificador nuevo <-> teléfono?
        for f in sorted(glob.glob(os.path.join(carpeta, "*.sqlite"))):
            item = {"nombre": os.path.basename(f), "bytes": os.path.getsize(f),
                    "modificado": datetime.fromtimestamp(os.path.getmtime(f)).isoformat(timespec="minutes")}
            out["ficheros"].append(item)
            try:
                t2, c2 = copia_lectura(f)
                try:
                    x = sqlite3.connect("file:%s?mode=ro" % c2, uri=True)
                    xc = x.cursor()
                    for t in _tablas(xc):
                        cols = [c for c in _columnas(xc, t) if "LID" in c.upper()]
                        if cols or "LID" in t.upper():
                            n = xc.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                            out["columnas_con_lid"]["%s:%s" % (item["nombre"], t)] = {
                                "columnas": cols or _columnas(xc, t), "filas": n}
                    x.close()
                finally:
                    shutil.rmtree(t2, ignore_errors=True)
            except Exception as e:
                item["error"] = str(e)[:120]

        wa = sqlite3.connect("file:%s?mode=ro" % copia, uri=True)
        cur = wa.cursor()
        cs = _columnas(cur, "ZWACHATSESSION")
        cm = _columnas(cur, "ZWAMESSAGE")
        out["columnas_sesion"] = cs
        out["columnas_mensaje"] = cm
        tot = cur.execute("SELECT COUNT(*), MIN(ZMESSAGEDATE), MAX(ZMESSAGEDATE) FROM ZWAMESSAGE "
                          "WHERE ZMESSAGEDATE > 0").fetchone()
        out["mensajes_en_local"] = {"total": tot[0], "primero": fecha(tot[1]), "ultimo": fecha(tot[2])}
        por_mes = {}
        for (f,) in cur.execute("SELECT ZMESSAGEDATE FROM ZWAMESSAGE WHERE ZMESSAGEDATE > 0"):
            iso = fecha(f)
            if iso:
                por_mes[iso[:7]] = por_mes.get(iso[:7], 0) + 1
        out["mensajes_por_mes"] = dict(sorted(por_mes.items())[-18:])
        out["sesiones_total"] = cur.execute("SELECT COUNT(*) FROM ZWACHATSESSION").fetchone()[0]

        nombre_col = "ZPARTNERNAME" if "ZPARTNERNAME" in cs else None

        def resumen(pk):
            n, a, b, con_texto, mios = cur.execute(
                "SELECT COUNT(*), MIN(ZMESSAGEDATE), MAX(ZMESSAGEDATE), "
                "SUM(CASE WHEN ZTEXT IS NOT NULL AND ZTEXT != '' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN ZISFROMME = 1 THEN 1 ELSE 0 END) FROM ZWAMESSAGE "
                "WHERE ZCHATSESSION = ?", (pk,)).fetchone()
            return {"sesion": pk, "mensajes": n, "primero": fecha(a), "ultimo": fecha(b),
                    "con_texto": con_texto or 0, "de_benjamin": mios or 0}

        todas = []
        if nombre_col:
            todas = cur.execute("SELECT Z_PK, ZCONTACTJID, %s FROM ZWACHATSESSION "
                                "WHERE ZCONTACTJID IS NOT NULL" % nombre_col).fetchall()
        agenda = telefonos_de(carpeta, [j for j in blancos if j.endswith("@lid")])
        out["agenda_columnas"] = agenda["columnas"]
        chats = []
        for jid, info in blancos.items():
            c = {"chat": info["chat"], "ws": info["ws"], "jid_tipo": jid.split("@")[-1],
                 "sesiones": [resumen(pk) for pk in sesiones(cur, jid)], "mismo_nombre": [],
                 "mensajes_suyos_en_otras_sesiones": [], "sesion_del_telefono": []}
            propias = {s["sesion"] for s in c["sesiones"]}
            c["telefono_en_agenda"] = bool(agenda["parejas"].get(jid))
            for tel in agenda["parejas"].get(jid, []):       # la pareja que da WhatsApp, sin nombres
                for pk in sesiones(cur, tel):
                    r = resumen(pk)
                    r["jid"] = tel
                    c["sesion_del_telefono"].append(r)
            if not jid.endswith("@g.us"):
                clave = _norm(info["chat"])
                for pk, j2, nom in todas:
                    if pk in propias or not clave or _norm(nom) != clave:
                        continue
                    if str(j2).split("@")[-1] not in ("lid", "s.whatsapp.net"):
                        continue
                    r = resumen(pk)
                    r["jid_tipo"] = str(j2).split("@")[-1]
                    r["jid"] = j2
                    c["mismo_nombre"].append(r)
                # mensajes con ese identificador guardados bajo otra sesión
                for col in ("ZFROMJID", "ZTOJID"):
                    if col in cm:
                        for pk, n in cur.execute(
                                "SELECT ZCHATSESSION, COUNT(*) FROM ZWAMESSAGE WHERE %s = ? "
                                "GROUP BY ZCHATSESSION" % col, (jid,)):
                            if pk not in propias:
                                c["mensajes_suyos_en_otras_sesiones"].append(
                                    {"sesion": pk, "columna": col, "mensajes": n})
            if any(d in _norm(info["chat"]) for d in detalle_de):
                c["linea_de_tiempo"] = []
                for pk in sorted(propias | {s["sesion"] for s in c["mismo_nombre"]}
                                 | {s["sesion"] for s in c["sesion_del_telefono"]}):
                    for f, yo, texto, t in cur.execute(
                            "SELECT ZMESSAGEDATE, ZISFROMME, ZTEXT, %s FROM ZWAMESSAGE "
                            "WHERE ZCHATSESSION = ? ORDER BY ZMESSAGEDATE"
                            % ("ZMESSAGETYPE" if "ZMESSAGETYPE" in cm else "0"), (pk,)):
                        c["linea_de_tiempo"].append({"sesion": pk, "fecha": fecha(f), "de_benjamin": bool(yo),
                                                     "tipo": t, "caracteres": len(texto or "")})
                c["linea_de_tiempo"] = c["linea_de_tiempo"][-80:]
            chats.append(c)
        wa.close()
        out["chats"] = chats
        out["resumen"] = {
            "chats_en_lista": len(blancos),
            "sin_sesion": [c["chat"] for c in chats if not c["sesiones"]],
            "con_varias_sesiones_del_mismo_jid": [c["chat"] for c in chats if len(c["sesiones"]) > 1],
            "con_otra_sesion_del_mismo_nombre": [c["chat"] for c in chats if c["mismo_nombre"]],
            "lid_con_telefono_en_agenda": sum(1 for c in chats if c["telefono_en_agenda"]),
            "con_sesion_aparte_en_el_telefono": [c["chat"] for c in chats if c["sesion_del_telefono"]],
            "equivalencias_propuestas": {j: sorted({s["jid"] for s in c["sesion_del_telefono"]})
                                         for j, c in zip(blancos, chats) if c["sesion_del_telefono"]},
            "con_mensajes_en_otras_sesiones": [c["chat"] for c in chats if c["mensajes_suyos_en_otras_sesiones"]],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out
