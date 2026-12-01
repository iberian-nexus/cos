"""`python3 -m cos.doctor`: comprobaciones de la instalación (fase 1). Solo lectura."""
import os
import shutil
import subprocess

from cos import rutas


def comprobar():
    r = []
    r.append(("es el Mac", rutas.es_el_mac(), "el estado solo se escribe desde el Mac (L39)"))
    claude = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
    ok = os.path.exists(claude)
    ver = ""
    if ok:
        try:
            ver = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:
            ver = "no responde (%s)" % e
    r.append(("Claude Code instalado", ok, ver or "falta: D7 no puede funcionar"))
    r.append(("sin ANTHROPIC_API_KEY en el entorno", "ANTHROPIC_API_KEY" not in os.environ,
              "con la clave, claude -p cobraria a precio de API"))
    clave = os.path.join(rutas.LOCAL, "anthropic_key")
    r.append(("sin fichero de clave de API", not os.path.exists(clave),
              "~/.aicos/anthropic_key sigue ahi: llm.py la usaria si alguien pone juez=api"))
    r.append(("Drive de AI-CoS montado", os.path.isdir(rutas.DRIVE_AICOS), rutas.DRIVE_AICOS))
    return r


if __name__ == "__main__":
    for nombre, ok, det in comprobar():
        print("%s %s: %s" % ("OK " if ok else "!! ", nombre, det))
