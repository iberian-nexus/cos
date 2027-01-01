# Arquitectura del AI-CoS

> **v1 · 12/12/2026.** Revisada por Benjamin el 12/12 (por voz: «todas me cuadran»). Desde hoy es la fuente que leen `latidos.py`, `inventario_scripts.py` y `diagnostico.py`. Sustituye al Inventario v7 y al Handoff v12, archivados en `9_Archivo/2026-12/` el 12/12/2026 (sección 0). Sin fecha en el nombre (decisión 5): antes de sobrescribir, la versión anterior va a `9_Archivo/<AAAA-MM>/`.
> Reparto de documentos: lo decidido vive en el Registro de decisiones, las reglas en el Reglamento, y aquí está **qué puede hacer el sistema y por dónde**. Antes de decir «no puedo», se mira aquí.
> Fuentes, leídas el 12/12/2026: `run_pipeline.py`, `config.json`, `deep_dive.py`, `sesion_delta.py`, `latidos.py`, `inventario_scripts.py`, `diagnostico.py`, el Registro, el Inventario v7 con su sección «Cambios», el Handoff v12 y las secciones «Diseño» y «Estructura» del documento de revisión, fase 0. Estado de la pasada al escribir: completa de las 19:08, 48 etapas, ninguna en rojo. [Seguro]
> Lo que vive en `~/cos` y en `~/.aicos` no se ve desde un chat: va marcado **[sin verificar en código]** y sale del Registro y de los comentarios de `run_pipeline.py`.

## 0. Relevo del Inventario y el Handoff

Estado a 12/12/2026, 20:30:
- Paso 1, hecho: revisión de Benjamin; nombre sin fecha.
- Paso 2, hecho: patrón cambiado en los tres scripts, con copia `9_Archivo/scripts__archiv/<script>_261212_ANTES_arquitectura.py`. Si este fichero desapareciera, `latidos.py` e `inventario_scripts.py` vuelven solos al Inventario.
- Paso 3, hecho: pasada completa del 12/12 a las 20:45, 48 etapas sin rojo; `inventario_scripts` encuentra los 78 scripts aquí y `latidos.json` lee esta tabla (12 filas).
- Pasos 4 a 6, hechos el 12/12/2026 por la noche (sesión de código): punteros cambiados en los diez prompts encendidos (copias en `9_Archivo/00_Global_archiv/20261212_Prompt_<tarea>_ANTES*.md`); las tres skills no nombraban el Inventario; Inventario v7 y Handoff v12 en `9_Archivo/2026-12/`. Quedan con el puntero viejo las dos tareas apagadas (Executor y Scan de fin de semana): se cambian el día que se enciendan.

Orden seguro, para quien siga:

Orden seguro. Saltarse un paso pone la pasada en rojo o deja al Médico sin roster.

1. Benjamin decide el nombre (decisión 5 del Reglamento: con fecha o sin ella) y revisa este borrador.
2. Cambiar el patrón en tres scripts, con copia previa en `9_Archivo/scripts__archiv/`:
   - `latidos.py`: `PAT_INVENTARIO` y `inventario_vigente()` (hoy `3_Sistema/*_CoS_Inventario_Contratos_v*.md`). Lee la sección cuya cabecera contiene «Tabla de latidos» (aquí, 7.2).
   - `inventario_scripts.py`: el `glob` del inventario y sus dos mensajes de error. Exige un solo fichero y que cada `scripts/*.py` aparezca nombrado (aquí, sección 8).
   - `diagnostico.py`: `_handoff_vigente()` cita `3_Sistema/*_CoS_Handoff_v*.md` en sus avisos.
3. Pasada completa sin etapas en rojo y `00_Global/latidos.json` con `fuente_tabla` = este fichero.
4. Punteros en los prompts de las tareas programadas («lee el inventario vigente, el único `*_CoS_Inventario_Contratos_v*.md` de 3_Sistema»). En el del Médico, además, «Cambios desde v6» pasa a ser la sección 11 de este documento.
5. Instrucciones del proyecto v20 y las tres skills (`modo-viaje`, `siguiente-tarea-cos`, `eph-estrategia`) si nombran el Inventario.
6. Solo entonces: Inventario v7 y Handoff v12 a `9_Archivo/2026-12/`.

Comprobado el 12/12 sin tocar ningún script: `latidos.leer_tabla()` lee la tabla 7.2 de este fichero y la expresión de `inventario_scripts.py` encuentra los 78 scripts en la sección 8. [Seguro]

## 1. Mapa

```
ENTRADAS                         NÚCLEO                          SALIDAS
Correo (EPH, WM, NEX) ──┐                                   ┌── Tablero y fotos de tareas (1_Hoy)
WhatsApp (lista blanca) ─┤   deltas ──► ~/cos (núcleo)      ├── Borradores de Gmail (nunca envía)
Reuniones y notas de voz ┤             ~/.aicos/cos.sqlite  ├── Propuestas de WhatsApp (nunca envía)
ClickUp (solo EPH) ──────┤             reglas: cierre,      ├── ClickUp EPH (estados, altas, comentarios)
Benjamin: Hoy, chat, voz ┤             frontera, caducidad  ├── Entregas a los Drives (cola y build)
Tareas programadas ──────┤             juez por API         ├── Bloques ⏳ en el calendario IBN
Calendario (4 fuentes) ──┘   export ──► master_todo.json    └── Libros contables de IBN
```

- **Una sola pasada mueve todo.** `launchd` lanza `scripts/run_pipeline.py` cada 10 minutos. Cada 30 hace una pasada **completa** (48 etapas). Entre medias, de lunes a viernes de 08:00 a 20:00, una **ligera** con diez etapas: `mail`, `cos_correo`, `dives`, `mail_triage`, `whatsapp`, `cos_whatsapp`, `deliver`, `deltas`, `remotos`, `tablero`. Fuera de esa franja solo corren las completas. Configuración: `config.json` → `pipeline`.
- **Solo corre en el Mac.** Si el sistema operativo no es macOS, la pasada se niega: el estado local de `~/.aicos` no es el de la máquina del puente. Un chat no lanza la pasada.
- **Pausa:** si existe `00_Global/PAUSA_PIPELINE`, no corre ninguna etapa. Caduca sola a las 6 horas.
- **Resultado:** `00_Global/pipeline_status.json` (`last_run`, `pasada`, `ultima_completa`, y por etapa `ok`, `error`, `detalle`). Una etapa que devuelve `ok:false` sale en rojo aunque no lance excepción.
- **El transporte es de Python; el modelo interpreta.** Un dato escrito por Benjamin lo mueve el raíl, nunca un modelo.
- **Dónde entra un modelo:** el juez por API dentro de la pasada (correo, WhatsApp, reuniones), las tareas programadas de la sección 7 y los chats.

## 2. Carpetas

Raíz: `Meine Ablage (benjamin@iberian-nexus.com)/AI-CoS`. La misma carpeta se alcanza por otra ruta (`Library/CloudStorage/GoogleDrive-…/Meine Ablage/AI-CoS`); se usa siempre la primera, que es la de la pasada.

| Carpeta | Qué vive ahí | Quién la abre |
|---|---|---|
| `00_Global/` | La máquina: exportaciones (`master_todo.json`, índices), colas (`todo_deltas/`, `deliver_queue/`, `clickup_jobs/`, `contable_jobs/`, `clickup_ingress/`), estados y sellos, `_traidos/`, `scans/`, `Briefs/`, `copia_base/` (copia diaria de la base, 14 días), informes de control (`espejo_clickup_sombra.*`, `limpieza_*`), huellas de las tareas programadas | la pasada y las tareas programadas |
| `1_Hoy/` | Lo que abre Benjamin: `Tablero_Tareas.xlsx`, `TAREAS_ABIERTAS.xlsx`, `CoS_Reporte_Voz_1.docx` y `_2.docx`, `MAIL_TRIAGE.md`, `WHATSAPP_TRIAGE.md`, `TIMEBOX.md`, `ESTRATEGIA_PREGUNTAS_ABIERTAS.xlsx`, paquetes de viaje, `_offline Tasks/` | Benjamin, sesiones sin Mac |
| `2_Ajustes/` | Lo que Benjamin edita para dirigir el sistema: `WhatsApp_Chats.xlsx` (lista blanca), `entidades_overrides.jsonl`, `S4_redaccion_neutra.jsonl`, `modo_vacaciones.json`, `ESTRATEGIA_NOTAS_CHAT.md` | Benjamin |
| `3_Sistema/` | Registro de decisiones, Reglamento, esta Arquitectura, la guía de entregables (`20261213_COS_Guia_Estilo_Pruebas_Entregables.md`), `REPARAR.md`, `LIMITACIONES_ABIERTAS.md`, partes del Médico, auditorías, Governance, instrucciones del proyecto vigentes | sesiones de mantenimiento |
| `5_Reuniones/` | Transcripciones (`.md`), `entrada/` (audios y notas de Gemini por procesar), `procesado/`, `error/`, `acuses/` | juez de reuniones, Estrategia, Prep |
| `9_Archivo/` | Todo lo archivado: `<AAAA-MM>/` (con `limpieza_D4/` y `retirados_D8/`), `00_Global_archiv/` (prompts «ANTES»), `scripts__archiv/` (scripts «ANTES»), `00_Global__archiv`, `scripts_archiv`, `raiz__archiv`, `hoy_dups`, `limitaciones_consumidas`, `offline_Tasks`, `d9_movimientos.jsonl` | nadie a diario |
| `WS_Ephemerall/`, `WS_WhyMalaga/`, `WS_IberianNexus/` | Por empresa: `inbox_digest.json`, `whatsapp_conversaciones.md`, `dives/`, documentos de trabajo y su `_archiv/`. En WM además `galaxia_whatsapp.json` y `galaxia_agencias_whatsapp.json` | la pasada, chats, tareas programadas |
| `scripts/` | El raíl en Python, `config.json`, `jobs/` (con `done/` y `_bloqueados/`), `specs/` | la pasada |

