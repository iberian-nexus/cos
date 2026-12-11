#!/usr/bin/env python3
"""AI-CoS — consolida los ficheros sueltos *_limitaciones_*.jsonl en el canonico
limitaciones.jsonl. Las sesiones LLM (Executor/Brief/Scan) NO pueden ANEXAR (el conector
solo LEE/CREA), asi que cada una escribe su propio fichero por pasada; el Mac (unico
escritor de limitaciones.jsonl) los fusiona con dedup por sintoma y archiva los consumidos.
Cierra el buzon que nadie vaciaba (detectado por el Weekly 14/08).
14/10/2026 (COS-20260901-4): una linea suelta con {"op":"cerrar","sintoma":<texto tal cual>,
"estado":"resuelta"|"descartada","resolucion":...} cierra la entrada canonica con la misma clave.
Asi el Auditor (solo puede CREAR ficheros) puede cerrar limitaciones sin tocar el canonico."""
import json, os, glob, datetime, hashlib
from config import AICOS_ROOT, log

GLOBAL = os.path.join(AICOS_ROOT, "00_Global")
CANON = os.path.join(GLOBAL, "limitaciones.jsonl")
CONSUMIDAS = os.path.join(AICOS_ROOT, "9_Archivo", "limitaciones_consumidas")  # D9
ABIERTAS_MD = os.path.join(AICOS_ROOT, "3_Sistema", "LIMITACIONES_ABIERTAS.md")  # D9;  # 03/11 Medico (COS-20261022-S1)

def _clave(d):
    s = (d.get("sintoma") or "").strip().lower()
    return hashlib.sha1(s[:80].encode("utf-8")).hexdigest()[:12]

def exportar_abiertas():
    """03/11/2026 Medico (COS-20261022-S1): el .jsonl llega a Drive como octet-stream y las
    sesiones en la nube no lo pueden leer (antiduplicados ciego). Copia en texto plano SOLO de
    las no cerradas (fecha, origen, sintoma). Se reescribe solo si cambia. Nunca rompe la etapa."""
    try:
        filas = []
        if os.path.exists(CANON):
            for ln in open(CANON, encoding="utf-8"):
                try:
                    d = json.loads(ln)
                except Exception:
                    continue
                if not d.get("sintoma") or d.get("estado") in ("resuelta", "descartada"):
                    continue
                sin = " ".join(str(d["sintoma"]).split())
                filas.append((0 if (d.get("estado") or "abierta") == "abierta" else 1,
                              "- %s · %s · %s · %s" % (str(d.get("fecha") or "?")[:10], d.get("origen") or "?",
                              d.get("estado") or "abierta", sin[:160] + ("…" if len(sin) > 160 else ""))))
        filas = [f for _, f in sorted(filas, key=lambda x: x[0])]  # abiertas primero, luego en_tarea
        txt = ("# Limitaciones abiertas\n\n_Lo escribe scripts/limitaciones_merge.py desde limitaciones.jsonl. "
               "No editar. Leer ANTES de escribir una limitacion nueva para no duplicarla._\n\n"
               "Total: %d\n\n%s\n" % (len(filas), "\n".join(filas)))
        if os.path.exists(ABIERTAS_MD) and open(ABIERTAS_MD, encoding="utf-8").read() == txt:
            return
        tmp = ABIERTAS_MD + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(txt)
        os.replace(tmp, ABIERTAS_MD)
        log("limitaciones_merge: LIMITACIONES_ABIERTAS.md reescrito (%d abiertas)" % len(filas))
    except Exception as e:
        log("limitaciones_merge: no pude exportar abiertas (%s)" % e)

def run():
    _run()
    exportar_abiertas()

def _run():
    sueltos = [p for p in glob.glob(os.path.join(GLOBAL, "*limitacion*.jsonl"))  # 14/10: tambien singular (COS-20260901-4)
               if os.path.abspath(p) != os.path.abspath(CANON)]
    if not sueltos:
        return
    vistos, existentes, idx = set(), [], {}
    if os.path.exists(CANON):
        for ln in open(CANON, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except Exception:
                existentes.append(ln); continue
            existentes.append(json.dumps(d, ensure_ascii=False))
            if d.get("sintoma"):
                vistos.add(_clave(d)); idx[_clave(d)] = len(existentes) - 1
    nuevas, cerradas, sin_match = [], 0, 0
    for p in sorted(sueltos):
        try:
            for ln in open(p, encoding="utf-8"):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    d = json.loads(ln)
                except Exception:
                    continue
                if not d.get("sintoma"):   # notas/_meta -> ignorar
                    continue
                k = _clave(d)
                if d.get("op") == "cerrar":
                    if k in idx:
                        e = json.loads(existentes[idx[k]])
                        e["estado"] = d.get("estado") or "resuelta"
                        e["resolucion"] = d.get("resolucion")
                        e["fecha_cierre"] = d.get("fecha") or datetime.date.today().isoformat()
                        existentes[idx[k]] = json.dumps(e, ensure_ascii=False); cerradas += 1
                    else:
                        sin_match += 1
                        log("limitaciones_merge: cierre sin entrada canonica: %s" % d["sintoma"][:60])
                    continue
                if k in vistos:
                    continue
                vistos.add(k); nuevas.append(json.dumps(d, ensure_ascii=False))
        except Exception as e:
            log("limitaciones_merge: no pude leer %s (%s)" % (os.path.basename(p), e))
    if nuevas or cerradas:
        tmp = CANON + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(existentes + nuevas) + "\n")
        os.replace(tmp, CANON)
    os.makedirs(CONSUMIDAS, exist_ok=True)
    consumidos = 0
    for p in sueltos:
        try:
            dst = os.path.join(CONSUMIDAS, os.path.basename(p))
            if os.path.exists(dst):
                dst = dst + "." + datetime.datetime.now().strftime("%H%M%S")
            os.replace(p, dst); consumidos += 1
        except Exception as e:
            log("limitaciones_merge: no pude archivar %s (%s)" % (os.path.basename(p), e))
    log("limitaciones_merge: %d nuevas anexadas, %d cerradas, %d cierres sin match, %d ficheros consumidos" % (len(nuevas), cerradas, sin_match, consumidos))

if __name__ == "__main__":
    run()
