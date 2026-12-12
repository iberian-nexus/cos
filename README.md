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

## El núcleo y el relevo (fase 3, viernes 04/12/2026)
- `cos/nucleo.py`: aplica los deltas de todo_deltas/ en la base (validación de
  compact_deltas importada tal cual), recalcula el scoring y exporta master_todo.json.
  Absorbe lo que escriban directamente las cuatro etapas viejas que aún lo hacen.
- Ensayo del 02/12 con datos reales: 1.404 deltas, 0 diferencias con compact_deltas en
  623 tareas; una segunda pasada sin cambios no toca nada.
- El pipeline elige solo: con la base en modo registro aplica el núcleo; si no,
  compact_deltas. Relevo: `~/.aicos/venv/bin/python -m cos relevo`.
  Vuelta atrás: `~/.aicos/venv/bin/python -m cos volver`.
- Copia diaria de la base en 00_Global/copia_base (14 días; D9, 11/12/2026).

## Fase 4 (12/12/2026): un solo escritor de master_todo.json
- `nucleo.guardar(tareas, actor)`: la puerta por la que el raíl cambia tareas. Apunta cada
  campo en el historial con su actor (`rail:sync`, `rail:ingress`, `rail:alta`,
  `rail:compactar`, `rail:comentarios`) y exporta el fichero.
- En `AI-CoS/scripts`, `puente_util.guardar_todo` y `comentario_estado` entregan ahí cuando
  la base está en modo registro. Con `cos volver` escriben el fichero como antes.
- `absorber` queda de red. `legado_campos` en el resultado de la pasada dice cuánto recogió
  del fichero escrito a mano: en marcha normal, 0.
- `limpieza.borrar_caducados`: doce meses en `9_Archivo/<AAAA-MM>/limpieza_D4/` y se borra
  (decisión 1 del 12/12). El mes es el de la carpeta. Único borrado del sistema.
- `copia_rail`: además de `scripts/`, copia `3_Sistema/COS_Reglamento.md` y
  `COS_Arquitectura.md` a `rail/sistema` (decisión 5 del 12/12).

## Estado de la base: ESPEJO hasta el relevo
Hasta el relevo de la fase 3 manda master_todo.json. La base se rellena importando y el
programa todavía no cambia tareas por su cuenta. Así no hay dos escritores del mismo dato.

## Reglas de trabajo
- Todo cambio entra con las pruebas en verde (D5). Las pruebas de las reglas de seguridad
  (`tests/test_frontera.py`) solo cambian con el OK de Benjamin.
- Pruebas: `python3 -m unittest discover -s tests` desde esta carpeta. Ninguna llama al modelo
  ni toca la base de verdad.
- Comprobaciones del Mac: `python3 -m cos.doctor`.
- La base de datos vive en `~/.aicos/cos.sqlite`, nunca en Drive (D2).

## Cómo paga el juez (D7)
Decidido el 01/12/2026: el juez gasta el crédito mensual de API incluido en el plan Max
(100 $), nunca los límites semanales. Tope propio de 80 $ y escalera 50/60/75/100 %; al
100 %, o ante un error de crédito, modo programado con la reserva de las 13:00 hasta el día 1.

Corrección del mismo día: el documento de decisiones daba por hecho que `claude -p` con la
sesión del plan gastaba ese crédito. No es así (el cambio del 15/06 se pausó). El crédito
solo cubre `claude -p` con una clave de API de una organización de Console enlazada al plan.
Por eso `juez.auth = credito_api` y la clave vive en `~/.aicos/clave_credito_api`.
Fuentes: https://support.claude.com/en/articles/15036540 ·
https://support.claude.com/en/articles/17154008

Puesta en marcha, una vez y a mano (credenciales: solo Benjamin):
1. Hecho el 01/12: el plan Max está enlazado a "Benjamin's Individual Org". Esa organización
   tiene saldo comprado (21,69 € el 01/12): agotados los 100 $ del mes, el soporte dice que
   se sigue gastando ese saldo y solo después se para. Recarga automática: apagada.
2. platform.claude.com > esa organización: crear un espacio de trabajo "CoS juez" con límite
   de gasto mensual y crear la clave DENTRO de ese espacio. Revocar la clave vieja que usaba
   llm.py (~/.aicos/anthropic_key.retirada_20261201): todas las claves de la organización
   comparten saldo.
3. En la Terminal, sin que la clave quede en el historial:
   `read -rs k && printf %s "$k" > ~/.aicos/clave_credito_api && chmod 600 ~/.aicos/clave_credito_api && unset k`
   (pegar la clave y pulsar Intro; no se ve al pegarla).
4. `cd ~/cos && ~/.aicos/venv/bin/python -m cos fase1`

`juez.auth = plan` queda solo como vuelta atrás manual en `~/.aicos/cos.local.json`.
`total_cost_usd` es una estimación de Claude Code a precio de API, no una factura; el saldo
real está en platform.claude.com/settings/billing.