Versión anterior de un documento: `9_Archivo/<AAAA-MM>/`. De un documento de empresa: el `_archiv` de su WS_. De un script: `9_Archivo/scripts__archiv/`. De un prompt: `9_Archivo/00_Global_archiv/`.

IDs fijas de Drive (no cambiaron con D9):

| Qué | ID |
|---|---|
| `TAREAS_ABIERTAS.xlsx` | `1lFI4HyutTezt-2YInaoDZuVyiUnEesUX` |
| `CoS_Reporte_Voz_1.docx` · `_2.docx` | `1uGjk8cqIFgvUmEANmIR8jtsaOV3TaSiC` · `1bM3UzK23bZx18m1O9Scqx3epVbyHyWYT` |
| Digest EPH · WM · NEX | `1usMKzexcV5CtVw6bh5bOR606nYZQ76cz` · `1xIYzuNZVIdnrt255E3lkklMc9X3CiKmo` · `16Ttl7kCV5LM2qMQujx2dWzadyefr7VyW` |
| Carpetas `00_Global` · `1_Hoy` · `3_Sistema` · `WS_IberianNexus` | `1Z4u0Wc_gBzS88Lu-2xy5Ha51L_It3Y3f` · `1aJ6ivlfXFvwnRvejTMQ41-70b1piXhnb` · `1HII33EBXFxuwkpqe7mhCs0iufhSpfyxE` · `1LJskaUZvmuQuaLOleUYaLVqZHUkimL7S` |
| Carpetas `scripts/jobs` · `todo_deltas/remotos` | `1hBR62hCqKL3DPf4ypAC5x_HOgx40NPyO` · `1k1RAPqvl6aFd9zxuWej045_ubykJ_WFp` |

## 3. Canales

Un canal son tres piezas: quién escribe, qué lo transporta, quién lo consume. Si falta una, el canal no existe.

| # | Canal | Escribe | Transporta | Consume o dónde sale |
|---|---|---|---|---|
| 1 | **Deltas de tareas** | Tareas programadas, `sesion_delta.py`, etapas del raíl (reuniones, WhatsApp, Tablero, entregas) → `00_Global/todo_deltas/*.json` | Etapa `deltas`: el núcleo de `~/cos` valida y aplica en `cos.sqlite`; lo inválido va a `todo_deltas/rechazados/` con motivo | `master_todo.json` (exportación) → Tablero, índices, fotos |
| 2 | **Canal remoto** (sin shell) | Chat sin Mac, sesión de voz y la página «CoS · Tablero» crean un fichero **nuevo** en `todo_deltas/remotos/` | Etapa `remotos` (después de `deltas`): mismas reglas que `sesion_delta.py`, con huella y conflicto por campo | Sale como delta normal. Rechazos en `remotos/rechazados/` |
| 3 | **Hoy en el Tablero** | Benjamin en la columna Acción: `X`, `OK`, `NO`, y en «🏷» la empresa | `tablero.py` lo lee y emite deltas (`*_empresa_hoy.json` y los de cierre) | Tareas |
| 4 | **Jobs** | Cualquier sesión deja un JSON en `scripts/jobs/` | Etapa `dives` (`deep_dive.py`), en pasadas completas y ligeras | Según el tipo, sección 5. Hecho: `jobs/done/`. Atascado más de 72 h: `jobs/_bloqueados/` |
| 5 | **Cola de entrega** | Una sesión deja un `.md` y su `<nombre>.deliver.json` en `00_Global/deliver_queue/` | Etapa `deliver` (`deliver_queue.py`): redacción neutra, filtro S4, destino explícito, comprobación de que el fichero llegó | Drive de EPH o de WM. Retenidos en `retenidos/`, fallos en `error/` |
| 6 | **Correo entrante** | `mail_digest.py`, tres cuentas | `WS_*/inbox_digest.json` (8 días: `messages`, `enviados`, `preguntas_sin_respuesta`) | Juez de correo, chats, tareas programadas |
| 7 | **Archivo de correo** | Etapa `cos_correo` → `~/.aicos/correo.sqlite` (un año, tres cuentas) | Job `buscar_correo` | `00_Global/_traidos/<fecha>_busqueda_correo_<consulta>.md` |
| 8 | **Juez de correo** | `mail_triage.py` monta el dossier y llama al juez | `llm.py` → `cos.juez` | Primero decide a quién le toca (`a_quien_toca`: benjamin, otro, nadie). Solo si es Benjamin: borrador en Gmail (uno por hilo, HTML con firma). Todo queda en `1_Hoy/MAIL_TRIAGE.md`. Nunca crea una tarea |
| 9 | **WhatsApp** | Lista blanca `2_Ajustes/WhatsApp_Chats.xlsx`; `cos_whatsapp` guarda los mensajes y reescribe `WS_*/whatsapp_conversaciones.md` (60 días, hasta 40 mensajes por chat) | `whatsapp_triage.py` + juez; dictados por el canal 2 con `tipo: whatsapp` | Tablero, pestaña «💬 WhatsApp», con enlace `wa.me`. Encargos claros → tarea `<WS>-AAAAMMDD-W<n>`. Un lead de Galaxia 31 nunca crea tarea |
| 10 | **Reuniones y notas de voz** | Audio en `5_Reuniones/entrada/` (Benjamin) y notas de Gemini (`notas_gemini.py`, tres cuentas) | `reuniones_transcribe.py` (whisper local) → `reuniones_index.json` → `reuniones_juez.py`, hasta 3 por pasada completa | Tareas `<WS>-AAAAMMDD-R<n>` con cita literal, notas en tareas, dudas en Hoy «🎙». Empresa por origen; sin origen claro, «sin confirmar» |
| 11 | **ClickUp (solo EPH)** | Entrada: `clickup_ingress.py` (toda tarjeta EPH asignada a Benjamin nace como tarea, sin modelo). Salida: `clickup_sync.py` deja jobs en `00_Global/clickup_jobs/` | `clickup_push.py`: cuatro filtros (origen EPH, campos permitidos, workspace real `9015492016`, estado válido en esa lista) y comentario de rastro; si el comentario falla, revierte | ClickUp. Dudas de duplicado: `clickup_ingress/revisar/` y Hoy «🔁». Control diario: `espejo_clickup_sombra.md` |
| 12 | **Calendario** | `calendar_export.py`: calendarios de Google (EPH, IBN, WM) y los locales del Mac | `00_Global/availability.json` | Juez de correo (huecos), `timebox.py`, tareas programadas. Escritura: solo `timebox.py` y `galaxia31_llamadas.py`, en el calendario IBN |
| 13 | **Estrategia EPH** | Tarea del martes (job `build` con `xlsx_append`); Benjamin responde en el Excel o por chat (job `estrategia_respuestas`) | `estrategia_estado.py` → `estrategia_estado.json` y `1_Hoy/ESTRATEGIA_PREGUNTAS_ABIERTAS.xlsx`; `decisiones_registro.py` | Tracker `EPH_Estrategia_Preguntas.xlsx` y `EPH_Registro_Decisiones.xlsx` en el Drive de EPH |
| 14 | **Weekly BB/XG** | Prep del domingo (job `xlsx_append`), feedback de Benjamin en el tracker, Cierre (`00_Global/*_EPH_Weekly_S<NN>_Cierre.json`) | `prep_feedback_extract.py` → `prep_bbxg_feedback.json`; `weekly_cierre_tracker.py` | Tracker `EPH_Prep_Weekly_BBXG_Tracker.xlsx` |
| 15 | **Contabilidad IBN** | Tarea del sábado: `contable_jobs/` y `*_Registro_Addendum*.json` | `contable_push.py` (copia previa, PDF de cierre con `render_cierre.py`); `bancos_ibn.py` (movimientos por PSD2) | Unidad compartida `Contabilidad` del Drive de IBN |
| 16 | **Lectura barata de tareas** | `tablero.py` → `master_index.json` y `master_abiertas.json`; `remotos.py` → `TAREAS_ABIERTAS.*`; `reporte_voz.py` → reportes de voz | n/a | Sesiones en la nube y sin Mac. Nadie carga `master_todo.json` entero |
| 17 | **Limitaciones** | Cualquier sesión deja `*limitacion*.jsonl` en `00_Global/` | `limitaciones_merge.py` → `limitaciones.jsonl` | Auditor (dueño) y Weekly Review |
| 18 | **Salud** | `run_pipeline.py` → `pipeline_status.json`; `latidos.py` → `latidos.json` | `diagnostico.py` (vía `tablero.py`) → `3_Sistema/REPARAR.md`, una pasada por detrás | Hoy «🔧» con enlace; Médico; hoja «🩺 Salud» |
| 19 | **Scan de reserva** | Si el juez no tiene crédito, las etapas dejan dossiers en `MAIL_COLA_SCAN.json`, `WHATSAPP_COLA_SCAN.json`, `CLICKUP_COLA_SCAN.json` | Tarea Scan L-V → `scans/*_veredictos.json`, `hoy_scan.json` | La pasada siguiente aplica los veredictos. Con crédito, las colas están vacías |

**Dónde lo ve Benjamin.** `Tablero_Tareas.xlsx`, hojas: Hoy (primera), 💬 WhatsApp, Tareas, Cola, 🩺 Salud, 🧟 Tarjetas paradas, Cómo dar entrada al CoS, 📄 Documentos, Hechas. Secciones de Hoy: 🔴 Requieren tu revisión, 🔧 fallos con su arreglo, 💳 juez por API, 🏷 Empresa sin confirmar, 🔁 ClickUp por revisar, 🎙 Reuniones, ❓ Preguntas de terceros sin contestar, ⏲ Pendiente de ti, ⏱ Time boxing, ▶ Top accionable, 🧹 ¿Obsoletas?, 📄 Documentos nuevos (mira `00_Global`, las `WS_*` y el primer nivel de `1_Hoy` y `3_Sistema`). La página «CoS · Tablero» de claude.ai lee el xlsx y `TAREAS_ABIERTAS.json` por el conector de Drive; sus botones ✓ y ✗ escriben por el canal 2.

