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
- `cos/config.py` y `config/cos.json`: ajustes del programa (juez, tope, escalera, copia,
  WhatsApp). Lo de un solo Mac va en `~/.aicos/cos.local.json`. Sin secretos.
- `cos/db.py`: la base (D2). Tareas, historial de cada cambio con su prueba, uso del modelo,
  mensajes de WhatsApp. El historial solo crece. Copia nocturna con control de integridad.
- `cos/importar.py`: espejo del sistema viejo. Lee master_todo.json y los deltas aplicados;
  nunca escribe en ellos. Reimportar da lo mismo.
- `cos/juez.py`: la única llamada al modelo, `claude -p` (D7). Apunta coste y tokens, aplica
  el tope mensual y la escalera, y trata un error de crédito como tope.
- `cos/whatsapp.py`: guarda cada mensaje de los chats de la lista blanca y une las sesiones
  que Benjamin confirma como la misma persona (S9).
- `cos/fase1.py`: la comprobación de la fase 1 en el Mac. Deja `datos/fase1_informe.json`.

## Órdenes
Con el python del venv, que es el que tiene openpyxl y permiso para leer WhatsApp:
`~/.aicos/venv/bin/python -m cos doctor | estado | tarea <id> | importar | copia | fase1`

## Estado de la base: ESPEJO
Hasta el relevo de la fase 3 manda master_todo.json. La base se rellena importando y el
programa todavía no cambia tareas por su cuenta. Así no hay dos escritores del mismo dato.

## Reglas de trabajo
- Todo cambio entra con las pruebas en verde (D5). Las pruebas de las reglas de seguridad
  (`tests/test_frontera.py`) solo cambian con el OK de Benjamin.
- Pruebas: `python3 -m unittest discover -s tests` desde esta carpeta. Ninguna llama al modelo
  ni toca la base de verdad.
- Comprobaciones del Mac: `python3 -m cos.doctor`.
- La base de datos vive en `~/.aicos/cos.sqlite`, nunca en Drive (D2).

## Cómo paga el juez (corrección a D7, 01/12/2026)
Leído en el soporte de Anthropic el 01/12/2026:
- Con la sesión del plan, `claude -p` gasta los límites del plan, los mismos del chat y
  Cowork. El crédito aparte anunciado para el 15/06 quedó en pausa.
  https://support.claude.com/en/articles/15036540
- El plan Max incluye 100 $ al mes de crédito de API. Cubre `claude -p` solo con una
  clave de una organización de Console enlazada al plan. Agotado, sin créditos comprados
  ni recarga automática, las llamadas se paran sin cargo.
  https://support.claude.com/en/articles/17154008
- `juez.auth` en la configuración elige la vía: `plan` o `credito_api`. Decisión de
  Benjamin pendiente.
- `total_cost_usd` es una estimación de Claude Code a precio de API, no una factura.
