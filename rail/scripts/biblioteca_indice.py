#!/usr/bin/env python3
"""Indice JSON de la Biblioteca de laminas EPH (COS-20261014-S4, 14/10/2026).

Por que: el .pptx (~17 MB) supera el limite de 10 MB del conector Drive; las sesiones en
la nube no pueden abrirlo. Este indice dice, por lamina (B##), que formas tiene, de que
tipo, si admiten texto y que texto llevan (recortado a 200 car.). Con eso el LLM elige
lamina y forma sin abrir el pptx; el montaje real sigue haciendose en el Mac.

Fuente: la version mas reciente de *_EPH_Biblioteca_Laminas_v*.pptx en la carpeta de
decks de la unidad EPH (config.json -> deliver_map.eph.root + destinos.decks).
Salida: <nombre_pptx_sin_ext>_indice.json AL LADO del pptx (mismo workspace EPH, S4).
Se regenera solo si cambia el pptx (mtime/tamano guardados en el propio JSON).
Nombre/fondo de cada B## se toman del *_indice.md hermano si existe (no se inventan).
"""
import glob, json, os, re, sys, datetime

PATRON = "*_EPH_Biblioteca_Laminas_v*.pptx"
TEXTO_MAX = 200


def _log(msg):
    try:
        from config import log
        log(msg)
    except Exception:
        print(msg, file=sys.stderr)


def carpeta_decks():
    from config import load_config
    eph = load_config()["deliver_map"]["eph"]
    return os.path.join(eph["root"], eph["destinos"]["decks"])


def _version(p):
    m = re.search(r"_v(\d+)\.pptx$", p, re.I)
    return (int(m.group(1)) if m else 0, os.path.basename(p))


def localizar(carpeta):
    # 14/10/2026 (Benjamin): la biblioteca vigente la fija config.json -> deliver_map.eph.biblioteca
    # (ruta relativa a la raiz EPH). Hoy: el Waypoint CPO Pitch v5. Si no hay clave, patron antiguo.
    try:
        from config import load_config
        eph = load_config()["deliver_map"]["eph"]
        rel = eph.get("biblioteca")
        if rel and os.path.isfile(os.path.join(eph["root"], rel)):
            return os.path.join(eph["root"], rel)
    except Exception:
        pass
    cands = [p for p in glob.glob(os.path.join(carpeta, PATRON)) if not os.path.basename(p).startswith("~$")]
    return max(cands, key=_version) if cands else None


def _meta_md(pptx):
    """B## -> {nombre, fondo} desde el *_indice.md hermano (tabla | B## | vN | Nombre | Huecos | Fondo |)."""
    m = re.match(r"(\d{8})_EPH_Biblioteca_Laminas_(v\d+)\.pptx$", os.path.basename(pptx), re.I)
    if not m:
        return {}, None
    md = os.path.join(os.path.dirname(pptx), "%s_EPH_Biblioteca_%s_indice.md" % (m.group(1), m.group(2)))
    if not os.path.exists(md):
        return {}, None
    out = {}
    for ln in open(md, encoding="utf-8"):
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 5 and re.fullmatch(r"B\d{2}", c[0]):
            out[c[0]] = {"nombre": c[2].strip("`"), "fondo": c[-1]}
    return out, os.path.basename(md)


def _formas(shapes, prefijo=""):
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    res = []
    for i, sh in enumerate(shapes, 1):
        idx = "%s%d" % (prefijo, i)
        st = sh.shape_type
        tipo = st.name.lower() if st is not None else "desconocido"
        if getattr(sh, "is_placeholder", False):
            try:
                tipo = "placeholder:" + sh.placeholder_format.type.name.lower()
            except Exception:
                tipo = "placeholder"
        f = {"idx": idx, "shape_id": sh.shape_id, "nombre": sh.name, "tipo": tipo}
        texto = None
        if sh.has_text_frame:
            f["admite_texto"] = True
            texto = sh.text_frame.text
        elif getattr(sh, "has_table", False) and sh.has_table:
            f["admite_texto"] = True
            texto = " | ".join(c.text for r in sh.table.rows for c in r.cells if c.text)
        else:
            f["admite_texto"] = False
        if texto is not None:
            texto = " ".join(texto.split())
            f["texto"] = texto if len(texto) <= TEXTO_MAX else texto[:TEXTO_MAX] + "…"
        res.append(f)
        if st == MSO_SHAPE_TYPE.GROUP:
            f["hijos"] = _formas(sh.shapes, idx + ".")
    return res


def construir(pptx):
    from pptx import Presentation
    prs = Presentation(pptx)
    meta, md = _meta_md(pptx)
    st = os.stat(pptx)
    laminas = []
    for n, s in enumerate(prs.slides, 1):
        b = "B%02d" % n
        lam = {"b": b, "n": n, "layout": s.slide_layout.name}
        lam.update(meta.get(b, {}))
        lam["formas"] = _formas(s.shapes)
        lam["n_formas"] = len(lam["formas"])
        lam["n_texto"] = sum(1 for f in lam["formas"] if f["admite_texto"])
        lam["n_img"] = sum(1 for f in lam["formas"] if f["tipo"] == "picture")
        laminas.append(lam)
    return {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
            "fuente": os.path.basename(pptx), "fuente_mtime": int(st.st_mtime),
            "fuente_bytes": st.st_size, "nombres_desde": md,
            "nota": "B## = posicion de la lamina en el pptx (1-based). idx de forma = orden en "
                    "el arbol de formas; '3.2' = hijo 2 del grupo 3. Texto recortado a %d car." % TEXTO_MAX,
            "n_laminas": len(laminas), "laminas": laminas}


def run(carpeta=None, destino_dir=None, forzar=False):
    try:
        carpeta = carpeta or carpeta_decks()
        pptx = localizar(carpeta)
        if not pptx:
            return {"ok": True, "estado": "sin_biblioteca", "carpeta": carpeta}
        if destino_dir is None and "_EPH_Biblioteca_Laminas_" not in os.path.basename(pptx):
            # biblioteca fijada por config (14/10): nombre estable que casa con el patron que
            # citan los prompts (*_EPH_Biblioteca_Laminas_v*_indice.json) en la carpeta de decks.
            dst = os.path.join(carpeta, "00_EPH_Biblioteca_Laminas_vigente_indice.json")
        else:
            dst = os.path.join(destino_dir or os.path.dirname(pptx),
                               os.path.splitext(os.path.basename(pptx))[0] + "_indice.json")
        st = os.stat(pptx)
        if not forzar and os.path.exists(dst):
            try:
                prev = json.load(open(dst))
                if (prev.get("fuente") == os.path.basename(pptx) and prev.get("fuente_mtime") == int(st.st_mtime)
                        and prev.get("fuente_bytes") == st.st_size):
                    return {"ok": True, "estado": "al_dia"}
            except Exception:
                pass                                   # JSON roto -> se regenera
        idx = construir(pptx)
        tmp = dst + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, dst)
        _log("biblioteca_indice: %s -> %s (%d laminas)" % (os.path.basename(pptx), os.path.basename(dst), idx["n_laminas"]))
        return {"ok": True, "estado": "regenerado", "laminas": idx["n_laminas"], "bytes": os.path.getsize(dst)}
    except Exception as e:
        return {"ok": False, "motivo": "biblioteca_indice: %s" % e}


if __name__ == "__main__":
    # uso: biblioteca_indice.py [carpeta_con_pptx] [carpeta_destino] [--forzar]
    a = [x for x in sys.argv[1:] if x != "--forzar"]
    print(run(a[0] if a else None, a[1] if len(a) > 1 else None, "--forzar" in sys.argv))
