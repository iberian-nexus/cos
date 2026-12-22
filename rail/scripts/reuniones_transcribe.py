#!/usr/bin/env python3
"""AI-CoS — transcripcion local de reuniones (02/09/2026).

Benjamin deja un audio en 00_Global/reuniones/entrada/ y el Mac lo transcribe
con whisper.cpp EN LOCAL. El audio nunca sale de su maquina: con NDAs de por
medio (ChargeSafe, Compass) esa es la razon principal de elegir esta via y no
un conector de reuniones.

NO BLOQUEA EL PIPELINE. Una reunion de una hora tarda minutos en transcribir y
el pipeline corre cada 30; si se hiciera en linea, una grabacion larga dejaria
sin correr el resto de etapas. Aqui se lanza un proceso SUELTO (sesion propia,
sobrevive a que el pipeline termine) y cada pasada posterior solo comprueba si
ya acabo. Un fichero por vez.

El candado vive en ~/.aicos (LOCAL, no sincronizado). Un candado dentro del
Drive lo verian todas las maquinas y llegaria tarde o pronto con retraso de
sync: seria un candado que miente.
"""
import datetime, json, os, re, shutil, subprocess, unicodedata

from config import AICOS_ROOT, log

BASE = os.path.join(AICOS_ROOT, "5_Reuniones")  # D9
ENTRADA = os.path.join(BASE, "entrada")
PROCESADO = os.path.join(BASE, "procesado")
ERROR = os.path.join(BASE, "error")
ACUSES = os.path.join(BASE, "acuses")
INDICE = os.path.join(AICOS_ROOT, "00_Global", "reuniones_index.json")

LOCAL = os.path.expanduser("~/.aicos/whisper")
LOCK = os.path.join(LOCAL, "en_curso.json")

AUDIO = (".wav", ".m4a", ".mp3", ".mp4", ".aac", ".flac", ".ogg", ".opus", ".webm", ".mov")
# 15/09/2026: Benjamin tiene muchas reuniones y varias ya le llegan transcritas
# (notas de Gemini, Teams, etc.). Subir el audio para volver a transcribir lo que
# ya esta escrito es pagar dos veces y perder calidad: la transcripcion ajena suele
# venir con hablantes identificados. Si en entrada/ hay texto, se indexa tal cual.
TEXTO = (".md", ".txt", ".vtt", ".srt")
MAX_INTENTOS = 3

BINARIOS = ["whisper-cpp", "whisper-cli", "/opt/homebrew/bin/whisper-cpp",
            "/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cpp"]
MODELO_DEF = os.path.expanduser("~/.aicos/models/ggml-large-v3-q5_0.bin")
FFMPEG = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg", "ffmpeg"]
MODELOS_ALT = ["~/.aicos/models", "~/models", "/opt/homebrew/share/whisper-cpp/models"]


def _buscar(candidatos):
    for c in candidatos:
        if os.path.isabs(c):
            if os.access(c, os.X_OK):
                return c
        else:
            w = shutil.which(c)
            if w:
                return w
    return None


def _cfg():
    try:
        from config import load_config
        return (load_config().get("whisper") or {})
    except Exception:
        return {}


def _bin():
    for c in (_cfg().get("bin"),) + tuple(BINARIOS):
        if not c:
            continue
        if os.path.isabs(c) and os.access(c, os.X_OK):
            return c
        w = shutil.which(c)
        if w:
            return w
    return None


def _modelo():
    m = _cfg().get("modelo")
    if m and os.path.exists(os.path.expanduser(m)):
        return os.path.expanduser(m)
    if os.path.exists(MODELO_DEF):
        return MODELO_DEF
    # cualquier ggml-*.bin en las rutas habituales: el modelo exacto da igual
    for d in MODELOS_ALT:
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        cands = sorted(f for f in os.listdir(d) if f.startswith("ggml-") and f.endswith(".bin"))
        if cands:
            return os.path.join(d, cands[0])
    return None


def _vivo(pid):
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _tipo(nombre):
    """Nota de voz dictada por Benjamin vs. grabacion de una reunion.
    Se decide por el prefijo del fichero porque es lo unico que el CoS puede
    saber ANTES de transcribir; el consumidor puede corregirlo leyendo el texto."""
    n = nombre.lower()
    return "nota" if n.startswith(("nota", "tarea", "memo")) else "reunion"


