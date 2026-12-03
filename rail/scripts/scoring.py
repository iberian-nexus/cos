#!/usr/bin/env python3
"""AI-CoS — Scoring determinista (governance v1.4 §6). Implementado 17/08/2026.

POR QUÉ EXISTE: el governance §6 se titula "PRIORIZACIÓN (scoring determinista)" y
define la fórmula exacta, pero NINGÚN script la calculaba: el `score` era un número
que un LLM escribía a mano al crear la tarea, y solo el Weekly (viernes) tenía mandato
de recalcularlo. Consecuencia observada el 17/08: cambiar un deadline no movía el orden
del Tablero, y 13 de 45 tareas abiertas tenían score=null — entre ellas las de deadline
más inminente, que por eso caían al FONDO del tablero (se ordena por `-(score or 0)`).

FÓRMULA (governance §6, literal):
  score = 35·f(deadline) + 25·impacto_economico + 20·impacto_cliente
        + 10·estrategico + 5·dependencias_bloqueantes + 5·urgencia_reuniones
  f(deadline): vencida/hoy=1.0 · mañana=0.9 · <=3d=0.7 · <=7d=0.5 · <=14d=0.3 · sin fecha=0.1
  Umbrales: Critical >=80 · High >=60 · Normal >=35 · Low <35

REPARTO DE TRABAJO (Ley 2: lo determinista lo hace Python, el LLM solo juicio):
  · Los 35 puntos de deadline son MECÁNICOS: los calcula este módulo en cada pasada.
  · Los 65 puntos restantes son JUICIO y son ESTABLES (no cambian porque muevas una fecha).
    Viven en el campo `factores` de la tarea: {"impacto_economico":0-1, "impacto_cliente":0-1,
    "estrategico":0-1, "dependencias":0-1, "urgencia_reuniones":0-1}. Los pone el Weekly.
  · Si una tarea aún no tiene `factores`, se derivan de `prioridad` (fallback), para que
    ninguna tarea quede sin score. En ese caso NO se toca `prioridad` (sería circular).
  · `score_manual` (int) tiene prioridad absoluta: escotilla para fijar una tarea a mano.
"""
import datetime

PESOS = {"impacto_economico": 25, "impacto_cliente": 20, "estrategico": 10,
         "dependencias": 5, "urgencia_reuniones": 5}
PESO_DEADLINE = 35
J_POR_PRIORIDAD = {"critical": 0.9, "crítica": 0.9, "critica": 0.9, "alta": 0.7,
                   "high": 0.7, "normal": 0.45, "media": 0.45, "low": 0.2, "baja": 0.2}
CERRADOS = ("done", "cancelled", "postponed")


def f_deadline(deadline, hoy=None):
    hoy = hoy or datetime.date.today()
    if not deadline:
        return 0.1
    try:
        d = datetime.date.fromisoformat(str(deadline)[:10])
    except Exception:
        return 0.1
    n = (d - hoy).days
    if n <= 0: return 1.0
    if n == 1: return 0.9
    if n <= 3: return 0.7
    if n <= 7: return 0.5
    if n <= 14: return 0.3
    return 0.15


def _clamp(x):
    try: return max(0.0, min(1.0, float(x)))
    except Exception: return 0.5


def parte_juicio(task):
    """Devuelve (puntos_de_juicio, usó_factores_explícitos)."""
    f = task.get("factores")
    if isinstance(f, dict) and f:
        return sum(p * _clamp(f.get(k, 0.5)) for k, p in PESOS.items()), True
    j = J_POR_PRIORIDAD.get(str(task.get("prioridad") or "normal").strip().lower(), 0.45)
    return sum(PESOS.values()) * j, False


def score_de(task, hoy=None):
    if isinstance(task.get("score_manual"), (int, float)):
        return int(task["score_manual"]), True
    juicio, explicitos = parte_juicio(task)
    return int(round(PESO_DEADLINE * f_deadline(task.get("deadline"), hoy) + juicio)), explicitos


def prioridad_de(score):
    if score >= 80: return "Critical"
    if score >= 60: return "High"
    if score >= 35: return "Normal"
    return "Low"


def recalcular(tasks, hoy=None):
    """Recalcula `score` in-place en las tareas ABIERTAS. Devuelve (n_cambiadas, detalle).
    Solo ajusta `prioridad` cuando la tarea tiene `factores` explícitos (si se derivó de
    prioridad, reescribirla sería circular). Las cerradas se dejan intactas: son historia."""
    cambiadas, detalle = 0, []
    for t in tasks:
        if str(t.get("estado") or "").lower() in CERRADOS:
            continue
        nuevo, explicitos = score_de(t, hoy)
        viejo = t.get("score")
        if viejo != nuevo:
            t["score"] = nuevo
            cambiadas += 1
            detalle.append((t.get("id"), viejo, nuevo))
        if explicitos and not isinstance(t.get("score_manual"), (int, float)):
            p = prioridad_de(nuevo)
            if t.get("prioridad") != p:
                t["prioridad"] = p
    return cambiadas, detalle
