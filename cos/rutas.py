"""Única fuente de rutas del CoS (fase 1). Nadie más escribe una ruta a mano.

Estructura nueva aprobada el 01/12/2026 (D9). Las rutas LEGADO describen lo que existe
hoy y desaparecen al terminar la migración de carpetas (fase 2).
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
    "maquina": "4_Maquina",    # exportaciones, buzón, copias traídas, copia nocturna de la base
    "reuniones": "5_Reuniones",
    "archivo": "9_Archivo",
}
WORKSPACES = {"EPH": "WS_Ephemerall", "WM": "WS_WhyMalaga", "NEX": "WS_IberianNexus"}

# Legado (hasta la fase 2)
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