**Retirado, para que nadie lo busque:** `Entrada_CoS.xlsx`, `entrada_reader`, la bandeja con acuse y `REVISAR_ClickUp.md` (D8, 02/12); el Evening Brief y `hoy_brief.json` (sin escritor); `usage_tracker` y `usage_rollup` (15/10); el Executor (apagado del todo el 28/12): nada desarrolla tareas solo.

## 4. Qué puede cada tipo de sesión

| Capacidad | Chat con Mac | Chat sin Mac (voz, móvil) | Tarea programada (nube) | Cómo |
|---|---|---|---|---|
| Leer AI-CoS | ✔ shell del puente, `$HOME/mnt/AI-CoS` | ✔ conector de Drive, por ID fija | ✔ conector de Drive | Sin Mac no hay búsqueda fiable: IDs de la sección 2 |
| Ver tareas | ✔ filtrando `master_todo.json` con Python, o `master_index.json` | ✔ `TAREAS_ABIERTAS.xlsx` (decir de cuándo es el campo «generado») | ✔ `master_index.json`, `master_abiertas.json` | Canal 16. Archivadas: `python3 scripts/historial.py <ID>` |
| Cambiar tareas | ✔ `python3 scripts/sesion_delta.py entrada.json` | ✔ fichero nuevo en `todo_deltas/remotos/` con huella | ✔ delta en `todo_deltas/` | Sección 5.1. Nunca editando un fichero con dueño |
| Leer correo | EPH: conector Gmail. WM y NEX: digest, `traer_correo`, `buscar_correo` | igual, digest por ID | igual | El conector Gmail es siempre la cuenta EPH |
| Borrador de correo | ✔ job `draft`, tres cuentas | ✔ job `draft` creado por Drive | ✔ job `draft` | Conector `create_draft` solo para EPH, si corre prisa y `borradores_cos_estado.json` no tiene un borrador del CoS abierto en ese hilo; siempre con `htmlBody` |
| Enviar correo | ✘ | Solo la excepción de S1: voz, orden expresa para ese correo, conector EPH | ✘ | Reglamento, S1 |
| Fichero de otro Drive | ✔ job `traer`, o pedir acceso a la carpeta para ese chat | ✔ job `traer` | ✔ job `traer`; EPH además en lectura por conector | Buscar antes en `00_Global/drive_files_index.json`. Lo traído es una copia |
| Entregar en el Drive de EPH o WM | ✔ cola de entrega o job `build` | ✔ igual | ✔ igual | Nunca crear ahí con el conector: el fichero sería propiedad de iberian-nexus (A5) |
| Binarios (pptx, xlsx, docx, pdf) | ✔ job `build` | ✔ job `build` | ✔ job `build` | El binario nace en el Mac. Por base64 de un modelo se corrompe |
| ClickUp | Leer por conector. Escribir solo por el raíl | igual | igual | Tarea EPH en el CoS → `_altas` crea la tarjeta. Nunca crear tarjetas con el conector |
| Calendario | Leer `availability.json`. Escribir solo por orden expresa, en IBN | igual | Leer | Los huecos se proponen desde `availability.json`: el conector no ve los calendarios locales del Mac |
| WhatsApp | Leer `WS_*/whatsapp_conversaciones.md`. Proponer con un JSON `tipo: whatsapp` en `remotos/` | igual | n/a | Nunca se envía. Sale en la pestaña WhatsApp |
| Transcribir un audio | Dejarlo en `5_Reuniones/entrada/` | n/a | n/a | Prefijo `nota_`, `tarea_` o `memo_` = nota de voz |
| Tocar código | `scripts/` sí; `~/cos` solo si se pide acceso a `/Users/benjaminb./cos` | ✘ | ✘ (el Médico, con Mac, dentro de sus límites) | Reglas de S5 en el Reglamento |
| `~/.aicos` (claves, tokens, base, log) | ✘ | ✘ | ✘ | El efecto se ve en `pipeline_status.json` tras la pasada siguiente |
| Tareas programadas | `update_trigger` por ID (sección 7). `list_triggers` es muy caro | igual | n/a | Leer un solo prompt: `update_trigger` con `enabled: true` sobre una tarea ya encendida |

Tres tareas programadas corren con el Mac por el puente y sí leen el disco: Médico, Auditor y Uso semanal. El **juez por API** no es una sesión: lo llama la pasada con un dossier ya montado y solo devuelve un veredicto en JSON.

## 5. Esquemas

### 5.1 Tareas

Con Mac, `entrada.json` para `sesion_delta.py` (admite `--dry`, `--estado <delta>`, `--siguiente`, `--alta <ID> si|no`, `--clickup <id> nueva|ignorar|vincular <ID>`):

```json
{"resumen": "una línea",
 "ops": [
  {"op": "update", "id": "EPH-20260911-3", "estado": "waiting", "siguiente_accion": "…", "comentario_benjamin": "texto literal", "nota_cos": "…", "deadline": "2026-12-20"},
  {"op": "add", "ws": "EPH", "titulo": "…", "siguiente_accion": "…", "prioridad": "High"}
 ]}
```

Sin Mac, fichero nuevo en `todo_deltas/remotos/` (`contentMimeType` application/json, `disableConversionToGoogleType` true, nombre `AAAAMMDD_HHMM_<ID>.json`):

```json
{"resumen": "…", "base": "<generado de TAREAS_ABIERTAS>",
 "ops": [{"op": "update", "id": "…", "huella": "<de la foto>", "estado": "done"}]}
```

- `op`: solo `update` o `add`. No existen `create`, `origen` ni `resolucion`.
- Campos: `estado`, `titulo`, `siguiente_accion`, `comentario_benjamin`, `nota_cos`, `deadline`, `prioridad`, `entregable`, `documento_revisar`, `duracion_min`, `enlace`, `ws`, `ws_sin_confirmar`. En `add`, además `dependencias`.
- Estados: `inbox`, `next`, `in_progress`, `waiting`, `review`, `done`, `later`, `cancelled`, `postponed`. Prioridad: `Critical`, `High`, `Normal`, `Low`. `ws`: `EPH`, `WM`, `NEX`, `COS`, `TRD`, `PERSONAL`. El campo se llama `ws`, nunca `workspace`.
- Remoto: si la tarea cambió desde la foto, se aplica lo que no choca y lo que choca va a `remotos/rechazados/<fichero>_NO_APLICADO.json`. La etapa queda en rojo mientras haya rechazos de menos de 24 h sin mover a `rechazados/archiv/`.
- `siguiente_accion` que empieza por `EJECUTAR:`, o un OK en Hoy, marca `needs_impl`. Desde el 28/12 (Executor apagado) eso sube la tarea entre lo urgente de `sesion_delta.py --siguiente` y la enseña en Hoy, «Te toca a ti». La trabaja un chat; al dejar otro `siguiente_accion`, la marca se quita sola.
- IDs: `<WS>-AAAAMMDD-<n>`; sufijos `-S<n>` sesión, `-R<n>` reunión, `-W<n>` WhatsApp, `-M<n>` correo, `NEX-CONT-*` y `NEX-OPT-*` contable.

WhatsApp dictado, mismo sitio, nombre `AAAAMMDD_HHMM_whatsapp_<para>.json`:

```json
{"tipo": "whatsapp", "para": "<nombre>", "telefono": "<si se sabe>", "ws": "EPH|WM|NEX", "texto": "…", "motivo": "una línea"}
```

### 5.2 Jobs en `scripts/jobs/`

| Tipo | Esquema | Resultado |
|---|---|---|
| `draft` | `{"type":"draft","account":"eph\|wm\|nex","to":[],"cc":[],"subject":"…","body":"…","thread_id":"…","task_id":"…","adjuntos":["<ruta relativa>"]}` | Borrador en Gmail. Con `thread_id` responde dentro del hilo y usa su asunto, **a todos** los del último mensaje real del hilo (como «Responder a todos»; lo que trae el job se queda donde está). Solo a `to`/`cc` del job si lleva `"responder_a_todos": false`. Retira el borrador anterior del CoS en ese hilo si está intacto. Adjuntos hasta 20 MB, del Drive de esa cuenta o de `00_Global/`; en la cuenta nex también `WS_IberianNexus/`. Opcional `reemplaza: {draft_id, hash, motivo, evidencia}` |
| `borrar_borrador` | `{"type":"borrar_borrador","account":"…","draft_id":"…","hash":"…","motivo":"…","evidencia":"…"}` | Borra un borrador del CoS solo si su huella sigue intacta. El texto queda en `9_Archivo/00_Global_archiv/borradores_cos_retirados.jsonl` |
| `traer` | `{"type":"traer","fichero":"<nombre>"}` | Copia en `00_Global/_traidos/` con `.origen.json`. Hasta 25 MB. Si el nombre no está en el índice, se para y propone parecidos |
| `traer_correo` | `{"type":"traer_correo","account":"eph\|wm\|nex","thread_id":"<id>"}` | Hilo entero y adjuntos en `_traidos/`. Los borradores del hilo van marcados «BORRADOR SIN ENVIAR» |
| `buscar_correo` | `{"type":"buscar_correo","consulta":"…","cuentas":["eph","wm","nex"],"desde":"AAAA-MM-DD","max_hilos":20}` | `_traidos/<fecha>_busqueda_correo_<consulta>.md`, una sección por cuenta |
| `crm` | `{"type":"crm","herramienta":"query_x\|create_x\|update_x\|invoke_alta_registro","args":{…},"escribir":true}` | CRM Why Malaga desde el Mac (vía A, `crm_conexion.py`; barrera: crear y editar en Property, Demand, Opportunity, Interaction, CommercialTask e Improvement; borrar, nunca). Resultado en `_traidos/<fecha>_crm_<herramienta>.json`. Si falla va a `jobs/_bloqueados` y no se reintenta (una escritura podría duplicarse) |
| búsqueda (dive) | `{"name":"…","account":"eph\|wm","query":"…","max":20}` | `WS_*/dives/<name>.json` |
| `build` | `{"type":"build","format":"…","ws":"…","destino":"<clave>"\|null,"task_id":"…","filename":"…","spec":{…}}` | Binario construido en el Mac con el estilo del ws, redacción neutra y filtro S4. Formatos: `pptx`, `pptx_base`, `xlsx`, `xlsx_append`, `docx`, `docx_edit`, `pdf` |
| `estrategia_respuestas` | `{"type":"estrategia_respuestas","hoja":"S<NN>","respuestas":[{"id":"Q70","respuesta":"…"}],"nuevas":[…],"listo":false,"origen":"…"}` | Escribe en «Respuesta de Benjamin» del tracker sin pisar nada |

