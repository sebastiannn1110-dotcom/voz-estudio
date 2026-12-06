# Motores, propiedad y licencias

**Registro histórico V1.** Los estados «no instalado/no descargado» de esta página describen aquella auditoría. El estado instalado y el inventario ampliado actual están en [LICENCIAS_V2.md](LICENCIAS_V2.md), con restricciones de procedencia, dependencias y voces separadas.

La API, interfaz, catálogo, datos y clientes de este proyecto son código y archivos de la instalación del usuario. Los modelos y librerías siguen perteneciendo a sus autores y conservan sus licencias. No se entrenó un modelo fundacional.

| Componente | Fuente y licencia observada | Estado en este equipo |
|---|---|---|
| Piper 1.9.0, código | [Repositorio oficial](https://github.com/OHF-Voice/piper1-gpl), GPL-3.0 | Instalado; inferencia CPU verificada |
| Fonemizador Piper | espeak-ng integrado; licencias incluidas en la distribución de Piper | Usado por inferencia; sin tokenizer Qwen |
| ONNX Runtime | Metadatos de la distribución instalada; MIT | Instalado, CPU |
| Voz Ald es_MX medium | [Ficha específica](https://huggingface.co/rhasspy/piper-voices/blob/9642c3d66c983be64ac78d7c95eaa30aee17f638/es/es_MX/ald/medium/MODEL_CARD): dataset Unlicense y base rdh CC0; colección etiquetada MIT | Voz preconfigurada; un hablante; 22050 Hz; requiere Piper>=1.5 |
| Qwen3-TTS, código | [Repositorio oficial](https://github.com/QwenLM/Qwen3-TTS), Apache-2.0 | No instalado; qwen-tts0.1.1 disponible según PyPI consultado |
| Qwen3-TTS-12Hz-0.6B-Base, pesos | [Ficha del modelo](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base), Apache-2.0 | Metadatos verificados; 2.511.637.364 bytes LFS; no descargado |
| Qwen tokenizer12Hz | [Ficha oficial](https://huggingface.co/Qwen/Qwen3-TTS-Tokenizer-12Hz), Apache-2.0 | No instalado ni probado |
| ElevenLabs | [API de streaming](https://elevenlabs.io/docs/api-reference/text-to-speech/stream), servicio externo sujeto a cuenta/permisos | Solo descubrimiento GET de modelos/voces/suscripción; síntesis deshabilitada |

La revisión y hashes exactos de Piper están en `models.lock.json`; Qwen en `evidence/qwen-feasibility.json`. Las dependencias Python observadas se listan en `docs/dependency-licenses.json`; las versiones completas están fijadas en `requirements.txt` y `frontend/package-lock.json`. Un campo de licencia ausente en metadatos no significa permiso ilimitado. La revisión de licencias transitivas para redistribuir binarios sigue pendiente; el paquete compartible contiene el código y metadatos, no pesos ni dependencias instaladas.

Ald no es una voz colombiana acreditada: el acento mexicano se declara por la ficha y no se ha evaluado auditivamente. La muestra de entrenamiento no se considera permiso para crear un clon personal. Los textos de evaluación se redactaron para esta tarea y los WAV compartidos se generaron con el preset público; no hay grabaciones aportadas por terceros.

Qwen Base admite clonación condicionada por referencia según su documentación. CustomVoice y VoiceDesign son variantes distintas; no se les atribuyen indistintamente las mismas funciones. El adaptador local utiliza Base, Español, CPU/float32 por defecto, atención eager y archivos locales. Compatibilidad/recursos/rendimiento no comprobados: no descargar automáticamente ni afirmar clonación terminada.

ElevenLabs se consultó con la clave existente solo en memoria. Las tres consultas devolvieron200: 11 modelos y25 voces en la página consultada. Los IDs públicos de modelos y sus idiomas figuran en el registro; no se exportaron nombres/IDs privados de voces ni clave. Leer modelos/voces no demuestra autorización de TTS. No se eligió automáticamente el modelo más nuevo ni se consumió síntesis. La [clonación profesional](https://elevenlabs.io/docs/eleven-creative/voices/voice-cloning/professional-voice-cloning) incluye verificación de voz del propietario; esa verificación no se ha simulado ni implementado.
