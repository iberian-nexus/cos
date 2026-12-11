"""Escenarios de WhatsApp (S9, caso Robin Callegari, 01/12/2026).

Base de WhatsApp de mentira con la forma de la real: una persona con dos sesiones
(identificador nuevo @lid y teléfono) y un grupo. Los nombres son inventados.
"""
import os
import sqlite3
import tempfile
import unittest

from cos import config, db, whatsapp

CFG = config.cargar(fichero="/no/existe", local="/no/existe")
LID = "111@lid"
TEL = "34600000001@s.whatsapp.net"
GRUPO = "999@g.us"
T0 = 786000000.0          # segundos desde 2001 (finales de 2025)
DIA = 86400.0


def base_whatsapp(nombre_tel="Rita Prueba", agenda=False):
    d = tempfile.mkdtemp()
    if agenda:
        a = sqlite3.connect(os.path.join(d, "ContactsV2.sqlite"))
        a.execute("CREATE TABLE ZWAADDRESSBOOKCONTACT (Z_PK INTEGER PRIMARY KEY, ZLID TEXT, "
                  "ZLIDHASH TEXT, ZWHATSAPPID TEXT, ZFULLNAME TEXT)")
        a.execute("INSERT INTO ZWAADDRESSBOOKCONTACT VALUES (1, ?, 'h', ?, 'Rita Prueba')", (LID, TEL))
        a.commit()
        a.close()
    ruta = os.path.join(d, "ChatStorage.sqlite")
    c = sqlite3.connect(ruta)
    c.executescript("""
        CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT, ZPARTNERNAME TEXT);
        CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZCONTACTNAME TEXT, ZFIRSTNAME TEXT, ZMEMBERJID TEXT);
        CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, ZTITLE TEXT);
        CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZISFROMME INTEGER, ZMESSAGEDATE REAL,
            ZTEXT TEXT, ZMESSAGETYPE INTEGER, ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER,
            ZPUSHNAME TEXT, ZFROMJID TEXT, ZTOJID TEXT, ZMEDIAITEM INTEGER);
        INSERT INTO ZWAMEDIAITEM VALUES (1, 'NDA_firmado.pdf');
    """)
    c.executemany("INSERT INTO ZWACHATSESSION VALUES (?, ?, ?)", [
        (1, TEL, nombre_tel), (2, LID, "Rita Prueba"), (3, GRUPO, "Equipo Prueba"),
        (4, "777@lid", "Otro Contacto")])
    c.execute("INSERT INTO ZWAGROUPMEMBER VALUES (1, 'Marta', NULL, '555@lid')")
    msgs = []
    pk = 0
    for i in range(40):                       # historia antigua, en la sesión del teléfono
        pk += 1
        msgs.append((pk, i % 2, T0 + i * DIA, "viejo %d" % i, 0, 1, None, None, TEL, None, None))
    for i, (yo, txt) in enumerate([(0, "Te paso el NDA"), (1, "Perfecto, gracias"),
                                   (0, "¿Tienes ya las ubicaciones?"), (0, None), (0, "Avísame")]):
        pk += 1                               # lo reciente, en la sesión @lid
        msgs.append((pk, yo, T0 + (60 + i) * DIA, txt, 0 if txt else 8, 2, None, "CMPR/9UGIABIAZ", LID, None,
                     None if txt else 1))
    pk += 1
    msgs.append((pk, 0, T0 + 61 * DIA, "hola equipo", 0, 3, 1, "XyZcodificado", None, None, None))
    pk += 1
    msgs.append((pk, 0, T0 + 61 * DIA, None, 6, 3, None, None, None, None, None))    # aviso de sistema
    pk += 1
    msgs.append((pk, 0, T0 + 62 * DIA, "privado, no está en la lista", 0, 4, None, None, None, None, None))
    c.executemany("INSERT INTO ZWAMESSAGE VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", msgs)
    c.commit()
    c.close()
    return ruta


BLANCOS = {LID: {"chat": "Rita Prueba", "ws": "EPH", "tipo": "persona"},
           GRUPO: {"chat": "Equipo Prueba", "ws": "EPH", "tipo": "grupo"}}


