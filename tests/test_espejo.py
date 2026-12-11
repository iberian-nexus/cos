"""Escenarios del espejo de ClickUp en sombra (D3). Casos reales del 01-02/12/2026."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cos import clickup_espejo as e


def tarjeta(i, nombre, estado="to do", tipo="open"):
    return {"id": i, "name": nombre, "status": {"status": estado, "type": tipo}, "url": "u/" + i}


def tarea(i, cid=None, estado="next", ws="EPH", titulo="t"):
    return {"id": i, "clickup_id": cid, "estado": estado, "ws": ws, "titulo": titulo}


class Espejo(unittest.TestCase):
    def test_tarjeta_nueva_se_crearia(self):
        r = e.comparar([tarjeta("c1", "Llamar a Wenea")], [])
        self.assertEqual([x["tarjeta"] for x in r["crear"]], ["c1"])

    def test_tarjeta_cerrada_cierra_la_tarea_del_cos(self):
        r = e.comparar([tarjeta("c1", "x", "complete", "done")], [tarea("EPH-1", "c1")])
        self.assertEqual(r["cerrar_en_cos"][0]["tarea"], "EPH-1")

    def test_gana_clickup_en_el_estado(self):
        r = e.comparar([tarjeta("c1", "x", "on hold", "custom")], [tarea("EPH-1", "c1", "next")])
        self.assertEqual(r["cambiar_estado"][0]["a"], "waiting")

    def test_waiting_e_in_progress_son_lo_mismo(self):
        r = e.comparar([tarjeta("c1", "x", "in progress", "custom")], [tarea("EPH-1", "c1", "waiting")])
        self.assertEqual(r["cambiar_estado"], [])

    def test_estado_sin_equivalencia_no_cambia(self):
        r = e.comparar([tarjeta("c1", "x", "planning", "custom")], [tarea("EPH-1", "c1", "next")])
        self.assertEqual(r["cambiar_estado"], [])
        self.assertEqual(r["sin_cambios"], 1)

    def test_expediente_no_es_tarea(self):
        r = e.comparar([tarjeta("c1", "O26031 Albacete")], [])
        self.assertEqual(r["crear"], [])
        self.assertEqual(len(r["expedientes"]), 1)

    def test_ignorada_no_se_crea(self):
        r = e.comparar([tarjeta("c1", "x")], [], ignoradas=["c1"])
        self.assertEqual(r["crear"], [])

    def test_tarjeta_cerrada_sin_tarea_no_se_crea(self):
        r = e.comparar([tarjeta("c1", "x", "complete", "done")], [])
        self.assertEqual(r["crear"], [])

    def test_duplicados_de_xavi_se_detectan(self):
        # caso del 01/12: [ACTA] que repite una tarjeta existente
        a = tarjeta("c1", "Aramark: separar oferta gastronomica de la financiacion del proyecto")
        b = tarjeta("c2", "[ACTA] Aramark separar oferta gastronomica de la financiacion")
        r = e.comparar([a, b], [])
        self.assertEqual(len(r["posibles_duplicados_en_clickup"]), 1)

    def test_tarea_eph_con_tarjeta_que_ya_no_aparece(self):
        r = e.comparar([], [tarea("EPH-1", "c9")])
        self.assertEqual(r["tarea_sin_tarjeta_visible"][0]["tarea"], "EPH-1")

    def test_solo_mira_eph_para_huerfanas(self):
        r = e.comparar([], [tarea("WM-1", None, ws="WM"), tarea("EPH-2", None)])
        self.assertEqual([x["tarea"] for x in r["eph_sin_tarjeta"]], ["EPH-2"])

    def test_pasada_no_escribe_mas_que_el_informe(self):
        d = tempfile.mkdtemp()
        m = os.path.join(d, "master.json")
        json.dump({"tasks": [tarea("EPH-1", "c1")]}, open(m, "w"))
        antes = open(m).read()
        calls = []
        def get(path, tok):
            calls.append(path)
            return {"tasks": [tarjeta("c1", "x", "complete", "done")]} if "include_closed=true" in path else {"tasks": []}
        out = os.path.join(d, "out")
        res = e.pasada("tok", get, "9015492016", "106653698", m, out)
        self.assertEqual(res["cerrar_en_cos"], 1)
        self.assertEqual(open(m).read(), antes)                 # el master no se toca
        self.assertEqual(sorted(os.listdir(out)), ["espejo_clickup_sombra.json", "espejo_clickup_sombra.md"])
        self.assertTrue(all("9015492016" in c for c in calls))   # solo el workspace de EPH

    def test_stand_by_de_tipo_done_no_cierra(self):
        # caso real del 03/12: 27 tareas vivas con su tarjeta en "stand by" (tipo done)
        r = e.comparar([tarjeta("c1", "x", "stand by", "done")], [tarea("EPH-1", "c1", "waiting")])
        self.assertEqual(r["cerrar_en_cos"], [])
        self.assertEqual(r["sin_cambios"], 1)

    def test_expediente_con_guion_bajo(self):
        r = e.comparar([tarjeta("c1", "O26031_A3_EE_ES_ENDESA_ALBACETE", "en progreso", "custom")], [])
        self.assertEqual(r["crear"], [])

    def test_cuenta_del_embudo_no_es_tarea(self):
        r = e.comparar([tarjeta("c1", "SODEXO", "contacted", "custom")], [])
        self.assertEqual(r["crear"], [])

    def test_aparcada_y_stand_by_no_cambia(self):
        r = e.comparar([tarjeta("c1", "x", "stand by", "done")], [tarea("EPH-1", "c1", "postponed")])
        self.assertEqual(r["cambiar_estado"], [])

    def test_pasos_del_mismo_proyecto_no_son_duplicados(self):
        a = tarjeta("c1", "Iberdrola bp pulse · Go / no-go de inversión ubicación 1")
        b = tarjeta("c2", "Iberdrola bp pulse · Firma del contrato ubicación 1 (vía su sistema de firma)")
        self.assertEqual(e.comparar([a, b], [])["posibles_duplicados_en_clickup"], [])


if __name__ == "__main__":
    unittest.main()
