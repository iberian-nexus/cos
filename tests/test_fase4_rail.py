"""Fase 4 (12/12/2026): las etapas del raíl ya no escriben master_todo.json.

Escenarios con el puente_util y el comentario_estado de verdad (AI-CoS/scripts) y el
núcleo de verdad sobre una base temporal. Lo único de mentira es `_nucleo`, que en vez de
abrir ~/.aicos/cos.sqlite entrega a `guardar_en` con la base de la prueba.
"""
import datetime
import json
import os
import sys
import tempfile
import types
import unittest

from cos import db, importar, nucleo
from tests.test_llm_puente import SCRIPTS

if SCRIPTS and SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

MASTER = {"version": 1, "updated": "x", "tasks": [
    {"id": "EPH-1", "ws": "EPH", "titulo": "Enviar oferta", "estado": "next", "clickup_id": "86abc",
     "comentario_benjamin": "[%s 09:00] falta el anexo"},
    {"id": "NEX-1", "ws": "NEX", "titulo": "Factura", "estado": "next"},
]}


@unittest.skipUnless(SCRIPTS, "no encuentro AI-CoS/scripts")
class RailPorElNucleo(unittest.TestCase):
    def setUp(self):
        import puente_util
        self.pu = puente_util
        self.raiz = tempfile.mkdtemp()
        self.g = os.path.join(self.raiz, "00_Global")
        os.makedirs(os.path.join(self.g, "todo_deltas", "applied"))
        self.ruta = os.path.join(self.g, "master_todo.json")
        m = json.loads(json.dumps(MASTER))
        m["tasks"][0]["comentario_benjamin"] %= datetime.date.today().strftime("%d/%m")
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        self.con = db.conectar(":memory:")
        importar.importar_tareas(self.con, self.ruta)
        db.poner_meta(self.con, "modo", "registro")
        self.archiv = os.path.join(self.raiz, "archiv")
        self._manda(True)
        self.addCleanup(setattr, self.pu, "_nucleo", self.pu._nucleo)

    def _manda(self, si):
        falso = types.SimpleNamespace(
            guardar=lambda tareas, actor, lote=None: nucleo.guardar_en(self.con, self.raiz, tareas, actor, lote))
        self.pu._nucleo = (lambda: falso) if si else (lambda: None)

    def _master(self):
        with open(self.ruta, encoding="utf-8") as f:
            return json.load(f)

    def test_guardar_todo_entrega_al_nucleo_y_no_deja_copia_antes(self):
        datos = self._master()
        datos["tasks"][0]["estado"] = "waiting"
        self.pu.guardar_todo(self.ruta, datos, self.archiv, "20261212_2100", "sync")
        self.assertEqual(db.historia(self.con, "EPH-1")[-1]["actor"], "rail:sync")
        self.assertEqual(self._master()["tasks"][0]["estado"], "waiting")
        self.assertFalse(os.path.isdir(self.archiv))          # la copia la hace el núcleo
        self.assertEqual(len(os.listdir(os.path.join(self.raiz, nucleo.COPIAS_REL))), 1)

    def test_si_la_base_rechaza_una_ficha_la_etapa_falla_a_la_vista(self):
        datos = self._master()
        datos["tasks"].append({"id": "EPH-9", "ws": "EPH", "titulo": "Mal", "estado": "inbox",
                               "prioridad": "urgent"})
        with self.assertRaises(self.pu.PuenteError) as e:
            self.pu.guardar_todo(self.ruta, datos, self.archiv, "20261212_2100", "ingress")
        self.assertIn("EPH-9", str(e.exception))

    def test_las_guardas_de_siempre_siguen_delante(self):
        datos = self._master()
        datos["tasks"] = datos["tasks"][:1]
        datos["tasks"][0]["estado"] = "waiting"
        with self.assertRaises(self.pu.PuenteError):
            self.pu.guardar_todo(self.ruta, datos, self.archiv, "20261212_2100", "sync")
        self.assertEqual(db.tarea(self.con, "EPH-1")["estado"], "next")

    def test_en_modo_espejo_escribe_el_fichero_como_antes(self):
        self._manda(False)
        datos = self._master()
        datos["tasks"][0]["estado"] = "waiting"
        self.pu.guardar_todo(self.ruta, datos, self.archiv, "20261212_2100", "sync")
        self.assertEqual(self._master()["tasks"][0]["estado"], "waiting")
        self.assertEqual(db.tarea(self.con, "EPH-1")["estado"], "next")    # la base no se entera
        self.assertEqual(len(os.listdir(self.archiv)), 1)

    def test_comentario_estado_entrega_solo_su_campo(self):
        import comentario_estado as ce
        for k, v in (("MASTER", self.ruta), ("APLICADOS", os.path.join(self.g, "todo_deltas", "applied")),
                     ("log", lambda *_: None)):
            self.addCleanup(setattr, ce, k, getattr(ce, k))
            setattr(ce, k, v)
        antes = len(db.historia(self.con, "EPH-1"))
        r = ce.calcular()
        self.assertEqual(r["cambios"], 1)
        self.assertTrue(self._master()["tasks"][0]["comentario_estado"].startswith("PENDIENTE"))
        self.assertTrue(db.tarea(self.con, "EPH-1")["comentario_estado"].startswith("PENDIENTE"))
        self.assertEqual(len(db.historia(self.con, "EPH-1")), antes)      # derivado: sin historial
        self.assertEqual(ce.calcular()["cambios"], 0)
        self.assertEqual(nucleo.absorber(self.con, self._master())["campos"], 0)


if __name__ == "__main__":
    unittest.main()
