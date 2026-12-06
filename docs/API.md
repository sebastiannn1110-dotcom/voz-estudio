# API v1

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

Límites: 5000 caracteres, diez trabajos pendientes, un trabajador, timeout 120 s, presupuesto local de datos2 GiB por comprobación previa. El límite de almacenamiento no reserva anticipadamente los bytes de un trabajo: no es una cuota estricta transaccional. No hay endpoint de streaming de inferencia en esta entrega.