IDIOMAS = {"es","en","de","fr","it","pt","ca","nl","sv","no","da","pl","ro","ru","zh","ja"}
IDIOMA_DEF = "es"

def _idioma(nombre):
    """El idioma lo fija Benjamin en el NOMBRE del fichero. Antes se pasaba
    `-l auto` y whisper lo deducia de los primeros 30 segundos: el 07/09 tres
    reuniones enteras salieron en noruego inventado ("Takk for at du sa med"
    x1888) porque el audio empezaba con ruido. Detectar mal el idioma no
    degrada la transcripcion, la destruye.

    Convenciones aceptadas, por orden:
      `[es]` en cualquier parte   -> ese idioma (tambien `[auto]`, bajo tu riesgo)
      sufijo final `_ES` / `-ES`  -> ese idioma (MAYUSCULAS y ultimo token)
    Si no hay marca, se usa IDIOMA_DEF. Nunca se vuelve a `auto` por defecto.

    El sufijo se exige en mayusculas y al final a proposito: en minusculas,
    `de` y `en` son palabras corrientes en castellano ("Reunion_de_Aramark")
    y cualquier reunion acabaria transcrita en aleman."""
    base = os.path.splitext(nombre)[0]
    m = re.search(r"\[([A-Za-z]{2}|auto)\]", base)
    if m:
        v = m.group(1).lower()
        if v == "auto" or v in IDIOMAS:
            return v, "marca [%s] en el nombre" % v
    m = re.search(r"[_-]([A-Z]{2})$", base)
    if m and m.group(1).lower() in IDIOMAS:
        return m.group(1).lower(), "sufijo _%s" % m.group(1)
    return IDIOMA_DEF, "por defecto (sin marca en el nombre)"


def _repeticion(cuerpo):
    """Proporcion de lineas repetidas. whisper.cpp arrastra el texto anterior
    como prompt: en cuanto alucina una linea se realimenta y la repite hasta
    el final. Medido el 13/09 sobre las 13 transcripciones existentes: tres
    estaban al 99-100% y se habian publicado como buenas."""
    lineas = [l.strip() for l in cuerpo.splitlines() if l.strip()]
    if len(lineas) < 20:
        return 0.0, 0, ""
    unicas = {}
    for l in lineas:
        unicas[l] = unicas.get(l, 0) + 1
    top, n = max(unicas.items(), key=lambda kv: kv[1])
    return 1.0 - (len(unicas) / float(len(lineas))), n, top


UMBRAL_BUCLE = 0.30


def _slug(nombre):
    s = unicodedata.normalize("NFKD", os.path.splitext(nombre)[0])
    s = s.encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return (s or "reunion")[:48]


def _carpetas():
    for d in (BASE, ENTRADA, PROCESADO, ERROR, ACUSES, LOCAL,
              os.path.dirname(MODELO_DEF)):
        os.makedirs(d, exist_ok=True)


def _publicar(job):
    """El .txt de whisper -> documento fechado y legible en reuniones/."""
    txt = job["salida_txt"]
    with open(txt, encoding="utf-8", errors="replace") as f:
        cuerpo = f.read().strip()
    if not cuerpo:
        raise ValueError("whisper devolvio un fichero vacio")
    ts = datetime.datetime.fromtimestamp(job["ts"])
    nombre = "%s_%s.md" % (ts.strftime("%Y%m%d_%H%M"), job["slug"])
    destino = os.path.join(BASE, nombre)
    tipo = _tipo(job["audio_nombre"])
    cab = ("# Transcripcion (%s) — %s\n\n"
           "- Audio origen: `%s`\n- Grabado/depositado: %s\n"
           "- Transcrito: %s\n- Motor: whisper.cpp local (el audio no ha salido del Mac)\n"
           "- Modelo: `%s`\n- Idioma fijado: `%s` (%s)\n\n> Transcripcion automatica sin revisar. "
           "Los nombres propios y las cifras pueden llevar error: contrasta antes de citar.\n\n---\n\n"
           % ("nota de voz" if tipo == "nota" else "reunion",
              job["slug"].replace("_", " "), job["audio_nombre"],
              ts.strftime("%d/%m/%Y %H:%M"),
              datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
              os.path.basename(job["modelo"]),
              job.get("idioma", "?"), job.get("motivo_idioma", "-")))
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(cab + cuerpo + "\n")
    os.replace(tmp, destino)
    origen = os.path.join(ENTRADA, job["audio_nombre"])
    if os.path.exists(origen):
        shutil.move(origen, os.path.join(PROCESADO, job["audio_nombre"]))
    rep, veces, frase = _repeticion(cuerpo)
    return destino, len(cuerpo.split()), rep, veces, frase


