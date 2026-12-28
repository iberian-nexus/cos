#!/usr/bin/env python3
"""AI-CoS F2 — Orquestador: calendario + correo + deep-dives + compactación (launchd 30 min)."""
import json, os, sys, platform, datetime, traceback

from config import AICOS_ROOT, AICOS_LOCAL, load_config, log


def _es_el_mac():
    """El pipeline SOLO puede correr en el Mac de Benjamin.

    El 02/09/2026 lo ejecute desde la VM Linux del puente de dispositivos. El
    Drive esta montado alli, asi que los scripts "funcionaron": pero el estado
    local (~/.aicos, donde viven las huellas de entrada_reader) es OTRO
    directorio, de modo que el reader no recordaba nada y re-emitio 6
    comentarios ya procesados con fecha de hoy. Ademas calendar y mail fallaron
    y escribieron su fallo en pipeline_status.json como si fuera del Mac.
    Escribir estado desde una maquina que no es la duena del estado corrompe el
    estado en silencio: mejor negarse.
    """
    return platform.system() == "Darwin"


def _cos_whatsapp():
    """Etapa del programa nuevo (rediseño, fase 1). Vive en ~/cos, fuera de Drive."""
    codigo = os.path.expanduser("~/cos")
    if not os.path.isdir(codigo):
        return {"ok": False, "motivo": "no existe ~/cos"}
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    from cos import whatsapp as cos_whatsapp
    return cos_whatsapp.pasada()


def _cos_correo():
    """Archivo de correo del programa nuevo (~/cos/cos/correo.py)."""
    codigo = os.path.expanduser("~/cos")
    if not os.path.isdir(codigo):
        return {"ok": False, "motivo": "no existe ~/cos"}
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    from cos import correo
    return correo.pasada()


def _deltas():
    """Rediseño, relevo del 04/12/2026. Antes del relevo aplica compact_deltas, como
    siempre. Cuando la base de ~/cos esta en modo registro, aplica el nucleo. Para volver
    atras: `~/.aicos/venv/bin/python -m cos volver` y esta etapa vuelve sola a compact_deltas."""
    codigo = os.path.expanduser("~/cos")
    if os.path.isdir(codigo):
        if codigo not in sys.path:
            sys.path.insert(0, codigo)
        try:
            from cos import nucleo
            modo = nucleo.modo()
        except Exception as e:
            log("deltas: no puedo leer el modo de la base de ~/cos (%s); sigue compact_deltas" % e)
            modo = None
        if modo == "registro":
            return nucleo.pasada()
    return __import__("compact_deltas").compact()


def _espejo_clickup():
    """D3 en sombra (02/12/2026): compara ClickUp con el CoS y deja
    00_Global/espejo_clickup_sombra.{json,md} (D9: 00_Global absorbe 4_Maquina). No escribe nada mas. Una vez al dia."""
    sello = os.path.expanduser("~/.aicos/espejo_clickup_ultimo.txt")
    # el sello lleva tambien la version del codigo: si se corrige el espejo, repite ese dia
    try:
        _v = int(os.path.getmtime(os.path.expanduser("~/cos/cos/clickup_espejo.py")))
    except Exception:
        _v = 0
    hoy = "%s|%d" % (datetime.datetime.now().strftime("%Y-%m-%d"), _v)
    try:
        if open(sello).read().strip() == hoy:
            return {"ok": True, "motivo": "ya hecho hoy"}
    except Exception:
        pass
    codigo = os.path.expanduser("~/cos")
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    from cos import clickup_espejo
    ci = __import__("clickup_ingress")
    tok = ci._token()
    if not tok:
        return {"ok": False, "motivo": "sin token de ClickUp"}
    raiz = AICOS_ROOT
    vistos = {}
    try:
        vistos = json.load(open(os.path.join(raiz, "00_Global", "clickup_ingress", "estado.json"))).get("vistos") or {}
    except Exception:
        pass
    ign = [k for k, v in vistos.items() if str(v) in ("no_es_tarea", "ignorada", "ajena")]
    r = clickup_espejo.pasada(tok, ci._get, ci.WORKSPACE, ci.BENJAMIN,
                              os.path.join(raiz, "00_Global", "master_todo.json"),
                              os.path.join(raiz, "00_Global"), ignoradas=ign)
    with open(sello, "w") as f:
        f.write(hoy)
    return r


