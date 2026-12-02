"""Escenarios de la limpieza en sombra (D4): nunca toca nada."""
import os, sys, tempfile, time, unittest
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cos import limpieza as l


def fichero(raiz, rel, dias):
    p = os.path.join(raiz, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write("x"); t = time.time() - dias * 86400; os.utime(p, (t, t)); return p


class Limpieza(unittest.TestCase):
    def setUp(self):
        self.r = tempfile.mkdtemp()

    def test_traido_viejo_se_borraria_y_sigue_ahi(self):
        p = fichero(self.r, "00_Global/_traidos/a.pdf", 40)
        out = os.path.join(self.r, "4_Maquina")
        res = l.pasada(self.r, out)
        self.assertEqual(res["borraria"], 1)
        self.assertTrue(os.path.exists(p))

    def test_traido_reciente_se_mantiene(self):
        fichero(self.r, "00_Global/_traidos/a.pdf", 5)
        self.assertEqual(l.inventario(self.r)["borrar"], [])

    def test_audio_sin_control_no_se_borra(self):
        fichero(self.r, "00_Global/reuniones/procesado/w.m4a", 200)
        inv = l.inventario(self.r)
        self.assertEqual(inv["borrar"], [])
        self.assertEqual(len(inv["audios_candidatos_sin_control"]), 1)

    def test_documento_de_benjamin_no_se_toca(self):
        fichero(self.r, "WS_Ephemerall/oferta.docx", 400)
        self.assertEqual(l.inventario(self.r)["borrar"], [])

    def test_informe_viejo_se_archivaria(self):
        fichero(self.r, "00_Global/20260801_Medico_Parte.md", 120)
        self.assertEqual(len(l.inventario(self.r)["archivar"]), 1)


if __name__ == "__main__":
    unittest.main()
