"""`python -m cos.fase1`: la comprobación de la fase 1, de una vez y en el Mac.

Hace cuatro cosas y deja el resultado en datos/fase1_informe.json (fuera de git):
  1. doctor: instalación.
  2. base: crea ~/.aicos/cos.sqlite e importa tareas e historial en modo espejo.
  3. claude -p: con qué cuenta sale, si responde y cuánto cuesta cada tipo de llamada.
  4. WhatsApp (S9): diagnóstico de sesiones, solo metadatos, y primer guardado de los
     chats de la lista blanca en la base.
Cada paso es independiente: si uno falla, los demás corren y el informe dice cuál falló.
No toca el pipeline viejo ni escribe nada en Drive.
"""
import json
import os
import sys
import traceback

from cos import config, db, doctor, importar, juez, rutas, whatsapp

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INFORME = os.path.join(REPO, "datos", "fase1_informe.json")

PROMPT_MINIMO = "Responde solo con la palabra: listo"

# Juicio de tamaño real con contenido INVENTADO (nombres ficticios): mide lo que costará
# un evento típico del juez sin sacar un solo dato real fuera del Mac.
SISTEMA_JUICIO = (
    "Eres el Chief of Staff de un directivo. Decides si el último mensaje de un chat pide "
    "respuesta y, si la pide, redactas un borrador breve. No inventas datos: lo que falte "
    "va como [FALTA: dato]. Devuelves solo el objeto pedido.")
