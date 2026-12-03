"""La copia de los scripts del sistema: solo copia, nunca toca el origen."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cos import copia_rail as c


class CopiaRail(unittest.TestCase):
    def test_copia_y_deja_fuera_bak(self):
        o, d = tempfile.mkdtemp(), tempfile.mkdtemp()
        for n in ("a.py", "config.json", "a.py.bak_20261112", ".oculto.py"):
            open(os.path.join(o, n), "w").write(n)
        os.makedirs(os.path.join(o, "jobs"))
        self.assertEqual(c.copiar(o, d), (2, 0))
        self.assertEqual(sorted(os.listdir(d)), ["a.py", "config.json"])
        self.assertEqual(c.copiar(o, d), (0, 0))           # sin cambios no copia

    def test_borrado_en_origen_se_refleja_en_la_copia_y_el_origen_no_se_toca(self):
        o, d = tempfile.mkdtemp(), tempfile.mkdtemp()
        open(os.path.join(o, "a.py"), "w").write("1")
        open(os.path.join(d, "viejo.py"), "w").write("x")
        self.assertEqual(c.copiar(o, d), (1, 1))
        self.assertEqual(os.listdir(o), ["a.py"])


if __name__ == "__main__":
    unittest.main()
