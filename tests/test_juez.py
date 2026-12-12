"""Escenarios del juez (D7): claude -p, tope mensual y escalera.

No llaman al modelo de verdad: usan un `claude` de mentira que devuelve lo que el
escenario necesita. La llamada real se prueba en el Mac con `python -m cos.fase1`.
"""
import json
import os
import stat
import tempfile
import unittest

from cos import config, db, juez

CFG = config.cargar(fichero="/no/existe", local="/no/existe")
CFG["juez"]["auth"] = "plan"        # los escenarios de llamada no dependen de la clave
RESULTADO = {"type": "result", "subtype": "success", "is_error": False, "result": "listo",
             "total_cost_usd": 0.0123, "duration_ms": 900, "num_turns": 1, "session_id": "s1",
             "usage": {"input_tokens": 20, "output_tokens": 3, "cache_read_input_tokens": 0,
                       "cache_creation_input_tokens": 0},
             "modelUsage": {"claude-sonnet-5": {"costUSD": 0.0123, "inputTokens": 20, "outputTokens": 3}}}


def claude_de_mentira(salida, codigo=0, stderr=""):
    """Ejecutable que imprime `salida`, deja sus argumentos y su entorno en un fichero."""
    d = tempfile.mkdtemp()
    ruta = os.path.join(d, "claude")
    rastro = os.path.join(d, "rastro.json")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\nimport json, os, sys\n"
                "json.dump({'argv': sys.argv[1:], 'clave': os.environ.get('ANTHROPIC_API_KEY'),\n"
                "           'cwd': os.listdir('.')}, open(%r, 'w'))\n"
                "sys.stdout.write(%r)\nsys.stderr.write(%r)\nsys.exit(%d)\n"
                % (rastro, salida if isinstance(salida, str) else json.dumps(salida), stderr, codigo))
    os.chmod(ruta, os.stat(ruta).st_mode | stat.S_IXUSR)
    return ruta, rastro


def base():
    return db.conectar(":memory:")


class Escalera(unittest.TestCase):
    """D7: 50 % aviso · 60 % filtro más estricto · 75 % Haiku · 100 % modo programado."""
    ESC = CFG["juez"]["escalera"]

    def test_por_debajo_de_la_mitad_no_hay_aviso(self):
        self.assertIsNone(juez.escalon(39.99, 80, self.ESC))

    def test_a_los_40_dolares_de_80_sale_el_aviso(self):
        self.assertEqual(juez.escalon(40, 80, self.ESC), "aviso")

    def test_a_los_48_el_filtro_se_endurece(self):
        self.assertEqual(juez.escalon(48, 80, self.ESC), "filtro_estricto")

    def test_a_los_60_se_clasifica_con_haiku(self):
        self.assertEqual(juez.escalon(60, 80, self.ESC), "haiku")

    def test_a_los_80_pasa_a_modo_programado(self):
        self.assertEqual(juez.escalon(80, 80, self.ESC), "programado")
        self.assertEqual(juez.escalon(131.5, 80, self.ESC), "programado")


class Entorno(unittest.TestCase):
    def test_con_la_cuenta_del_plan_ninguna_clave_de_api_llega_a_claude(self):
        env, retiradas = juez.entorno("plan", base={"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-x",
                                                    "ANTHROPIC_BASE_URL": "http://otro"})
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        self.assertEqual(sorted(retiradas), ["ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"])

    def test_con_el_credito_de_api_la_clave_va_solo_al_proceso(self):
        original = {"PATH": "/bin"}
        env, _ = juez.entorno("credito_api", clave="sk-credito", base=original)
        self.assertEqual(env["ANTHROPIC_API_KEY"], "sk-credito")
        self.assertNotIn("ANTHROPIC_API_KEY", original)

    def test_credito_de_api_sin_clave_no_arranca(self):
        with self.assertRaises(ValueError):
            juez.entorno("credito_api", clave=None, base={})


