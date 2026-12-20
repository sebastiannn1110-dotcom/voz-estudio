# VOZ IA ESTUDIO

Estudio local para Windows con interfaz web, API FastAPI, texto a voz Piper y adaptadores de clonación Qwen3-TTS. Incluye la API de conversación local y transcripción usada por [ALFRED V6](https://github.com/sebastiannn1110-dotcom/alfred).

## Instalación básica

Requisitos: Python 3.12, Node.js 22.12 o posterior y npm. Desde PowerShell en este directorio:

```powershell
.\INSTALL.ps1
```

El instalador crea `.venv`, instala las dependencias, descarga la voz Piper fijada en `models.lock.json` y compila la interfaz. Necesita acceso a Internet. Los pesos y las dependencias no están incluidos en Git.

Para iniciar con el directorio de datos que utiliza ALFRED:

```powershell
$env:AVS_DATA_DIR = Join-Path $env:LOCALAPPDATA 'AlfredVoiceStudio\data'
$env:AVS_ITERATION = 'V3'
.\START.ps1
```

Abrir `http://127.0.0.1:8765`. El token se crea en el primer arranque; abrir `%LOCALAPPDATA%\AlfredVoiceStudio\data\access-token.txt` y copiarlo en **Token local**. No publicar ese archivo. Solo debe ejecutarse una instancia del servidor sobre el mismo directorio de datos.

Las variables exportadas prevalecen sobre `.env`. Si se utiliza `INICIAR.cmd` directamente, configurar antes el directorio de datos y `AVS_ITERATION` en el entorno o en un `.env` local con rutas absolutas. El README describe la configuración compartida; sin ella, el servidor usa `data/` dentro del repositorio.

## Generar y comparar

En Windows x64 con Python 3.12, el instalador prepara Praat-Parselmouth 0.4.7 en `.engines/praat-local`. Para agregar los efectos a una instalación existente, ejecuta en la raíz del proyecto el siguiente comando y recompila la interfaz.

```powershell
.\.venv\Scripts\python.exe -m pip install --target .engines/praat-local --no-deps --only-binary=:all: --require-hashes -r docs/requirements-praat.txt
Push-Location frontend
npm run build
Pop-Location
```

- Abre `VOZ_IA_ESTUDIO.cmd` y elige una voz. El editor guarda los borradores en el perfil del navegador. Conserva los datos del sitio para recuperarlos.
- Escribe `¡Lo logramos! "alegría:80"`. El banco de referencias permite registrar una interpretación de la misma persona para ese estilo e intensidad. Si falta una referencia, **Generar con efectos locales** aplica cambios acústicos por oración con Piper o Qwen GGUF. La voz seleccionada se conserva. El resultado requiere escucha.
- Abre `ESCUCHAR_VOZ_IA.cmd` para comparar el original de un clon con ocho efectos en clips de hasta 45 segundos. Las valoraciones se guardan localmente.
- En la iteración V3, **Autorizar más intentos** permite confirmar hasta 554 intentos adicionales de síntesis y reconocimiento sobre los 200 iniciales. Se conserva el historial. Instalar o actualizar el código no concede intentos.

## Componentes opcionales

La instalación básica habilita Piper. La clonación, el chat y el ASR necesitan sus propios runtimes y modelos; no los instala `INSTALL.ps1` ni los descarga el arranque. Se conserva el código de los adaptadores y esta estructura esperada:

| Función | Componentes locales esperados |
| --- | --- |
| Qwen CPP CPU | `.engines/qwentts-cpp-cpu/libqwen.dll`, bibliotecas dependientes y `models/qwentts-cpp/` con `qwen-talker-0.6b-base-Q4_K_M.gguf` y `qwen-tokenizer-12hz-Q8_0.gguf` |
| Qwen Python | `.engines/qwen/Scripts/python.exe` y `models/Qwen3-TTS-12Hz-0.6B-Base/`; admite `QWEN_PYTHON` y `QWEN_MODEL_PATH` |
| Chat local | `.tools/ollama-v5/ollama.exe` y `models/ollama-v5/` con el modelo `qwen3:1.7b`; el proceso propio usa `127.0.0.1:11435` |
| ASR local | `.engines/asr/Scripts/python.exe` y `models/faster-whisper-small/` |

El adaptador CPP requiere ABI 6 y la revisión `2edb35f87b709a070b2d5379f77e5c52a1daa585` de qwentts.cpp. Consultar `server/engines/qwen_cpp.py`, las versiones de dependencias en `docs/*requirements.lock.txt` y los avisos en `docs/licenses/`. La instalación nativa completa todavía requiere preparar esos componentes por separado; este repositorio no es un instalador autónomo de clonación.

Para clonar una voz, registrar una referencia original propia o autorizada desde la interfaz. No usar una salida sintética como sustituto de la grabación original. La referencia y las características de la voz permanecen en los datos locales.

Para preparar las bibliotecas opcionales de Q4 compacto, consulta `scripts/compilar_qwen_compacto.py` y `scripts/compilar_qwen_filas.py`. Requieren las fuentes, herramientas y artefactos nativos indicados en esos scripts. El servidor verifica las bibliotecas y la elegibilidad de cada plan antes de seleccionar el perfil compacto.

## Desarrollo y pruebas

```powershell
Push-Location frontend
npm run build
Pop-Location
.\.venv\Scripts\python.exe -B scripts/regresion_expresion.py
```

Las pruebas usan datos desechables y simulaciones. No ejecutar pruebas de proveedores reales para validar esta publicación. La API está descrita en [docs/API.md](docs/API.md); `client/` conserva los adaptadores y parches de integración históricos. El ALFRED integrado se publica en su repositorio separado, no necesita reaplicar esos parches.

## Datos, límites y licencias

Esta es una publicación de código con historial nuevo. Excluye audios, referencias, tokens, bases de datos, evidencias privadas, paquetes compilados, modelos y entornos instalados. Conserva los límites de intentos del código; usar el mismo directorio de datos preserva su registro de consumo. No se reinician los presupuestos de la instalación existente al publicar.

Los documentos de licencias V2/V3 describen revisiones históricas; sus referencias a evidencias o paquetes locales no implican que esos archivos se distribuyan aquí. Consultar también [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) y las fichas de modelos. La calidad de clonación y el recorrido físico por micrófono no se consideran certificados por esta publicación.
