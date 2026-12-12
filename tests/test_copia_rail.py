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

    def test_reglamento_y_arquitectura_entran_en_la_copia(self):
        raiz, d = tempfile.mkdtemp(), tempfile.mkdtemp()
        sis = os.path.join(raiz, "3_Sistema"); os.makedirs(sis)
        for n in ("COS_Reglamento.md", "COS_Arquitectura.md", "lessons.md", "20261212_Otro.md"):
            open(os.path.join(sis, n), "w").write(n)
        self.assertEqual(c.copiar_documentos(sis, d), 2)
        self.assertEqual(sorted(os.listdir(d)), ["COS_Arquitectura.md", "COS_Reglamento.md"])
        self.assertEqual(c.copiar_documentos(sis, d), 0)
        open(os.path.join(sis, "COS_Reglamento.md"), "w").write("v2")
        self.assertEqual(c.copiar_documentos(sis, d), 1)

    def test_si_falta_un_documento_la_copia_anterior_se_queda(self):
        raiz, d = tempfile.mkdtemp(), tempfile.mkdtemp()
        open(os.path.join(d, "COS_Reglamento.md"), "w").write("v1")
        self.assertEqual(c.copiar_documentos(os.path.join(raiz, "3_Sistema"), d), 0)
        self.assertEqual(open(os.path.join(d, "COS_Reglamento.md")).read(), "v1")

    def test_publicar_deja_los_documentos_en_el_commit(self):
        import subprocess
        raiz, repo = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(raiz, "scripts")); os.makedirs(os.path.join(raiz, "3_Sistema"))
        open(os.path.join(raiz, "scripts", "a.py"), "w").write("1")
        open(os.path.join(raiz, "3_Sistema", "COS_Reglamento.md"), "w").write("r")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        r = c.publicar(repo, os.path.join(raiz, "scripts"), fecha="2026-12-12")
        self.assertTrue(r["commit"])
        self.assertEqual(r["documentos"], 1)
        ls = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True).stdout
        self.assertIn("rail/sistema/COS_Reglamento.md", ls)
        self.assertIn("rail/scripts/a.py", ls)


if __name__ == "__main__":
    unittest.main()
