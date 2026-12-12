"""Copia diaria de los scripts del sistema actual en este repositorio (03/12/2026).

Los scripts de AI-CoS/scripts viven en Drive y no tenian historial: cada cambio dejaba un
.bak o una copia _ANTES. Desde hoy se copian cada dia a rail/scripts, se hace commit si
algo cambio y se sube a GitHub (iberian-nexus/cos, privado). Es lo que permite que la
limpieza (D4) borre los .bak sin perder nada.
"""
import os, shutil, subprocess

EXTENSIONES = (".py", ".json", ".sh", ".md", ".patch", ".png")
# Decisión 5 de Benjamin del 12/12/2026: el Reglamento y la Arquitectura van sin fecha en
# el nombre y su historial es este repositorio. Se copian a rail/sistema.
DOCUMENTOS = ("COS_Reglamento.md", "COS_Arquitectura.md")
SUB_DOCUMENTOS = os.path.join("rail", "sistema")


def _vale(nombre):
    return (nombre.endswith(EXTENSIONES) and ".bak" not in nombre
            and not nombre.startswith((".", "~")))


def copiar(origen, destino):
    """Copia los ficheros de primer nivel de origen que cambiaron. Quita de destino los que
    ya no existen en origen. Devuelve (copiados, quitados)."""
    os.makedirs(destino, exist_ok=True)
    vivos = {n for n in os.listdir(origen) if os.path.isfile(os.path.join(origen, n)) and _vale(n)}
    copiados = 0
    for n in sorted(vivos):
        a, b = os.path.join(origen, n), os.path.join(destino, n)
        if not os.path.exists(b) or open(a, "rb").read() != open(b, "rb").read():
            shutil.copy2(a, b)
            copiados += 1
    quitados = 0
    for n in os.listdir(destino):
        if _vale(n) and n not in vivos:
            os.remove(os.path.join(destino, n))
            quitados += 1
    return copiados, quitados


def copiar_documentos(carpeta_sistema, destino, nombres=DOCUMENTOS):
    """Copia los documentos sin fecha de 3_Sistema que cambiaron. Si uno falta en el
    origen, la copia anterior se queda (nunca quita). Devuelve cuántos copió."""
    copiados = 0
    for n in nombres:
        a, b = os.path.join(carpeta_sistema, n), os.path.join(destino, n)
        if not os.path.isfile(a):
            continue
        os.makedirs(destino, exist_ok=True)
        if not os.path.exists(b) or open(a, "rb").read() != open(b, "rb").read():
            shutil.copy2(a, b)
            copiados += 1
    return copiados


def _git(repo, *args, timeout=60):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          timeout=timeout, env=env)


def publicar(repo, origen, sub=os.path.join("rail", "scripts"), fecha=""):
    """Copia, hace commit si hay cambios y sube. Nunca pide credenciales (sin terminal)."""
    c, q = copiar(origen, os.path.join(repo, sub))
    # 3_Sistema cuelga de la misma raíz que scripts/
    d = copiar_documentos(os.path.join(os.path.dirname(os.path.abspath(origen)), "3_Sistema"),
                          os.path.join(repo, SUB_DOCUMENTOS))
    r = {"ok": True, "copiados": c, "quitados": q, "documentos": d, "commit": False, "subido": False}
    _git(repo, "add", "-A", sub)
    if os.path.isdir(os.path.join(repo, SUB_DOCUMENTOS)):
        _git(repo, "add", "-A", SUB_DOCUMENTOS)
    if _git(repo, "diff", "--cached", "--quiet").returncode != 0:
        p = _git(repo, "-c", "user.name=CoS (Mac)", "-c", "user.email=benjamin@iberian-nexus.com",
                 "commit", "-q", "-m", "Copia diaria de los scripts del CoS %s" % fecha)
        r["commit"] = p.returncode == 0
        if p.returncode != 0:
            return dict(r, ok=False, motivo="commit fallido: %s" % (p.stderr or p.stdout)[:200])
    p = _git(repo, "push", "-q", "origin", "HEAD")
    r["subido"] = p.returncode == 0
    if p.returncode != 0:
        r.update(ok=False, motivo="no se pudo subir a GitHub (¿token caducado?): %s" % (p.stderr or "")[:200])
    return r
