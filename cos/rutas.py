"""Única fuente de rutas del CoS (fase 1). Nadie más escribe una ruta a mano.

Estructura nueva aprobada el 01/12/2026 (D9) y aplicada el 11/12/2026. Decisión del 11/12:
00_Global NO se renombra, sigue siendo la carpeta de la máquina y absorbe 4_Maquina. Lo de
Benjamin y el sistema documental viven en 1_Hoy, 2_Ajustes, 3_Sistema y 5_Reuniones; todo lo
archivado, en 9_Archivo. Las rutas LEGADO siguen valiendo para lo que se queda en 00_Global.
"""
import os
import platform

HOME = os.path.expanduser("~")
LOCAL = os.path.join(HOME, ".aicos")                 # base de datos, tokens, logs (fuera de Drive)
CODIGO = os.path.join(HOME, "cos")                   # este repositorio (fuera de Drive)
BASE_DATOS = os.path.join(LOCAL, "cos.sqlite")       # D2: un solo escritor, el programa
DRIVE_AICOS = os.path.join(HOME, "Meine Ablage (benjamin@iberian-nexus.com)", "AI-CoS")

# D9: carpetas nuevas dentro de AI-CoS
CARPETAS = {
    "hoy": "1_Hoy",            # lo que abre Benjamin
    "ajustes": "2_Ajustes",    # lo que edita Benjamin para dirigir el sistema
    "sistema": "3_Sistema",    # reglamento, arquitectura, lecciones, informes
    "maquina": "00_Global",    # D9 (11/12/2026): la máquina sigue en 00_Global (absorbió 4_Maquina): exportaciones, buzón, copias traídas, copia nocturna de la base
    "reuniones": "5_Reuniones",
    "archivo": "9_Archivo",
}
WORKSPACES = {"EPH": "WS_Ephemerall", "WM": "WS_WhyMalaga", "NEX": "WS_IberianNexus"}

# Lo que sigue en 00_Global tras D9
LEGADO = {
    "global": "00_Global",
    "scripts": "scripts",
    "master": os.path.join("00_Global", "master_todo.json"),
    "deltas": os.path.join("00_Global", "todo_deltas"),
    "remotos": os.path.join("00_Global", "todo_deltas", "remotos"),
}


def es_el_mac():
    """L39: el estado solo lo escribe la máquina dueña del estado."""
    return platform.system() == "Darwin"


def drive(*partes, raiz=None):
    return os.path.join(raiz or DRIVE_AICOS, *partes)


def carpeta(clave, raiz=None):
    return drive(CARPETAS[clave], raiz=raiz)
