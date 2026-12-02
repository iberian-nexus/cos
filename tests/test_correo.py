"""Archivo local de correo (02/12/2026). Gmail de mentira: nada sale a la red."""
import base64
import datetime
import json
import os
import tempfile
import unittest

from cos import config, correo

CFG = config.cargar(fichero="/no/existe", local="/no/existe")
CC = dict(CFG["correo"], pausa_s=0)


def _b(t):
    return base64.urlsafe_b64encode(t.encode()).decode()


def mensaje(i, asunto, cuerpo, de="Ricardo <r@x.es>", hilo=None, html=False, adj=None, ms=1764670000000):
    partes = [{"mimeType": "text/html" if html else "text/plain", "body": {"data": _b(cuerpo)}}]
    if adj:
        partes.append({"mimeType": "application/pdf", "filename": adj, "body": {"attachmentId": "a"}})
    return {"id": i, "threadId": hilo or "t" + i, "internalDate": str(ms), "labelIds": ["INBOX"],
            "payload": {"mimeType": "multipart/mixed", "parts": partes,
                        "headers": [{"name": "From", "value": de}, {"name": "To", "value": "b@iberian-nexus.com"},
                                    {"name": "Subject", "value": asunto}]}}


class R:
    def __init__(self, v): self.v = v
    def execute(self): return self.v


class Gmail:
    """messages().list pagina de 2 en 2 para probar el listado por páginas."""
    def __init__(self, mensajes):
        self.m, self.gets, self.lists = mensajes, [], []
    def users(self): return self
    def messages(self): return self
    def list(self, userId, q, maxResults, pageToken=None):
        self.lists.append(q)
        ids = sorted(self.m)
        ini = int(pageToken or 0)
        r = {"messages": [{"id": i} for i in ids[ini:ini + 2]]}
        if ini + 2 < len(ids):
            r["nextPageToken"] = str(ini + 2)
        return R(r)
    def get(self, userId, id, format):
        self.gets.append(id)
        if id not in self.m:
            raise RuntimeError("HttpError 404 not found")
        return R(self.m[id])


def base():
    return correo.conectar(os.path.join(tempfile.mkdtemp(), "c.sqlite"))


class Carga(unittest.TestCase):
    def setUp(self):
        os.environ.pop("AICOS_PASADA", None)

    def test_texto_plano_y_html_sin_etiquetas(self):
        self.assertEqual(correo.texto(mensaje("1", "a", "hola")["payload"]), "hola")
        t = correo.texto(mensaje("2", "a", "<p>Hola <b>Ricardo</b></p><script>x()</script>", html=True)["payload"])
        self.assertIn("Hola Ricardo", t); self.assertNotIn("x()", t)

    def test_listado_por_paginas_y_luego_solo_lo_nuevo(self):
        g = Gmail({k: mensaje(k, "s" + k, "c") for k in ("a", "b", "c", "d", "e")})
        con = base()
        cc = dict(CC, paginas_por_pasada=2)
        correo.listar(con, g, "nex", cc, lambda r, q="": r.execute())
        self.assertEqual(correo.recuento(con, "nex")["pendientes"], 4)
        self.assertFalse(correo.recuento(con, "nex")["listado_completo"])
        correo.listar(con, g, "nex", cc, lambda r, q="": r.execute())      # sigue donde lo dejó
        r = correo.recuento(con, "nex")
        self.assertEqual((r["pendientes"], r["listado_completo"]), (5, True))
        correo.listar(con, g, "nex", cc, lambda r, q="": r.execute())
        self.assertTrue(g.lists[-1].startswith("newer_than:2d"))
        self.assertEqual(correo.recuento(con, "nex")["pendientes"], 5)      # nada duplicado

    def test_bajar_guarda_quita_de_pendientes_y_salta_los_borrados(self):
        g = Gmail({"a": mensaje("a", "Albacete", "parcela", adj="plano.pdf")})
        con = base()
        con.executemany("INSERT INTO pendientes VALUES ('eph', ?)", [("a",), ("zz",)])
        hechos, perdidos = correo.bajar(con, g, "eph", 10, CC, lambda r, q="": r.execute(), lambda s: None)
        self.assertEqual((hechos, perdidos), (1, 1))
        r = correo.recuento(con, "eph")
        self.assertEqual((r["guardados"], r["pendientes"]), (1, 0))
        fila = con.execute("SELECT * FROM correos").fetchone()
        self.assertEqual(json.loads(fila["adjuntos"]), ["plano.pdf"])

    def test_lote_mas_grande_de_noche_y_pequeno_en_las_ligeras(self):
        self.assertEqual(correo._lote(CC, datetime.datetime(2026, 12, 3, 3, 0), False), CC["lote_noche"])
        self.assertEqual(correo._lote(CC, datetime.datetime(2026, 12, 3, 11, 0), False), CC["lote_dia"])
        self.assertEqual(correo._lote(CC, datetime.datetime(2026, 12, 3, 11, 0), True), 20)

    def test_pasada_ligera_no_hace_el_listado_inicial(self):
        g = Gmail({k: mensaje(k, "s", "c") for k in ("a", "b", "c")})
        con = base()
        os.environ["AICOS_PASADA"] = "ligera"
        out = correo.pasada(con=con, cfg=CFG, servicios={"wm": g}, ejecutar=lambda r, q="": r.execute(),
                            dormir=lambda s: None)
        self.assertEqual(g.lists, [])
        self.assertTrue(out["ok"])
        os.environ.pop("AICOS_PASADA")
        out = correo.pasada(con=con, cfg=dict(CFG, correo=CC), servicios={"wm": g},
                            ejecutar=lambda r, q="": r.execute(), dormir=lambda s: None)
        self.assertIn("3 guardados", out["wm"])