Notas del `build`:
- `pptx_base` es el formato por defecto si el deck tiene versión anterior: `spec.base`, `spec.biblioteca`, `spec.laminas[]` con `{"de":4}`, `{"de":"B17"}`, `textos`, `tablas`, `pie`. Un índice de forma que no existe tumba el job entero. No mueve cajas.
- `docx_edit` nunca pisa el original y rechaza `.doc`. Un `buscar` sin resultado aborta. Para negociar redacción, el entregable es un memo de cambios.
- `pdf` necesita LibreOffice en el Mac. Gráficos: un slide admite `"chart"` (bar, line, pie, barh) y el Mac lo dibuja.
- `xlsx_append` añade una hoja a un tracker existente con copia previa; con `"ampliar": true` añade filas a la hoja vigente.
- No se aplica la marca de un cliente: siempre el estilo del ws (decisión del 20/11).
- Claves de `destino` (manda `config.json` → `deliver_map`). **eph:** estrategia, modelo_negocio, producto, gtm, ofertas, partner_notes, decks, financiero, management, referencias, weekly_reports, inbox, decisiones, roadmap, ofertas_activas, ofertas_enviadas, ofertas_negociacion, ofertas_cerradas, oferta_albacete, partners_carga, partners_digital, partners_hosteleria, partners_modular, case_studies, decks_cpo, decks_operadores, decks_investor, unit_economics, forecasts, actas, action_plans, monthly_reviews, proyectos_activos, lista_referencias. **wm:** crm, listings, marketing, colaboradores, contratos, partners, inbox. **nexus:** ninguna. Una clave inventada manda la entrega a `error/`.

### 5.3 Otras colas

- **Cola de entrega:** `.md` más `<nombre>.deliver.json` con `{"ws","destino":"raiz"|<clave>,"task_id","archivar_previa"}`. Un falso positivo del filtro se libera con `"override_confidencialidad": true`. Contrato completo: `00_Global/deliver_queue/LEEME_contrato_entrega.md`.
- **`clickup_jobs/`:** solo los escribe `clickup_sync.py`. Campos permitidos: `estado`, `comentario`, `due_date`.
- **`contable_jobs/`:** los escribe la tarea Contable. Rechazos en `contable_jobs/rechazados/`.

## 6. Ficheros con dueño

Se leen libremente. No se editan a mano: la pasada los reescribe y un chat no toma su cerrojo. Lo que tenga que entrar va por `sesion_delta.py`, por `todo_deltas/remotos/`, por Hoy o cambiando el script dueño. Moverlos conserva su ID de Drive.

| Fichero | Dueño |
|---|---|
| `~/.aicos/cos.sqlite` | el núcleo (`~/cos`) |
| `00_Global/master_todo.json` | exportación del núcleo, su único escritor desde la fase 4 (12/12/2026). `clickup_ingress`, `clickup_sync`, `compactar_todo` y `comentario_estado` entregan sus tareas a `nucleo.guardar()` (vía `puente_util.guardar_todo` y `puente_util.guardar_por_nucleo`). Si alguien lo escribe a mano, la pasada lo recoge y lo cuenta en `legado_campos` (etapa `deltas`) |
| `master_todo_archivo_*.json` | `compactar_todo.py` |
| `1_Hoy/Tablero_Tareas.xlsx`, `master_index.json`, `master_abiertas.json` | `tablero.py` |
| `1_Hoy/TAREAS_ABIERTAS.xlsx`, `00_Global/TAREAS_ABIERTAS.json`, `TAREAS_ABIERTAS_huellas.json` | `remotos.py` (etapa `exportar`) |
| `todo_deltas/remotos/` | solo sesiones sin shell y la página Tablero, solo ficheros nuevos |
| `sesiones_log.md` y los deltas de un chat con Mac | `sesion_delta.py` |
| `1_Hoy/CoS_Reporte_Voz_*.docx` | `reporte_voz.py` |
| `1_Hoy/_offline Tasks/*.xlsx` | `lista_offline.py` |
| `availability.json`, `calendar_historico.json` | `calendar_export.py` |
| `WS_*/inbox_digest.json`, `evidencia_correo.jsonl` | `mail_digest.py` |
| `WS_*/whatsapp_conversaciones.md` | `cos whatsapp` (núcleo) |
| `1_Hoy/MAIL_TRIAGE.md`, `mail_triage_estado.json`, `correo_aprendizaje.jsonl`, `MAIL_COLA_SCAN.json` | `mail_triage.py` |
| `1_Hoy/WHATSAPP_TRIAGE.md`, `whatsapp_triage_estado.json`, `whatsapp_aprendizaje.jsonl`, `WHATSAPP_COLA_SCAN.json` | `whatsapp_triage.py` |
| `2_Ajustes/WhatsApp_Chats.xlsx` | Benjamin; `whatsapp_probe.py` solo añade filas al final |
| `borradores_cos.json`, `borradores_cos_estado.json` | `borradores_cos.py` |
| `1_Hoy/TIMEBOX.md`, `timebox_estado.json`, `timebox_aviso.json` | `timebox.py` |
| `clickup_ingress/` (estado, revisar, altas retenidas), `CLICKUP_COLA_SCAN.json` | `clickup_ingress.py` |
| `clickup_sync_estado.json`, `clickup_jobs/` | `clickup_sync.py` |
| `clickup_push_log.md`, `clickup_push_ultimo.json` | `clickup_push.py` |
| `clickup_karteileichen.json` | `clickup_karteileichen.py` |
| `espejo_clickup_sombra.*`, `limpieza_sombra.*`, `limpieza_aplicada.jsonl` | `~/cos` (etapas `espejo_clickup` y `limpieza_sombra`) |
| `reuniones_index.json` | `reuniones_transcribe.py` |
| `reuniones_dudas.json`, `5_Reuniones/acuses/` | `reuniones_juez.py` |
| `notas_gemini_estado.json` | `notas_gemini.py` |
| `entidades.json` | `entidades_harvest.py` |
| `2_Ajustes/entidades_overrides.jsonl` | `deliver_queue.py` y Benjamin |
| `2_Ajustes/S4_redaccion_neutra.jsonl` | el Médico (añade reglas); `S4_redaccion_log.jsonl` → `s4_redaccion.py` |
| `estrategia_estado.json`, `1_Hoy/ESTRATEGIA_PREGUNTAS_ABIERTAS.xlsx` | `estrategia_estado.py` |
| `prep_bbxg_feedback.json` | `prep_feedback_extract.py` |
| `OBSOLETAS_CANDIDATAS.json` | `obsoletas.py` |
| `limitaciones.jsonl` | `limitaciones_merge.py` |
| `latidos.json` | `latidos.py` |
| `WS_WhyMalaga/embudos_estado.json`, `WS_WhyMalaga/embudos_whatsapp.json` | `embudo.py` |
| `pipeline_status.json` | `run_pipeline.py` |
| `3_Sistema/REPARAR.md`, `diagnostico_estado.json` | `diagnostico.py` |
| `scans/*_veredictos.json`, `hoy_scan.json` | el Scan (solo crea) |
| `*_obsoletas_veredicto.json` | la Weekly Review |
| `*_EPH_Weekly_S<NN>_Cierre.json` | la tarea Cierre weekly |
| `3_Sistema/*_Medico_Parte.md`, `*_limitacion_medico.jsonl` | el Médico |
| `20260929_CoS_Uso_Semanal.csv` | la tarea Uso semanal (solo añade) |
| `drive_files_index.json` | `tablero.py` (índice por nombre de los Drives montados, se rehace cada 12 horas) |

Se pueden escribir desde un chat: los scripts de `scripts/`, documentos nuevos (sistema en `3_Sistema/`, empresa en su `WS_*`, lo que abre Benjamin en `1_Hoy/`), jobs y entregas por sus colas.

## 7. Tareas programadas

### 7.1 Roster

Horas de Madrid. Cinco tareas tienen el cron en UTC y en invierno corren una hora antes que en verano (decisión del 26/11: se quedan así). Las horas de esta tabla son las de invierno. La de la Weekly Review está comprobada con su última huella (viernes 11/12, 16:11). [Seguro]

