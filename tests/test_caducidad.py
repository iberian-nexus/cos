"""Escenarios de qué se borra (D4)."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cos.reglas import caducidad as c


class Caducidad(unittest.TestCase):
    def test_lo_de_benjamin_y_terceros_nunca(self):
        for t in ("correo", "contrato", "transcripcion", "entregable", "tarea"):
            self.assertEqual(c.accion(t, 10000), "mantener", t)

    def test_audio_solo_con_transcripcion_valida(self):
        self.assertEqual(c.accion("audio_reunion", 91, transcripcion_valida=True), "borrar")
        self.assertEqual(c.accion("audio_reunion", 400, transcripcion_valida=False), "mantener")
        self.assertEqual(c.accion("audio_reunion", 89, transcripcion_valida=True), "mantener")

    def test_copias_de_la_maquina_caducan(self):
        self.assertEqual(c.accion("exportacion", 8), "borrar")
        self.assertEqual(c.accion("cola_procesada", 29), "mantener")

    def test_informes_al_archivo(self):
        self.assertEqual(c.accion("informe_sistema", 91), "archivar")

    def test_lo_desconocido_no_se_toca(self):
        self.assertEqual(c.accion("algo_nuevo", 9999), "mantener")


if __name__ == "__main__":
    unittest.main()
