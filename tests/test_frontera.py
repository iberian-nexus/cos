"""Escenarios de la frontera entre empresas (D3, D6). Casos reales: L85 (llamada de México)."""
import json, os, sys, unittest
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, R)
from cos.reglas import frontera as f
CFG = json.load(open(os.path.join(R, "config", "frontera.json"), encoding="utf-8"))


class Origen(unittest.TestCase):
    def test_correo_de_cada_cuenta(self):
        self.assertEqual(f.empresa_por_origen("correo", "eph", cfg=CFG), "EPH")
        self.assertEqual(f.empresa_por_origen("correo", "benjamin@whymalaga.com", cfg=CFG), "WM")
        self.assertEqual(f.empresa_por_origen("calendario", "benjamin@iberian-nexus.com", cfg=CFG), "NEX")

    def test_grabacion_propia_no_tiene_empresa(self):
        # L85: la llamada de México acabó hablando de estaciones de servicio y el modelo la puso EPH
        self.assertIsNone(f.empresa_por_origen("grabacion", cfg=CFG))
        self.assertIsNone(f.empresa_por_origen("voz", cfg=CFG))
        self.assertIsNone(f.empresa_por_origen("whatsapp_sin_marcar", cfg=CFG))

    def test_marca_de_benjamin_manda(self):
        self.assertEqual(f.empresa_por_origen("whatsapp", marcada="EPH", cfg=CFG), "EPH")


class TarjetasClickUp(unittest.TestCase):
    def test_eph_limpia_crea_tarjeta(self):
        ok, _ = f.puede_crear_tarjeta({"ws": "EPH", "titulo": "Enviar oferta a Wenea"}, CFG)
        self.assertTrue(ok)

    def test_sin_confirmar_no_crea(self):
        ok, _ = f.puede_crear_tarjeta({"ws": "EPH", "ws_sin_confirmar": True, "titulo": "Llamada México"}, CFG)
        self.assertFalse(ok)

    def test_nex_y_wm_nunca(self):
        self.assertFalse(f.puede_crear_tarjeta({"ws": "NEX", "titulo": "Factura"}, CFG)[0])
        self.assertFalse(f.puede_crear_tarjeta({"ws": "WM", "titulo": "Lead"}, CFG)[0])

    def test_eph_que_nombra_a_nex_no_crea(self):
        ok, motivo = f.puede_crear_tarjeta({"ws": "EPH", "titulo": "Plataforma WhatsApp para CPOs", "nota": "documento de Chargia para NetworkCore"}, CFG)
        self.assertFalse(ok)
        self.assertIn("Chargia", motivo)


class Entregas(unittest.TestCase):
    def test_destino_compartido_retiene(self):
        self.assertEqual(f.decision_entrega("nota sobre Galaxia 31", "EPH", "drive_eph", CFG)[0], "retiene")

    def test_destino_privado_avisa(self):
        self.assertEqual(f.decision_entrega("nota sobre Galaxia 31", "EPH", "borrador_benjamin", CFG)[0], "avisa")

    def test_vocabulario_del_sistema_no_bloquea(self):
        # 24/11: «AI-COS» retuvo el panel de ubicaciones
        self.assertEqual(f.decision_entrega("Generado por el AI-COS", "EPH", "drive_eph", CFG)[0], "pasa")


if __name__ == "__main__":
    unittest.main()


class PalabraCompleta(unittest.TestCase):
    def test_mila_no_salta_en_familia(self):
        from cos.reglas import frontera as f
        cfg = {"exclusivos": {"NEX": ["Mila"], "WM": []}}
        self.assertEqual(f.nombres_ajenos("plan familiar similar", "EPH", cfg), [])
        self.assertEqual(f.nombres_ajenos("llamar a Mila mañana", "EPH", cfg), ["Mila"])

