"""Puente del rail al juez (02/12/2026, D7 paso 1): AI-CoS/scripts/llm.py llama a cos.juez.

Sin modelo de verdad. Los escenarios sustituyen el juez por uno de mentira; el último
usa el juez real con un `claude` de mentira en el PATH.
"""
import json
import os
import sys
import tempfile
import types
import unittest

from cos import config, db, juez, rutas
from tests.test_juez import RESULTADO, claude_de_mentira


def _carpeta_scripts():
    for c in (os.environ.get("AICOS_SCRIPTS"), os.path.join(rutas.DRIVE_AICOS, "scripts"),
              os.path.join(rutas.HOME, "mnt", "AI-CoS", "scripts")):
        if c and os.path.isfile(os.path.join(c, "llm.py")):
            return c
    return None


SCRIPTS = _carpeta_scripts()
if SCRIPTS and SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)


def cfg():
    c = config.cargar(fichero="/no/existe", local="/no/existe")
    c["juez"]["auth"] = "plan"
    return c


class JuezDeMentira:
    CLAVE_CREDITO = "/no/existe"

    def __init__(self, nivel=None, respuesta=None):
        self.nivel, self.respuesta, self.llamadas = nivel, respuesta, []

    def estado(self, con, c):
        return {"nivel": self.nivel}

    def localizar(self):
        return "/bin/claude"

    def llamar(self, prompt, proposito, c, con=None, modelo=None, perfil=None, sistema=None, **k):
        self.llamadas.append({"prompt": prompt, "proposito": proposito, "modelo": modelo,
                              "perfil": perfil, "sistema": sistema})
        return dict(self.respuesta)


@unittest.skipIf(SCRIPTS is None, "no encuentro AI-CoS/scripts/llm.py")
class Puente(unittest.TestCase):
    def setUp(self):
        import llm
        self.llm = llm
        d = tempfile.mkdtemp()
        self.orig = (llm.USO, llm.FALLOS, llm._abrir)
        llm.USO, llm.FALLOS = os.path.join(d, "uso.json"), os.path.join(d, "fallos.json")

    def tearDown(self):
        self.llm.USO, self.llm.FALLOS, self.llm._abrir = self.orig

    def con_juez(self, j):
        self.llm._abrir = lambda: (cfg(), db.conectar(":memory:"), j)

    def test_respuesta_json_buena_se_devuelve_y_cuenta_una_llamada(self):
        j = JuezDeMentira(respuesta={"ok": True, "texto": '```json\n{"a": 1}\n```', "coste_usd": 0.02})
        self.con_juez(j)
        dato, motivo = self.llm.preguntar_json("SIS", "dossier", esquema_pista='{"a": 0}', proposito="correo")
        self.assertEqual(dato, {"a": 1}); self.assertIsNone(motivo)
        self.assertEqual(j.llamadas[0]["sistema"], "SIS")
        self.assertEqual(j.llamadas[0]["perfil"], "minimo")
        self.assertIn('{"a": 0}', j.llamadas[0]["prompt"])
        self.assertEqual(self.llm._uso_hoy()["llamadas"], 1)

    def test_un_dossier_que_falla_dos_veces_no_se_vuelve_a_pagar(self):
        j = JuezDeMentira(respuesta={"ok": True, "texto": "no es json", "coste_usd": 0.02})
        self.con_juez(j)
        for _ in range(3):
            dato, motivo = self.llm.preguntar_json("SIS", "mismo dossier")
        self.assertIsNone(dato)
        self.assertEqual(len(j.llamadas), 2)
        self.assertIn("no se reintenta", motivo)
        self.llm.preguntar_json("SIS", "otro dossier")
        self.assertEqual(len(j.llamadas), 3)

    def test_al_tope_del_mes_no_se_llama_y_no_hay_juez(self):
        j = JuezDeMentira(nivel="programado", respuesta={"ok": True, "texto": "{}"})
        self.con_juez(j)
        dato, motivo = self.llm.preguntar_json("SIS", "x")
        self.assertIsNone(dato); self.assertIn("Scan", motivo)
        self.assertEqual(j.llamadas, [])
        self.assertFalse(self.llm.disponible())
        self.assertEqual(self.llm.presupuesto_restante(), 0)

    def test_desde_el_escalon_haiku_clickup_clasifica_con_haiku_y_el_correo_sigue_con_sonnet(self):
        j = JuezDeMentira(nivel="haiku", respuesta={"ok": True, "texto": "{}"})
        self.con_juez(j)
        self.llm.preguntar_json("SIS", "tarjeta", clasificar=True)
        self.llm.preguntar_json("SIS", "correo")
        self.assertEqual(j.llamadas[0]["modelo"], "haiku")
        self.assertEqual(j.llamadas[1]["modelo"], "sonnet")

    def test_con_filtro_estricto_baja_el_tope_diario(self):
        self.con_juez(JuezDeMentira(nivel="filtro_estricto"))
        self.assertEqual(self.llm.presupuesto_restante(), self.llm.TOPE_DIA_ESTRICTO)
        self.con_juez(JuezDeMentira(nivel=None))
        self.assertEqual(self.llm.presupuesto_restante(), self.llm.TOPE_DIA)

    def test_un_corte_por_credito_no_cuenta_como_fallo_del_dossier(self):
        j = JuezDeMentira(respuesta={"ok": False, "tipo_error": "tope", "error": "credit balance"})
        self.con_juez(j)
        dato, motivo = self.llm.preguntar_json("SIS", "x")
        self.assertIsNone(dato); self.assertIn("tope", motivo)
        self.assertEqual(self.llm._fallos_vivos(), {})

    def test_si_el_programa_no_carga_no_revienta(self):
        def roto():
            raise RuntimeError("sin ~/cos")
        self.llm._abrir = roto
        self.assertFalse(self.llm.disponible())
        self.assertEqual(self.llm.presupuesto_restante(), 0)
        dato, motivo = self.llm.preguntar_json("SIS", "x")
        self.assertIsNone(dato); self.assertIn("no disponible", motivo)

    def test_con_el_juez_real_y_un_claude_de_mentira_la_llamada_queda_apuntada(self):
        salida = dict(RESULTADO, result='{"requiere_respuesta": false}')
        ruta, rastro = claude_de_mentira(salida)
        fichero = os.path.join(tempfile.mkdtemp(), "b.sqlite")
        db.conectar(fichero).close()
        self.llm._abrir = lambda: (cfg(), db.conectar(fichero), types.SimpleNamespace(
            estado=juez.estado, localizar=juez.localizar, CLAVE_CREDITO=juez.CLAVE_CREDITO,
            llamar=lambda *a, **k: juez.llamar(*a, ejecutable=ruta, **k)))
        dato, motivo = self.llm.preguntar_json("SISTEMA DEL TRIAJE", "dossier", proposito="correo")
        self.assertEqual(dato, {"requiere_respuesta": False}, motivo)
        con = db.conectar(fichero)
        fila = con.execute("SELECT proposito, ok, coste_usd FROM llm_uso").fetchone()
        self.assertEqual((fila["proposito"], fila["ok"]), ("correo", 1))
        argv = json.load(open(rastro))["argv"]
        self.assertTrue(any(a.endswith("SISTEMA DEL TRIAJE") for a in argv))   # 13/12: con la base delante


if __name__ == "__main__":
    unittest.main()
