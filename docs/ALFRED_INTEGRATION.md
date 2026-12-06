# Integración con ALFRED V6

El cliente de escritorio integrado está en https://github.com/sebastiannn1110-dotcom/alfred.

Voice Studio sirve la API en `http://127.0.0.1:8765/api/v1`. El proceso principal de Electron lee el token de `%LOCALAPPDATA%\AlfredVoiceStudio\data\access-token.txt`; iniciar Studio con ese mismo directorio de datos según el README.

Las solicitudes de voz usan `client/alfred-main-adapter.ts`. El cliente de navegador reutilizable está en `client/alfred-voice-client.ts`. Los directorios `client/alfred-v*-overlay` y sus parches documentan versiones históricas; no son aplicaciones independientes y no se compilan como parte del frontend web.

El chat local y ASR se implementan en `server/local_chat.py` y `server/local_asr.py`. Requieren sus runtimes locales, descritos en el README. La salida de voz usa un trabajo TTS y el reproductor de Electron; su disponibilidad depende de la voz y del motor instalados.
