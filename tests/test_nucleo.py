"""Escenarios del núcleo (relevo del 04/12/2026).

Con un compact_deltas y un scoring de mentira, mínimos, para no depender de Drive.
El ensayo con los módulos y los datos reales se hizo el 02/12 en la VM: 1.404 deltas
reales, 0 diferencias con compact_deltas en las 623 tareas.
"""
import json
import os
import shutil
import tempfile
import types
import unittest

from cos import db, nucleo


def cd_de_mentira():
    cd = types.SimpleNamespace(RECHAZADOS=None)

    def _cargar_delta(texto, fname=""):
        return json.loads(texto)

    def validar_estructura(d):
        return None if isinstance(d, dict) and isinstance(d.get("ops"), list) and d["ops"] else "sin ops"

    def separar_ops(delta, ids):
        ids = set(ids)
        validas, malas = [], []
        for i, op in enumerate(delta["ops"]):
            tid = (op.get("task") or {}).get("id")
            if op.get("op") == "update" and tid not in ids:
                malas.append((i, op, "ops[%d]: update sobre ID inexistente %s" % (i, tid)))
                continue
            if op.get("op") == "add" and tid in ids:
                malas.append((i, op, "ops[%d]: add sobre ID ya existente %s" % (i, tid)))
                continue
            validas.append(op)
            if op.get("op") == "add":
                ids.add(tid)
        return validas, malas, []

    def normalizar_task(t):
        return t

    def _frist_auto(task, tid):
        pass

    def _rechazar(ruta, fname, motivo):
        os.makedirs(cd.RECHAZADOS, exist_ok=True)
        shutil.move(ruta, os.path.join(cd.RECHAZADOS, fname))

    def _rechazar_parcial(fname, delta, malas, n):
        os.makedirs(cd.RECHAZADOS, exist_ok=True)
        with open(os.path.join(cd.RECHAZADOS, fname), "w") as f:
            json.dump({"ops": [op for _, op, _ in malas], "motivos": [m for _, _, m in malas]}, f)

    for fn in (_cargar_delta, validar_estructura, separar_ops, normalizar_task, _frist_auto,
               _rechazar, _rechazar_parcial):
        setattr(cd, fn.__name__, fn)
    return cd


def scoring_de_mentira():
    def recalcular(tareas, hoy=None):
        for t in tareas:
            t["score"] = 90 if t.get("prioridad") == "High" else 10
        return 0, []
    return types.SimpleNamespace(recalcular=recalcular)


MASTER = {"version": 1, "updated": "x", "schema": {"task": ["id"]}, "tasks": [
    {"id": "EPH-1", "ws": "EPH", "titulo": "Enviar oferta", "estado": "next", "prioridad": "High",
     "score": 90, "deadline": None, "nota_cos": "algo", "dependencias": []},
    {"id": "NEX-1", "ws": "NEX", "titulo": "Factura", "estado": "done", "creada": "2026-09-01",
     "nota": "ficha completa", "clickup_url": ""},
]}


