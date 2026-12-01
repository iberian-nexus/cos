"""Escenarios de la configuración (fase 1)."""
import json
import os
import tempfile
import unittest

from cos import config


class Configuracion(unittest.TestCase):
    def _fichero(self, contenido):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(contenido, f)
        f.close()
        self.addCleanup(os.remove, f.name)
        return f.name

    def test_la_configuracion_del_repositorio_es_valida(self):
        cfg = config.cargar(local="/no/existe")
        self.assertEqual(cfg["juez"]["tope_mes_usd"], 80)           # D7
        self.assertEqual(cfg["juez"]["escalera"][-1]["nivel"], "programado")
        self.assertEqual(cfg["juez"]["reserva_diaria"], "13:00")

    def test_la_escalera_es_la_aprobada_el_01_12(self):
        esc = config.cargar(local="/no/existe")["juez"]["escalera"]
        self.assertEqual([(p["desde"], p["nivel"]) for p in esc],
                         [(0.5, "aviso"), (0.6, "filtro_estricto"), (0.75, "haiku"), (1.0, "programado")])

    def test_sin_ningun_fichero_el_juez_sigue_gastando_el_credito_de_api_no_el_plan(self):
        cfg = config.cargar(fichero="/no/existe", local="/no/existe")
        self.assertEqual(cfg["juez"]["auth"], "credito_api")

    def test_el_juez_del_repositorio_gasta_el_credito_de_api_d7(self):
        self.assertEqual(config.cargar(local="/no/existe")["juez"]["auth"], "credito_api")

    def test_el_ajuste_local_del_mac_gana_al_del_repositorio(self):
        local = self._fichero({"juez": {"tope_mes_usd": 40}})
        cfg = config.cargar(local=local)
        self.assertEqual(cfg["juez"]["tope_mes_usd"], 40)
        self.assertEqual(cfg["juez"]["modelo"], "sonnet")           # lo demás no se pierde

    def test_un_tope_negativo_no_se_acepta_y_el_error_lo_dice(self):
        local = self._fichero({"juez": {"tope_mes_usd": -5}})
        with self.assertRaises(config.ErrorDeConfiguracion) as e:
            config.cargar(local=local)
        self.assertIn("tope_mes_usd", str(e.exception))

    def test_una_escalera_que_no_acaba_en_modo_programado_no_se_acepta(self):
        local = self._fichero({"juez": {"escalera": [{"desde": 0.5, "nivel": "aviso"}]}})
        with self.assertRaises(config.ErrorDeConfiguracion):
            config.cargar(local=local)

    def test_un_fichero_roto_se_rechaza_en_vez_de_ignorarse(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        f.write("{esto no es json")
        f.close()
        self.addCleanup(os.remove, f.name)
        with self.assertRaises(config.ErrorDeConfiguracion):
            config.cargar(local=f.name)

    def test_las_claves_que_empiezan_por_guion_bajo_son_comentarios(self):
        cfg = config.cargar(local="/no/existe")
        self.assertNotIn("_nota", cfg)
        self.assertNotIn("_nota", cfg["juez"])

    def test_la_frontera_se_lee_por_la_misma_puerta(self):
        f = config.frontera()
        self.assertEqual(f["cuentas"]["benjamin@whymalaga.com"], "WM")


if __name__ == "__main__":
    unittest.main()