| Tarea | Cuándo | Modelo | Qué hace |
|---|---|---|---|
| Juez por API (dentro de la pasada) | cada pasada con algo que juzgar; reuniones solo en las completas | Sonnet | Correo, WhatsApp, reuniones. Tope de 80 $ al mes con escalera (Registro 2.3) |
| Scan L-V | L-V 12:53 | Sonnet 5 | Reserva si el juez no tiene crédito. Escribe `hoy_scan.json` |
| Scan fin de semana | apagado desde el 11/12 | n/a | Copia del Scan L-V. Al encenderlo se le copia el texto del L-V |
| Executor | apagado del todo el 28/12/2026 (Benjamin) | n/a | Hacía entregables por jobs y deltas. Ese trabajo se pide ahora en un chat |
| EPH Cierre weekly BB/XG | L-V 21:47; solo trabaja la noche de la weekly | Opus 5.5 | Acta por tema en `*_EPH_Weekly_S<NN>_Cierre.json`. No crea tareas |
| Weekly Review | viernes 16:00 (17:00 en verano) | Opus 5 | Balance, obsoletas, limitaciones de la semana, economía |
| EPH Prep weekly BB/XG | domingo 19:00 (20:00 en verano) | Opus 5 | Hoja S<NN> del tracker por `xlsx_append`. Empieza leyendo `prep_bbxg_feedback.json` |
| EPH Estrategia | martes 08:00 (09:00 en verano) | Opus 5 | Lee `estrategia_estado.json` y actúa según el modo: PREGUNTAR, AMPLIAR, LEER, DESCONOCIDO |
| Contable IBN | sábado 07:00 (08:00 en verano) | Opus 5 | Revisa los libros, exporta acciones `NEX-CONT-*` y `NEX-OPT-*` |
| WM Partner-Outreach | miércoles 06:00 (07:00 en verano) | Sonnet 5 | Borradores a partners DACH por job `draft` (cuenta wm) y log en `00_Global` |
| Uso semanal | jueves 13:40, con Mac | Opus 5.5 | Añade el consumo del plan al CSV antes del reinicio de las 14:00 |
| Auditor | día 1, 08:47, con Mac | Opus 5.5 | Controles de fallos silenciosos, dueño de `limitaciones.jsonl`, control del roster |
| Médico | lunes 02:40, con Mac | Opus 5.5 | Cura lo que se arregla con lógica, cierra por contexto con prueba, escribe su parte y sus lecciones |

Borradas el 02/12: Evening Brief, Galaxia 31 lote de agencias, WM Promotoras, NEX Country Manager. Apagadas y fuera de la tabla 7.2: el Auditor antiguo sin Mac (`trig_01M6roqCp8uoW6FWtarUBZ5s`) y el one-shot de Wenea (`trig_01V5SrjCooCnMFgju9X3G8EP`).

### 7.2 Tabla de latidos (la lee `latidos.py`)

Esta tabla es la fuente de la etapa `latidos`, que escribe `00_Global/latidos.json`. El Médico lee ese JSON en vez de `list_triggers`. Se mide por salida: el fichero huella más reciente contra `periodo_max_h`. Quien cambie una cadencia, un ID o una huella cambia su fila en el mismo paso.
Formato que espera el script: ID entre comillas invertidas en la primera columna; `encendida`, `apagada` o `no medible` en Esperado; un número en `periodo_max_h`; patrones entre comillas invertidas con prefijo `00_Global/`, `3_Sistema/`, `1_Hoy/`, `todo_deltas/`, `jobs/`, `scans/`, `Briefs/`, `deliver_queue/` o `contable_jobs/`. La búsqueda es recursiva, así que una huella movida a `done/` o `applied/` sigue contando.

| ID | Tarea | Real (12/12) | Esperado | periodo_max_h | Huella (patrones) | Nota |
|---|---|---|---|---|---|---|
| `trig_01KCFHUnB8BqSMThP9DX3UWH` | Executor (apagado del todo, 28/12) | apagada | apagada | 60 | `todo_deltas/*_delta_executor.json` | No encender desde un chat |
| `trig_012yWL6TyGBcpoKgP1QGSsAg` | CoS Scan L-V (reserva del juez) | encendida | encendida | 78 | `todo_deltas/*_scan_delta.json` · `00_Global/hoy_scan.json` · `scans/*_scan.json` | El hueco más largo va de viernes a lunes desde que el Scan de fin de semana está apagado |
| `trig_018mkkEApD1pXyK9HYVcTaGJ` | CoS Scan fin de semana | apagada | apagada | n/a | `todo_deltas/*_scan_delta.json` | No tocar |
| `trig_014v1biguFYk4oPvBdd12KTg` | CoS Médico semanal | encendida | encendida | 175 | `3_Sistema/*_Medico_Parte.md` | Lunes 02:40 |
| `trig_01DEKXh5iScgRuDWrSH6XtrL` | CoS Weekly Review | encendida | encendida | 192 | `00_Global/*_obsoletas_veredicto.json` · `todo_deltas/*_delta_obsoletas.json` · `Briefs/*WeeklyReview*` | |
| `trig_01UXeMLRREvdzxaq5ZUazmBg` | CoS Auditor del sistema (con Mac) | encendida | encendida | 840 | `3_Sistema/*_COS_Auditoria_Sistema_v*.md` · `00_Global/*_limitacion_auditor.jsonl` | |
| `trig_01Vr6KVuFP927qPR2DV9aGrR` | CoS Uso semanal | encendida | encendida | 192 | `00_Global/20260929_CoS_Uso_Semanal.csv` | |
| `trig_01HHydLvhuGVFAux8pkR1i9u` | Revisión Semanal Contable (IBN) | encendida | encendida | 192 | `todo_deltas/*_contable_delta.json` · `jobs/*_contable_libros.json` | |
| `trig_0137FzCzNo22dLuT9poxvyWu` | EPH Estrategia, prep del martes | encendida | encendida | 192 | `todo_deltas/*_delta_estrategia.json` · `jobs/*_build_estrategia.json` | |
| `trig_01XmEHyrkK5CSfY12wDq5bf4` | EPH Prep weekly BB/XG con Xavi | encendida | encendida | 192 | `jobs/*_build_prep_xavi.json` · `todo_deltas/*_delta_prep_xavi.json` | |
| `trig_01VgiHXah5Tfmfr5vGVSUpWC` | EPH Cierre weekly BB/XG | encendida | encendida | 240 | `00_Global/*_EPH_Weekly_S*_Cierre.json` | Solo escribe si esa semana hubo weekly con fuentes |
| `trig_01JvvaNcsfhUk6Efh5JMCKwJ` | WM Partner-Outreach DACH | encendida | encendida | 192 | `00_Global/*_WM_Outreach_log.md` · `jobs/*_wm_outreach_*.json` | |

Cómo leer un resultado:
- `vencido` significa «míralo». El script no distingue «no corrió» de «corrió y no produjo nada», y un vencido no pone la etapa en rojo.
- El Cierre weekly sale vencido cada semana sin weekly. El 12/12 lo está: el último cierre es el de la S49, del 30/11.
- Una pasada que termina en menos de 60 segundos es señal débil: registra que el arranque se entregó.

### 7.3 Fuera del CoS

No se tocan y no entran en la tabla: Daily check entries, Monthly trading review, las pasadas de QuantOS y los backtests, los cuestionarios y la revisión semanal de salud, Empleos Málaga, Cita certificado UE, las dos de la Comunidad Eugenio Selles, y Seguros y suministros.

### 7.4 Mantenimiento

- **Semanal (Médico):** lee `latidos.json`. Solo recurre a `list_triggers` si el fichero falta o tiene más de 2 horas.
- **Mensual (Auditor):** compara la tabla 7.2 con `list_triggers`. Una apagada que aparece encendida, o una encendida que no está en 7.2 ni en 7.3, es fallo.
- **Cambiar un prompt:** copia o nota de vuelta atrás en `9_Archivo/00_Global_archiv/AAAAMMDD_Prompt_<tarea>_ANTES.md`. `update_trigger` con `prompt` sustituye el texto entero y conserva encendido o apagado. La respuesta puede superar el límite de tamaño y aun así haberse aplicado: se comprueba.
- Los prompts citan los documentos del sistema por patrón, nunca por versión.

## 8. Scripts, uno por uno

Todo `.py` del primer nivel de `scripts/` tiene que estar nombrado aquí o la etapa `inventario_scripts` sale en rojo. Quien añade un script añade su línea en el mismo cambio. Antes de proponer código nuevo se mira si ya existe.

### 8.1 Etapas de la pasada, en su orden