class Guardado(unittest.TestCase):
    def setUp(self):
        self.wa = base_whatsapp()
        self.con = db.conectar(":memory:")
        self.cur = sqlite3.connect(self.wa).cursor()

    def _guardar(self, jids):
        n = 0
        for j in jids:
            for pk in whatsapp.sesiones(self.cur, j):
                n += whatsapp.guardar(self.con, LID, j, BLANCOS[LID],
                                      whatsapp.mensajes(self.cur, pk, "Rita Prueba"))
        return n

    def test_se_guardan_todos_los_mensajes_de_la_sesion_no_los_ultimos_30(self):
        self.assertEqual(self._guardar([TEL]), 40)

    def test_guardar_dos_veces_no_duplica(self):
        self._guardar([LID])
        self.assertEqual(self._guardar([LID]), 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM wa_mensajes").fetchone()[0], 5)

    def test_lo_guardado_sigue_ahi_aunque_whatsapp_lo_pierda(self):
        self._guardar([LID])
        os.remove(self.wa)
        conv, _ = whatsapp.conversacion(self.con, LID)
        self.assertEqual(len(conv), 5)

    def test_un_mensaje_sin_texto_se_guarda_marcado_no_se_inventa_su_contenido(self):
        self._guardar([LID])
        f = self.con.execute("SELECT texto, sin_texto FROM wa_mensajes WHERE sin_texto = 1").fetchone()
        self.assertEqual((f[0], f[1]), (None, 1))

    def test_de_un_adjunto_se_guarda_el_titulo_y_el_tipo_aunque_no_se_pueda_leer(self):
        self._guardar([LID])
        f = self.con.execute("SELECT adjunto, tipo, texto FROM wa_mensajes WHERE sin_texto = 1").fetchone()
        self.assertEqual((f[0], f[1], f[2]), ("NDA_firmado.pdf", 8, None))

    def test_en_un_chat_de_persona_el_autor_es_el_nombre_del_chat_no_la_cadena_codificada(self):
        self._guardar([LID])
        autores = {f[0] for f in self.con.execute("SELECT autor FROM wa_mensajes WHERE de_benjamin = 0")}
        self.assertEqual(autores, {"Rita Prueba"})

    def test_un_autor_mal_guardado_antes_se_corrige_en_la_siguiente_pasada(self):
        self._guardar([LID])
        self.con.execute("UPDATE wa_mensajes SET autor = 'CMPR/9UGIABIAZ'")
        self._guardar([LID])
        self.assertEqual({f[0] for f in self.con.execute("SELECT autor FROM wa_mensajes")},
                         {"Rita Prueba", "Benjamin"})

    def test_un_mensaje_guardado_antes_sin_titulo_de_adjunto_se_completa_sin_duplicar(self):
        self._guardar([LID])
        self.con.execute("UPDATE wa_mensajes SET adjunto = NULL, tipo = NULL")
        self.assertEqual(self._guardar([LID]), 0)
        f = self.con.execute("SELECT adjunto, tipo FROM wa_mensajes WHERE sin_texto = 1").fetchone()
        self.assertEqual((f[0], f[1]), ("NDA_firmado.pdf", 8))

    def test_con_la_equivalencia_confirmada_las_dos_sesiones_salen_unidas_y_en_orden(self):
        self._guardar([LID, TEL])
        conv, _ = whatsapp.conversacion(self.con, LID, previo=1000)
        self.assertEqual(len(conv), 45)
        self.assertEqual([m["fecha"] for m in conv], sorted(m["fecha"] for m in conv))
        self.assertEqual(conv[0]["texto"], "viejo 0")
        self.assertEqual(conv[-1]["texto"], "Avísame")

    def test_el_dossier_lleva_todo_lo_que_llego_desde_la_ultima_respuesta_de_benjamin(self):
        self._guardar([LID, TEL])
        conv, pendientes = whatsapp.conversacion(self.con, LID, previo=3)
        self.assertEqual(pendientes, 3)                       # tres mensajes suyos sin contestar
        self.assertEqual([m["texto"] for m in conv[-3:]], ["¿Tienes ya las ubicaciones?", None, "Avísame"])
        self.assertEqual(conv[2]["texto"], "Perfecto, gracias")    # última respuesta de Benjamin
        self.assertEqual(len(conv), 6)                        # 3 de contexto (incluida la suya) + 3

    def test_los_avisos_de_sistema_del_grupo_no_son_mensajes(self):
        pk = whatsapp.sesiones(self.cur, GRUPO)[0]
        ms = whatsapp.mensajes(self.cur, pk, "Equipo Prueba", es_grupo=True)
        self.assertEqual([(m["autor"], m["texto"]) for m in ms], [("Marta", "hola equipo")])


class Sincronizacion(unittest.TestCase):
    def _raiz_con_lista(self):
        from openpyxl import Workbook
        raiz = tempfile.mkdtemp()
        os.makedirs(os.path.join(raiz, "00_Global"))
        os.makedirs(os.path.join(raiz, "2_Ajustes"))   # D9: la lista blanca la edita Benjamin en 2_Ajustes
        wb = Workbook()
        ws = wb.active
        ws.title = "Chats"
        ws.append(["chat", "jid", "tipo", "ultimo_mensaje", "msgs_30d", "ws", "incluir", "nota"])
        ws.append(["Rita Prueba", LID, "persona", None, 3, "EPH", "si", ""])
        ws.append(["Equipo Prueba", GRUPO, "grupo", None, 1, "EPH", "si", ""])
        ws.append(["Otro Contacto", "777@lid", "persona", None, 1, "", "no", ""])
        ws.append(["Sin empresa", "888@lid", "persona", None, 1, "", "si", ""])
        wb.save(os.path.join(raiz, "2_Ajustes", "WhatsApp_Chats.xlsx"))
        return raiz

    def test_lo_que_no_esta_en_la_lista_blanca_no_se_lee_nunca(self):
        con = db.conectar(":memory:")
        r = whatsapp.sincronizar(con, CFG, self._raiz_con_lista(), ruta_db=base_whatsapp())
        self.assertTrue(r["ok"])
        self.assertEqual(r["chats"], 2)
        textos = [f[0] for f in con.execute("SELECT texto FROM wa_mensajes")]
        self.assertNotIn("privado, no está en la lista", textos)
        self.assertEqual({f[0] for f in con.execute("SELECT DISTINCT jid FROM wa_mensajes")}, {LID, GRUPO})

    def test_sin_equivalencia_confirmada_no_se_une_por_parecido_de_nombre(self):
        con = db.conectar(":memory:")
        whatsapp.sincronizar(con, CFG, self._raiz_con_lista(), ruta_db=base_whatsapp())
        self.assertEqual(con.execute("SELECT COUNT(*) FROM wa_mensajes WHERE chat_id = ?", (LID,)).fetchone()[0], 5)

    def test_con_la_equivalencia_en_la_configuracion_entra_la_historia_del_telefono(self):
        import copy
        cfg = copy.deepcopy(CFG)
        cfg["whatsapp"]["equivalencias"] = {LID: [TEL]}
        con = db.conectar(":memory:")
        whatsapp.sincronizar(con, cfg, self._raiz_con_lista(), ruta_db=base_whatsapp())
        self.assertEqual(con.execute("SELECT COUNT(*) FROM wa_mensajes WHERE chat_id = ?", (LID,)).fetchone()[0], 45)


class Exportacion(unittest.TestCase):
    """Caso Robin (01/12): un chat de sesión tiene que poder leer la conversación entera."""

    def _exportar(self, dias=60, minimo=3):
        from datetime import datetime
        raiz = Sincronizacion()._raiz_con_lista()
        for c in ("WS_Ephemerall", "WS_WhyMalaga"):
            os.makedirs(os.path.join(raiz, c))
        con = db.conectar(":memory:")
        whatsapp.sincronizar(con, CFG, raiz, ruta_db=base_whatsapp())
        con.execute("INSERT INTO wa_chats VALUES ('wm@g.us', 'wm@g.us', 'Chat WM', 'WM', 'grupo')")
        con.execute("INSERT INTO wa_mensajes (chat_id, jid, pk, fecha, de_benjamin, autor, texto, sin_texto, guardado) "
                    "VALUES ('wm@g.us', 'wm@g.us', 1, '2025-12-30T10:00:00', 0, 'Laura', 'precio del ático', 0, 'x')")
        ahora = datetime.fromisoformat(whatsapp.fecha(T0 + 64 * DIA))
        hechos = whatsapp.exportar(con, raiz, dias=dias, minimo=minimo, ahora=ahora)
        def leer(c):
            with open(os.path.join(raiz, c, whatsapp.EXPORT_NOMBRE), encoding="utf-8") as f:
                return f.read()
        return hechos, leer("WS_Ephemerall"), leer("WS_WhyMalaga")

    def test_el_mensaje_que_no_es_el_ultimo_tambien_se_puede_leer(self):
        _, eph, _ = self._exportar()
        self.assertIn("Te paso el NDA", eph)
        self.assertIn("¿Tienes ya las ubicaciones?", eph)
        self.assertIn("Avísame", eph)

    def test_el_adjunto_aparece_con_su_titulo_y_avisando_de_que_no_se_lee(self):
        _, eph, _ = self._exportar()
        self.assertIn("[adjunto «NDA_firmado.pdf» tipo 8, el CoS no lo puede leer]", eph)

    def test_cada_empresa_ve_solo_sus_chats(self):
        hechos, eph, wm = self._exportar()
        self.assertEqual(hechos, {"EPH": 2, "WM": 1})
        self.assertNotIn("precio del ático", eph)
        self.assertIn("precio del ático", wm)
        self.assertNotIn("Rita Prueba", wm)

    def test_un_chat_viejo_trae_al_menos_sus_ultimos_mensajes(self):
        _, _, wm = self._exportar(dias=1, minimo=3)
        self.assertIn("precio del ático", wm)

    def test_sin_la_carpeta_de_la_empresa_no_se_crea_ninguna(self):
        raiz = tempfile.mkdtemp()
        con = db.conectar(":memory:")
        self.assertEqual(whatsapp.exportar(con, raiz), {})
        self.assertEqual(os.listdir(raiz), [])


class Diagnostico(unittest.TestCase):
    def test_el_diagnostico_encuentra_la_otra_sesion_de_la_misma_persona(self):
        d = whatsapp.diagnostico(BLANCOS, ruta_db=base_whatsapp(), detalle_de=("rita",))
        self.assertTrue(d["ok"])
        rita = [c for c in d["chats"] if c["chat"] == "Rita Prueba"][0]
        self.assertEqual(rita["sesiones"][0]["mensajes"], 5)
        self.assertEqual([(s["jid_tipo"], s["mensajes"]) for s in rita["mismo_nombre"]],
                         [("s.whatsapp.net", 40)])
        self.assertEqual(d["resumen"]["con_otra_sesion_del_mismo_nombre"], ["Rita Prueba"])

    def test_la_agenda_de_whatsapp_delata_la_sesion_del_telefono_aunque_el_nombre_no_coincida(self):
        d = whatsapp.diagnostico(BLANCOS, ruta_db=base_whatsapp(nombre_tel="+34 600 000 001", agenda=True))
        rita = [c for c in d["chats"] if c["chat"] == "Rita Prueba"][0]
        self.assertEqual(rita["mismo_nombre"], [])
        self.assertEqual([(s["jid"], s["mensajes"]) for s in rita["sesion_del_telefono"]], [(TEL, 40)])
        self.assertEqual(d["resumen"]["equivalencias_propuestas"], {LID: [TEL]})

    def test_sin_agenda_el_diagnostico_no_propone_ninguna_pareja(self):
        d = whatsapp.diagnostico(BLANCOS, ruta_db=base_whatsapp(nombre_tel="Otro Nombre"))
        self.assertEqual(d["resumen"]["equivalencias_propuestas"], {})
        self.assertEqual(d["resumen"]["lid_con_telefono_en_agenda"], 0)

    def test_el_diagnostico_no_lleva_el_texto_de_ningun_mensaje(self):
        import json
        d = whatsapp.diagnostico(BLANCOS, ruta_db=base_whatsapp(), detalle_de=("rita",))
        volcado = json.dumps(d, ensure_ascii=False)
        for texto in ("Te paso el NDA", "viejo 3", "privado", "hola equipo", "NDA_firmado"):
            self.assertNotIn(texto, volcado)
        self.assertNotIn("Otro Contacto", volcado)            # ni nombres de chats fuera de la lista


if __name__ == "__main__":
    unittest.main()
