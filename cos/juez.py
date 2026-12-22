"""El único sitio del programa que llama a un modelo (D7): `claude -p` en el Mac.

Qué hace y qué no:
  - Lanza `claude -p` con un entorno limpio. Con auth='plan' quita del entorno toda
    credencial de API para que la llamada solo pueda salir con la sesión de Claude Code
    de Benjamin. Con auth='credito_api' pasa la clave de ~/.aicos/clave_credito_api
    SOLO a ese proceso (nunca al entorno general).
  - Apunta cada llamada en `llm_uso`: coste estimado por Claude Code, tokens, duración,
    error. El tope mensual y la escalera salen de esa tabla, no de un contador aparte.
  - Antes de llamar mira el tope. Al 100 % no llama: devuelve tipo_error='tope' y el
    evento se queda pendiente para la tarea de reserva (modo programado).
  - Un error de crédito o de límite cuenta como tope (decisión de Benjamin, D7).
  - Nunca lanza excepción: quien llama decide con el resultado.

El coste es la estimación de Claude Code a precio de API (`total_cost_usd`). No es una
factura. Sirve para comparar llamadas y para frenar a tiempo.
Compatible con Python 3.9.
"""
import datetime
import json
import os
import shutil
import subprocess
import tempfile

from cos import db, rutas

CLAVE_CREDITO = os.path.join(rutas.LOCAL, "clave_credito_api")
SISTEMA_MINIMO = ("Eres el juez del CoS de Benjamin Bartsch. Respondes solo con lo que se "
                  "te pide, sin preámbulo ni explicación.")
# Credenciales y desvíos que harían que la llamada no saliera por la cuenta de Benjamin.
_VARIABLES_FUERA = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                    "ANTHROPIC_MODEL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                    "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_OAUTH_TOKEN")
_SENALES_TOPE = ("credit balance", "credit", "usage limit", "rate limit", "rate_limit",
                 "limit reached", "billing", "quota", "overage", "429",
                 "out of extra usage", "weekly limit", "5-hour limit")
_SENALES_SESION = ("not logged in", "authentication", "invalid api key", "oauth",
                   "please run /login", "401")


def localizar():
    """Ruta del ejecutable `claude`, o None."""
    hallado = shutil.which("claude")
    if hallado:
        return hallado
    for p in ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude",
              "/usr/local/bin/claude"):
        p = os.path.expanduser(p)
        if os.path.exists(p):
            return p
    return None


def entorno(auth, clave=None, base=None):
    """(entorno para el proceso, variables retiradas). Función pura sobre `base`."""
    env = dict(os.environ if base is None else base)
    retiradas = [k for k in _VARIABLES_FUERA if k in env]
    for k in retiradas:
        del env[k]
    if auth == "credito_api":
        if not clave:
            raise ValueError("auth='credito_api' sin clave")
        env["ANTHROPIC_API_KEY"] = clave
    return env, retiradas


def clasificar_error(texto):
    """'tope', 'sesion' u 'otro'. Un error de crédito o de límite cuenta como tope."""
    t = str(texto or "").lower()
    if any(s in t for s in _SENALES_TOPE):
        return "tope"
    if any(s in t for s in _SENALES_SESION):
        return "sesion"
    return "otro"


def escalon(gastado, tope, escalera):
    """Nivel de la escalera para un gasto. None por debajo del primer peldaño."""
    if tope <= 0:
        return "programado"
    fraccion = gastado / float(tope)
    nivel = None
    for p in sorted(escalera, key=lambda x: x["desde"]):
        if fraccion >= p["desde"]:
            nivel = p["nivel"]
    return nivel


def gasto_mes(con, mes=None):
    """Coste estimado acumulado del mes (YYYY-MM), con y sin error."""
    mes = mes or datetime.date.today().strftime("%Y-%m")
    return con.execute("SELECT COALESCE(SUM(coste_usd), 0) FROM llm_uso WHERE substr(ts, 1, 7) = ?",
                       (mes,)).fetchone()[0]


def estado(con, cfg, mes=None):
    """Gasto del mes, tope, fracción y nivel. Para `cos estado` y para el aviso en Hoy."""
    j = cfg["juez"]
    g = gasto_mes(con, mes)
    # Un error de crédito o de límite corta el juez (D7). Con el crédito mensual de API
    # vuelve solo el día 1. Con los límites del plan, que se reponen antes, corta el día.
    m = mes or datetime.date.today().strftime("%Y-%m")
    desde = m if j["auth"] == "credito_api" else datetime.date.today().isoformat()
    cortado = con.execute("SELECT COUNT(*) FROM llm_uso WHERE tipo_error = 'tope' "
                          "AND substr(ts, 1, ?) = ?", (len(desde), desde)).fetchone()[0]
    nivel = "programado" if cortado else escalon(g, j["tope_mes_usd"], j["escalera"])
    return {"mes": m, "gastado_usd": round(g, 4), "tope_usd": j["tope_mes_usd"],
            "fraccion": round(g / float(j["tope_mes_usd"]), 4), "nivel": nivel,
            "cortado_por_error_de_credito": bool(cortado)}