def _latidos():
    """04/12/2026 (COS-20261201-S4, COS-20261113-L2): latidos.py mide por SALIDA si cada
    tarea programada dejo su huella a tiempo (tabla F2 del inventario) y escribe
    00_Global/latidos.json. El Medico lo lee en vez de list_triggers. Un vencido no pone
    la etapa en rojo: es una senal para el Medico, no un fallo del raíl."""
    import latidos
    rc = latidos.main([])
    try:
        with open(os.path.join(AICOS_ROOT, "00_Global", "latidos.json")) as fh:
            d = json.load(fh)
    except Exception:
        d = {}
    r = {"ok": rc == 0, "resumen": d.get("resumen"), "vencidos": d.get("vencidos")}
    if d.get("aviso"):
        r["aviso"] = d["aviso"]
    return r


SCRIPTS_DIR_LOCAL = os.path.dirname(os.path.abspath(__file__))


def _limpieza_sombra():
    """D4 en sombra (02/12/2026): 00_Global/limpieza_sombra.{json,md} (D9). No borra nada. Una vez al dia."""
    sello = os.path.expanduser("~/.aicos/limpieza_sombra_ultimo.txt")
    hoy = datetime.datetime.now().strftime("%Y-%m-%d")
    try:
        if open(sello).read().strip() == hoy:
            return {"ok": True, "motivo": "ya hecho hoy"}
    except Exception:
        pass
    codigo = os.path.expanduser("~/cos")
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    from cos import limpieza
    # 11/12/2026 (D4 activo, decision de Benjamin): config.json "limpieza": "activo" mueve
    # lo caducado a 9_Archivo/<mes>/limpieza_D4 (no borra nada). Volver: "sombra".
    try:
        _act = str(json.load(open(os.path.join(SCRIPTS_DIR_LOCAL, "config.json"))).get("limpieza") or "sombra").lower() == "activo"
    except Exception:
        _act = False
    r = limpieza.pasada(AICOS_ROOT, os.path.join(AICOS_ROOT, "00_Global"), activo=_act)
    with open(sello, "w") as f:
        f.write(hoy)
    return r


def _pruebas_diarias():
    """Pruebas de escenario de ~/cos una vez al dia (02/12/2026). Son el control diario
    que permite pasar el Medico a semanal (D7). Si fallan, la etapa queda en rojo todo
    el dia (el sello guarda el resultado) y tablero.py lo pinta en Hoy."""
    import subprocess
    sello = os.path.expanduser("~/.aicos/pruebas_ultimo.json")
    hoy = datetime.datetime.now().strftime("%Y-%m-%d")
    try:
        prev = json.load(open(sello))
        if prev.get("dia") == hoy:
            return prev.get("resultado") or {"ok": True}
    except Exception:
        pass
    codigo = os.path.expanduser("~/cos")
    if not os.path.isdir(os.path.join(codigo, "tests")):
        return {"ok": False, "motivo": "no encuentro ~/cos/tests"}
    py = os.path.expanduser("~/.aicos/venv/bin/python")
    if not os.path.exists(py):
        py = sys.executable
    try:
        p = subprocess.run([py, "-m", "unittest", "discover", "-s", "tests"], cwd=codigo,
                           capture_output=True, text=True, timeout=240)
        ultima = [l for l in (p.stderr or "").strip().splitlines() if l.strip() and set(l.strip()) != {"-"}]
        resumen = " | ".join(ultima[-3:])[:300]
        res = {"ok": p.returncode == 0, "resumen": resumen}
        if p.returncode != 0:
            fallos = [l for l in p.stderr.splitlines() if l.startswith(("FAIL:", "ERROR:"))]
            res["motivo"] = ("pruebas en rojo: " + "; ".join(fallos[:5]))[:500] or resumen
    except subprocess.TimeoutExpired:
        res = {"ok": False, "motivo": "las pruebas no terminaron en 4 minutos"}
    with open(sello, "w") as f:
        json.dump({"dia": hoy, "resultado": res}, f)
    return res


