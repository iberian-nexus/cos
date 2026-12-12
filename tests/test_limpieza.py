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
        out = os.path.join(self.r, "00_Global")
        res = l.pasada(self.r, out)
        self.assertEqual(res["borraria"], 1)
        self.assertTrue(os.path.exists(p))

    def test_traido_reciente_se_mantiene(self):
        fichero(self.r, "00_Global/_traidos/a.pdf", 5)
        self.assertEqual(l.inventario(self.r)["borrar"], [])

    def test_audio_sin_control_no_se_borra(self):
        fichero(self.r, "5_Reuniones/procesado/w.m4a", 200)
        inv = l.inventario(self.r)
        self.assertEqual(inv["borrar"], [])
        self.assertEqual(len(inv["audios_candidatos_sin_control"]), 1)

    def test_documento_de_benjamin_no_se_toca(self):
        fichero(self.r, "WS_Ephemerall/oferta.docx", 400)
        self.assertEqual(l.inventario(self.r)["borrar"], [])

    def test_informe_viejo_se_archivaria(self):
        fichero(self.r, "00_Global/20260801_Medico_Parte.md", 120)
        self.assertEqual(len(l.inventario(self.r)["archivar"]), 1)

class BorradoDoceMeses(unittest.TestCase):
    """S3 nueva, decisión 1 del 12/12/2026: doce meses en limpieza_D4 y se borra. Solo eso."""

    def setUp(self):
        self.r = tempfile.mkdtemp()
        self.viejo = fichero(self.r, "9_Archivo/2026-12/limpieza_D4/00_Global/_traidos/a.pdf", 5)
        self.reciente = fichero(self.r, "9_Archivo/2027-06/limpieza_D4/scripts/x.py.bak", 900)
        self.de_benjamin = fichero(self.r, "9_Archivo/2026-12/20261212_COS_Reglamento_v1.md", 900)
        self.otro_archivo = fichero(self.r, "9_Archivo/scripts__archiv/a_ANTES.py", 900)
        self.vivo = fichero(self.r, "WS_Ephemerall/limpieza_D4/oferta.docx", 900)

    def test_en_diciembre_de_2027_todavia_no_se_borra_nada(self):
        self.assertEqual(l.caducados_del_archivo(self.r, datetime(2027, 12, 31)), [])
        self.assertEqual(l.borrar_caducados(self.r, datetime(2027, 12, 31)), (0, []))
        self.assertTrue(os.path.exists(self.viejo))

    def test_en_enero_de_2028_se_borra_solo_la_carpeta_de_diciembre_de_2026(self):
        n, err = l.borrar_caducados(self.r, datetime(2028, 1, 1))
        self.assertEqual((n, err), (1, []))
        self.assertFalse(os.path.exists(self.viejo))
        for p in (self.reciente, self.de_benjamin, self.otro_archivo, self.vivo):
            self.assertTrue(os.path.exists(p), p)
        reg = open(os.path.join(self.r, "00_Global", "limpieza_aplicada.jsonl")).read()
        self.assertIn('"borrado": "9_Archivo/2026-12/limpieza_D4/00_Global/_traidos/a.pdf"', reg)

    def test_la_fecha_del_fichero_no_cuenta_cuenta_la_carpeta_del_mes(self):
        # el fichero de 2027-06 tiene 900 dias de antiguedad, pero entro en junio de 2027
        self.assertNotIn(os.path.relpath(self.reciente, self.r),
                         l.caducados_del_archivo(self.r, datetime(2028, 6, 30)))
        self.assertIn(os.path.relpath(self.reciente, self.r),
                      l.caducados_del_archivo(self.r, datetime(2028, 7, 1)))

    def test_en_sombra_solo_cuenta(self):
        out = os.path.join(self.r, "00_Global")
        l.pasada(self.r, out, ahora=datetime(2028, 1, 1), activo=False)
        self.assertTrue(os.path.exists(self.viejo))

    def test_en_activo_la_pasada_borra_y_lo_dice(self):
        out = os.path.join(self.r, "00_Global")
        res = l.pasada(self.r, out, ahora=datetime(2028, 1, 1), activo=True)
        self.assertEqual(res["borrados_12m"], 1)
        self.assertFalse(os.path.exists(self.viejo))
        self.assertTrue(os.path.exists(self.de_benjamin))

    def test_un_enlace_dentro_de_la_carpeta_no_se_sigue(self):
        fuera = fichero(self.r, "WS_WhyMalaga/contrato.pdf", 900)
        os.symlink(os.path.dirname(fuera), os.path.join(self.r, "9_Archivo/2026-12/limpieza_D4/enlace"))
        l.borrar_caducados(self.r, datetime(2028, 1, 1))
        self.assertTrue(os.path.exists(fuera))


if __name__ == "__main__":
    unittest.main()
