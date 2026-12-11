"""inventario_scripts.py — etapa del pipeline `inventario_scripts` (09/11/2026, auditoría de octubre P5, L19).

Cada .py del primer nivel de scripts/ tiene que estar nombrado en el inventario vigente
(el único 3_Sistema/*_CoS_Inventario_Contratos_v*.md; D9). Un script que ningún LLM sabe que
existe es una capacidad que el sistema tiene y no usa. Si falta alguno, o si hay más de un
inventario en 3_Sistema, la etapa devuelve ok:false con la lista y el Tablero lo enseña como 🔧.
No escribe ningún fichero. Arreglo: añadir la línea del script a la sección D2 del inventario,
o mover el script a 9_Archivo/scripts__archiv/ si ya no se usa.
"""
import os, re, glob
from config import AICOS_ROOT


def run():
    sd = os.path.join(AICOS_ROOT, "scripts")
    invs = sorted(glob.glob(os.path.join(AICOS_ROOT, "3_Sistema", "*_CoS_Inventario_Contratos_v*.md")))
    if len(invs) != 1:
        return {"ok": False, "motivo": "en 3_Sistema debe haber un solo *_CoS_Inventario_Contratos_v*.md y hay %d: %s"
                % (len(invs), ", ".join(os.path.basename(i) for i in invs) or "ninguno")}
    with open(invs[0], encoding="utf-8") as f:
        txt = f.read()
    pys = sorted(f for f in os.listdir(sd) if f.endswith(".py"))
    faltan = [f for f in pys if not re.search(r"(?<![\w])%s(?![\w])" % re.escape(f[:-3]), txt)]
    if faltan:
        return {"ok": False, "motivo": "%d script(s) sin ficha en %s: %s. Añade su línea a la sección D2 del inventario o muévelos a 9_Archivo/scripts__archiv/."
                % (len(faltan), os.path.basename(invs[0]), ", ".join(faltan))}
    return {"ok": True, "scripts": len(pys), "inventario": os.path.basename(invs[0])}


if __name__ == "__main__":
    print(run())