def _copia_codigo():
    """03/12/2026: historial de los scripts del sistema. Copia scripts/ a ~/cos/rail/scripts,
    commit si cambio y push a github.com/iberian-nexus/cos (privado). Una vez al dia; si el
    push falla (token caducado, sin red), queda en rojo ese dia."""
    sello = os.path.expanduser("~/.aicos/copia_codigo_ultimo.json")
    hoy = datetime.datetime.now().strftime("%Y-%m-%d")
    try:
        prev = json.load(open(sello))
        if prev.get("dia") == hoy and prev.get("resultado", {}).get("ok"):
            return prev["resultado"]
    except Exception:
        pass
    codigo = os.path.expanduser("~/cos")
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    from cos import copia_rail
    r = copia_rail.publicar(codigo, os.path.join(AICOS_ROOT, "scripts"), fecha=hoy)
    with open(sello, "w") as f:
        json.dump({"dia": hoy, "resultado": r}, f)
    return r


# 02/12/2026 (franja de 10 min). launchd arranca el pipeline cada 10 min. Cada 30 min
# toca una pasada COMPLETA, como siempre. Entre medias, de lunes a viernes de 08:00 a
# 20:00, una pasada LIGERA: solo lo que acerca un borrador o una entrega a Benjamin.
# Fuera de la franja, si no toca completa, no hace nada. La parte cara de Gmail
# (preguntas sin respuesta) solo va en las completas; el resto de mail_digest usa cache.
# Config: config.json -> pipeline {minutos_completa, franja_ligera {dias, desde, hasta}}.
# AICOS_PASADA=completa|ligera en el entorno fuerza el tipo (p. ej. a mano).
ETAPAS_LIGERAS = ("mail", "cos_correo", "dives", "mail_triage", "whatsapp", "cos_whatsapp", "deliver",
                  "deltas", "remotos", "tablero", "embudos")  # 23/12/2026 (Benjamin): embudos tambien en las ligeras
SELLO_COMPLETA = os.path.join(AICOS_LOCAL, "pipeline_ultima_completa.txt")


def _tipo_pasada(ahora=None, cfg=None, sello=None):
    """'completa', 'ligera' o None (no toca nada)."""
    forzado = os.environ.get("AICOS_PASADA")
    if forzado in ("completa", "ligera"):
        return forzado
    ahora = ahora or datetime.datetime.now()
    try:
        cfg = cfg if cfg is not None else load_config()
    except Exception:
        cfg = {}
    p = cfg.get("pipeline") or {}
    minutos = int(p.get("minutos_completa", 30))
    try:
        with open(sello or SELLO_COMPLETA) as f:
            ultima = datetime.datetime.fromisoformat(f.read().strip())
    except Exception:
        ultima = None
    if ultima is None or ahora - ultima >= datetime.timedelta(minutes=minutos - 1):
        return "completa"
    fr = p.get("franja_ligera") or {}
    dias = fr.get("dias", [0, 1, 2, 3, 4])
    if ahora.weekday() in dias and fr.get("desde", "08:00") <= ahora.strftime("%H:%M") < fr.get("hasta", "20:00"):
        return "ligera"
    return None


def _sellar_completa(ahora, sello=None):
    try:
        with open(sello or SELLO_COMPLETA, "w") as f:
            f.write(ahora.isoformat(timespec="seconds"))
    except Exception as e:
        log("pipeline: no pude escribir el sello de la pasada completa (%s)" % e)


