"""Escenarios de la importación del sistema viejo (modo espejo)."""
import json
import os
import tempfile
import unittest

from cos import db, importar


def _escribir(ruta, contenido):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(contenido, f, ensure_ascii=False)


class Importacion(unittest.TestCase):
    def setUp(self):
        self.raiz = tempfile.mkdtemp()
        g = os.path.join(self.raiz, "00_Global")
        self.master = os.path.join(g, "master_todo.json")
        _escribir(self.master, {"version": 1, "updated": "2026-12-01T17:32:50", "tasks": [
            {"id": "EPH-1", "ws": "EPH", "titulo": "Enviar oferta", "estado": "next",
             "clickup_id": "86abc", "borrador_hilo": {"thread": "t1"}},
            {"id": "NEX-1", "ws": "NEX", "titulo": "Factura", "estado": "done",
             "archivado_en": "2026Q4", "deadline": None},
        ]})
        _escribir(os.path.join(g, "master_todo_archivo_2026Q3.json"), {"tasks": [
            {"id": "WM-9", "ws": "WM", "titulo": "Vieja", "estado": "done"},
            {"id": "EPH-1", "ws": "EPH", "titulo": "Versión vieja", "estado": "done"},
        ]})
        ap = os.path.join(g, "todo_deltas", "applied")
        _escribir(os.path.join(ap, "20261001_101500_delta_sesion.json"), {
            "origen": "sesion_delta.py", "resumen": "x",
            "ops": [{"op": "add", "task": {"id": "EPH-1", "ws": "EPH", "titulo": "Enviar oferta"}},
                    {"op": "update", "task": {"id": "EPH-1", "estado": "next", "actualizada": "2026-10-01"}}]})
        _escribir(os.path.join(ap, "20260724_1330_delta.json"), {
            "generated": "2026-07-24T13:30", "source": "respuesta_directa_benjamin",
            "updates": [{"id": "NEX-1", "estado": "done", "nota": "OK"}]})
        _escribir(os.path.join(ap, "20260723_1421_delta.json"), {
            "generated": "2026-07-23T14:21", "source": "scan",
            "deltas": [{"task_id": "TRD-1", "accion": "actualizar", "detalle": "texto libre"}]})
        self.con = db.conectar(":memory:")

    def test_entran_todas_las_tareas_y_ningun_campo_se_pierde(self):
        r = importar.importar_todo(self.con, self.raiz)
        self.assertEqual(r["tareas"]["tareas"], 3)
        self.assertEqual(r["diferencias_con_master"], [])
        t = db.tarea(self.con, "EPH-1")
        self.assertEqual(t["borrador_hilo"], {"thread": "t1"})
        self.assertEqual(db.tarea(self.con, "NEX-1")["archivada_en"], "2026Q4")

    def test_si_una_tarea_esta_en_el_master_y_en_el_archivo_gana_el_master(self):
        importar.importar_todo(self.con, self.raiz)
        self.assertEqual(db.tarea(self.con, "EPH-1")["titulo"], "Enviar oferta")

    def test_cada_delta_aplicado_entra_en_el_historial_con_su_fecha_y_su_origen(self):
        importar.importar_todo(self.con, self.raiz)
        h = db.historia(self.con, "EPH-1")
        self.assertEqual([(x["op"], x["campo"]) for x in h], [("alta", None), ("cambio", "estado")])
        self.assertEqual(h[0]["ts"], "2026-10-01T10:15:00")
        self.assertEqual(h[0]["actor"], "sesion_delta.py")
        self.assertEqual(h[0]["lote"], "legado:20261001_101500_delta_sesion.json")

    def test_el_valor_anterior_que_el_legado_no_guardo_queda_vacio_no_inventado(self):
        importar.importar_todo(self.con, self.raiz)
        self.assertIsNone(db.historia(self.con, "EPH-1")[1]["antes"])

    def test_importar_dos_veces_da_lo_mismo(self):
        a = importar.importar_todo(self.con, self.raiz)
        b = importar.importar_todo(self.con, self.raiz)
        self.assertEqual(b["historial"]["deltas_nuevos"], 0)
        self.assertEqual(a["recuento"]["historial"], b["recuento"]["historial"])
        self.assertEqual(b["recuento"]["tareas"], 3)

    def test_un_delta_de_forma_desconocida_se_nombra_y_no_genera_historial(self):
        r = importar.importar_todo(self.con, self.raiz)
        self.assertEqual([x["fichero"] for x in r["historial"]["sin_entender"]], ["20260723_1421_delta.json"])
        self.assertEqual(db.historia(self.con, "TRD-1"), [])

    def test_la_forma_antigua_updates_si_se_entiende(self):
        importar.importar_todo(self.con, self.raiz)
        self.assertEqual({x["campo"] for x in db.historia(self.con, "NEX-1")}, {"estado", "nota"})

    def test_una_tarea_que_no_cabe_se_rechaza_con_motivo_y_la_comparacion_la_delata(self):
        with open(self.master, encoding="utf-8") as f:
            d = json.load(f)
        d["tasks"].append({"id": "X-1", "ws": "EPH", "titulo": "Rara", "estado": "done_for_now"})
        _escribir(self.master, d)
        r = importar.importar_todo(self.con, self.raiz)
        self.assertEqual(r["tareas"]["rechazadas"][0]["id"], "X-1")
        self.assertIn("X-1 está en el master y no en la base", r["diferencias_con_master"])

    def test_cuando_la_base_ya_es_el_registro_no_se_reimporta_encima(self):
        importar.importar_todo(self.con, self.raiz)
        db.poner_meta(self.con, "modo", "registro")
        with self.assertRaises(db.ErrorDeDatos):
            importar.importar_todo(self.con, self.raiz)

    def test_la_importacion_no_escribe_en_el_sistema_viejo(self):
        antes = os.path.getmtime(self.master)
        importar.importar_todo(self.con, self.raiz)
        self.assertEqual(os.path.getmtime(self.master), antes)


if __name__ == "__main__":
    unittest.main()