class Busqueda(unittest.TestCase):
    def setUp(self):
        self.con = base()
        for cuenta, m in (("eph", mensaje("1", "Parcela Albacete", "Hola Ricardo, te mando el plano", hilo="h1",
                                          ms=1764670000000)),
                          ("eph", mensaje("2", "Re: Parcela Albacete", "Gracias, lo reviso", hilo="h1",
                                          de="Benjamin <b@e.com>", ms=1764680000000)),
                          ("nex", mensaje("3", "Factura", "Torrecillas pagó la factura", hilo="h3", de="Ricardo T <rt@t.es>")),
                          ("wm", mensaje("4", "Ático Málaga", "visita el jueves", hilo="h4", de="Ana <a@wm.es>"))):
            correo.guardar(self.con, correo.fila(cuenta, m))

    def test_encuentra_por_remitente_y_por_texto_en_varias_cuentas_y_trae_el_hilo_entero(self):
        res = correo.buscar(self.con, "Ricardo")
        self.assertEqual(set(res), {"eph", "nex"})
        self.assertEqual([m["msg_id"] for m in res["eph"][0]], ["1", "2"])   # hilo entero, en orden

    def test_acentos_no_importan_y_se_filtra_por_cuenta(self):
        self.assertIn("wm", correo.buscar(self.con, "atico malaga"))
        self.assertEqual(set(correo.buscar(self.con, "Ricardo", cuentas=["nex"])), {"nex"})

    def test_el_job_deja_un_md_con_una_seccion_por_cuenta(self):
        salida = tempfile.mkdtemp()
        r = correo.procesar_job({"type": "buscar_correo", "consulta": "Torrecillas", "cuentas": ["eph", "nex"]},
                                salida, con=self.con, ahora=datetime.datetime(2026, 12, 2, 17, 0))
        txt = open(os.path.join(salida, r["fichero"]), encoding="utf-8").read()
        self.assertEqual(r["fichero"], "20261202_1700_busqueda_correo_torrecillas.md")
        self.assertIn("## Cuenta eph: 0 hilo(s)", txt)
        self.assertIn("## Cuenta nex: 1 hilo(s)", txt)
        self.assertIn("thread_id `h3`", txt)

    def test_sin_consulta_no_hay_fichero(self):
        with self.assertRaises(ValueError):
            correo.procesar_job({"type": "buscar_correo"}, tempfile.mkdtemp(), con=self.con)


if __name__ == "__main__":
    unittest.main()