class Errores(unittest.TestCase):
    def test_un_error_de_credito_cuenta_como_tope(self):
        for txt in ("Credit balance is too low", "You've hit your usage limit", "rate_limit_error",
                    "API Error: 429"):
            self.assertEqual(juez.clasificar_error(txt), "tope", txt)

    def test_sesion_caducada_no_es_tope(self):
        self.assertEqual(juez.clasificar_error("Not logged in · Please run /login"), "sesion")

    def test_lo_desconocido_es_otro(self):
        self.assertEqual(juez.clasificar_error("boom"), "otro")


class Llamada(unittest.TestCase):
    def test_una_llamada_buena_devuelve_el_texto_y_queda_apuntada_con_su_coste(self):
        exe, rastro = claude_de_mentira(RESULTADO)
        con = base()
        r = juez.llamar("hola", "prueba", CFG, con=con, ejecutable=exe)
        self.assertTrue(r["ok"])
        self.assertEqual(r["texto"], "listo")
        self.assertAlmostEqual(r["coste_usd"], 0.0123)
        f = dict(con.execute("SELECT * FROM llm_uso").fetchone())
        self.assertEqual((f["ok"], f["proposito"], f["tokens_salida"]), (1, "prueba", 3))
        self.assertAlmostEqual(juez.gasto_mes(con), 0.0123)

    def test_el_perfil_minimo_quita_herramientas_mcp_y_prompt_por_defecto(self):
        exe, rastro = claude_de_mentira(RESULTADO)
        juez.llamar("hola", "prueba", CFG, ejecutable=exe)
        with open(rastro) as f:
            d = json.load(f)
        argv = d["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--system-prompt", argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertIsNone(d["clave"])
        self.assertEqual(d["cwd"], [])                 # carpeta vacía: sin CLAUDE.md ni ajustes

    def test_con_esquema_devuelve_los_datos_estructurados(self):
        exe, _ = claude_de_mentira(dict(RESULTADO, structured_output={"requiere_respuesta": False}))
        r = juez.llamar("dossier", "juicio", CFG, ejecutable=exe, esquema={"type": "object"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["datos"], {"requiere_respuesta": False})

    def test_si_pedimos_esquema_y_no_llega_no_se_da_por_buena(self):
        exe, _ = claude_de_mentira(RESULTADO)
        r = juez.llamar("dossier", "juicio", CFG, ejecutable=exe, esquema={"type": "object"})
        self.assertFalse(r["ok"])
        self.assertEqual(r["tipo_error"], "otro")

    def test_un_error_de_credito_queda_apuntado_como_tope_y_corta_las_siguientes(self):
        exe, _ = claude_de_mentira(dict(RESULTADO, is_error=True, total_cost_usd=0,
                                        result="Credit balance is too low"), codigo=1)
        con = base()
        r = juez.llamar("hola", "prueba", CFG, con=con, ejecutable=exe)
        self.assertFalse(r["ok"])
        self.assertEqual(r["tipo_error"], "tope")
        self.assertEqual(juez.estado(con, CFG)["nivel"], "programado")
        bueno, rastro = claude_de_mentira(RESULTADO)
        r2 = juez.llamar("hola", "prueba", CFG, con=con, ejecutable=bueno)
        self.assertEqual(r2["tipo_error"], "tope")
        self.assertFalse(os.path.exists(rastro))       # ni siquiera se lanzó

    def test_al_llegar_al_tope_de_80_no_se_llama_y_el_evento_espera(self):
        con = base()
        con.execute("INSERT INTO llm_uso (ts, proposito, ok, coste_usd) VALUES (?, 'juicio', 1, 80.0)",
                    (db.ahora(),))
        exe, rastro = claude_de_mentira(RESULTADO)
        r = juez.llamar("hola", "juicio", CFG, con=con, ejecutable=exe)
        self.assertEqual((r["ok"], r["tipo_error"]), (False, "tope"))
        self.assertFalse(os.path.exists(rastro))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM llm_uso").fetchone()[0], 1)

    def test_el_gasto_del_mes_pasado_no_cuenta(self):
        con = base()
        con.execute("INSERT INTO llm_uso (ts, proposito, ok, coste_usd) VALUES ('2026-10-15T10:00:00', 'j', 1, 79.0)")
        self.assertEqual(juez.estado(con, CFG, mes="2026-11")["nivel"], None)
        self.assertEqual(juez.estado(con, CFG, mes="2026-10")["nivel"], "haiku")

    def test_una_salida_que_no_es_json_es_un_error_apuntado_no_una_excepcion(self):
        exe, _ = claude_de_mentira("esto no es json", codigo=1, stderr="error: unknown option '--tools'")
        con = base()
        r = juez.llamar("hola", "prueba", CFG, con=con, ejecutable=exe)
        self.assertFalse(r["ok"])
        self.assertIn("unknown option", r["error"])
        self.assertEqual(con.execute("SELECT ok FROM llm_uso").fetchone()[0], 0)

    def test_con_credito_de_api_y_sin_clave_no_se_llama_y_dice_que_falta(self):
        import copy
        from unittest import mock
        cfg = copy.deepcopy(CFG)
        cfg["juez"]["auth"] = "credito_api"
        exe, rastro = claude_de_mentira(RESULTADO)
        with mock.patch.object(juez, "CLAVE_CREDITO", "/no/existe/clave"):
            r = juez.llamar("hola", "prueba", cfg, ejecutable=exe)
        self.assertEqual((r["ok"], r["tipo_error"]), (False, "sesion"))
        self.assertIn("clave_credito_api", r["error"].replace("/no/existe/clave", "clave_credito_api"))
        self.assertFalse(os.path.exists(rastro))

    def test_con_credito_de_api_la_clave_del_fichero_llega_solo_a_claude(self):
        import copy
        from unittest import mock
        cfg = copy.deepcopy(CFG)
        cfg["juez"]["auth"] = "credito_api"
        d = tempfile.mkdtemp()
        clave = os.path.join(d, "clave_credito_api")
        with open(clave, "w") as f:
            f.write("sk-ant-prueba\n")
        exe, rastro = claude_de_mentira(RESULTADO)
        with mock.patch.object(juez, "CLAVE_CREDITO", clave):
            r = juez.llamar("hola", "prueba", cfg, ejecutable=exe)
        self.assertTrue(r["ok"])
        with open(rastro) as f:
            self.assertEqual(json.load(f)["clave"], "sk-ant-prueba")
        self.assertNotIn("sk-ant-prueba", os.environ.get("ANTHROPIC_API_KEY", ""))

    def test_sin_claude_instalado_lo_dice_y_no_revienta(self):
        r = juez.llamar("hola", "prueba", CFG, ejecutable="/no/existe/claude")
        self.assertFalse(r["ok"])

    def test_la_salida_en_forma_de_lista_tambien_se_entiende(self):
        d = juez.interpretar(json.dumps([{"type": "system"}, RESULTADO]))
        self.assertEqual(d["result"], "listo")



class BaseDelJuez(unittest.TestCase):
    """Prompt base del Reglamento en el juez (Benjamin, 13/12/2026)."""

    def _sistema(self, cmd, bandera):
        return cmd[cmd.index(bandera) + 1]

    def test_minimo_lleva_la_base_delante_del_sistema(self):
        cmd = juez.orden("claude", "dossier", "m", sistema="Juzga este correo.")
        s = self._sistema(cmd, "--system-prompt")
        self.assertTrue(s.startswith(juez.BASE_JUEZ))
        self.assertTrue(s.endswith("Juzga este correo."))

    def test_minimo_sin_sistema_lleva_base_y_minimo(self):
        s = self._sistema(juez.orden("claude", "d", "m"), "--system-prompt")
        self.assertTrue(s.startswith(juez.BASE_JUEZ))
        self.assertIn(juez.SISTEMA_MINIMO, s)

    def test_defecto_lleva_la_base_en_el_append(self):
        cmd = juez.orden("claude", "d", "m", perfil="defecto", sistema="X")
        self.assertTrue(self._sistema(cmd, "--append-system-prompt").startswith(juez.BASE_JUEZ))

    def test_la_base_no_se_duplica(self):
        una = juez.con_base("X")
        self.assertEqual(juez.con_base(una), una)

    def test_la_base_no_promete_lo_que_el_juez_no_hace(self):
        for palabra in ("pregunta:", "carpeta", "envías"):
            self.assertNotIn(palabra, juez.BASE_JUEZ)

if __name__ == "__main__":
    unittest.main()
