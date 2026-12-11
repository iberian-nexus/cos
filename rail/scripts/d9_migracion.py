"""D9 · migración de carpetas de AI-CoS (11/12/2026, decisiones de Benjamin).

Decisiones: 00_Global sigue siendo la carpeta de la máquina (no se renombra) y absorbe
4_Maquina. Se sacan de ella lo que es para Benjamin y el sistema documental:
1_Hoy, 2_Ajustes, 3_Sistema, 5_Reuniones. Todo lo archivado (00_Global/archiv,
00_Global/_archiv, scripts/_archiv y restos) pasa a 9_Archivo.

Uso:  python3 scripts/d9_migracion.py            -> ensayo: plan + referencias, no mueve nada
      python3 scripts/d9_migracion.py --aplicar  -> mueve (solo con el OK de Benjamin)
Nada se borra (S3). Cada movimiento queda en 9_Archivo/d9_movimientos.jsonl para deshacerlo.
"""
import datetime, fnmatch, json, os, re, sys

RAIZ = os.environ.get("AICOS_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G = "00_Global"
HOY = datetime.date.today()
CORTE = (HOY - datetime.timedelta(days=30)).strftime("%Y%m%d")

# (patrón sobre el nombre en el primer nivel de 00_Global, destino). Gana la primera regla.
REGLAS_FICHEROS = [
    # 1_Hoy: lo que abre Benjamin
    ("Tablero_Tareas.xlsx", "1_Hoy"), ("TAREAS_ABIERTAS.xlsx", "1_Hoy"),
    ("CoS_Reporte_Voz_*.docx", "1_Hoy"), ("MAIL_TRIAGE.md", "1_Hoy"),
    ("WHATSAPP_TRIAGE.md", "1_Hoy"), ("TIMEBOX.md", "1_Hoy"),
    ("ESTRATEGIA_PREGUNTAS_ABIERTAS.xlsx", "1_Hoy"),
    ("*_COS_Paquete_*", "1_Hoy|reciente"),
    # 2_Ajustes: lo que edita Benjamin para dirigir el sistema
    ("WhatsApp_Chats.xlsx", "2_Ajustes"), ("entidades_overrides.jsonl", "2_Ajustes"),
    ("S4_redaccion_neutra.jsonl", "2_Ajustes"), ("modo_vacaciones.json", "2_Ajustes"),
    ("ESTRATEGIA_NOTAS_CHAT.md", "2_Ajustes"),
    # 3_Sistema: reglamento, arquitectura, lecciones, informes
    ("lessons.md", "3_Sistema"), ("REPARAR.md", "3_Sistema"), ("LIMITACIONES_ABIERTAS.md", "3_Sistema"),
    ("*_CoS_Inventario_Contratos_v*.md", "3_Sistema"), ("*_CoS_Handoff_v*.md", "3_Sistema"),
    ("*_CoS_Projektanweisungen_v*.md", "3_Sistema"),
    ("*_Medico_Parte*.md", "3_Sistema|reciente"), ("*_COS_Auditoria_Sistema_*", "3_Sistema|reciente"),
    # documentos de empresa que acabaron aquí: a su workspace
    ("*_IBN_*", "WS_IberianNexus"), ("*_NEX_*", "WS_IberianNexus|doc"), ("*_CONT_*", "WS_IberianNexus|doc"),
    # resto de documentos sueltos (propuestas, parches, análisis): recientes a 3_Sistema, viejos a 9_Archivo
    ("*.md", "3_Sistema|reciente|doc"), ("*.gdoc", "3_Sistema|reciente|doc"),
    ("*.docx", "3_Sistema|reciente|doc"), ("*.xlsx", "3_Sistema|reciente|doc"), ("*.txt", "9_Archivo|doc"),
]
# logs que escribe la máquina por anexado: se quedan en 00_Global
QUEDAN = ("*_log.md", "*_Uso_Semanal.csv", "sesiones_log.md", "*.json", "*.jsonl")

REGLAS_CARPETAS = [
    (G + "/reuniones", "5_Reuniones"),
    (G + "/archiv", "9_Archivo/00_Global_archiv"),
    (G + "/_archiv", "9_Archivo/00_Global__archiv"),
    (G + "/_limitaciones_consumidas", "9_Archivo/limitaciones_consumidas"),
    (G + "/_hoy_dups", "9_Archivo/hoy_dups"),
    # _offline Tasks es salida viva para Benjamin (lista_offline, cada mañana): va a 1_Hoy;
    # solo su subcarpeta archiv/ es archivo. El orden importa: primero la subcarpeta.
    (G + "/_offline Tasks/archiv", "9_Archivo/offline_Tasks"),
    (G + "/_offline Tasks", "1_Hoy/_offline Tasks"),
    ("scripts/_archiv", "9_Archivo/scripts__archiv"),
    ("scripts/archiv", "9_Archivo/scripts_archiv"),
    ("_archiv", "9_Archivo/raiz__archiv"),
    ("4_Maquina/copia_base", G + "/copia_base"),
]


EXT_DOC = (".md", ".gdoc", ".docx", ".xlsx", ".pptx", ".pdf", ".gsheet", ".gslides", ".txt")


def _mes(nombre):
    m = re.match(r"^(\d{4})(\d{2})", nombre)
    return "9_Archivo/%s-%s/docs_00_Global" % (m.group(1), m.group(2))


def _instrucciones_vigentes():
    try:
        c = sorted(n for n in os.listdir(os.path.join(RAIZ, G)) if fnmatch.fnmatch(n, "*_CoS_Projektanweisungen_v*.md"))
        return c[-1] if c else None
    except OSError:
        return None


VIGENTE_INSTR = _instrucciones_vigentes()


def destino_fichero(nombre):
    for pat in QUEDAN:
        if fnmatch.fnmatch(nombre, pat) and not nombre in ("entidades_overrides.jsonl", "S4_redaccion_neutra.jsonl", "modo_vacaciones.json"):
            return None
    # D9 (11/12/2026, corrección del traspaso): los documentos de empresa van a su workspace
    # por PREFIJO (fecha + EPH_/WM_), sea cual sea su edad. Un "_EPH_" en medio del nombre
    # (p. ej. COS_Referencias_EPH_...) no cuenta.
    m = re.match(r"^\d{8}(?:_\d{4})?_(EPH|WM)_", nombre)
    if m and nombre.lower().endswith(EXT_DOC):
        return {"EPH": "WS_Ephemerall", "WM": "WS_WhyMalaga"}[m.group(1)]
    # instrucciones del proyecto: solo la versión más alta se queda en 3_Sistema
    if fnmatch.fnmatch(nombre, "*_CoS_Projektanweisungen_v*.md") and VIGENTE_INSTR and nombre != VIGENTE_INSTR:
        return _mes(nombre)
    for pat, dst in REGLAS_FICHEROS:
        if fnmatch.fnmatch(nombre, pat):
            partes = dst.split("|")
            base = partes[0]
            m = re.match(r"^(\d{8})", nombre)
            if "reciente" in partes and m and m.group(1) < CORTE:
                return _mes(nombre)
            if base == "9_Archivo" and m:
                return _mes(nombre)
            return base
    return None


def plan():
    movs = []
    for n in sorted(os.listdir(os.path.join(RAIZ, G))):
        p = os.path.join(RAIZ, G, n)
        if not os.path.isfile(p):
            continue
        d = destino_fichero(n)
        if d:
            movs.append((os.path.join(G, n), os.path.join(d, n)))
    for src, dst in REGLAS_CARPETAS:
        if os.path.isdir(os.path.join(RAIZ, src)):
            movs.append((src, dst))
    co = os.path.join("Claude outputs", "20261202_Instrucciones_Proyecto_AI-CoS.md")
    if os.path.isfile(os.path.join(RAIZ, co)):
        movs.append((co, "9_Archivo/2026-12/20261202_Instrucciones_Proyecto_AI-CoS.md"))
    for n in ("espejo_clickup_sombra.json", "espejo_clickup_sombra.md", "limpieza_sombra.json",
              "limpieza_sombra.md", "limpieza_aplicada.jsonl"):
        if os.path.exists(os.path.join(RAIZ, "4_Maquina", n)):
            movs.append((os.path.join("4_Maquina", n), os.path.join(G, n)))
    return movs


def referencias(movs):
    """Dónde aparece cada ruta que se mueve: scripts, ~/cos, prompts guardados, inventario."""
    fuentes = []
    for d in (os.path.join(RAIZ, "scripts"), os.path.expanduser("~/cos/cos"), os.path.expanduser("~/mnt/cos/cos")):
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.endswith(".py"):
                    fuentes.append(os.path.join(d, n))
    for n in os.listdir(os.path.join(RAIZ, G, "archiv")) if os.path.isdir(os.path.join(RAIZ, G, "archiv")) else []:
        if n.startswith("2026121") and "Prompt_" in n and "ANTES" not in n:
            fuentes.append(os.path.join(RAIZ, G, "archiv", n))
    textos = {}
    for f in fuentes:
        try:
            textos[f] = open(f, encoding="utf-8", errors="replace").read()
        except Exception:
            pass
    out = {}
    for src, dst in movs:
        clave = os.path.basename(src)
        # patrón genérico para ficheros con fecha (los busca la máquina por patrón)
        pat = re.sub(r"^\d{8}_", "", clave)
        hits = sorted({os.path.relpath(f, RAIZ) if f.startswith(RAIZ) else f.replace(os.path.expanduser("~"), "~")
                       for f, t in textos.items() if clave in t or (pat != clave and len(pat) > 12 and pat in t)})
        if hits:
            out[src] = hits
    return out


def aplicar(movs):
    log = os.path.join(RAIZ, "9_Archivo", "d9_movimientos.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    n = 0
    with open(log, "a", encoding="utf-8") as lg:
        for src, dst in movs:
            a, b = os.path.join(RAIZ, src), os.path.join(RAIZ, dst)
            if not os.path.exists(a):
                continue
            if os.path.exists(b):
                b = b + "_d9"
            os.makedirs(os.path.dirname(b), exist_ok=True)
            os.replace(a, b)
            lg.write(json.dumps({"fecha": datetime.datetime.now().isoformat(timespec="seconds"),
                                 "de": src, "a": os.path.relpath(b, RAIZ)}, ensure_ascii=False) + "\n")
            n += 1
    return n


if __name__ == "__main__":
    movs = plan()
    if "--aplicar" in sys.argv:
        print(json.dumps({"movidos": aplicar(movs)}))
        sys.exit(0)
    por_dest = {}
    for s, d in movs:
        k = d.split("/")[0] if not d.startswith("9_Archivo/20") else "9_Archivo (docs viejos)"
        por_dest.setdefault(k, []).append(s)
    refs = referencias(movs)
    informe = {"generado": datetime.datetime.now().isoformat(timespec="seconds"), "modo": "ensayo",
               "movimientos": [{"de": s, "a": d} for s, d in movs],
               "por_destino": {k: len(v) for k, v in por_dest.items()},
               "referencias": refs}
    salida = os.path.join(RAIZ, G, "d9_plan_ensayo.json")
    json.dump(informe, open(salida, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(informe["por_destino"], ensure_ascii=False, indent=1))
    print("rutas con referencias:", len(refs))
    for k, v in sorted(refs.items(), key=lambda x: -len(x[1]))[:40]:
        print(" ", k, "->", len(v), ", ".join(os.path.basename(x) for x in v[:8]))