def run():
    if not _es_el_mac() and not os.environ.get("AICOS_FORZAR_HOST"):
        log("pipeline ABORTADO: esto no es el Mac (%s). El estado local de "
            "~/.aicos no es el suyo y ejecutar aqui lo corrompe. "
            "AICOS_FORZAR_HOST=1 para saltarselo a sabiendas." % platform.system())
        return {"abortado": "host_incorrecto", "sistema": platform.system()}

    # 11/12/2026 (D9): pausa explicita para migraciones. Si existe 00_Global/PAUSA_PIPELINE,
    # no corre ninguna etapa (nadie escribe ficheros en rutas viejas a mitad de un traslado).
    # Caduca sola a las 6 h para que un olvido no pare el sistema.
    _pausa = os.path.join(AICOS_ROOT, "00_Global", "PAUSA_PIPELINE")
    if os.path.exists(_pausa):
        if (datetime.datetime.now().timestamp() - os.path.getmtime(_pausa)) < 6 * 3600:
            log("pipeline en PAUSA (%s)" % _pausa)
            return {"saltada": "pausa explicita (00_Global/PAUSA_PIPELINE)"}
        log("pipeline: PAUSA_PIPELINE tiene mas de 6 h; se ignora")

    ahora = datetime.datetime.now()
    tipo = _tipo_pasada(ahora)
    if tipo is None:
        return {"saltada": "fuera de la franja y sin completa pendiente"}
    os.environ["AICOS_PASADA"] = tipo
    if tipo == "completa":
        _sellar_completa(ahora)
    status = {"last_run": ahora.isoformat(timespec="seconds"), "pasada": tipo, "components": {}}
    dest = os.path.join(AICOS_ROOT, "00_Global", "pipeline_status.json")
    if tipo == "ligera":
        # las etapas que no corren conservan su ultimo estado de la pasada completa
        try:
            with open(dest) as f:
                previo = json.load(f)
            status["components"] = dict(previo.get("components") or {})
            status["ultima_completa"] = previo.get("ultima_completa") or previo.get("last_run")
        except Exception:
            pass
    else:
        status["ultima_completa"] = status["last_run"]
    for name, fn in [
        ("calendar", lambda: __import__("calendar_export").export_availability()),
        ("mail", lambda: __import__("mail_digest").run()),
        ("cos_correo", lambda: _cos_correo()),  # 02/12/2026: archivo local de correo de las tres cuentas (un año) en ~/.aicos/correo.sqlite; carga inicial por lotes, luego solo lo nuevo. Busqueda por job buscar_correo
        ("dives", lambda: __import__("deep_dive").process_jobs()),
        ("galaxia_leads", lambda: __import__("galaxia_leads").run()),  # L-V 1x/dia 09:00-09:50: leads Galaxia 31 -> Excel de Benjamin, SOLO añade filas (01/10/2026)
        ("galaxia_llamadas", lambda: __import__("galaxia31_llamadas").run()),  # 03/11/2026: L-V 09:00-17:30, bloques de 15 min en el calendario IBN para las llamadas de leads Galaxia 31 (lee el Excel, no lo escribe)
        ("entidades", lambda: __import__("entidades_harvest").run()),  # P08: lista viva de entidades por ws (antes de deliver)
        ("mail_triage", lambda: __import__("mail_triage").run()),  # correo -> borrador o tarea (21/09/2026); va tras entidades porque las necesita
        ("borradores", lambda: __import__("borradores_cos").run()),  # 13/11/2026: cada 2 h, estado de los borradores del CoS (huella intacta o tocada, que paso en el hilo) -> borradores_cos_estado.json para el Medico
        ("whatsapp_chats", lambda: __import__("whatsapp_probe").run()),  # 25/10/2026: 1x/dia añade chats nuevos al final de WhatsApp_Chats.xlsx, sin marcar; nunca toca filas de Benjamin
        ("whatsapp", lambda: __import__("whatsapp_triage").run()),  # 22/10/2026: chats de WhatsApp_Chats.xlsx -> dossier para el Scan -> borrador en WHATSAPP_TRIAGE.md (nunca envia, nunca tarea)
        ("cos_whatsapp", lambda: _cos_whatsapp()),  # 01/12/2026 (COS-20261201-S9): programa nuevo ~/cos guarda cada mensaje de la lista blanca en ~/.aicos/cos.sqlite y reescribe WS_*/whatsapp_conversaciones.md para que los chats lean la conversacion entera
        ("galaxia_whatsapp", lambda: __import__("galaxia_whatsapp").run()),  # 05/11/2026: chats de los leads del Excel de Galaxia (por telefono, o por nombre marcado) -> WS_WhyMalaga/galaxia_whatsapp.json, un solo fichero sobrescrito; solo lo lee el chat de Galaxia
        ("galaxia_citas", lambda: __import__("galaxia31_citas").run()),  # 28/12/2026: citas pactadas por WhatsApp (dia y hora exactos) -> bloque ocupado en el calendario IBN (marca cos_cita). Solo lee galaxia_whatsapp.json; nunca escribe Excel ni envia
        ("galaxia_agencias_whatsapp", lambda: __import__("galaxia_agencias_whatsapp").run()),  # 13/11/2026: chats de WhatsApp con las agencias de Galaxia 31 (telefonos de las hojas de Agencias) -> WS_WhyMalaga/galaxia_agencias_whatsapp.json; solo lectura
        ("galaxia31_whatsapp_sync", lambda: __import__("galaxia31_whatsapp_sync").run()),  # 05/11/2026: mensajes nuevos de galaxia_whatsapp.json -> filas nuevas en Historial del Excel (solo anade; base 05/11)
        ("embudos", lambda: __import__("embudo").run()),  # 16/12/2026 (Benjamin): embudo por propiedad WM en dos fases (propietario y venta), configuracion en 2_Ajustes/embudos.json. Motor aparte de Galaxia 31. Con modo "seco" no escribe ni en el Excel ni en el calendario: deja el plan en WS_WhyMalaga/embudos_estado.json
        ("embudo_citas", lambda: __import__("embudo_citas").run()),  # 28/12/2026 (Benjamin): citas con dia y hora exactos pactadas por WhatsApp en las propiedades del motor (clientes y propietarios) -> bloque ocupado en IBN (cos_cita). Reutiliza galaxia31_citas.py; solo lee embudos_whatsapp.json
        ("deliver", lambda: __import__("deliver_queue").run()),
        # 02/12/2026 (D8): retiradas las etapas entrada (Entrada_CoS.xlsx), bandeja y revisar_md (REVISAR_ClickUp.md). Scripts en 9_Archivo/scripts__archiv/*_RETIRADO_20261202.py
        ("deltas", lambda: _deltas()),  # 02/12/2026: compact_deltas hasta el relevo; con la base de ~/cos en modo registro, el nucleo (aplica deltas en la base y exporta master_todo.json)
        ("remotos", lambda: __import__("remotos").ingerir()),  # deltas que deja el chat SIN Mac en todo_deltas/remotos/ (07/10/2026). DESPUES de deltas: la huella se compara con el estado ya actualizado; lo remoto se aplica en la pasada siguiente
        ("compactar", lambda: __import__("compactar_todo").run()),
        ("timebox", lambda: __import__("timebox").run()),  # por la tarde: 3 bloques para el dia siguiente (22/09/2026)  # 1x/dia: lo cerrado sale del fichero caliente (21/09/2026)
        ("limitaciones", lambda: __import__("limitaciones_merge").run()),  # fusiona los *_limitaciones_*.jsonl sueltos en limitaciones.jsonl (unico escritor)
        ("inventario_scripts", lambda: __import__("inventario_scripts").run()),
        ("latidos", lambda: _latidos()),  # 04/12/2026 (S4): huella de cada tarea programada contra F2 -> 00_Global/latidos.json  # 09/11/2026 (auditoria oct. P5, L19): falla si un .py de scripts/ no tiene linea en el inventario vigente
        ("notas_gemini", lambda: __import__("notas_gemini").run()),  # correos de Gemini (Meet) -> reuniones/entrada (29/09/2026)
        ("reuniones", lambda: __import__("reuniones_transcribe").run()),  # transcripcion local de audios en 5_Reuniones/entrada
        ("reuniones_juez", lambda: __import__("reuniones_juez").run()),  # 11/12/2026 (D7): el juez del Mac lee las transcripciones; el Scan L-V queda de reserva
        ("estrategia", lambda: __import__("estrategia_estado").run()),
        ("comentarios", lambda: __import__("comentario_estado").calcular()),  # marca si el comentario de Benjamin ya fue atendido (L37)
        ("obsoletas", lambda: __import__("obsoletas").run()),  # 1x/dia: candidatas a obsoletas + contexto para la Weekly (02/10/2026)
        ("decisiones", lambda: __import__("decisiones_registro").run()),  # registro de decisiones EPH desde el tracker de estrategia
        ("clickup_ingress", lambda: __import__("clickup_ingress").run()),
        ("espejo_clickup", lambda: _espejo_clickup()),
        ("limpieza_sombra", lambda: _limpieza_sombra()),
        ("pruebas", lambda: _pruebas_diarias()),
        ("copia_codigo", lambda: _copia_codigo()),  # 03/12/2026: scripts/ a ~/cos/rail/scripts + commit + push a GitHub, una vez al dia  # 02/12/2026 D7: las pruebas de ~/cos una vez al dia; en rojo sale en Hoy (requisito del Medico semanal)  # 02/12/2026 D4 en SOMBRA: informe de lo que se borraria, no borra  # 02/12/2026 D3 en SOMBRA: solo informe en 4_Maquina, una vez al dia  # ClickUp -> Tablero: lo que crea Xavier (20/09/2026)
        ("clickup_sync", lambda: __import__("clickup_sync").run()),  # Tablero -> clickup_jobs/ (el puente que faltaba, 20/09/2026)
        ("clickup", lambda: __import__("clickup_push").run()),
        ("karteileichen", lambda: __import__("clickup_karteileichen").run()),  # 1x/dia: tarjetas que nadie toca (20/09/2026)
        ("contable", lambda: __import__("contable_push").run()),  # el contable propone, el Mac escribe los libros (xlsx canonico de Drive)
        ("banco", lambda: __import__("bancos_ibn").run()),  # 17/11/2026: 1x/dia movimientos de IBN (Santander y Vivid) via Enable Banking (PSD2) -> Contabilidad/<año>/<Banco> statements/; sin sesion se salta; 15 dias antes de caducar el consentimiento da ok:false con el comando
        ("viajes", lambda: __import__("viajes_evidencia").run()),  # dia -> oportunidad -> evidencia citable (anexo de justificacion de viajes)  # mueve fases en ClickUp EPH desde clickup_jobs/ (frontera de workspace en Python)
        ("weekly_cierre_tracker", lambda: __import__("weekly_cierre_tracker").run()),  # 16/11/2026: acta de la weekly (00_Global/*_EPH_Weekly_S<NN>_Cierre.json) -> columna "Resultado weekly (CoS)" de la hoja S<NN> del tracker. ANTES de prep_feedback
        ("prep_feedback", lambda: __import__("prep_feedback_extract").run()),  # feedback del tracker BB/XG -> JSON para el Prep Weekly
        ("tablero", lambda: __import__("tablero").write_board()),  # condicional: solo si cambió y sin edición reciente
        ("biblioteca_indice", lambda: __import__("biblioteca_indice").run()),  # S4 (14/10/2026): indice JSON del pptx de laminas EPH (17 MB) para la nube; solo si cambio el pptx
        ("exportar", lambda: __import__("remotos").exportar()),  # foto TAREAS_ABIERTAS.json para sesiones sin Mac (07/10/2026)
        ("reporte_voz", lambda: __import__("reporte_voz").run()),  # semana de viajes 13-17/10: CoS_Reporte_Voz.docx (nombre fijo = fileId fijo) para trabajar por voz sin Mac (13/10/2026)
        ("lista_offline", lambda: __import__("lista_offline").run()),  # 15/10/2026: cada mañana un .xlsx NUEVO con fecha en 1_Hoy/_offline Tasks/ para trabajar sin conexion
    ]:
        if tipo == "ligera" and name not in ETAPAS_LIGERAS:
            continue
        try:
            _r = fn()
            # Una etapa puede terminar sin excepcion y aun asi haber fallado. El
            # 20/09/2026 'decisiones' devolvia {"ok": false, "motivo": "tracker
            # bloqueado"} y la pasada lo publicaba como ok:true. Quien miraba el
            # estado veia una pipeline sana. Si la etapa se declara rota, esta rota.
            ok = True
            motivo = None
            if isinstance(_r, dict):
                if _r.get("ok") is False:
                    ok = False
                    motivo = str(_r.get("motivo") or _r.get("error") or "la etapa devolvio ok:false")
                elif _r.get("error"):
                    ok = False
                    motivo = str(_r.get("error"))
            status["components"][name] = {"ok": ok}
            if motivo:
                status["components"][name]["error"] = motivo[:600]
            if isinstance(_r, dict):
                # el detalle de la etapa, para poder diagnosticar sin el log local
                status["components"][name]["detalle"] = {
                    k: v for k, v in _r.items() if not isinstance(v, (list, dict))}
        except Exception as e:
            status["components"][name] = {"ok": False, "error": str(e)[:300]}
            log(f"pipeline {name} ERROR: {e}\n{traceback.format_exc()}")

    with open(dest, "w") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    log(f"pipeline fin ({tipo}): {json.dumps({k: v['ok'] for k, v in status['components'].items()})}")
    # ABC de consumo (usage_tracker/usage_rollup) retirado el 15/10/2026 (COS-20261001-5):
    # medía tamaño de estado con crons escritos a mano y no veía los chats. La medida
    # que vale es 00_Global/20260929_CoS_Uso_Semanal.csv (% real del plan).

if __name__ == "__main__":
    run()