# Prompt base del Reglamento (parte 3), versión del juez. Benjamin, 13/12/2026: solo los
# puntos 1, 2, 3 y 6; el juez no envía, no crea carpetas y no puede preguntar.
BASE_JUEZ = (
    "Trabajas para Benjamin Bartsch (Málaga) en su sistema Chief of Staff. "
    "Tres empresas que no se mezclan: EPH (Ephemerall Energy), WM (WhyMalaga) y NEX (Iberian Nexus). "
    "1. Lee el dossier entero antes de escribir; lo que no está en él no lo afirmes. "
    "2. No inventes nombres, cifras, fechas ni fuentes: lo que falta se marca [FALTA: …]. "
    "3. Di cuánto sabes: [Seguro] con prueba, [Probable] conclusión sólida, [Suponiendo] hueco rellenado. "
    "4. Estilo de Benjamin. En correos y mensajes a terceros escribe como él con el móvil: "
    "«Hola <nombre>,» / «Hi <nombre>,» / «Hallo <nombre>,», al grano, frases normales unidas con "
    "«y», «ya que», «además», de tres a seis líneas salvo que haya que contestar varias preguntas, "
    "despedida en su línea y el nombre debajo. En posts y textos públicos: frases cortas y desiguales, "
    "un hecho concreto al empezar, cierre en seco o con pregunta real. En todo texto: un número "
    "verificado o ninguno; nada de «no es X, sino Y», enumeraciones de tres en prosa, rayas en medio "
    "de frase, «con calma» ni cierres de póster. Lo demás son tendencias y no prohibiciones: una "
    "fórmula que él no suele usar vale si encaja en ese correo. "
    "Debajo van las instrucciones de este juicio; si chocan con esta base, mandan ellas."
)


def con_base(sistema):
    """El texto de sistema del juez con la base delante. Nunca la pone dos veces."""
    sistema = sistema or ""
    if sistema.startswith(BASE_JUEZ):
        return sistema
    return BASE_JUEZ + ("\n\n" + sistema if sistema else "")


def orden(ejecutable, prompt, modelo, perfil="minimo", sistema=None, esquema=None):
    """La línea de órdenes. 'minimo' quita herramientas, MCP, skills y el prompt por
    defecto de Claude Code: el juez solo lee un dossier y contesta. 'defecto' no quita
    nada (sirve para medir cuánto cuesta lo que quita el mínimo)."""
    cmd = [ejecutable, "-p", prompt, "--output-format", "json", "--model", modelo]
    if perfil == "minimo":
        cmd += ["--system-prompt", con_base(sistema or SISTEMA_MINIMO),
                "--tools", "",
                "--disallowedTools", "mcp__*",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                "--max-turns", "3" if esquema else "1"]
    elif sistema:
        cmd += ["--append-system-prompt", con_base(sistema)]
    if esquema:
        cmd += ["--json-schema", json.dumps(esquema, ensure_ascii=False)]
    return cmd


def interpretar(salida):
    """El mensaje 'result' de la salida JSON de claude -p (objeto o lista), o None."""
    try:
        d = json.loads(salida)
    except Exception:
        d = None
        for linea in reversed(str(salida or "").strip().splitlines()):
            try:
                d = json.loads(linea)
                break
            except Exception:
                continue
    if isinstance(d, list):
        d = next((x for x in reversed(d) if isinstance(x, dict) and x.get("type") == "result"), None)
    return d if isinstance(d, dict) else None


def _apuntar(con, fila):
    if con is None:
        return
    campos = ("ts", "proposito", "modelo", "auth", "perfil", "ok", "coste_usd", "tokens_entrada",
              "tokens_cache_escritura", "tokens_cache_lectura", "tokens_salida", "duracion_ms",
              "turnos", "tipo_error", "error", "sesion")
    con.execute("INSERT INTO llm_uso (%s) VALUES (%s)" % (", ".join(campos), ", ".join("?" * len(campos))),
                [fila.get(k) for k in campos])


