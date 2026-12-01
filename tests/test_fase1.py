"""Los pasos de la comprobación de la fase 1 sobre una base temporal, con un Drive
temporal, un `claude` falso y una base de WhatsApp falsa. La pasada de verdad solo
corre en el Mac: `python -m cos.fase1`."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from cos import config, db, fase1, rutas
from tests import test_juez, test_whatsapp

CFG = config.cargar(fichero="/no/existe", local="/no/existe")
CFG["juez"]["auth"] = "plan"        # el claude de mentira no necesita clave


class Fase1(unittest.TestCase):
    def _correr(self, salida_claude, codigo=0):
        raiz = test_whatsapp.Sincronizacion()._raiz_con_lista()
        g = os.path.join(raiz, "00_Global")
        with open(os.path.join(g, "master_todo.json"), "w", encoding="utf-8") as f:
            json.dump({"updated": "x", "tasks": [
                {"id": "EPH-1", "ws": "EPH", "titulo": "Enviar oferta", "estado": "next"}]}, f)
        os.makedirs(os.path.join(g, "todo_deltas", "applied"))
        ruta_base = os.path.join(tempfile.mkdtemp(), "cos.sqlite")
        con = db.conectar(ruta_base)
        exe, _ = test_juez.claude_de_mentira(salida_claude, codigo)
        try:
            return fase1.correr(con, CFG, raiz, ruta_base, ejecutable=exe, ruta_wa=test_whatsapp.base_whatsapp())
        finally:
            con.close()

    def test_con_todo_en_orden_deja_base_coste_y_diagnostico_en_el_informe(self):
        inf = self._correr(dict(test_juez.RESULTADO, structured_output={
            "requiere_respuesta": True, "por_que": "x", "borrador": "y", "faltan": []}))
        self.assertTrue(inf["base"]["ok"])
        self.assertEqual(inf["base"]["recuento"]["tareas"], 1)
        self.assertEqual(len(inf["claude"]["llamadas"]), 5)
        self.assertAlmostEqual(inf["claude"]["coste_total_usd"], 5 * 0.0123)
        self.assertEqual(inf["whatsapp"]["guardado_en_la_base"]["mensajes_nuevos"], 6)
        self.assertIn("Base: 1 tareas", fase1.resumen(inf))
        json.dumps(inf)                                   # el informe se puede escribir tal cual

    def test_sin_credito_para_a_la_primera_y_el_resto_de_pasos_corre(self):
        inf = self._correr(dict(test_juez.RESULTADO, is_error=True, total_cost_usd=0,
                                result="Credit balance is too low"), codigo=1)
        self.assertEqual(len(inf["claude"]["llamadas"]), 1)
        self.assertEqual(inf["claude"]["llamadas"][0]["tipo_error"], "tope")
        self.assertFalse(inf["claude"]["ok"])
        self.assertTrue(inf["base"]["ok"])
        self.assertTrue(inf["whatsapp"]["ok"])

    def test_sin_la_clave_del_credito_el_resumen_dice_que_hacer(self):
        import copy
        from unittest import mock
        from cos import juez
        cfg = copy.deepcopy(CFG)
        cfg["juez"]["auth"] = "credito_api"
        with mock.patch.object(juez, "CLAVE_CREDITO", "/no/existe/clave_credito_api"):
            raiz = test_whatsapp.Sincronizacion()._raiz_con_lista()
            g = os.path.join(raiz, "00_Global")
            with open(os.path.join(g, "master_todo.json"), "w", encoding="utf-8") as f:
                json.dump({"updated": "x", "tasks": []}, f)
            os.makedirs(os.path.join(g, "todo_deltas", "applied"))
            ruta = os.path.join(tempfile.mkdtemp(), "cos.sqlite")
            con = db.conectar(ruta)
            exe, _ = test_juez.claude_de_mentira(test_juez.RESULTADO)
            inf = fase1.correr(con, cfg, raiz, ruta, ejecutable=exe, ruta_wa=test_whatsapp.base_whatsapp())
            con.close()
        self.assertEqual(len(inf["claude"]["llamadas"]), 1)
        self.assertIn("Falta la clave del crédito de API", fase1.resumen(inf))

    def test_fuera_del_mac_la_orden_no_hace_nada(self):
        with mock.patch.object(rutas, "es_el_mac", return_value=False), redirect_stdout(io.StringIO()):
            self.assertEqual(fase1.main(), 2)

    def test_el_dossier_de_prueba_no_lleva_ningun_nombre_real(self):
        texto = fase1._dossier_de_prueba()
        for nombre in ("Robin", "Xavi", "Endesa", "Ricardo", "Chargia", "WhyMalaga"):
            self.assertNotIn(nombre, texto)


if __name__ == "__main__":
    unittest.main()