| Etapa | Script | Qué hace |
|---|---|---|
| (orquestador) | `run_pipeline.py` | El orquestador (sección 1). `config.py` da las rutas, `load_config` y el log |
| `calendar` | `calendar_export.py` | Calendarios → `availability.json` |
| `mail` | `mail_digest.py` | Digest de las tres cuentas; caché en `~/.aicos/mail_cache/`; preguntas sin respuesta solo en completas |
| `cos_correo` | (`~/cos`, `cos/correo.py`) | Archivo de correo de un año |
| `dives` | `deep_dive.py` | Procesa `scripts/jobs/` (sección 5.2). Usa `borrador_mime.py`, `build_deliverable.py`, `borradores_cos.py`, `estrategia_estado.py` |
| `galaxia_leads` | `galaxia_leads.py` | L-V, una vez al día: leads de Galaxia 31 al Excel de seguimiento, solo añade filas |
| `galaxia_llamadas` | `galaxia31_llamadas.py` | L-V: bloques de 15 minutos en el calendario IBN para llamar a leads |
| `entidades` | `entidades_harvest.py` | Entidades por empresa para el filtro S4 → `entidades.json` |
| `mail_triage` | `mail_triage.py` | Juez de correo → borrador (canal 8). Aprende de lo que Benjamin envía |
| `borradores` | `borradores_cos.py` | Cada 2 horas: huella y estado de cada borrador del CoS. Una vez al día retira los intactos cuyo hilo Benjamin ya contestó (29/12/2026; el recuento sale en `pipeline_status.json`, `retirados_hoy`). `caducados()` lo usa `tablero.py` para avisar en Hoy de los borradores con huecos ya pasados |
| `whatsapp_chats` | `whatsapp_probe.py` | Una vez al día: chats nuevos al final de `WhatsApp_Chats.xlsx`, sin marcar |
| `whatsapp` | `whatsapp_triage.py` | Juez de WhatsApp, leads de Galaxia, dictados, aprendizaje (canal 9) |
| `cos_whatsapp` | (`~/cos`, `cos/whatsapp.py`) | Mensajes de la lista blanca a la base; reescribe `whatsapp_conversaciones.md` |
| `galaxia_whatsapp` | `galaxia_whatsapp.py` | Chats con los leads del Excel → `WS_WhyMalaga/galaxia_whatsapp.json` |
| `galaxia_agencias_whatsapp` | `galaxia_agencias_whatsapp.py` | Chats con las agencias de Galaxia 31. Solo lectura |
| `galaxia31_whatsapp_sync` | `galaxia31_whatsapp_sync.py` | Mensajes nuevos → hoja Historial del Excel, solo añade |
| `embudos` | `embudo.py` | Embudo por propiedad WM en dos fases (propietario y venta), uno por entrada de `2_Ajustes/embudos.json`. Excel por propiedad en su carpeta del listing (solo añade filas), chats por teléfono, captura de avisos de Idealista y web, bloques `⏳ 🏡` en IBN con marca `cos_embudo` (Galaxia no los ve). Modo `seco`: solo plan en `WS_WhyMalaga/embudos_estado.json`. Desde el 23/12, con `fuente: crm` lee y escribe el CRM Why Malaga (vía A, `crm_conexion.py`) en lugar del Excel. Corre también en las pasadas ligeras: ahí solo relee una propiedad del CRM si cambia su huella (fechas de cambio) o hay WhatsApp nuevo de un contacto conocido |
| `deliver` | `deliver_queue.py` | Cola de entrega (canal 5). Usa `destino_router.py` y `s4_redaccion.py` |
| `deltas` | (`~/cos`, `cos/nucleo.py`); reserva: `compact_deltas.py` | Aplica deltas y exporta `master_todo.json`. `compact_deltas.py` solo actúa si la base no está en modo registro; usa `scoring.py` |
| `remotos` | `remotos.py` (`ingerir`) | Canal 2 |
| `compactar` | `compactar_todo.py` | Una vez al día: lo cerrado sale a `master_todo_archivo_*.json` |
| `timebox` | `timebox.py` | Por la tarde: hasta tres bloques ⏳ para el día siguiente |
| `limitaciones` | `limitaciones_merge.py` | Canal 17 |
| `inventario_scripts` | `inventario_scripts.py` | Comprueba esta sección |
| `latidos` | `latidos.py` | Comprueba la tabla 7.2 |
| `notas_gemini` | `notas_gemini.py` | Notas de Gemini de las tres cuentas → `5_Reuniones/entrada/`, con la transcripción completa por la API de Drive |
| `reuniones` | `reuniones_transcribe.py` | Whisper local, un audio cada vez, sin bloquear la pasada |
| `reuniones_juez` | `reuniones_juez.py` | Canal 10 |
| `estrategia` | `estrategia_estado.py` | Canal 13 |
| `comentarios` | `comentario_estado.py` | Veredicto sobre cada comentario de Benjamin: ATENDIDO, PENDIENTE o SIN VERIFICAR. No reescribe su texto |
| `obsoletas` | `obsoletas.py` | Una vez al día: candidatas a cerrar para la Weekly y Hoy «🧹» |
| `decisiones` | `decisiones_registro.py` | Respuestas del tracker de estrategia → registro de decisiones EPH, copia literal |
| `clickup_ingress` | `clickup_ingress.py` | Canal 11, entrada y altas. Usa `ws_frontera.py`, `clickup_pendientes.py`, `puente_util.py` |
| `espejo_clickup` | (`~/cos`, `cos/clickup_espejo.py`) | Informe diario de control |
| `limpieza_sombra` | (`~/cos`, `cos/limpieza.py`) | Limpieza D4, activa: mueve lo caducado a `9_Archivo/<AAAA-MM>/limpieza_D4/` y borra lo que lleva más de doce meses en esa carpeta (por el mes de la carpeta; el primero, el 01/01/2028) |
| `pruebas` | (`~/cos/tests`) | Una vez al día. En rojo sale en Hoy |
| `copia_codigo` | (`~/cos`, `cos/copia_rail.py`) | Una vez al día: `scripts/` a `~/cos/rail/scripts` y `3_Sistema/COS_Reglamento.md` y `COS_Arquitectura.md` a `~/cos/rail/sistema`, commit y push |
| `clickup_sync` | `clickup_sync.py` | Canal 11, estados en los dos sentidos. Gana ClickUp |
| `clickup` | `clickup_push.py` | Canal 11, la única escritura en ClickUp |
| `karteileichen` | `clickup_karteileichen.py` | Una vez al día: tarjetas que nadie toca |
| `contable` | `contable_push.py` | Canal 15. Usa `render_cierre.py` |
| `banco` | `bancos_ibn.py` | Una vez al día: movimientos de Santander y Vivid. Avisa 15 días antes de que caduque la autorización |
| `viajes` | `viajes_evidencia.py` | Evidencia citable para justificar viajes |
| `weekly_cierre_tracker` | `weekly_cierre_tracker.py` | Canal 14: el acta al tracker |
| `prep_feedback` | `prep_feedback_extract.py` | Canal 14: el feedback a JSON |
| `tablero` | `tablero.py` | Tablero, índices, autocierre con `regla_cierre.py`, fecha automática, `diagnostico.py`, `master_abiertas.py` |
| `biblioteca_indice` | `biblioteca_indice.py` | Índice del pptx de láminas EPH para usarlo sin abrirlo |
| `exportar` | `remotos.py` (`exportar`) | Foto `TAREAS_ABIERTAS.*`; se reescribe al menos cada 60 minutos |
| `reporte_voz` | `reporte_voz.py` | Reportes de voz; se regeneran al cambiar las tareas o cada 3 horas |
| `lista_offline` | `lista_offline.py` | Cada mañana un xlsx nuevo en `1_Hoy/_offline Tasks/`. No lee lo que Benjamin escriba ahí |

### 8.2 Librerías

| Script | Qué hace |
|---|---|
| `llm.py` | Único punto de llamada a un modelo: pasa a `cos.juez` (`claude -p`, crédito de API). `mail_triage`, `whatsapp_triage` y `reuniones` en `"juez": "api"`; volver con `"scan"` |
| `regla_cierre.py` | Puente a `~/cos/cos/reglas/cierre.py`. Si `~/cos` falta, no cierra nada |
| `ws_frontera.py` | Segunda llave de «solo EPH en ClickUp»: retiene altas que nombran entidades NEX o WM, o cuyo título empieza por un tercero. Falla cerrado |
| `s4_redaccion.py` | Sustituciones aprendidas de `S4_redaccion_neutra.jsonl` antes del filtro. No relaja el filtro |
| `gmail_cuota.py` | Pausa y reintento ante el tope por minuto de Gmail. Toda llamada a Gmail pasa por aquí |
| `borrador_mime.py` | MIME de todo borrador: HTML con la firma de la cuenta, cabeceras de respuesta |
| `estilo_correo.py` | Estilo de Benjamin para el juez de correo y aviso suave de tono automático (nunca bloquea). Lee `2_Ajustes/estilo_correo.json` (21/12/2026) |
| `build_deliverable.py` | Motor del job `build`. Usa `render_docx.py`, `render_pptx_base.py` y `clone_slide.py` |
| `destino_router.py` | Destino determinista de un entregable |
| `puente_util.py` | Utilidades comunes del puente con ClickUp, el triaje y el timebox |
| `clickup_pendientes.py` | Tarjetas sin tarea y altas retenidas; lo usan `sesion_delta.py` y `tablero.py` |
| `scoring.py` | Score determinista de las tareas |
| `master_abiertas.py` | Foto de abiertas para modelos, de menos de 100 KB |
| `diagnostico.py` | `REPARAR.md` con recetas. Único arreglo automático: aparcar en `jobs/_bloqueados` |
| `render_cierre.py` | PDF del cierre mensual de IBN |
| `config.py` | Rutas y configuración comunes |

### 8.3 A mano o desde una sesión

| Script | Qué hace |
|---|---|
| `sesion_delta.py` | Sección 5.1 |
| `historial.py` | `python3 scripts/historial.py <ID>`: ficha de una tarea archivada |
| `autorizar_cuenta.py` | OAuth de una cuenta de Gmail, en la Terminal del Mac |
| `crm_conexion.py` | PRUEBA (23/12/2026): autoriza al Mac en el CRM Why Malaga (Base44, App MCP). Órdenes `sonda`, `autorizar`, `probar`. Lee siempre; escribe solo si quien llama pasa `escribir=True` (crear y editar en Property, Demand, Opportunity, Interaction, CommercialTask, Improvement y `alta_registro`; borrar, nunca). En la Terminal del Mac; no es etapa de la pasada |
| `ee_offer_docx.py` | Ofertas y term sheets de Ephemerall Energy en `.docx` (skill de ofertas). Solo EPH |
| `clickup_vincular.py` | Pone el ID de ClickUp en una tarea. El camino normal es `sesion_delta.py --clickup` |
| `lead_extract.py` | Extractor de leads para búsquedas puntuales |
| `leads_index.py` | Índice histórico de leads de WM. Hoy no es etapa de la pasada [Seguro: no está en `run_pipeline.py`] |
| `purgar_archiv_decisiones.py` | Deja una copia por cambio real en `Decisions/archiv/` |
| `d9_migracion.py` | Migración de carpetas del 11/12. Hecha. No volver a lanzar con `--aplicar` |

### 8.4 Sin uso vivo (no lanzar)

`galaxia31_agencias_lote.py` y `wm_promotoras_outreach.py` (sus tareas programadas se borraron el 02/12), `migrar_energy.py` (traslado de octubre, hecho), `pptx_clone.py` (superado por `render_pptx_base.py`), y los constructores de decks de un día `build_decks_v3.py`, `build_apac_v4.py`, `build_amazon_v4.py`, `build_pitch_v4.py`, `build_pitch_web.py`.