ESQUEMA_JUICIO = {
    "type": "object",
    "properties": {
        "requiere_respuesta": {"type": "boolean"},
        "por_que": {"type": "string"},
        "borrador": {"type": "string"},
        "faltan": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["requiere_respuesta", "por_que", "borrador", "faltan"],
}


def _dossier_de_prueba():
    lineas = []
    for i in range(45):
        quien = "Ana Prueba" if i % 3 else "Directivo"
        lineas.append("%02d/11 %02d:%02d · %s: Mensaje de prueba número %d sobre la instalación "
                      "ficticia de Villaejemplo, con detalles de fechas, permisos y el plano "
                      "pendiente de revisar por el arquitecto inventado." % (1 + i % 28, 9 + i % 9, i, quien, i))
    lineas.append("30/11 18:02 · Ana Prueba: ¿Me confirmas si el jueves a las 10 te va bien "
                  "para ver el plano y cuántos módulos entran al final?")
    acta = ("ACTA DE PRUEBA 24/11. Se acordó revisar el plano de Villaejemplo antes del 05/12. "
            "El número de módulos queda pendiente del estudio de la parcela. ") * 12
    return json.dumps({"hoy": "2026-12-01", "canal": "WhatsApp", "chat": "Ana Prueba",
                       "conversacion": lineas, "reuniones_relevantes": [acta],
                       "disponibilidad": ["jueves 03/12 09:00-12:00", "viernes 04/12 09:30-13:00"]},
                      ensure_ascii=False)


def paso(informe, nombre, fn):
    try:
        informe[nombre] = fn()
    except Exception as e:                                   # un paso roto no tumba los demás
        informe[nombre] = {"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                           "traza": traceback.format_exc()[-1500:]}
    return informe[nombre]


def _doctor():
    return [{"comprobacion": n, "ok": bool(ok), "detalle": d} for n, ok, d in doctor.comprobar()]


def _base(con, raiz, ruta_base):
    r = importar.importar_todo(con, raiz)
    r["ruta"] = ruta_base
    r["bytes"] = os.path.getsize(ruta_base) if os.path.exists(ruta_base) else None
    r["integridad"] = con.execute("PRAGMA integrity_check").fetchone()[0]
    r["ok"] = (not r["diferencias_con_master"] and not r["tareas"]["rechazadas"]
               and r["integridad"] == "ok")
    r["diferencias_con_master"] = r["diferencias_con_master"][:40]
    return r


def _claude(con, cfg, ejecutable=None):
    out = {"sesion": juez.sesion(ejecutable), "llamadas": []}
    pruebas = [
        ("minimo_sonnet", dict(prompt=PROMPT_MINIMO, modelo=cfg["juez"]["modelo"], perfil="minimo")),
        ("minimo_haiku", dict(prompt=PROMPT_MINIMO, modelo=cfg["juez"]["modelo_clasificar"], perfil="minimo")),
        ("juicio_tipo_sonnet", dict(prompt=_dossier_de_prueba(), modelo=cfg["juez"]["modelo"],
                                    perfil="minimo", sistema=SISTEMA_JUICIO, esquema=ESQUEMA_JUICIO)),
        ("juicio_tipo_haiku", dict(prompt=_dossier_de_prueba(), modelo=cfg["juez"]["modelo_clasificar"],
                                   perfil="minimo", sistema=SISTEMA_JUICIO, esquema=ESQUEMA_JUICIO)),
        ("defecto_sonnet", dict(prompt=PROMPT_MINIMO, modelo=cfg["juez"]["modelo"], perfil="defecto")),
    ]
    for nombre, kw in pruebas:
        r = juez.llamar(proposito="prueba_fase1:" + nombre, cfg=cfg, con=con, ejecutable=ejecutable, **kw)
        fila = {k: r.get(k) for k in ("ok", "modelo", "perfil", "coste_usd", "tokens", "modelos",
                                      "duracion_ms", "turnos", "tipo_error", "error", "codigo_salida",
                                      "retiradas", "subtipo")}
        fila["prueba"] = nombre
        fila["respuesta"] = (str(r.get("texto") or "")[:200] if not kw.get("esquema")
                             else r.get("datos"))
        fila["orden"] = r.get("orden_sin_prompt")
        out["llamadas"].append(fila)
        if r.get("tipo_error") in ("sesion", "tope"):
            break                                            # sin sesión o sin crédito no se insiste
    out["coste_total_usd"] = round(sum(x["coste_usd"] or 0 for x in out["llamadas"]), 6)
    out["estado_del_tope"] = juez.estado(con, cfg)
    out["ok"] = any(x["ok"] for x in out["llamadas"])
    return out


def _whatsapp(con, cfg, raiz, ruta_wa=None):
    w = cfg["whatsapp"]
    blancos = whatsapp.lista_blanca(os.path.join(raiz, w["lista_blanca"]), tuple(w["ws_validos"]))
    d = whatsapp.diagnostico(blancos, ruta_db=ruta_wa)
    if d.get("ok"):
        d["guardado_en_la_base"] = whatsapp.sincronizar(con, cfg, raiz, ruta_db=ruta_wa)
    return d


def correr(con, cfg, raiz, ruta_base, ejecutable=None, ruta_wa=None):
    """Los tres pasos sobre una base ya abierta. Devuelve el informe (sin doctor)."""
    informe = {}
    paso(informe, "base", lambda: _base(con, raiz, ruta_base))
    paso(informe, "claude", lambda: _claude(con, cfg, ejecutable))
    paso(informe, "whatsapp", lambda: _whatsapp(con, cfg, raiz, ruta_wa))
    return informe


def resumen(informe):
    """El informe en diez líneas, para la Terminal."""
    L = ["", "== Fase 1 =="]
    for d in informe.get("doctor") if isinstance(informe.get("doctor"), list) else []:
        L.append("  %s %s" % ("OK " if d["ok"] else "!! ", d["comprobacion"]))
    b = informe.get("base") or {}
    if b.get("recuento"):
        L.append("Base: %d tareas (%d abiertas), %d líneas de historial, %d diferencias con el master"
                 % (b["recuento"]["tareas"], b["recuento"]["abiertas"], b["recuento"]["historial"],
                    len(b.get("diferencias_con_master") or [])))
    else:
        L.append("Base: FALLO %s" % (b.get("error") or informe.get("arranque")))
    c = informe.get("claude") or {}
    s = c.get("sesion") or {}
    L.append("Claude: sesión %s · plan %s" % (s.get("authMethod", "?"), s.get("subscriptionType", "?")))
    for x in c.get("llamadas") or []:
        L.append("  %-20s %s  %.4f $  %s" % (x["prueba"], "OK " if x["ok"] else "!! ",
                                              x["coste_usd"] or 0, x.get("error") or ""))
    errores = " ".join(str(x.get("error") or "") for x in c.get("llamadas") or [])
    if "clave_credito_api" in errores:
        L.append("  -> Falta la clave del crédito de API (D7): enlaza la organización de Console al "
                 "plan, crea la clave y guárdala en ~/.aicos/clave_credito_api. Pasos en el README.")
    elif any(x.get("tipo_error") == "sesion" for x in c.get("llamadas") or []):
        L.append("  -> La credencial no vale: con auth='credito_api', revisa la clave; con "
                 "auth='plan', `claude auth login` con la cuenta del plan.")
    w = informe.get("whatsapp") or {}
    if w.get("ok"):
        r = w.get("resumen") or {}
        g = w.get("guardado_en_la_base") or {}
        L.append("WhatsApp: %s chats en lista, %s con sesión aparte (nombre o teléfono), %s mensajes guardados"
                 % (r.get("chats_en_lista"),
                    len(set((r.get("con_otra_sesion_del_mismo_nombre") or [])
                            + (r.get("con_sesion_aparte_en_el_telefono") or []))),
                    g.get("mensajes_guardados")))
    else:
        L.append("WhatsApp: FALLO %s" % (w.get("motivo") or w.get("error")))
    return "\n".join(L)


def main():
    if not rutas.es_el_mac():
        print("Esto corre solo en el Mac (L39). Aquí no hago nada.")
        return 2
    informe = {"generado": db.ahora(), "python": sys.version.split()[0]}
    paso(informe, "doctor", _doctor)
    try:
        cfg = config.cargar()
        con = db.conectar()
    except Exception as e:
        informe["arranque"] = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    else:
        informe.update(correr(con, cfg, rutas.DRIVE_AICOS, rutas.BASE_DATOS))
        con.close()
    os.makedirs(os.path.dirname(INFORME), exist_ok=True)
    with open(INFORME, "w", encoding="utf-8") as f:
        json.dump(informe, f, ensure_ascii=False, indent=1, default=str)
    print(resumen(informe))
    print("\nInforme: %s" % INFORME)
    return 0


if __name__ == "__main__":
    sys.exit(main())
