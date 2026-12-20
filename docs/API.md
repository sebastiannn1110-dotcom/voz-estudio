# API v1

## Preparación y revisiones locales de voz

Studio y el proveedor de ALFRED usan la misma preparación en el servidor. El cliente conserva el original y lo envía en `text`. `POST /api/v1/speech/preview` recibe `text`, `voice_id` y `settings`. Devuelve el original, `spoken_text`, transformaciones, correspondencias, ambigüedades, señales de prosodia y segmentos. Los índices cuentan puntos de código Unicode. La vista previa no reserva inferencia. Una ambigüedad pendiente impide crear el trabajo. `settings.language` selecciona el idioma del motor y `settings.locale` la región de lectura.

Los trabajos se crean mediante `POST /api/v1/jobs`. El `request_id` permite seguir la solicitud hasta su `id` de trabajo, voz, plan y `result.audio_sha256`. En el chat de ALFRED el mismo identificador acompaña al turno y a la petición de audio. El epoch lo gestiona el reproductor. Una revisión directa de Studio carece de turno de chat.

Para una corrección local, `POST /api/v1/jobs/{id}/revisions` admite `request_id`, `segment_id` (desde cero) y `reading_overrides`. Cada selección incluye `start`, `end` exclusivo, `original` y `replacement`, sobre el original completo del trabajo padre. La aplicación ofrece esta acción cuando `can_revise_segments` es verdadero. Se requiere una versión compatible con al menos dos segmentos de un archivo completo y fragmentos verificables. La corrección debe conservar todas las demás divisiones y lecturas. El servidor comprueba de nuevo la voz y la evidencia al crear y ejecutar la revisión.

La respuesta 202 contiene un trabajo nuevo con `revision.parent_job_id`, `revision.segment_id` y `revision.reused_segments`. Se cuentan la nueva ejecución y las llamadas internas adicionales de Piper. Los fragmentos reutilizados conservan sus muestras, incluidos los silencios. El resultado identifica por separado los segmentos generados y los reutilizados. Las versiones antiguas o de caché que carecen del inventario requerido admiten reproducción del WAV disponible. La entrega y la revocación siguen las rutas autenticadas del trabajo.

## Contrato histórico de la primera versión

La tabla y los límites de esta sección describen la primera versión. La instalación actual admite las entregas y revisiones descritas arriba. Los parámetros vigentes se consultan en `/api/v1/engines`, `/api/v1/budget` y la preparación autenticada.

Base local: `http://127.0.0.1:8765/api/v1`. Todas las rutas requieren `Authorization: Bearer <token-local>` o sesión HttpOnly, salvo creación de sesión. `/health` es público y solo informa proceso vivo. `/api/v1/openapi.json` devuelve el contrato OpenAPI autenticado. Esta versión usa JSON con validación explícita; sus esquemas OpenAPI de cuerpos aún son limitados.

| Método y ruta | Entrada / resultado |
|---|---|
| POST `/auth/session` | `{token}`; cookie de ocho horas, HttpOnly, SameSite Strict |
| DELETE `/auth/session` | Cierra la sesión actual |
| GET `/health` | Estado por motor: proceso, modelo cargado, generación comprobada; estado de cola y RAM |
| GET `/engines` | Capacidades reales de la implementación; Qwen ausente y ElevenLabs deshabilitado |
| GET `/voices` / `/voices/{id}` | Metadatos sin rutas de muestras ni transcripción privada |
| PATCH `/voices/{id}` | `name`, `tags`, `favorite`, `archived`, `is_default` |
| POST `/samples` | Multipart `file`; WAV/FLAC/Ogg, 3–60 s, <=20 MB; análisis y advertencias |
| GET `/samples/{id}/audio` | Muestra procesada privada |
| DELETE `/samples/{id}` | Elimina muestra sin voz activa asociada |
| POST `/voices` | `name`, `engine_id:qwen`, `sample_id`, `transcript`, `consent:{basis:self|authorized,scope,confirmed:true}` |
| POST `/voices/{id}/revoke` | Revoca, cancela pendientes y elimina originales/derivados locales |
| DELETE `/voices/{id}` | Revoca y elimina registro; presets se archivan |
| POST `/jobs` | `text`, `voice_id`, `settings:{language:es,profile:studio|conversation,speed}`, `request_id`, `project_id?` |
| GET `/jobs` / `/jobs/{id}` | Historial y estados: queued/running/completed/failed/cancelled |
| POST `/jobs/{id}/cancel` | Cancela cola/inferencia; no acredita por sí sola detener altavoces |
| POST `/jobs/cancel-request` | `{request_id}`; cancela incluso una creación tardía |
| GET `/jobs/{id}/audio` | WAV terminado, privado, `X-Audio-Delivery: completed-file`; 410 si falta |
| DELETE `/jobs/{id}` | Cancela y elimina registro/audio |
| GET/POST `/projects`, DELETE `/projects/{id}` | Lista/crea/elimina asociación; eliminar proyecto conserva audio |
| GET/PATCH `/settings` | `retention_days`: entero1–3650 |
| POST `/retention/run` | Elimina trabajos vencidos y muestras huérfanas vencidas |
| GET `/events` | Últimos100 eventos persistentes; polling, no streaming de inferencia |
| GET `/metrics` | Informe guardado de evaluación; no estadísticas acumuladas de uso |
| GET/POST `/playback-events` | Telemetría declarada del estudio; nunca prueba ALFRED ni escucha física |

Errores: `{error:{code,message},message}`. 401 acceso; 403 Host/Origin; 409 conflicto/capacidad; 410 archivo ausente; 413 tamaño; 422 entrada; 429 cola o intentos de sesión; 507 almacenamiento. Una excepción de inferencia produce trabajo `failed` con error tipado. Se muestran estados indeterminados, no porcentajes inventados.

`request_id` deduplica bajo bloqueo SQLite de este proceso. Reutilizarlo con texto/voz/ajustes diferentes devuelve 409. Un mismo resultado no vuelve a generar audio ni añade otra fila. El servidor es de un solo proceso y usuario; no arrancar varios workers Uvicorn sobre la misma carpeta.

### Lectura del estudio independiente

El editor envía `settings.interpret_quoted_emotions` a `POST /api/v1/speech/preview` y `POST /api/v1/jobs`. Está activado de partida en el editor. El plan diferencia texto original, texto hablado, transformaciones y oraciones. Cada oración incluye los intervalos en ambos textos y los campos `requested_style` y `effective_style`. Los clientes anteriores conservan su protocolo de lectura.

En `El hombre encontró un tesoro "emoción".` el texto hablado es «El hombre encontró un tesoro.» y el estilo solicitado es entusiasmo. Una etiqueta después del punto tiene el mismo alcance. La frase siguiente vuelve a neutro. Las palabras desconocidas entre comillas se conservan. Para leer el nombre de una emoción al final de una frase, desactiva la opción o escribe `Aprendimos la palabra \"alegría\".` en el editor.

La vista previa indica cuándo la voz carece de una interpretación disponible. El valor predeterminado de `emotion_fallback` es `reject`. Una elección expresa de `neutral` permite generar con esa misma voz para esa solicitud. El consentimiento no se guarda en la configuración compartida. El modo de números, el idioma regional y las entradas opcionales del diccionario pueden revisarse antes de generar.

Límites: 5000 caracteres, diez trabajos pendientes, un trabajador, timeout 120 s, presupuesto local de datos2 GiB por comprobación previa. El límite de almacenamiento no reserva anticipadamente los bytes de un trabajo: no es una cuota estricta transaccional. No hay endpoint de streaming de inferencia en esta entrega.