## 9. Fuera de Drive

| Dónde | Qué hay | Quién llega |
|---|---|---|
| `~/cos` | El programa nuevo, en git, con remoto privado `github.com/iberian-nexus/cos` que el Mac sube a diario. Módulos que usa la pasada: `nucleo`, `juez`, `correo`, `whatsapp`, `clickup_espejo`, `limpieza`, `copia_rail`, `rutas`, `reglas/cierre`, `reglas/frontera`, `reglas/caducidad`. Configuración: `config/frontera.json` (nombres exclusivos, la edita Benjamin). Pruebas: `python3 -m unittest discover -s tests`. Copia diaria de `scripts/` en `rail/scripts` [sin verificar en código] | Un chat con Mac, pidiendo acceso a `/Users/benjaminb./cos` |
| `~/.aicos` | `cos.sqlite` (tareas e historial), `correo.sqlite`, `mail_cache/`, `tokens/` (OAuth por cuenta), `clave_credito_api`, `clickup_token`, `enablebanking/`, `venv/`, `models/` (whisper), `whisper/` (candado), sellos de las etapas diarias, `pipeline.log`, `llm_uso.json` | Nadie desde un chat |
| Drive de EPH | Unidad compartida `BU.01_ENERGY`. Raíz y claves en `config.json` → `deliver_map.eph` | La pasada. Un chat, por job `traer` o conectando la carpeta |
| Drive de WM | `Meine Ablage/Benjamin Shared`. `deliver_map.wm` | igual |
| Contabilidad | Unidad compartida `Contabilidad` del Drive de IBN | `contable_push.py`, `bancos_ibn.py` |
| Google Cloud | Proyecto `581254479688`: las API de Calendar y Drive se activan ahí con la cuenta IBN. Cada token pertenece a la cuenta dueña de los datos | Benjamin |

Volver atrás del núcleo: `~/.aicos/venv/bin/python -m cos volver`, en la Terminal, dentro de `~/cos`. La etapa `deltas` vuelve sola a `compact_deltas.py`.

Interruptores en `scripts/config.json`: `mail_triage.juez`, `whatsapp_triage.juez`, `reuniones.juez` (`api` o `scan`), `clickup.espejo` (`activo` o `sombra`), `limpieza` (`activo` o `sombra`), `pipeline` (franja), `jornada` (horario de Benjamin, fuente única de `timebox.py` y `mail_triage.py`), `timebox`, `deliver_map`, `mail_accounts`, `calendar_map`, `whisper`.

## 10. Trampas vigentes

Heredadas del Handoff y del traspaso del 12/12. Solo las que siguen siendo verdad. Las numeradas 15 a 18 vienen de `lessons.md` (reparto del 13/12/2026, Registro sección 9); las 19 a 21, de L91 a L93 (29/12/2026). Al final de la sección están las lecciones nuevas pendientes de revisión.

1. **Shell del puente.** Es una máquina Linux con las carpetas montadas en `$HOME/mnt/`. El reloj va en UTC. `rm` no está permitido: se mueve o se renombra. Desde ahí no se lanza la pasada.
2. **Los cambios en `scripts/` llegan al Mac por la sincronización de Drive.** Tras cambiar un script: `python3 -m py_compile`, esperar la siguiente pasada completa, mirar `pipeline_status.json`.
3. **`config.json` se relee justo antes de reescribirlo.** Una copia en caché ya borró dos bloques enteros una vez.
4. **launchd no tiene el PATH de la Terminal.** Todo binario externo va por ruta absoluta o en `config.json`. Las dependencias viven en `~/.aicos/venv`.
5. **Reescribir un fichero sin perder su ID de Drive:** fichero temporal en la misma carpeta y `os.replace`.
6. **`date_updated_gt` de ClickUp se comporta como «mayor o igual».** Se suma 1 ms a la marca de agua.
7. **Tarjetas de ClickUp.** Un `add` cuya tarjeta ya existe crea una segunda: en ese caso, `sesion_delta.py --clickup <id> nueva`. En INBOX ACCIONES, «discard», «archived» y «Closed» son cerradas; «stand by» significa en espera.
8. **Borradores.** Gmail enseña uno por hilo. Los creados con el conector no están registrados y el raíl no los toca. Un borrador en texto plano se nota: siempre HTML.
9. **Huecos de agenda** solo desde `availability.json`, en la hora del contacto si no está en la de Madrid.
10. **`git` en `~/cos` desde un chat** deja ficheros `.lock` que se renombran a `stale-*`. `git push` da 403: sube el Mac.
11. **`REPARAR.md` va una pasada por detrás.**
12. **El usuario del Mac es `benjaminb.`**, con punto final.
13. **Fuentes en PDF:** LibreOffice sustituye en silencio. Si el diseño importa, se comprueba el PDF.
14. **Una sesión no diagnostica el fallo de otra desde sus propias capacidades:** primero lee el prompt de la tarea que falla.
15. **Los punteros de Drive no son ficheros.** Un `.gdoc`, `.gslides` o `.gsheet` es un JSON con un `doc_id`. Moverlo no cambia el propietario: un entregable de EPH o WM que sigue siendo de la cuenta de IBN es una fuga de aislamiento que no se ve. `deliver_queue.py` los rechaza, también renombrados (regla D2), y las subidas llevan `disableConversionToGoogleType: true`. (L8)
16. **Un permiso del sistema operativo concedido desde la Terminal no vale para launchd.** Las pasadas programadas tienen a launchd como proceso responsable y no ven el permiso (Calendario, TCC). Un cambio que depende de un permiso se prueba en una pasada programada, no con `launchctl kickstart` desde la Terminal. (L21)
17. **whisper.cpp.** Nunca `-l auto`: fija el idioma con los 30 primeros segundos y alucina el resto. El idioma sale del nombre del fichero (`_ES`, `[es]`). Con `-mc 0` (sin arrastre de contexto), `-et` y `-lpt` altos y búsqueda en haz. Un detector manda a `error/` lo que repita más del 30 % de líneas. Whisper no cambia de idioma dentro de un fichero: en una reunión con varios idiomas se marca el dominante. Comprobado el 13/12/2026 en `reuniones_transcribe.py`: el detector `_repeticion` y el freno `-mc 0` están. Los valores de `-et` y `-lpt` no los releí. [Probable] (L57)
18. **El correo de Gemini es el resumen.** La transcripción completa está en el Google Doc que enlaza ese correo. `notas_gemini.py` la exporta por la API de Drive con un token de solo lectura por cuenta (`drive_<cuenta>.json`). Activar la API se hace con la cuenta dueña del proyecto de Google Cloud (IBN) y autorizar el token con la cuenta dueña de los datos (EPH). Si no puede, usa el resumen y lo avisa con 🔧. (L65)
19. **Un borrador con huecos de agenda caduca con el último hueco.** Desde el 29/12/2026 `borradores_cos.caducados()` lee las fechas con hora de cada borrador abierto y Hoy las enseña en «⌛ Borradores con fechas ya pasadas». Solo avisa: el borrador no se toca. No ve los huecos sin hora («el jueves por la mañana»). (L91)
20. **Quien cambia cómo se lee un correo, lo cambia en todas partes.** Antes de tocar una lectura de Gmail (HTML, citas, borradores, recortes): grep de `threads().get` y `messages().get` en `scripts/`, y cada lector se corrige o se descarta por escrito en la misma cura. Un borrador nunca prueba que algo se dijo. (L92)
21. **Las huellas de valor se comparan por tipo.** Números como números, con tolerancia; texto como texto. `contable_push.py` lo hace desde el 28/12/2026. Quien reemite un job rechazado lee antes el valor actual y archiva el rechazado que sustituye. (L93)

### Lecciones pendientes de revisión

- 29/12/2026 (chat de borradores) · **Una marca de «ya hecho» por grupo no puede guardar solo el último elemento.** `mail_triage` guardaba un único mensaje por hilo; con dos mensajes recientes se pisaban y el juez los repetía en cada pasada (unas 2.650 de 2.918 llamadas de correo en diciembre). La señal estaba a la vista: muchas más llamadas que correos. Quien mida el gasto del juez compara llamadas con correos distintos, no solo el importe.

Aquí escriben el Médico y el Auditor sus lecciones nuevas, siempre al final de esta sección, justo encima de «## 11. Cambios», con el número siguiente a la última y la marca «pendiente de revisar por Benjamin». Cuando Benjamin revisa una, la pasa a la lista numerada de arriba, a la guía de entregables o al Reglamento, o la descarta. Quien añade una lección actualiza la línea siguiente.

Última lección numerada: L95

Ninguna pendiente. L91, L92 y L93 las revisó Benjamin el 29/12/2026: son las trampas 19 a 21.

#### L94 — La tabla de latidos mide huellas, no el interruptor
**Fecha:** 01/01/2027 · **Coste:** WM Partner-Outreach lleva apagada desde el 24/12/2026 12:19 UTC (`enabled: false` en list_triggers) sin nota en el nombre, en el Registro ni en la Arquitectura, que la sigue dando como encendida en 7.1 y 7.2. El miércoles 30/12 no salieron borradores a partners DACH. `latidos.json` la marca `vencido` desde el 31/12, la etapa sigue en verde y el Médico, semanal, no la verá hasta el lunes 04/01.
`latidos.py` compara la última huella con `periodo_max_h`, no lee `enabled`. Una tarea semanal apagada pasa 8 días como «ok» y después queda «vencido», que no pone nada en rojo. Es L74 otra vez, ahora dentro de la herramienta que nació para cerrarlo: el control existe y mira otra cosa.
**Lección:** un control de roster compara también el interruptor (`enabled`) con el «Esperado» de la tabla, y un apagado sin línea en la tabla o en el Registro sale en rojo la misma pasada. Quien apaga una tarea cambia su fila de 7.2 en el mismo paso.
*(Auditor 01/01/2027, pendiente de revisar por Benjamin; informe 20270101_COS_Auditoria_Sistema_v1.md)*