def llamar(prompt, proposito, cfg, con=None, modelo=None, perfil="minimo", sistema=None,
           esquema=None, ejecutable=None, forzar=False):
    """Una llamada a `claude -p`. Devuelve un dict; `ok` dice si hay respuesta usable.

    Claves: ok, texto, datos (si hubo esquema), coste_usd, tokens, duracion_ms, modelos,
    tipo_error ('tope' | 'sesion' | 'otro' | None), error, orden_sin_prompt, retiradas.
    """
    j = cfg["juez"]
    modelo = modelo or j["modelo"]
    r = {"ok": False, "texto": None, "datos": None, "coste_usd": 0.0, "tipo_error": None,
         "error": None, "modelo": modelo, "perfil": perfil, "auth": j["auth"], "proposito": proposito}
    base = {"ts": db.ahora(), "proposito": proposito, "modelo": modelo, "auth": j["auth"],
            "perfil": perfil, "ok": 0, "coste_usd": 0.0}

    if con is not None and not forzar and estado(con, cfg)["nivel"] == "programado":
        r.update(tipo_error="tope", error="tope mensual alcanzado: el evento espera a la tarea de reserva")
        return r                           # no se apunta: no hubo llamada

    ejecutable = ejecutable or localizar()
    if not ejecutable:
        r.update(tipo_error="otro", error="no encuentro el ejecutable claude")
        return r
    clave = None
    if j["auth"] == "credito_api":
        try:
            with open(CLAVE_CREDITO, encoding="utf-8") as f:
                clave = f.read().strip()
        except OSError:
            r.update(tipo_error="sesion", error="auth='credito_api' y falta %s" % CLAVE_CREDITO)
            return r
    env, retiradas = entorno(j["auth"], clave)
    cmd = orden(ejecutable, prompt, modelo, perfil, sistema, esquema)
    r["retiradas"] = retiradas
    r["orden_sin_prompt"] = [c for i, c in enumerate(cmd) if i != 2]
    carpeta = tempfile.mkdtemp(prefix="cos_juez_")   # vacía: sin CLAUDE.md ni ajustes de proyecto
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=j["timeout_s"],
                           env=env, cwd=carpeta, stdin=subprocess.DEVNULL)
        salida, errores, codigo = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        salida, errores, codigo = "", "sin respuesta en %d s" % j["timeout_s"], -1
    except OSError as e:
        salida, errores, codigo = "", "no se pudo lanzar claude: %s" % e, -1
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)

    d = interpretar(salida)
    r["codigo_salida"] = codigo
    if d is None:
        txt = (errores or salida or "").strip()[:600]
        r.update(tipo_error=clasificar_error(txt), error=txt or "salida vacía (código %s)" % codigo)
        _apuntar(con, dict(base, tipo_error=r["tipo_error"], error=r["error"]))
        return r

    u = d.get("usage") or {}
    r.update(
        coste_usd=float(d.get("total_cost_usd") or 0.0),
        texto=d.get("result"),
        datos=d.get("structured_output"),
        duracion_ms=d.get("duration_ms"), duracion_api_ms=d.get("duration_api_ms"),
        turnos=d.get("num_turns"), sesion=d.get("session_id"),
        tokens={"entrada": u.get("input_tokens"), "cache_escritura": u.get("cache_creation_input_tokens"),
                "cache_lectura": u.get("cache_read_input_tokens"), "salida": u.get("output_tokens")},
        modelos={k: {"coste_usd": (v or {}).get("costUSD"),
                     "entrada": (v or {}).get("inputTokens"), "salida": (v or {}).get("outputTokens"),
                     "cache_lectura": (v or {}).get("cacheReadInputTokens"),
                     "cache_escritura": (v or {}).get("cacheCreationInputTokens")}
                 for k, v in (d.get("modelUsage") or {}).items()},
        subtipo=d.get("subtype"))
    fallo = bool(d.get("is_error")) or codigo != 0 or (d.get("subtype") not in (None, "success"))
    if fallo:
        txt = str(d.get("result") or d.get("subtype") or errores or "")[:600]
        r.update(tipo_error=clasificar_error(txt + " " + str(d.get("subtype") or "")), error=txt)
    elif esquema and r["datos"] is None:
        r.update(tipo_error="otro", error="el modelo no devolvió la salida con esquema")
    else:
        r["ok"] = True
    _apuntar(con, dict(base, ok=1 if r["ok"] else 0, coste_usd=r["coste_usd"],
                       tokens_entrada=r["tokens"]["entrada"],
                       tokens_cache_escritura=r["tokens"]["cache_escritura"],
                       tokens_cache_lectura=r["tokens"]["cache_lectura"],
                       tokens_salida=r["tokens"]["salida"], duracion_ms=r.get("duracion_ms"),
                       turnos=r.get("turnos"), tipo_error=r["tipo_error"], error=r["error"],
                       sesion=r.get("sesion")))
    return r


def sesion(ejecutable=None):
    """Con qué cuenta saldría una llamada: `claude auth status`, sin correo ni tokens."""
    ejecutable = ejecutable or localizar()
    if not ejecutable:
        return {"error": "no encuentro el ejecutable claude"}
    env, retiradas = entorno("plan")
    out = {"variables_de_api_en_el_entorno": retiradas}
    try:
        v = subprocess.run([ejecutable, "--version"], capture_output=True, text=True, timeout=30, env=env)
        out["version"] = v.stdout.strip()
        p = subprocess.run([ejecutable, "auth", "status"], capture_output=True, text=True,
                           timeout=30, env=env)
        d = json.loads(p.stdout)
        for k in ("loggedIn", "authMethod", "apiProvider", "subscriptionType", "apiKeySource"):
            if k in d:
                out[k] = d[k]
    except Exception as e:
        out["error"] = "claude auth status no dio JSON (%s)" % e
    return out
