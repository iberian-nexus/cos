# cos: el programa único del AI-CoS

Rediseño aprobado por Benjamin el 01/12/2026. Documento de decisiones (D1 a D9):
https://claude.ai/artifact/T8Zu8tB8vAwrQLu1yqVhRn · tarea COS-20261201-S8.

## Qué hay hoy (fase 1, base)
- `cos/rutas.py`: única fuente de rutas (estructura nueva D9 y legado).
- `cos/reglas/cierre.py`: cierre automático por el verbo de la tarea (L87). La usa ya
  el pipeline actual a través de `scripts/regla_cierre.py`.
- `cos/reglas/frontera.py`: empresa por origen, filtro de ClickUp y de entregas (D3, D6).
- `cos/reglas/caducidad.py`: qué se borra y qué no (D4).
- `config/frontera.json`: cuentas y nombres exclusivos por empresa. Lo edita Benjamin.
- `cos/doctor.py`: comprobaciones de la instalación.

## Reglas de trabajo
- Todo cambio entra con las pruebas en verde (D5). Las pruebas de las reglas de seguridad
  (`tests/test_frontera.py`) solo cambian con el OK de Benjamin.
- Pruebas: `python3 -m unittest discover -s tests` desde esta carpeta.
- Comprobaciones del Mac: `python3 -m cos.doctor`.
- La base de datos vive en `~/.aicos/cos.sqlite`, nunca en Drive (D2).