#### L95 — Un detector de «atendido» que descarta el delta que transporta la orden marca pendiente todo lo aplicado en el acto
**Fecha:** 01/01/2027 · **Coste:** el 01/01/2027 hay 30 tareas abiertas con `comentario_estado` «PENDIENTE: no consta trabajo sobre esta tarea» y las 30 cambiaron siguiente_accion, deadline o estado en el mismo delta que trajo el comentario (ejemplo: NEX-20261104-S1, delta 20261223_173748_delta_sesion.json, deadline 11/01 aplicado). El Tablero lo pinta al lado de cada comentario.
`comentario_estado.py` (L37, septiembre) solo cuenta deltas posteriores al comentario, para que el transporte no se certifique solo. Tenía sentido cuando el comentario llegaba por Entrada_CoS y el trabajo venía después. Desde D8 la voz y el chat escriben orden y cambio juntos en `sesion_delta.py` o `remotos`, y la regla convierte cada orden cumplida en una falsa alarma.
**Lección:** cuando cambia el canal de entrada, se revisan los detectores que lo leen, no solo el canal (L90). Un cambio sustantivo en el mismo delta que el comentario cuenta como atendido; lo que no cuenta es un delta que solo copia el comentario.
*(Auditor 01/01/2027, pendiente de revisar por Benjamin; informe 20270101_COS_Auditoria_Sistema_v1.md)*

## 11. Cambios

Quien añade o cambia un canal, un job, un script o una tarea programada cambia su fila aquí en el mismo paso, o deja una línea debajo. El Médico solo añade líneas.

- 12/12/2026 · Primer borrador. Sustituye, cuando se haga el relevo, al Inventario v7 (canales, capacidades, fichas, tabla de latidos) y al Handoff v12 (cableado y trampas). Diferencias con el Inventario: fuera lo retirado en D8 y las tareas borradas el 02/12; rutas de D9; periodo del Scan L-V a 78 h porque el Scan de fin de semana está apagado; horas de invierno en el roster.
- 12/12/2026 · v1. Revisada por Benjamin. `latidos.py`, `inventario_scripts.py` y `diagnostico.py` leen ya este fichero (copias `*_261212_ANTES_arquitectura.py`). Borrador v0 en `9_Archivo/2026-12/20261212_COS_Arquitectura_v0_borrador.md`.
- 12/12/2026 · Sesión de código. Fase 4 del núcleo: un solo escritor de `master_todo.json` (`nucleo.guardar`, commit `f73abf7` en `~/cos`; pasada de las 23:27 en verde con `legado_campos` 0). Borrado a los doce meses en `limpieza.py` y copia a git de Reglamento y Arquitectura. Punteros de los prompts aquí y prompt base del Reglamento en los diez prompts encendidos. Inventario v7 y Handoff v12 archivados. Detalle y vuelta atrás: Registro, sección 6. Versión anterior: `9_Archivo/2026-12/20261212_COS_Arquitectura_v1_antes_sesion_codigo.md`.
- 12/12/2026 · Lecciones (decisión de Benjamin, por escrito en el chat): cuando se reparta y archive `lessons.md`, el Médico y el Auditor escriben sus lecciones nuevas al final de la sección 10 de este documento, marcadas como pendientes de revisión. Hasta ese día siguen en `lessons.md`.
- 13/12/2026 · Lecciones repartidas y `lessons.md` archivado en `9_Archivo/2026-12/20261213_COS_lessons_archivado.md`. Sección 10: trampas 15 a 18 (desde L8, L21, L57 y L65) y subapartado de lecciones pendientes de revisión, con L91 y L92. El Médico (PASO 7b) y el Auditor escriben ahí. Reparto completo: Registro, sección 9. Versión anterior: `9_Archivo/2026-12/20261213_COS_Arquitectura_antes_lecciones.md`.
- 15/12/2026 · Borradores a todos (Benjamin, chat). `borrador_mime.responder_a_todos` lo usan el job `draft` (`deep_dive.py`) y el triaje (`mail_triage.py`); el triaje ya no pone «Va solo a X». El job `draft` contesta al último mensaje que no es borrador (antes el In-Reply-To podía apuntar a un borrador). Detalle: Registro, 9.8.
- 16/12/2026 · Etapa `embudos` (`embudo.py`) tras `galaxia31_whatsapp_sync`: embudo por propiedad en dos fases, sin tocar Galaxia 31. Empieza en modo seco. Configuración `2_Ajustes/embudos.json`. Detalle y vuelta atrás: Registro, entrada del 16/12 «Motor de embudos por propiedad». Versión anterior: `9_Archivo/2026-12/20261216_COS_Arquitectura_ANTES_embudo.md`.
- 21/12/2026 · Estilo de correo (Benjamin, chat): `estilo_correo.py` y `2_Ajustes/estilo_correo.json` nuevos; cambian `mail_triage.py`, `deep_dive.py`, `BASE_JUEZ` y el prompt de WM Partner-Outreach. Detalle y vuelta atrás: Registro, «21/12/2026 · Estilo de correo».
- 22/12/2026 · Ruta de Contabilidad IBN (Benjamin, chat): `contable_push.py` y `bancos_ibn.py` aceptan «Geteilte Ablagen», «Unidades compartidas» o «Shared drives» como carpeta de unidades compartidas. Detalle y vuelta atrás: Registro, «Ruta de la unidad Contabilidad de IBN».
- 22/12/2026 · `5_Reuniones/entrada/Transcribir_ahora.command` (lanzador a mano de la etapa `reuniones`) y cerrojo en `reuniones_transcribe.run()`; whisper con `-t`. Detalle: Registro, «22/12/2026 · Transcripción de reuniones a mano».
- 23/12/2026 · Job `crm` en `deep_dive.py`: los chats leen y escriben en el CRM Why Malaga a través del Mac (vía A). Copia previa `9_Archivo/scripts__archiv/20261223_deep_dive_ANTES_crm.py`. Detalle: Registro, 23/12.
- 23/12/2026 · Motor de embudos v2: las propiedades con `fuente: crm` salen del CRM Why Malaga (propiedad, oportunidades, demandas e interacciones) y la captura y el WhatsApp escriben allí. Copia previa `9_Archivo/scripts__archiv/20261223_embudo_ANTES_crm_v2.py`. Detalle: Registro, 23/12.
- 23/12/2026 · `embudos` entra en `ETAPAS_LIGERAS` (lead nuevo con WhatsApp y bloque en unos 10 minutos). En la ligera se compara una huella barata del CRM antes de releer. Copias previas `9_Archivo/scripts__archiv/20261223_run_pipeline_ANTES_embudos_ligera.py` y `20261223_embudo_ANTES_ligera.py`. Detalle: Registro, 23/12.
- 26/12/2026 · `embudo.py`: tras escribir interacciones en el CRM, adelanta `last_interaction_date` en la propiedad, la oportunidad y la demanda enlazadas (nunca la retrasa), para que no salten las alarmas del CRM de «sin primer contacto» o «sin interacción». Alessandri (P-039) pasa a `fuente: crm`. Copia previa `9_Archivo/scripts__archiv/20261226_embudo_ANTES_ultima_interaccion.py`. Detalle: Registro, 25 y 26/12.
- 28/12/2026 · Etapa `embudo_citas` (`scripts/embudo_citas.py`) tras `embudos`: las citas con día y hora exactos pactadas por WhatsApp en las propiedades del motor (clientes y propietarios) van como bloque ocupado a IBN (`cos_cita=1`, `cos_cita_lead=<clave>:<contacto>`). Reutiliza `galaxia31_citas.py` sin tocarlo; estado en `WS_WhyMalaga/embudo_citas_estado.json`. Copia previa `9_Archivo/scripts__archiv/20261228_run_pipeline_ANTES_embudo_citas.py`. Detalle: Registro, 28/12.
- 28/12/2026 · `scripts/idioma_wa.py` (nuevo, lo usan `embudo.py` y `galaxia31_llamadas.py`): el WhatsApp sugerido va en el idioma de su chat (español, inglés o alemán; sin chat, el campo de idioma del CRM; si no, español). Los dos motores aceptan textos que empiezan por Hi/Hallo además de Hola. Detalle: Registro, 28/12.
- 28/12/2026 · Executor apagado del todo (Benjamin). Cambian `sesion_delta.py` y `tablero.py` (qué pasa con `EJECUTAR:` y con un OK en Hoy), el prompt del Scan L-V y las secciones 3, 5 y 7 de este documento. `contable_push.py` compara los números como números en `valor_esperado_actual` (L93). Detalle y vuelta atrás: Registro, «28/12/2026 · Executor apagado y cierre del rediseño». Versión anterior: `9_Archivo/2026-12/20261228_COS_Arquitectura_ANTES_executor.md`.
- 29/12/2026 · L91 a L93 revisadas por Benjamin: trampas 19 a 21. Sección «⌛» nueva en Hoy (`borradores_cos.py`, `tablero.py`). Detalle y vuelta atrás: Registro, 29/12/2026. Versión anterior: `9_Archivo/2026-12/20261229_COS_Arquitectura_ANTES_lecciones.md`.
- 29/12/2026 · `mail_triage.py`: un juicio por mensaje nuevo (fin de las repeticiones), el juez decide a quién le toca, los borradores borrados quedan descartados y el aprendizaje sobrevive a un nuevo juicio del hilo. `mail_triage_estado.json` gana `vistos`, `previos` y `descartado`; `correo_aprendizaje.jsonl` gana los tipos `medida` y `descartado`. Detalle y vuelta atrás: Registro, «29/12/2026 · Borradores de correo». Versión anterior: `9_Archivo/2026-12/20261229_COS_Arquitectura_ANTES_a_quien_toca.md`.