def _publicar_texto(nombre):
    """Transcripcion que YA viene escrita (Gemini, Teams, un .vtt): se indexa tal
    cual, con la misma cabecera y el mismo nombre que las que hace whisper, para
    que el resto del CoS no tenga que distinguirlas. El original va a procesado/."""
    src = os.path.join(ENTRADA, nombre)
    with open(src, encoding="utf-8", errors="replace") as f:
        cuerpo = f.read().strip()
    if not cuerpo:
        raise ValueError("el fichero esta vacio")
    ts = datetime.datetime.fromtimestamp(os.path.getmtime(src))
    slug = _slug(nombre)
    destino = os.path.join(BASE, "%s_%s.md" % (ts.strftime("%Y%m%d_%H%M"), slug))
    tipo = _tipo(nombre)
    cab = ("# Transcripcion (%s) — %s\n\n"
           "- Fichero origen: `%s`\n- Grabado/depositado: %s\n"
           "- Indexado: %s\n- Motor: NINGUNO — la transcripcion venia ya hecha\n\n"
           "> Transcripcion de terceros, sin revisar. Los nombres propios y las cifras "
           "pueden llevar error: contrasta antes de citar.\n\n---\n\n"
           % ("nota de voz" if tipo == "nota" else "reunion",
              slug.replace("_", " "), nombre,
              ts.strftime("%d/%m/%Y %H:%M"),
              datetime.datetime.now().strftime("%d/%m/%Y %H:%M")))
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(cab + cuerpo + "\n")
    os.replace(tmp, destino)
    shutil.move(src, os.path.join(PROCESADO, nombre))
    log("reuniones: %s indexado sin transcribir -> %s" % (nombre, os.path.basename(destino)))
    return os.path.basename(destino)


def _reservada_al_juez(ruta):
    """11/12/2026 (D7): con reuniones.juez = "api" el juez del Mac tiene 2 h para leer una
    transcripcion nueva; hasta entonces no sale en sin_procesar y el Scan de reserva no la
    toca (evita tareas dobles si los dos la leen a la vez)."""
    try:
        c = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")))
        if str((c.get("reuniones") or {}).get("juez") or "").lower() != "api":
            return False
        return (datetime.datetime.now().timestamp() - os.path.getmtime(ruta)) < 2 * 3600
    except Exception:
        return False


def _indice():
    acusados = {m for m in (_nombre_md(a) for a in os.listdir(ACUSES)) if m}
    filas, sin_procesar = [], []
    for f in sorted(os.listdir(BASE)):
        if f.endswith(".md") and f != "LEEME.md":
            p = os.path.join(BASE, f)
            fila = {"fichero": f,
                    "tipo": "nota" if "(nota de voz)" in open(
                        p, encoding="utf-8", errors="replace").readline() else "reunion",
                    "palabras": len(open(p, encoding="utf-8", errors="replace").read().split()),
                    "modificado": datetime.datetime.fromtimestamp(
                        os.path.getmtime(p)).isoformat(timespec="seconds"),
                    "procesado": f in acusados}
            filas.append(fila)
            if not fila["procesado"] and not _reservada_al_juez(p):
                sin_procesar.append(f)
    pend = [f for f in sorted(os.listdir(ENTRADA)) if f.lower().endswith(AUDIO)]
    est = {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
           "carpeta": BASE, "transcripciones": filas[-30:],
           "sin_procesar": sin_procesar,
           "como_acusar": ("crea un fichero en reuniones/acuses/ llamado "
                           "<nombre_del_md>.ok cuando lo hayas leido y escrito los "
                           "deltas. Puede ir VACIO, pero si dentro pones las lineas "
                           "'titulo: <titulo corto y concreto>' y 'tipo: reunion|nota', "
                           "el Mac RENOMBRA la transcripcion con ese titulo y corrige "
                           "el tipo de la cabecera. Tu conector solo puede CREAR; mover "
                           "y renombrar lo hace el Mac."),
           "en_cola": pend, "en_curso": os.path.exists(LOCK)}
    tmp = INDICE + ".tmp"
    json.dump(est, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, INDICE)


