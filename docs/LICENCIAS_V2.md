# Inventario y límites observados en V2

Esta revisión distingue propiedad del código local, bibliotecas, binarios nativos, pesos, recursos de texto y voces. El inventario no concede derechos sobre una identidad vocal ni declara que todos los componentes puedan redistribuirse bajo una sola licencia.

`evidence/v2/license-inventory.json` registra 150 distribuciones Python en tres entornos aislados, con versión, declaraciones de licencia, archivos y hashes. También contrasta las 72 entradas del lock frontend con las 27 instaladas; las variantes opcionales de otras plataformas se distinguen de las instaladas. Todas las distribuciones instaladas tienen alguna declaración o archivo de licencia. Eso no demuestra cobertura individual de todas sus bibliotecas nativas. `THIRD_PARTY_NOTICES.txt` conserva los avisos completos de React, React DOM y Scheduler incorporados en el frontend compilado.

| Capa | Fuente / declaración observada | Límite |
|---|---|---|
| Código local de API, UI y adaptadores | Árbol Git del proyecto; contribuciones en esta instalación | No se atribuye propiedad sobre código/modelos ajenos. No se añade una licencia global que sustituya la de terceros. |
| Piper 1.9.0 | GPL-3.0-or-later en metadatos y COPYING instalado; [fuente oficial](https://github.com/OHF-Voice/piper1-gpl) | Incluye fonemización eSpeak NG. Los modelos de voz tienen fichas y procedencias propias. |
| ONNX Runtime | Metadatos MIT y avisos incluidos, registrados por hash | Ejecución CPU; configuración de hilos documentada por [ONNX Runtime](https://onnxruntime.ai/docs/performance/tune-performance/threading.html). |
| Qwen3-TTS 0.1.1, código | Apache-2.0, metadatos instalados y [licencia oficial](https://github.com/QwenLM/Qwen3-TTS/blob/main/LICENSE) | Instalado en `.engines/qwen`; importación CPU comprobada, sin inferencia. |
| Qwen Base 0.6B, pesos | Apache-2.0 declarado por [ficha oficial](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base); revisión 5d83992436eae1d760afd27aff78a71d676296fc | Pesos descargados y hashes registrados; no se redistribuyen en el ZIP. |
| Qwen tokenizer 12Hz | Apache-2.0 declarado por [ficha oficial](https://huggingface.co/Qwen/Qwen3-TTS-Tokenizer-12Hz); recursos de la revisión fijada | Separado del código y de los pesos del generador; no demuestra derechos sobre una muestra humana. |
| faster-whisper / CTranslate2 | MIT declarada en distribuciones instaladas; versiones y fuentes en inventario | Modelo tiny convertido separado de las bibliotecas; limitado a análisis auxiliar. |
| Whisper tiny convertido | [Repositorio SYSTRAN](https://huggingface.co/Systran/faster-whisper-tiny), revisión d90ca5fe260221311c53c58e660288d3deb8d356 | Archivos y hashes en evidencia ASR; no se incluye el modelo en el ZIP. |
| PyAV 19.0.2, código Python | BSD-3-Clause; [licencia oficial](https://github.com/PyAV-Org/PyAV/blob/master/LICENSE.txt) y archivo instalado | No se traslada esta licencia automáticamente a FFmpeg ni a sus codecs. |
| FFmpeg cargado por PyAV | Las siete DLL consultadas devuelven **LGPL version 3 or later** mediante sus funciones `*_license()` | `ffmpeg-native-licenses.json` conserva configuración, versiones y hashes. La distribución incluye además x264/x265 y bibliotecas auxiliares: su mapeo individual de obligaciones sigue pendiente. No se afirma una licencia uniforme para toda la rueda. |
| NumPy, Torch, SoundFile y otras dependencias | Metadatos, COPYING/LICENSE/NOTICE registrados por entorno | Los avisos incluyen bibliotecas nativas; la revisión de redistribución de cada binario no está cerrada. |

## Voces instaladas

Las diez voces tienen ONNX/configuración fijados a `rhasspy/piper-voices` revisión `9642c3d66c983be64ac78d7c95eaa30aee17f638` y una vista previa sintetizada. `models.catalog.json` y `docs/model-cards/` conservan hashes y fichas específicas. No son diez clones personales ni diez voces con calidad humana aceptada.

| Voz | Declaración de la ficha y procedencia | Limitación registrada |
|---|---|---|
| Ald, es_MX | Dataset Unlicense; base rdh CC0 | La [revisión oficial de Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) señala que el permiso del hablante original no queda confirmado. Se conserva como preset histórico; no se presenta como voz con autorización personal comprobada ni como voz comercial aprobada. |
| DaveFX, es_ES | CC0; base rdh CC0 | Acento/naturalidad sin valoración humana. |
| Carlfm, es_ES | Dominio público según ficha | Verificación de calidad independiente de la licencia. |
| MLS 10246 / MLS 9972, es_ES | Dataset CC BY 4.0; base Ryan low | Cadena con restricción no comercial; no declaradas aptas para redistribución comercial. |
| Alba / Cori, en_GB | CC BY 4.0; base Hi-Fi TTS | Conservar atribución del dataset y de la base; fichas incluidas. |
| Jenny (Dioco), en_GB | Licencia propia permite uso comercial; base Hi-Fi TTS | Mantener nombre Jenny y Jenny (Dioco) cuando sea práctico, además de las atribuciones de la base. |
| Ryan, en_US | CC BY-NC-SA 4.0 según ficha | Restricción no comercial registrada. |
| LJSpeech, en_US | Dominio público según ficha | No se infiere semejanza autorizada con una referencia aportada por el usuario. |

La lista oficial actual de Piper exige revisar la cadena de entrenamiento y la revisión exacta, porque un mismo nombre de voz puede corresponder a pesos antiguos con otra base. Aquí no se sustituyeron fichas por una etiqueta MIT genérica de la colección.

## Estado de O04 y del paquete

Inventario documental ampliado, pero **O04 permanece parcial**: faltan asociaciones completas entre cada biblioteca nativa, su fuente correspondiente y sus obligaciones de distribución. La procedencia de Ald requiere información del titular o del publicador. No se interpreta la ausencia de esa información como autorización.

El ZIP contiene código, frontend compilado con avisos, fichas, metadatos y audios sintéticos de desarrollo. No contiene pesos, entornos Python, DLL de los motores, `node_modules`, credenciales ni referencias humanas privadas. Los audios de evaluación no se publican como catálogo comercial ni acreditan derechos de clonación personal.