class Nucleo(unittest.TestCase):
    def setUp(self):
        self.raiz = tempfile.mkdtemp()
        self.g = os.path.join(self.raiz, "00_Global")
        self.deltas = os.path.join(self.g, "todo_deltas")
        os.makedirs(self.deltas)
        self._escribir_master(MASTER)
        self.con = db.conectar(":memory:")
        from cos import importar
        importar.importar_tareas(self.con, self.ruta_master)
        db.poner_meta(self.con, "modo", "registro")
        self.cd, self.sc = cd_de_mentira(), scoring_de_mentira()
        self._legado = nucleo.legado
        nucleo.legado = lambda carpeta=None: (self.cd, self.sc)
        self.addCleanup(setattr, nucleo, "legado", self._legado)

    @property
    def ruta_master(self):
        return os.path.join(self.g, "master_todo.json")

    def _escribir_master(self, datos):
        with open(os.path.join(self.g, "master_todo.json"), "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)

    def _master(self):
        with open(self.ruta_master, encoding="utf-8") as f:
            return json.load(f)

    def _delta(self, nombre, ops):
        with open(os.path.join(self.deltas, nombre), "w", encoding="utf-8") as f:
            json.dump({"origen": "sesion_delta.py", "ops": ops}, f)

    def _pasada(self):
        return nucleo.pasada_en(self.con, self.raiz)

    # ---------------------------------------------------------------- deltas
    def test_un_delta_se_aplica_queda_en_el_historial_y_sale_en_el_master(self):
        self._delta("20261204_090000_delta_sesion.json",
                    [{"op": "update", "task": {"id": "EPH-1", "estado": "waiting", "comentario_benjamin": "enviada"}}])
        r = self._pasada()
        self.assertTrue(r["ok"], r)
        t = {x["id"]: x for x in self._master()["tasks"]}["EPH-1"]
        self.assertEqual((t["estado"], t["comentario_benjamin"]), ("waiting", "enviada"))
        h = [x for x in db.historia(self.con, "EPH-1") if x["campo"] == "estado"][-1]
        self.assertEqual((h["antes"], h["despues"], h["actor"]), ("next", "waiting", "sesion_delta.py"))
        self.assertIn("20261204_090000_delta_sesion.json", os.listdir(os.path.join(self.deltas, "applied")))

    def test_el_nucleo_no_sella_actualizada_por_su_cuenta(self):
        self._delta("d1.json", [{"op": "update", "task": {"id": "EPH-1", "nota_cos": "nueva"}}])
        self._pasada()
        self.assertNotIn("actualizada", {x["id"]: x for x in self._master()["tasks"]}["EPH-1"])

    def test_una_op_que_la_base_no_acepta_va_al_rechazo_parcial_y_las_demas_entran(self):
        self._delta("d2.json", [{"op": "update", "task": {"id": "EPH-1", "estado": "done_for_now"}},
                                {"op": "update", "task": {"id": "NEX-1", "nota": "otra"}}])
        r = self._pasada()
        self.assertFalse(r["ok"])
        self.assertEqual(db.tarea(self.con, "EPH-1")["estado"], "next")
        self.assertEqual(db.tarea(self.con, "NEX-1")["nota"], "otra")
        with open(os.path.join(self.deltas, "rechazados", "d2.json")) as f:
            rech = json.load(f)
        self.assertEqual(rech["ops"][0]["task"]["estado"], "done_for_now")
        self.assertIn("la base no lo acepta", rech["motivos"][0])

    def test_un_alta_nueva_entra_con_su_historial(self):
        self._delta("d3.json", [{"op": "add", "task": {"id": "WM-9", "ws": "WM", "titulo": "Llamar a Laura"}}])
        self._pasada()
        self.assertIn("WM-9", {x["id"] for x in self._master()["tasks"]})
        self.assertEqual(db.historia(self.con, "WM-9")[0]["op"], "alta")

    # ---------------------------------------------------------------- absorber
    def test_sin_cambios_de_nadie_una_pasada_no_toca_el_master(self):
        self._pasada()
        antes = os.path.getmtime(self.ruta_master)
        r = self._pasada()
        self.assertEqual(r["absorbido"]["campos"], 0)
        self.assertFalse(r["exportado"])
        self.assertEqual(os.path.getmtime(self.ruta_master), antes)

    def test_lo_que_escribe_una_etapa_vieja_en_el_master_se_absorbe_y_no_se_pierde(self):
        self._pasada()
        m = self._master()
        for t in m["tasks"]:
            if t["id"] == "EPH-1":
                t["clickup_id"] = "86abc"            # lo que haría clickup_sync
        self._escribir_master(m)
        r = self._pasada()
        self.assertEqual(r["absorbido"]["campos"], 1)
        self.assertEqual(db.tarea(self.con, "EPH-1")["clickup_id"], "86abc")
        self.assertEqual(db.historia(self.con, "EPH-1")[-1]["actor"], nucleo.ACTOR_LEGADO)

    def test_un_campo_que_falta_en_el_master_no_se_borra_de_la_base(self):
        self._pasada()
        m = self._master()
        for t in m["tasks"]:
            t.pop("nota_cos", None)
        self._escribir_master(m)
        self._pasada()
        self.assertEqual(db.tarea(self.con, "EPH-1")["nota_cos"], "algo")
        self.assertEqual({x["id"]: x for x in self._master()["tasks"]}["EPH-1"]["nota_cos"], "algo")

    def test_cuando_compactar_todo_archiva_una_tarea_la_base_guarda_el_munon_y_el_historial_lo_de_antes(self):
        self._pasada()
        m = self._master()
        m["tasks"] = [t if t["id"] != "NEX-1" else
                      {"id": "NEX-1", "ws": "NEX", "titulo": "Factura", "estado": "done",
                       "creada": "2026-09-01", "archivado_en": "master_todo_archivo_2026Q3.json"}
                      for t in m["tasks"]]
        self._escribir_master(m)
        self._pasada()
        t = {x["id"]: x for x in self._master()["tasks"]}["NEX-1"]
        self.assertNotIn("nota", t)
        self.assertEqual(t["archivado_en"], "master_todo_archivo_2026Q3.json")
        quitado = [h for h in db.historia(self.con, "NEX-1") if h["campo"] == "nota"][-1]
        self.assertEqual((quitado["antes"], quitado["despues"]), ("ficha completa", None))

    def test_una_tarea_que_desaparece_del_master_no_se_borra(self):
        self._pasada()
        m = self._master()
        m["tasks"] = [t for t in m["tasks"] if t["id"] != "NEX-1"]
        self._escribir_master(m)
        self._pasada()
        self.assertIn("NEX-1", {x["id"] for x in self._master()["tasks"]})

    # ---------------------------------------------------------------- otros
    def test_en_modo_espejo_el_nucleo_no_escribe(self):
        db.poner_meta(self.con, "modo", "espejo")
        antes = self._master()
        self._delta("d4.json", [{"op": "update", "task": {"id": "EPH-1", "estado": "done"}}])
        r = self._pasada()
        self.assertFalse(r["ok"])
        self.assertEqual(self._master(), antes)
        self.assertIn("d4.json", os.listdir(self.deltas))

    def test_la_cabecera_del_master_se_conserva(self):
        self._delta("d5.json", [{"op": "update", "task": {"id": "EPH-1", "nota_cos": "x"}}])
        self._pasada()
        m = self._master()
        self.assertEqual((m["version"], m["schema"]), (1, {"task": ["id"]}))

    def test_el_scoring_cambia_sin_historial(self):
        self._delta("d6.json", [{"op": "update", "task": {"id": "EPH-1", "prioridad": "Low"}}])
        self._pasada()
        self.assertEqual(db.tarea(self.con, "EPH-1")["score"], 10)
        self.assertFalse([h for h in db.historia(self.con, "EPH-1") if h["campo"] == "score"])

    def test_la_copia_del_dia_se_hace_una_vez_y_solo_si_existe_la_carpeta(self):
        con = db.conectar(os.path.join(tempfile.mkdtemp(), "c.sqlite"))
        raiz = tempfile.mkdtemp()   # D9: la carpeta de la máquina es 00_Global
        self.assertIn("falta la carpeta", nucleo.copia_diaria(con, raiz, hoy="2026-12-04"))
        os.makedirs(os.path.join(raiz, "00_Global"))
        self.assertEqual(nucleo.copia_diaria(con, raiz, hoy="2026-12-04"), "cos_20261204.sqlite")
        self.assertTrue(os.path.exists(os.path.join(raiz, "00_Global", "copia_base", "cos_20261204.sqlite")))
        self.assertIsNone(nucleo.copia_diaria(con, raiz, hoy="2026-12-04"))

    def test_volver_atras_deja_la_base_en_espejo(self):
        nucleo.volver(self.con)
        self.assertEqual(db.meta(self.con, "modo"), "espejo")

    def test_el_relevo_no_se_hace_si_la_importacion_no_cuadra(self):
        db.poner_meta(self.con, "modo", "espejo")
        m = self._master()
        m["tasks"].append({"id": "X-1", "ws": "EPH", "titulo": "Rara", "estado": "done_for_now"})
        self._escribir_master(m)
        os.makedirs(os.path.join(self.deltas, "applied"), exist_ok=True)
        r = nucleo.relevo(self.con, self.raiz)
        self.assertFalse(r["ok"])
        self.assertEqual(db.meta(self.con, "modo"), "espejo")

class Fase4(Nucleo):
    """Fase 4 (12/12/2026): las etapas del raíl entregan sus tareas a guardar()."""

    def setUp(self):
        super().setUp()
        self._pasada()

    def _guardar(self, tareas, actor="rail:sync"):
        return nucleo.guardar_en(self.con, self.raiz, tareas, actor)

    def test_un_cambio_de_clickup_sync_queda_con_su_actor_y_sale_en_el_master(self):
        m = self._master()
        for t in m["tasks"]:
            if t["id"] == "EPH-1":
                t["estado"] = "waiting"
                t["nota_clickup"] = "la tarjeta la movio una persona"
        r = self._guardar(m["tasks"])
        self.assertTrue(r["ok"])
        self.assertEqual(r["campos"], 2)
        self.assertTrue(r["exportado"])
        h = [x for x in db.historia(self.con, "EPH-1") if x["campo"] == "estado"][-1]
        self.assertEqual((h["antes"], h["despues"], h["actor"]), ("next", "waiting", "rail:sync"))
        self.assertEqual({t["id"]: t["estado"] for t in self._master()["tasks"]}["EPH-1"], "waiting")

    def test_despues_de_guardar_la_pasada_no_encuentra_nada_de_legado(self):
        m = self._master()
        m["tasks"][0]["clickup_id"] = "86abc"
        self._guardar(m["tasks"], actor="rail:alta")
        r = self._pasada()
        self.assertEqual(r["legado_campos"], 0)
        self.assertNotIn(nucleo.ACTOR_LEGADO, [x["actor"] for x in db.historia(self.con, "EPH-1")])

    def test_si_alguien_escribe_el_fichero_a_mano_la_pasada_lo_cuenta(self):
        m = self._master()
        m["tasks"][0]["clickup_id"] = "86abc"
        self._escribir_master(m)
        self.assertEqual(self._pasada()["legado_campos"], 1)

    def test_alta_de_clickup_ingress(self):
        m = self._master()
        m["tasks"].append({"id": "EPH-2", "ws": "EPH", "titulo": "Tarjeta nueva", "estado": "inbox",
                           "prioridad": "High", "clickup_id": "86xyz"})
        r = self._guardar(m["tasks"], actor="rail:ingress")
        self.assertTrue(r["ok"])
        self.assertEqual(r["altas"], 1)
        h = db.historia(self.con, "EPH-2")[0]
        self.assertEqual((h["op"], h["actor"]), ("alta", "rail:ingress"))
        self.assertIn("EPH-2", {t["id"] for t in self._master()["tasks"]})

    def test_alta_que_la_base_rechaza_avisa_y_lo_demas_entra(self):
        # el caso del 11/12: ClickUp daba la prioridad en minusculas y el alta se perdia callada
        m = self._master()
        m["tasks"][0]["clickup_id"] = "86abc"
        m["tasks"].append({"id": "EPH-3", "ws": "EPH", "titulo": "Mal", "estado": "inbox",
                           "prioridad": "urgent"})
        r = self._guardar(m["tasks"], actor="rail:ingress")
        self.assertFalse(r["ok"])
        self.assertIn("EPH-3", r["motivo"])
        self.assertIsNone(db.tarea(self.con, "EPH-3"))
        self.assertEqual(db.tarea(self.con, "EPH-1")["clickup_id"], "86abc")
        self.assertNotIn("EPH-3", {t["id"] for t in self._master()["tasks"]})

    def test_desvincular_una_tarjeta_ajena_vacia_el_clickup_id(self):
        self._guardar([{"id": "EPH-1", "clickup_id": "86abc"}])
        r = self._guardar([{"id": "EPH-1", "clickup_id": None, "clickup_id_desvinculado": "86abc",
                            "estado": "done"}])
        self.assertTrue(r["ok"])
        t = db.tarea(self.con, "EPH-1")
        self.assertIsNone(t["clickup_id"])
        self.assertEqual((t["clickup_id_desvinculado"], t["estado"]), ("86abc", "done"))
        self.assertNotIn("clickup_id", {x["id"]: x for x in self._master()["tasks"]}["EPH-1"])

    def test_el_munon_de_compactar_recorta_la_ficha_y_el_historial_guarda_lo_que_sale(self):
        m = self._master()
        m["tasks"] = [t if t["id"] != "NEX-1" else
                      {"id": "NEX-1", "ws": "NEX", "titulo": "Factura", "estado": "done",
                       "creada": "2026-09-01", "archivado_en": "master_todo_archivo_2026Q3.json"}
                      for t in m["tasks"]]
        r = self._guardar(m["tasks"], actor="rail:compactar")
        self.assertTrue(r["ok"])
        ficha = {x["id"]: x for x in self._master()["tasks"]}["NEX-1"]
        self.assertNotIn("nota", ficha)
        self.assertEqual(ficha["archivado_en"], "master_todo_archivo_2026Q3.json")
        sale = [x for x in db.historia(self.con, "NEX-1") if x["campo"] == "nota"][-1]
        self.assertEqual((sale["antes"], sale["despues"], sale["actor"]),
                         ("ficha completa", None, "rail:compactar"))

    def test_comentario_estado_entra_con_ficha_parcial_y_sin_historial(self):
        antes = len(db.historia(self.con, "EPH-1"))
        r = self._guardar([{"id": "EPH-1", "comentario_estado": "PENDIENTE: no consta trabajo"}],
                          actor="rail:comentarios")
        self.assertTrue(r["ok"])
        self.assertEqual(len(db.historia(self.con, "EPH-1")), antes)
        ficha = {x["id"]: x for x in self._master()["tasks"]}["EPH-1"]
        self.assertEqual(ficha["comentario_estado"], "PENDIENTE: no consta trabajo")
        self.assertEqual(ficha["nota_cos"], "algo")          # lo que no venía no se pierde

    def test_guardar_no_borra_tareas_que_no_vienen(self):
        self._guardar([{"id": "EPH-1", "estado": "waiting"}])
        self.assertEqual({t["id"] for t in self._master()["tasks"]}, {"EPH-1", "NEX-1"})

    def test_guardar_se_niega_en_modo_espejo_sin_lista_o_sin_actor(self):
        self.assertFalse(self._guardar([])["ok"])
        with self.assertRaises(db.ErrorDeDatos):
            self._guardar([{"id": "EPH-1", "estado": "waiting"}], actor=" ")
        db.poner_meta(self.con, "modo", "espejo")
        antes = os.path.getmtime(self.ruta_master)
        self.assertFalse(self._guardar([{"id": "EPH-1", "estado": "waiting"}])["ok"])
        self.assertEqual(db.tarea(self.con, "EPH-1")["estado"], "next")
        self.assertEqual(os.path.getmtime(self.ruta_master), antes)

    def test_guardar_dos_veces_lo_mismo_no_toca_nada(self):
        self._guardar([{"id": "EPH-1", "estado": "waiting"}])
        antes = os.path.getmtime(self.ruta_master)
        r = self._guardar([{"id": "EPH-1", "estado": "waiting"}])
        self.assertEqual((r["campos"], r["exportado"]), (0, False))
        self.assertEqual(os.path.getmtime(self.ruta_master), antes)


if __name__ == "__main__":
    unittest.main()
