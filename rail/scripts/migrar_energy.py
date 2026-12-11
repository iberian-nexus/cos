# -*- coding: utf-8 -*-
"""Traslado de Energy: de la unidad CORP a la unidad compartida BU.01_ENERGY.

Uso, desde AI-CoS/scripts:
    python3 migrar_energy.py --comprobar   # no escribe: dice si el destino esta listo
    python3 migrar_energy.py --aplicar     # cambia config.json (guarda copia en _archiv)
    python3 migrar_energy.py --revertir    # vuelve a la ruta anterior

Por que existe: TODO el enrutado de entregas pasa por config.json ->
config.deliver_path(). Verificado el 16/09/2026 con grep sobre deliver_queue.py,
build_deliverable.py, destino_router.py, tablero.py y config.py: no hay ninguna
ruta de Energy escrita a mano fuera de config.json. Por eso el traslado cuesta
UNA edicion, no una refactorizacion.
"""
import json, io, os, sys, shutil, datetime

AQUI    = os.path.dirname(os.path.abspath(__file__))
CONFIG  = os.path.join(AQUI, "config.json")
ARCHIV  = os.path.join(os.path.dirname(AQUI), "9_Archivo", "scripts__archiv")  # D9

BASE = "/Users/benjaminb./Library/CloudStorage/GoogleDrive-b.bartsch@ephemerallgroup.com/Geteilte Ablagen"

VIEJO = {
    "root": BASE + "/00.CORP_EPHEMERALL GROUP/01_BUSINESS UNITS/01.01_EPHEMERALL ENERGY",
    "destinos": {
        "estrategia":     "01.01.01_Strategy",
        "modelo_negocio": "01.01.02_Offer & Business Model",
        "producto":       "01.01.03_Product & Solution",
        "gtm":            "01.01.04_GTM & Sales",
        "ofertas":        "01.01.05_Offers",
        "partner_notes":  "01.01.06_Specific Partners/Partner Notes",
        "decks":          "01.01.07_Marketing & Proof/Decks & One-Pagers",
        "financiero":     "01.01.08_Financial Reporting",
        "management":     "01.01.09_Management & Reporting",
        "referencias":    "01.01.10_Project References",
        "weekly_reports": "01.01.09_Management & Reporting/Weekly Reports",
        "inbox":          "00.00_Inbox",
    },
}

NUEVO = {
    "root": BASE + "/BU.01_ENERGY",
    "destinos": {
        "estrategia":     "02_STRATEGY",
        "modelo_negocio": "03_OFFER & BUSINESS MODEL",
        "producto":       "04_PRODUCT & SOLUTION",
        "gtm":            "05_GTM & SALES",
        "ofertas":        "06_OFFERS",
        "partner_notes":  "07_SPECIFIC PARTNERS/Partner Notes",
        "decks":          "08_MARKETING & PROOF/Decks & One-Pagers",
        "financiero":     "09_FINANCIAL REPORTING",
        "management":     "10_MANAGEMENT & REPORTING",
        "referencias":    "11_PROJECT REFERENCES",
        "weekly_reports": "10_MANAGEMENT & REPORTING/Weekly Reports",
        "inbox":          "01_INBOX",
    },
}

def comprobar(perfil, exigir_subcarpetas=True):
    """Devuelve (ok, lineas). No escribe nada."""
    out, ok = [], True
    raiz = perfil["root"]
    if not os.path.isdir(raiz):
        return False, ["FALTA la raiz: %s" % raiz]
    out.append("raiz OK: %s" % raiz)
    for clave, rel in sorted(perfil["destinos"].items()):
        p = os.path.join(raiz, rel)
        hay = os.path.isdir(p)
        # las subcarpetas de segundo nivel (Partner Notes, Decks...) viajan CON
        # el contenido al arrastrar, asi que antes del traslado no existen aun
        if not hay and not exigir_subcarpetas and "/" in rel:
            out.append("  . %-15s %s  (llegara con el contenido)" % (clave, rel)); continue
        if not hay: ok = False
        out.append("  %s %-15s %s" % ("OK" if hay else "NO", clave, rel))
    return ok, out

def _cargar():
    return json.load(io.open(CONFIG, encoding="utf-8"))

def _guardar(cfg, etiqueta):
    os.path.isdir(ARCHIV) or os.makedirs(ARCHIV)
    sello = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    copia = os.path.join(ARCHIV, "%s_config_%s.json.bak" % (sello, etiqueta))
    shutil.copy2(CONFIG, copia)
    tmp = CONFIG + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, CONFIG)
    return copia

def aplicar(perfil, etiqueta):
    cfg = _cargar()
    eph = cfg["deliver_map"]["eph"]
    eph["root"] = perfil["root"]
    eph["destinos"] = dict(perfil["destinos"])
    eph["migrado_el"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    copia = _guardar(cfg, etiqueta)
    print("config.json actualizado. Copia previa en:\n  %s" % copia)

if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "--comprobar"

    if modo == "--comprobar":
        print("=== DESTINO (BU.01_ENERGY) ===")
        ok_n, l = comprobar(NUEVO, exigir_subcarpetas=False); print("\n".join(l))
        print("\n=== ORIGEN (unidad CORP) ===")
        ok_v, l = comprobar(VIEJO, exigir_subcarpetas=False); print("\n".join(l))
        print("\nDestino listo para --aplicar: %s" % ("SI" if ok_n else "NO"))
        sys.exit(0 if ok_n else 1)

    if modo == "--aplicar":
        ok, l = comprobar(NUEVO, exigir_subcarpetas=False)
        if not ok:
            print("\n".join(l)); print("\nABORTADO: faltan carpetas de primer nivel en el destino.")
            sys.exit(1)
        aplicar(NUEVO, "pre_migracion_energy")
        idx = os.path.join(os.environ.get("AICOS_ROOT", ""), "00_Global", "drive_files_index.json")
        if idx and os.path.isfile(idx):
            os.remove(idx); print("indice de Drive invalidado (se reconstruye solo en la siguiente pasada).")
        sys.exit(0)

    if modo == "--revertir":
        aplicar(VIEJO, "revert_energy"); sys.exit(0)

    print(__doc__); sys.exit(2)
