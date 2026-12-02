"""`python -m cos <orden>`: la puerta de entrada del programa.

  doctor            comprobaciones de la instalación
  estado            recuento de la base y gasto del juez este mes
  tarea <id>        una tarea con su historial
  importar          reimporta tareas e historial del sistema viejo (modo espejo)
  copia             copia de la base a Drive (D2)
  fase1             la comprobación completa de la fase 1
  whatsapp          guarda los mensajes nuevos y reescribe WS_*/whatsapp_conversaciones.md
  relevo            la base pasa a mandar sobre las tareas (última importación y comprobación)
  volver            vuelta atrás: la base deja de mandar y vuelve compact_deltas
  nucleo            una pasada del núcleo a mano (solo con la base mandando)
"""
import json
import sys

from cos import config, db, doctor, importar, juez, rutas


def main(argv):
    orden = argv[1] if len(argv) > 1 else ""
    if orden == "doctor":
        for nombre, ok, det in doctor.comprobar():
            print("%s %s: %s" % ("OK " if ok else "!! ", nombre, det))
        return 0
    if orden == "whatsapp":
        from cos import whatsapp
        print(json.dumps(whatsapp.pasada(), ensure_ascii=False, indent=1))
        return 0
    if orden == "fase1":
        from cos import fase1
        return fase1.main()
    if orden in ("relevo", "volver", "nucleo"):
        from cos import nucleo
        if orden == "nucleo":
            print(json.dumps(nucleo.pasada(), ensure_ascii=False, indent=1, default=str))
            return 0
        con = db.conectar()
        try:
            r = nucleo.relevo(con, rutas.DRIVE_AICOS) if orden == "relevo" else nucleo.volver(con)
        finally:
            con.close()
        print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
        return 0 if r.get("ok") else 1
    if orden not in ("estado", "tarea", "importar", "copia"):
        print(__doc__)
        return 1
    cfg = config.cargar()
    con = db.conectar()
    try:
        if orden == "estado":
            print(json.dumps({"base": db.recuento(con), "juez": juez.estado(con, cfg)},
                             ensure_ascii=False, indent=1))
        elif orden == "tarea":
            if len(argv) < 3:
                print("uso: python -m cos tarea <id>")
                return 1
            t = db.tarea(con, argv[2])
            if not t:
                print("No existe %s" % argv[2])
                return 1
            print(json.dumps({"tarea": t, "historial": db.historia(con, argv[2])},
                             ensure_ascii=False, indent=1))
        elif orden == "importar":
            print(json.dumps(importar.importar_todo(con, rutas.DRIVE_AICOS), ensure_ascii=False, indent=1))
        elif orden == "copia":
            import os
            destino = rutas.carpeta(cfg["base"]["copia_carpeta"])
            if not os.path.isdir(destino):
                print("Aún no existe %s: las carpetas nuevas nacen en la fase 2 (D9). "
                      "No creo carpetas en la raíz de Drive por mi cuenta." % destino)
                return 1
            print(db.copia(con, os.path.join(destino, "copia_base"), cfg["base"]["copias_a_conservar"]))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
