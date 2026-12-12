#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""puente_util.py — lo que comparten los tres scripts del puente. 20/09/2026.

Nace de la revision adversarial del 20/09, que encontro dos fallos capaces de
destruir datos y que ninguno de los tres scripts habria notado:

  1. `except: return {}` al leer master_todo.json. El fichero vive en un montaje
     de Google Drive: un error transitorio bastaba para que el script creyera
     que el Tablero estaba vacio, y despues lo REESCRIBIA con las cuatro tareas
     que acababa de inventar. 234 tareas perdidas, devolviendo ok:true.
  2. Ningun cerrojo. La pasada corre cada 30 minutos y el ingress puede tardar
     mas que eso (hasta 25 llamadas al modelo). Dos pasadas solapadas leen el
     mismo documento entero y la ultima en escribir se lleva por delante a la
     primera.

Regla de este modulo: ante la duda, NO escribir. Un fallo ruidoso se arregla;
un fichero silenciosamente vaciado no se recupera.
"""
import json, os, re, errno, time, datetime, shutil


class PuenteError(Exception):
    """Algo no esta en condiciones de escribir. Quien llama aborta la etapa."""


# ----------------------------------------------------------------- cerrojo
class Cerrojo:
    """Cerrojo entre procesos. Se considera caduco a los 45 minutos: mas que la
    pasada mas larga imaginable y menos que dos pasadas seguidas atascadas."""

    def __init__(self, nombre, caduca_seg=45 * 60):
        self.ruta = os.path.expanduser("~/.aicos/%s.lock" % nombre)
        self.caduca = caduca_seg
        self.tomado = False

    def __enter__(self):
        os.makedirs(os.path.dirname(self.ruta), exist_ok=True)
        try:
            fd = os.open(self.ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError as e:
            if e.errno != errno.EEXIST:
                raise
            try:
                edad = time.time() - os.path.getmtime(self.ruta)
            except Exception:
                edad = 0
            if edad < self.caduca:
                raise PuenteError(
                    "otra pasada tiene el cerrojo %s desde hace %d min" %
                    (os.path.basename(self.ruta), edad // 60))
            # caducado: lo tomamos, dejando constancia
            os.unlink(self.ruta)
            fd = os.open(self.ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"pid": os.getpid(),
                                "desde": datetime.datetime.now().isoformat(timespec="seconds")}))
        self.tomado = True
        return self

    def __exit__(self, *a):
        if self.tomado:
            try:
                os.unlink(self.ruta)
            except Exception:
                pass
        return False


# ------------------------------------------------------------------ ficheros
def leer_json_estricto(ruta, por_defecto_si_no_existe=None):
    """Lee, o explota. NO devuelve un valor por defecto ante un error de lectura:
    esa es justamente la confusion que costaba el Tablero entero."""
    if not os.path.exists(ruta):
        if por_defecto_si_no_existe is None:
            raise PuenteError("no existe %s" % ruta)
        return por_defecto_si_no_existe
    try:
        with open(ruta) as f:
            return json.load(f)
    except Exception as e:
        raise PuenteError("no se pudo leer %s (%s). No se escribe nada." % (ruta, e))


def leer_estado(ruta):
    """Un fichero de sellos ilegible es distinto: se puede reconstruir. Pero
    perderlo hace que todo vuelva a 'primera vez', asi que tampoco se ignora en
    silencio: se aparta con marca de tiempo y se avisa."""
    if not os.path.exists(ruta):
        return {}, None
    try:
        with open(ruta) as f:
            return json.load(f), None
    except Exception as e:
        roto = "%s.roto_%s" % (ruta, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            shutil.move(ruta, roto)
        except Exception:
            pass
        return {}, "el fichero de sellos estaba corrupto (%s); apartado en %s" % (e, roto)


def escribir_json(ruta, obj):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ruta)


def _nucleo():
    """El nucleo de ~/cos si la base manda (modo registro); si no, None.

    Fase 4 del rediseno (12/12/2026): con la base en modo registro, master_todo.json lo
    escribe solo el nucleo. Tras `python -m cos volver` (modo espejo), o sin ~/cos, esto
    devuelve None y guardar_todo escribe el fichero como antes."""
    import sys
    codigo = os.path.expanduser("~/cos")
    if not os.path.isdir(codigo):
        return None
    if codigo not in sys.path:
        sys.path.insert(0, codigo)
    try:
        from cos import nucleo
        if hasattr(nucleo, "guardar") and nucleo.modo() == "registro":
            return nucleo
    except Exception:
        pass
    return None


def guardar_por_nucleo(tareas, motivo):
    """Entrega fichas (completas o parciales, con 'id') al nucleo. Devuelve True si las
    guardo el nucleo, False si no manda la base (quien llama escribe como antes). Lanza
    PuenteError si la base rechaza alguna ficha: lo demas ya quedo guardado."""
    n = _nucleo()
    if n is None:
        return False
    r = n.guardar(tareas, actor="rail:%s" % motivo)
    if not r.get("ok"):
        raise PuenteError("el nucleo no guarda (%s): %s" % (motivo, r.get("motivo")))
    return True


def guardar_todo(ruta, datos, archiv, sello, motivo):
    """Guarda las tareas con dos guardas duras antes de tocar nada.

    Fase 4 (12/12/2026): con la base de ~/cos en modo registro NO escribe el fichero.
    Entrega las tareas al nucleo, que apunta cada cambio en el historial con el actor
    'rail:<motivo>' y exporta master_todo.json (con su copia previa en
    9_Archivo/raiz__archiv/master_backups). En modo espejo escribe como siempre."""
    tareas = datos.get("tasks")
    if not isinstance(tareas, list) or not tareas:
        raise PuenteError("me niego a escribir un master_todo sin tareas (%s)" % motivo)
    # Nunca se guarda una version con menos tareas que la que hay en disco: este
    # puente solo anade y modifica, jamas borra.
    try:
        with open(ruta) as f:
            en_disco = len((json.load(f).get("tasks") or []))
    except Exception:
        en_disco = None
    if en_disco is not None and len(tareas) < en_disco:
        raise PuenteError("me niego a escribir %d tareas cuando en disco hay %d (%s)"
                          % (len(tareas), en_disco, motivo))
    if guardar_por_nucleo(tareas, motivo):
        datos["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
        return
    os.makedirs(archiv, exist_ok=True)
    try:
        shutil.copy2(ruta, os.path.join(archiv, "master_todo_%s_ANTES_%s.json" % (sello, motivo)))
    except Exception as e:
        raise PuenteError("no se pudo archivar antes de escribir (%s); no escribo" % e)
    datos["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    escribir_json(ruta, datos)


# -------------------------------------------------------------- duplicados
def clickup_ids_duplicados(tareas):
    """{clickup_id: [ids de tareas]} para los que aparecen mas de una vez.

    Dos tareas del Tablero apuntando a la misma tarjeta hacen que cada pasada
    escriba ordenes contradictorias sobre ella. Se detecta y se aparta, no se
    resuelve sola: cual de las dos es la buena no lo puede saber un script.
    """
    vistos = {}
    for t in tareas:
        cid = (t.get("clickup_id") or "").strip()
        if cid:
            vistos.setdefault(cid, []).append(t.get("id"))
    return {k: v for k, v in vistos.items() if len(v) > 1}


# ------------------------------------------------------------------- errores
def es_transitorio(motivo):
    """Un 429, un 500 o un timeout se reintentan; un JSON mal formado no.

    Sellar un fallo transitorio como definitivo saca la tarjeta del circuito
    para siempre por un pico de trafico de cinco segundos.
    """
    m = str(motivo or "").lower()
    for s in ("429", " 500", " 502", " 503", " 504", "timeout", "timed out",
              "tope diario", "temporarily", "connection", "reset", "unreachable"):
        if s in m:
            return True
    return False


# ------------------------------------------------- que NO es una tarea
# Aprendido en caliente el 21/09/2026: el puente cerro en ClickUp la tarjeta
# O26012_A3_EE_US_GREENSPACE_TEXAS porque una tarea del Tablero enlazada a ella
# estaba en 'done'. Pero esa tarjeta no es una tarea: es el EXPEDIENTE del
# presupuesto. Cerrarla le dice a todo el equipo que la oferta esta cerrada.
#
# Lo mismo con SODEXO, COMPASS GROUP, ISS A/S: son CUENTAS del embudo comercial,
# no cosas que se hagan y se terminen.
#
# Las dos se reconocen sin modelo, y por eso esto es un `if` y no un prompt:
#   · el expediente lleva el codigo del grupo al principio del titulo;
#   · la cuenta vive en una lista cuyo vocabulario de estados es de ventas
#     (contacted, development, new lead), no de trabajo (pendiente, hecho).
# El modelo ya lo estaba senalando —"el estado 'contacted' no lo se traducir"—
# pero nadie convertia esa senal en una exclusion.

CODIGO_EXPEDIENTE = re.compile(r"^[OP]\d{5}[_ ]")

ESTADOS_DE_VENTAS = {"contacted", "contactado", "development", "desarrollo",
                     "new lead", "lead", "nuevo lead", "qualified", "cualificado",
                     "negotiation", "negociacion", "won", "lost", "ganado", "perdido",
                     "prospect", "prospecto"}


def es_expediente(nombre):
    return bool(CODIGO_EXPEDIENTE.match((nombre or "").strip()))


def es_lista_de_cuentas(estados_lista):
    """Una lista cuyo vocabulario es de embudo comercial no contiene tareas."""
    bajos = {str(e).strip().lower() for e in (estados_lista or []) if e}
    return bool(bajos & ESTADOS_DE_VENTAS)


def no_es_tarea(nombre, estados_lista):
    """(True, motivo) si esta tarjeta no debe tratarse como tarea."""
    if es_expediente(nombre):
        return True, ("es un expediente (%s), no una tarea: cerrarlo diria que la "
                      "oferta esta cerrada" % (nombre or "")[:40])
    if es_lista_de_cuentas(estados_lista):
        return True, ("vive en una lista con estados de embudo comercial (%s): es una "
                      "cuenta, no una tarea"
                      % ", ".join(sorted(str(e) for e in (estados_lista or []))[:4]))
    return False, None
