"""Escenarios de la regla de cierre, con los 19 autocierres reales de noviembre de 2026.
Ejecutar desde ~/cos: python3 -m unittest discover -s tests"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cos.reglas import cierre as rc

# (titulo, siguiente_accion, tiene_clickup)
FALSOS = [
    ("Amazon JWO en el concepto Waypoint: decidir si entra como opcion estandar de tienda", "", True),
    ("Newco Ephemerall Energy: constitucion (Xavi con Jose Maria y Joan)", "", True),
    ("Pedir a Marketlyzer presupuesto en firme y cobertura de datos para Australia", "", True),
    ("Aclarar con Victor (Macco) los huecos del caso Kime Pasta Lab antes de llevarlo al partner", "", True),
    ("Recibir de JI Asesores los justificantes de presentacion del T3 2026 (111 y 303) y archivarlos", "", False),
    ("Falta la factura del coche de alquiler de Bilbao (BSP AUTO, 36 EUR del 20/11)", "", False),
]
SIGUEN_CERRANDO = [  # 04/12/2026, opcion A: solo envio puro y sin tarjeta
    ("Robin Callegari: enviarle el modelo de NDA de Ephemerall", "", False),
    ("Iberdrola/CT: reenviar a Jose Maria y Xavi el correo de Pablo (tabla de indemnizacion)", "", False),
    ("Contestar a Olga sobre la factura de octubre", "", False),
]
PASAN_A_WAITING = [  # legitimos en noviembre; ahora esperan al Medico o a Benjamin
    ("Aramark: business case de las 2 ubicaciones piloto, coordinar necesidades y estimar coste", "", False),
    ("[MAIL] Brasil: Crear 1-2 diapositivas de vehiculos utilitarios (City/Interurban)", "", True),
    ("Actualizar presentacion ARAMARK con los comentarios de Xavi", "", True),
    ("3D Modular: llamada a Jose Juan Lavilla sobre la oferta SQ 26-417.01", "", True),
    ("Motivo de negocio de la traduccion jurada ES-GER de 206,91 EUR y duda de retencion", "", False),
    # con tarjeta, aunque sea envio puro (04/12/2026)
    ("Enviar deck de Ephemerall a Evie Networks", "", True),
    ("3D Modular (Jose Juan Lavilla): entregar estimacion de coste por m2 para la unidad de Madrid", "", True),
    ("Podcast Charge Point (FLEXECHARGE): enviar a Christophe 4-5 preguntas clave para la grabacion", "", True),
    # produccion propia sin tarjeta (04/12/2026)
    ("EXECUTOR: lista de 20 empresas DACH (carga/energia, movilidad/automocion)", "", False),
    ("Chargia para NetworkCore (Victor): documento sobre la plataforma WhatsApp para CPOs", "", False),
    ("EJECUTAR: recuento de viviendas de obra nueva por debajo de 200.000 EUR en Malaga capital", "", False),
]


class EscenariosNoviembre(unittest.TestCase):
    def test_ningun_falso_de_noviembre_cierra(self):
        for c in FALSOS:
            self.assertEqual(rc.decidir(*c)[0], rc.WAITING, c[0])

    def test_envios_y_entregas_siguen_cerrando(self):
        for c in SIGUEN_CERRANDO:
            self.assertEqual(rc.decidir(*c)[0], rc.DONE, c[0])

    def test_lo_dudoso_pasa_a_waiting(self):
        for c in PASAN_A_WAITING:
            self.assertEqual(rc.decidir(*c)[0], rc.WAITING, c[0])


class Reglas(unittest.TestCase):
    def test_espera_anunciada_tras_envio(self):
        e, _ = rc.decidir("Enviar a Victor las preguntas", "Enviar el correo. Despues, esperar su respuesta.")
        self.assertEqual(e, rc.WAITING)

    def test_con_tildes_y_mayusculas(self):
        self.assertEqual(rc.decidir("ENVIAR la oferta a Wenea")[0], rc.DONE)
        self.assertEqual(rc.decidir("Recibir la factura de Olga")[0], rc.WAITING)

    def test_clickup_nunca_cierra_el_rail(self):
        self.assertEqual(rc.decidir("Preparar el deck de Aramark", "", True)[0], rc.WAITING)
        self.assertEqual(rc.decidir("Enviar el deck a Aramark", "", True)[0], rc.WAITING)

    def test_produccion_propia_espera(self):
        self.assertEqual(rc.decidir("Preparar el deck de Aramark", "", False)[0], rc.WAITING)

    def test_desconocido_espera(self):
        self.assertEqual(rc.decidir("Oriteral y Mila")[0], rc.WAITING)


if __name__ == "__main__":
    unittest.main()