# El conector de Drive puede CONVERTIR el acuse al crearlo: el fichero vacio
# `<md>.ok` aparece en el Mac como `<md>.ok.gdoc` (Google Doc). Con la
# comprobacion literal `endswith(".ok")` el acuse no se veia, la transcripcion
# volvia a salir como sin_procesar cada pasada, y el mecanismo pensado para que
# nada se pierda en silencio se convertia en un bucle: nada se acusa nunca.
# Descubierto el 02/09/2026 con `20260902_1403_nota_Prueba.md.ok.gdoc`.
_EXT_ACUSE = (".ok", ".ok.gdoc", ".ok.gsheet", ".ok.txt")


def _nombre_md(acuse):
    """'X.md.ok.gdoc' -> 'X.md'. None si el fichero no es un acuse."""
    for e in _EXT_ACUSE:
        if acuse.endswith(e):
            return acuse[: -len(e)]
    return None


def _aplicar_acuses():
    """El Scan deja en acuses/<md>.ok dos lineas opcionales:
        titulo: Compass — seguimiento con Marc
        tipo: reunion|nota
    Solo el LLM puede saber de que va una grabacion; solo Python debe mover
    ficheros. Aqui se cierra ese reparto: el modelo propone el nombre, el Mac lo
    aplica. Se renombran el .md Y su acuse a la vez, para que el emparejamiento
    no se rompa nunca.
    """
    cambios = 0
    for a in sorted(os.listdir(ACUSES)):
        md = _nombre_md(a)
        if md is None:
            continue
        ruta_ok = os.path.join(ACUSES, a)
        _ext_ok = a[len(md):]          # conserva la extension real (.ok o .ok.gdoc)
        origen = os.path.join(BASE, md)
        if not os.path.exists(origen):
            continue
        try:
            texto = open(ruta_ok, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        titulo = tipo = None
        for linea in texto.splitlines():
            l = linea.strip()
            if l.lower().startswith("titulo:"):
                titulo = l.split(":", 1)[1].strip()
            elif l.lower().startswith("tipo:"):
                t = l.split(":", 1)[1].strip().lower()
                tipo = t if t in ("nota", "reunion") else None
        if not titulo and not tipo:
            continue

        # corregir el tipo en la cabecera si el Scan lo ha rectificado
        if tipo:
            try:
                cont = open(origen, encoding="utf-8", errors="replace").read()
                etiqueta = "nota de voz" if tipo == "nota" else "reunion"
                nueva = re.sub(r"^# Transcripcion \([^)]*\)",
                               "# Transcripcion (%s)" % etiqueta, cont, count=1)
                if nueva != cont:
                    tmp = origen + ".tmp"
                    open(tmp, "w", encoding="utf-8").write(nueva)
                    os.replace(tmp, origen)
            except Exception as e:
                log("reuniones: no pude corregir el tipo de %s (%s)" % (md, e))

        if not titulo:
            continue
        sello = md[:14] if re.match(r"^\d{8}_\d{4}_", md) else \
            datetime.datetime.fromtimestamp(os.path.getmtime(origen)).strftime("%Y%m%d_%H%M_")
        nuevo = sello + _slug(titulo) + ".md"
        if nuevo == md:
            continue
        destino = os.path.join(BASE, nuevo)
        if os.path.exists(destino):        # colision: se deja como esta
            log("reuniones: %s ya existe, no renombro %s" % (nuevo, md))
            continue
        os.rename(origen, destino)
        os.rename(ruta_ok, os.path.join(ACUSES, nuevo + _ext_ok))
        log("reuniones: renombrada %s -> %s (titulo del Scan)" % (md, nuevo))
        cambios += 1
    return cambios


def run():
    """22/12/2026: la misma etapa la llaman el pipeline y Transcribir_ahora.command
    (Benjamin, a mano). El cerrojo evita que los dos lancen whisper sobre el mismo
    audio: quien llega segundo no hace nada y lo dice."""
    from puente_util import Cerrojo, PuenteError
    try:
        with Cerrojo("reuniones_transcribe", caduca_seg=20 * 60):
            return _run()
    except PuenteError as e:
        return {"estado": "ocupado", "detalle": str(e)}


def _hilos():
    """Hilos para whisper (22/12/2026). Por defecto whisper usa 4; el Mac tiene mas.
    config.json -> whisper.hilos lo fija a mano."""
    try:
        n = int(_cfg().get("hilos") or 0)
    except Exception:
        n = 0
    return n if n > 0 else max(4, min(8, os.cpu_count() or 4))


def _run():
    _carpetas()
    try:
        _aplicar_acuses()
    except Exception as e:
        log("reuniones: aplicar acuses no critico (%s)" % e)

    # ── 1. hay algo en marcha?
    if os.path.exists(LOCK):
        job = json.load(open(LOCK))
        if _vivo(job["pid"]):
            _indice()
            return {"estado": "en_curso", "audio": job["audio_nombre"]}
        # el proceso ha terminado (bien o mal)
        os.remove(LOCK)
        if os.path.exists(job["salida_txt"]):
            try:
                destino, palabras, rep, veces, frase = _publicar(job)
                if rep >= UMBRAL_BUCLE:
                    # No es una transcripcion mala: no es una transcripcion. Publicarla
                    # como buena fue el fallo real del 07/09 — tres ficheros de basura
                    # entraron en el indice y alimentaron la prep de la weekly.
                    malo = os.path.join(ERROR, os.path.basename(destino))
                    shutil.move(destino, malo)
                    with open(malo + ".motivo.txt", "w", encoding="utf-8") as f:
                        f.write(
                            "BUCLE DE ALUCINACION — no publicado como transcripcion.\n\n"
                            "Lineas repetidas: %.0f%% (umbral %.0f%%).\n"
                            "Frase repetida %d veces: %r\n\n"
                            "Idioma usado: %s (%s)\n"
                            "Audio en procesado/%s\n\n"
                            "Que hacer: vuelve a dejar el audio en entrada/ con el idioma\n"
                            "marcado en el nombre, p.ej. 'Weekly_Xavi_14-09_ES.m4a' o\n"
                            "'Weekly_Xavi_14-09[es].m4a'. Si ya estaba marcado, el audio\n"
                            "probablemente empieza con mucho silencio: recortalo y reintenta.\n"
                            % (rep * 100, UMBRAL_BUCLE * 100, veces, frase[:160],
                               job.get("idioma", "?"), job.get("motivo_idioma", "-"),
                               job["audio_nombre"]))
                    log("reuniones: %s DESCARTADA por bucle (%.0f%% repetido, %r x%d)"
                        % (job["audio_nombre"], rep * 100, frase[:40], veces))
                    _indice()
                    return {"estado": "bucle", "audio": job["audio_nombre"],
                            "repeticion": round(rep, 3), "frase": frase[:80]}
                log("reuniones: transcrita %s -> %s (%d palabras, %.0f%% repetido)"
                    % (job["audio_nombre"], os.path.basename(destino), palabras, rep * 100))
                _indice()
                return {"estado": "ok", "fichero": os.path.basename(destino),
                        "palabras": palabras, "repeticion": round(rep, 3)}
            except Exception as e:
                log("reuniones: fallo al publicar %s (%s)" % (job["audio_nombre"], e))
        # sin salida: reintento contado
        n = job.get("intentos", 1)
        origen = os.path.join(ENTRADA, job["audio_nombre"])
        if n >= MAX_INTENTOS:
            if os.path.exists(origen):
                shutil.move(origen, os.path.join(ERROR, job["audio_nombre"]))
                with open(os.path.join(ERROR, job["audio_nombre"] + ".motivo.txt"), "w") as f:
                    f.write("whisper no produjo transcripcion en %d intentos.\n"
                            "Log: %s\n" % (n, job.get("log", "-")))
            log("reuniones: %s a error/ tras %d intentos" % (job["audio_nombre"], n))
        else:
            job["intentos"] = n + 1
            json.dump(job, open(LOCK + ".reintento", "w"))
        _indice()
        return {"estado": "fallo", "audio": job["audio_nombre"], "intentos": n}

    # ── 2. lanzar el siguiente
    textos = sorted(f for f in os.listdir(ENTRADA) if f.lower().endswith(TEXTO))
    if textos:
        # No pasa por whisper ni ocupa el candado: es copiar y encabezar.
        hechos = []
        for fn in textos:
            try:
                hechos.append(_publicar_texto(fn))
            except Exception as e:
                log("reuniones: no pude indexar %s (%s)" % (fn, e))
                shutil.move(os.path.join(ENTRADA, fn), os.path.join(ERROR, fn))
                with open(os.path.join(ERROR, fn + ".motivo.txt"), "w") as f:
                    f.write("No se pudo indexar el texto: %s\n" % str(e)[:400])
        _indice()
        if hechos:
            log("reuniones: %d transcripcion(es) de texto indexada(s)" % len(hechos))
            return {"estado": "ok_texto", "ficheros": hechos}

    pendientes = sorted(f for f in os.listdir(ENTRADA) if f.lower().endswith(AUDIO))
    if not pendientes:
        _indice()
        return {"estado": "vacio"}

    binario, modelo = _bin(), _modelo()
    if not binario or not modelo:
        falta = "whisper.cpp (buscado en: %s)" % ", ".join(BINARIOS) if not binario \
            else "el modelo ggml (buscado en: %s y %s)" % (MODELO_DEF, ", ".join(MODELOS_ALT))
        log("reuniones: %d audio(s) en cola pero falta %s — no transcribo" % (len(pendientes), falta))
        _indice()
        return {"estado": "sin_motor", "falta": falta, "en_cola": len(pendientes)}

    nombre = pendientes[0]
    src = os.path.join(ENTRADA, nombre)
    slug = _slug(nombre)
    wav = os.path.join(LOCAL, slug + ".wav")
    logf = os.path.join(LOCAL, slug + ".log")

    # whisper.cpp exige PCM 16 kHz mono; ffmpeg lo normaliza sea cual sea el origen
    ff = _buscar([_cfg().get("ffmpeg")] + FFMPEG if _cfg().get("ffmpeg") else FFMPEG)
    if not ff:
        log("reuniones: falta ffmpeg (PATH de launchd es minimo; busque en %s)" % ", ".join(FFMPEG))
        _indice()
        return {"estado": "sin_motor", "falta": "ffmpeg", "en_cola": len(pendientes)}
    try:
        subprocess.run([ff, "-y", "-i", src, "-ar", "16000", "-ac", "1", wav],
                       check=True, capture_output=True, timeout=900)
    except Exception as e:
        shutil.move(src, os.path.join(ERROR, nombre))
        with open(os.path.join(ERROR, nombre + ".motivo.txt"), "w") as f:
            f.write("ffmpeg no pudo convertir el audio: %s\n" % str(e)[:400])
        log("reuniones: ffmpeg fallo con %s" % nombre)
        _indice()
        return {"estado": "fallo_conversion", "audio": nombre}

    salida_txt = wav + ".txt"
    if os.path.exists(salida_txt):
        os.remove(salida_txt)
    idioma, motivo_idioma = _idioma(nombre)
    # -mc 0: sin arrastre de contexto. Es EL freno del bucle: con el contexto por
    # defecto, una linea alucinada se convierte en el prompt de la siguiente y se
    # repite indefinidamente (Weekly Xavi 07/09: 1888 lineas identicas).
    # -et / -lpt: cortan el segmento cuando la salida es basura en vez de insistir.
    # -bo/-bs: busqueda por haces, mas lento y bastante mas fiable.
    cmd = [binario, "-m", modelo, "-l", idioma, "-t", str(_hilos()), "-mc", "0",
           "-et", "2.6", "-lpt", "-0.8", "-bo", "5", "-bs", "5",
           "--output-txt", "-f", wav]
    log("reuniones: %s -> idioma '%s' (%s)" % (nombre, idioma, motivo_idioma))
    with open(logf, "w") as lf:
        p = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT,
                             start_new_session=True)   # sobrevive al pipeline
    json.dump({"pid": p.pid, "audio_nombre": nombre, "slug": slug,
               "wav": wav, "salida_txt": salida_txt, "log": logf,
               "modelo": modelo, "idioma": idioma, "motivo_idioma": motivo_idioma,
               "ts": os.path.getmtime(src),
               "lanzado": datetime.datetime.now().isoformat(timespec="seconds"),
               "intentos": 1}, open(LOCK, "w"), ensure_ascii=False)
    log("reuniones: lanzada transcripcion de %s (pid %d)" % (nombre, p.pid))
    _indice()
    return {"estado": "lanzado", "audio": nombre, "pid": p.pid}


if __name__ == "__main__":
    print(run())
