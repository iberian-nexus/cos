"""Qué se borra y qué no (S3 nueva, D4, 01/12/2026).

Lo de Benjamin y lo de terceros nunca se borra: se archiva. Las copias de trabajo de la
máquina caducan con el plazo de PLAZOS. Los audios de reuniones se borran a los 90 días,
y solo si su transcripción existe y pasó el control de calidad (L57).
Borrar algo protegido necesita el OK de Benjamin (D5): esta regla nunca lo decide.
"""
PROTEGIDOS = ("correo", "contrato", "transcripcion", "entregable", "tarea", "historial",
              "documento_benjamin", "documento_tercero")
PLAZOS = {  # dias hasta borrar
    "cola_procesada": 30, "exportacion": 7, "traido": 30,
    "bak": 14,   # 11/12/2026: dos semanas para poder volver atrás desde el sitio
}
INFORMES_A_ARCHIVO = 90
AUDIO_DIAS = 90


def accion(tipo, edad_dias, transcripcion_valida=False):
    """'mantener', 'archivar' o 'borrar'."""
    if tipo in PROTEGIDOS:
        return "mantener"
    if tipo == "audio_reunion":
        return "borrar" if (edad_dias >= AUDIO_DIAS and transcripcion_valida) else "mantener"
    if tipo == "informe_sistema":
        return "archivar" if edad_dias >= INFORMES_A_ARCHIVO else "mantener"
    if tipo in PLAZOS:
        return "borrar" if edad_dias >= PLAZOS[tipo] else "mantener"
    return "mantener"   # lo desconocido no se toca
