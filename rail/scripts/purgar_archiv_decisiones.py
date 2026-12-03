#!/usr/bin/env python3
"""Purga de Decisions/archiv/ — deja una copia por cambio real (13/10/2026).

Contexto: decisiones_registro.py archivaba en cada pasada del rail (cada 30 min)
aunque nada hubiera cambiado. Entre el 01/09 y el 13/10 dejo ~1.220 copias
identicas en BU.01_ENERGY/02_STRATEGY/Decisions/archiv/.

Que hace: recorre las copias en orden cronologico (el sello va en el nombre),
compara el CONTENIDO de la hoja (no los bytes: el xlsx cambia de bytes en cada
guardado aunque el contenido sea el mismo) y conserva solo la primera de cada
tramo identico. El resto lo MUEVE a Decisions/_to_delete/archiv_duplicados/.
No borra nada (S3): vaciar _to_delete/ lo decide Benjamin.

Uso, desde AI-CoS/scripts:
    python3 purgar_archiv_decisiones.py              # simulacion: no mueve nada
    python3 purgar_archiv_decisiones.py --aplicar    # mueve los duplicados
"""
import hashlib, os, shutil, sys

from config import deliver_path

HOJA = "Decisiones"


def _huella(ruta):
    from openpyxl import load_workbook
    wb = load_workbook(ruta, read_only=True, data_only=True)
    ws = wb[HOJA] if HOJA in wb.sheetnames else wb.worksheets[0]
    h = hashlib.sha256()
    for r in ws.iter_rows(values_only=True):
        h.update(repr(tuple("" if v is None else str(v).strip() for v in r)).encode())
    wb.close()
    return h.hexdigest()


def main(aplicar):
    carpeta = os.path.join(deliver_path("eph", "estrategia"), "Decisions")
    arch = os.path.join(carpeta, "archiv")
    destino = os.path.join(carpeta, "_to_delete", "archiv_duplicados")
    ficheros = sorted(f for f in os.listdir(arch)
                      if f.startswith("EPH_Registro_Decisiones_") and f.endswith(".xlsx"))
    conservar, mover, ilegibles, ultima = [], [], [], None
    for i, f in enumerate(ficheros, 1):
        try:
            hu = _huella(os.path.join(arch, f))
        except Exception as e:
            ilegibles.append((f, str(e)[:80]))   # ante la duda, se queda
            continue
        if hu == ultima:
            mover.append(f)
        else:
            conservar.append(f)
            ultima = hu
        if i % 100 == 0:
            print("  %d/%d leidas" % (i, len(ficheros)))

    print("\nCopias en archiv/: %d" % len(ficheros))
    print("Se conservan (una por cambio real): %d" % len(conservar))
    for f in conservar:
        print("   ", f)
    print("Duplicadas a mover: %d" % len(mover))
    if ilegibles:
        print("Ilegibles (se quedan donde estan): %d" % len(ilegibles))
        for f, e in ilegibles:
            print("   ", f, "->", e)

    if not aplicar:
        print("\nSIMULACION. Nada movido. Para aplicar: --aplicar")
        return
    os.makedirs(destino, exist_ok=True)
    for f in mover:
        shutil.move(os.path.join(arch, f), os.path.join(destino, f))
    print("\nMovidas %d copias a %s" % (len(mover), destino))


if __name__ == "__main__":
    main("--aplicar" in sys.argv)
