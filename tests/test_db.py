"""Escenarios de la base de datos (D2): un escritor, historial de cada cambio."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from cos import db, rutas


def base():
    return db.conectar(":memory:")


TAREA = {"id": "EPH-20261201-T1", "ws": "EPH", "titulo": "Enviar la oferta a Ricardo",
         "estado": "next", "prioridad": "High", "deadline": "2026-12-04",
         "nota": "campo que no es columna"}


class Tareas(unittest.TestCase):
    def test_un_alta_deja_la_tarea_y_su_linea_de_historial(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin", prueba="«apúntalo»")
        t = db.tarea(con, "EPH-20261201-T1")
        self.assertEqual(t["estado"], "next")
        self.assertEqual(t["nota"], "campo que no es columna")       # no se pierde ningún campo
        h = db.historia(con, "EPH-20261201-T1")
        self.assertEqual([(x["op"], x["actor"], x["prueba"]) for x in h],
                         [("alta", "benjamin", "«apúntalo»")])

    def test_cada_campo_que_cambia_deja_que_habia_que_hay_quien_y_con_que_prueba(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        cambiados = db.cambiar(con, TAREA["id"], {"estado": "waiting", "deadline": "2026-12-10"},
                               actor="regla:cierre", prueba="envío del 01/12 17:00 en el hilo")
        self.assertEqual(sorted(cambiados), ["deadline", "estado"])
        h = [x for x in db.historia(con, TAREA["id"]) if x["op"] == "cambio"]
        por_campo = {x["campo"]: x for x in h}
        self.assertEqual((por_campo["estado"]["antes"], por_campo["estado"]["despues"]), ("next", "waiting"))
        self.assertEqual(por_campo["estado"]["actor"], "regla:cierre")
        self.assertEqual(por_campo["estado"]["prueba"], "envío del 01/12 17:00 en el hilo")

    def test_poner_el_mismo_valor_no_es_un_cambio(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        self.assertEqual(db.cambiar(con, TAREA["id"], {"estado": "next"}, actor="juez"), [])
        self.assertEqual(len(db.historia(con, TAREA["id"])), 1)

    def test_un_estado_inventado_se_rechaza_y_no_queda_nada_a_medias(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        with self.assertRaises(db.ErrorDeDatos):
            db.cambiar(con, TAREA["id"], {"deadline": "2026-12-20", "estado": "done_for_now"}, actor="juez")
        t = db.tarea(con, TAREA["id"])
        self.assertEqual((t["estado"], t["deadline"]), ("next", "2026-12-04"))   # ni el campo bueno entra
        self.assertEqual(len(db.historia(con, TAREA["id"])), 1)

    def test_una_empresa_que_no_existe_se_rechaza(self):
        con = base()
        with self.assertRaises(db.ErrorDeDatos):
            db.alta(con, dict(TAREA, ws="OTRA"), actor="juez")
        self.assertIsNone(db.tarea(con, TAREA["id"]))

    def test_un_cambio_sin_actor_no_entra(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        with self.assertRaises(db.ErrorDeDatos):
            db.cambiar(con, TAREA["id"], {"estado": "done"}, actor="")

    def test_cambiar_una_tarea_que_no_existe_es_un_error_no_un_alta(self):
        con = base()
        with self.assertRaises(db.ErrorDeDatos):
            db.cambiar(con, "EPH-NO-EXISTE", {"estado": "done"}, actor="juez")

    def test_una_fecha_mal_escrita_se_rechaza(self):
        con = base()
        with self.assertRaises(db.ErrorDeDatos):
            db.alta(con, dict(TAREA, deadline="04/12/2026"), actor="voz")

    def test_las_abiertas_no_incluyen_cerradas_ni_canceladas(self):
        con = base()
        db.alta(con, TAREA, actor="b")
        db.alta(con, dict(TAREA, id="EPH-2", estado="done"), actor="b")
        db.alta(con, dict(TAREA, id="WM-1", ws="WM", estado="waiting"), actor="b")
        self.assertEqual({t["id"] for t in db.abiertas(con)}, {TAREA["id"], "WM-1"})
        self.assertEqual([t["id"] for t in db.abiertas(con, ws="WM")], ["WM-1"])


class Historial(unittest.TestCase):
    def test_el_historial_no_se_puede_borrar(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("DELETE FROM historial")
        self.assertEqual(len(db.historia(con, TAREA["id"])), 1)

    def test_el_historial_no_se_puede_reescribir(self):
        con = base()
        db.alta(con, TAREA, actor="benjamin")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("UPDATE historial SET actor = 'otro'")


class Instalacion(unittest.TestCase):
    def test_fuera_del_mac_la_base_de_verdad_no_se_abre(self):
        with mock.patch.object(rutas, "es_el_mac", return_value=False):
            with self.assertRaises(db.ErrorDeDatos):
                db.conectar()

    def test_abrir_dos_veces_no_repite_las_migraciones(self):
        d = tempfile.mkdtemp()
        ruta = os.path.join(d, "cos.sqlite")
        con = db.conectar(ruta)
        db.alta(con, TAREA, actor="b")
        con.close()
        con = db.conectar(ruta)
        self.assertEqual(db.version(con), len(db.MIGRACIONES))
        self.assertIsNotNone(db.tarea(con, TAREA["id"]))
        con.close()

    def test_una_base_de_la_version_anterior_sube_sin_perder_lo_guardado(self):
        d = tempfile.mkdtemp()
        ruta = os.path.join(d, "cos.sqlite")
        todas = db.MIGRACIONES
        with mock.patch.object(db, "MIGRACIONES", todas[:1]):
            con = db.conectar(ruta)
            db.alta(con, TAREA, actor="b")
            con.execute("INSERT INTO wa_mensajes (chat_id, jid, pk, fecha, de_benjamin, guardado) "
                        "VALUES ('c', 'c', 1, '2026-11-30T20:14:02', 0, 'x')")
            con.close()
        con = db.conectar(ruta)
        self.assertEqual(db.version(con), len(todas))
        self.assertEqual(con.execute("SELECT tipo, adjunto FROM wa_mensajes").fetchone()[:], (None, None))
        self.assertIsNotNone(db.tarea(con, TAREA["id"]))
        con.close()

    def test_la_copia_nocturna_es_una_base_integra_y_se_conservan_las_ultimas(self):
        d = tempfile.mkdtemp()
        con = db.conectar(os.path.join(d, "cos.sqlite"))
        db.alta(con, TAREA, actor="b")
        destino = os.path.join(d, "copias")
        for dia in ("20261201", "20261202", "20261203"):
            ruta = db.copia(con, destino, conservar=2, hoy=dia)
        self.assertEqual(sorted(os.listdir(destino)), ["cos_20261202.sqlite", "cos_20261203.sqlite"])
        c = db.conectar(ruta, solo_lectura=True)
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        c.close()
        copia = db.conectar(ruta, solo_lectura=True)
        self.assertEqual(db.tarea(copia, TAREA["id"])["titulo"], TAREA["titulo"])
        copia.close()
        con.close()


if __name__ == "__main__":
    unittest.main()
