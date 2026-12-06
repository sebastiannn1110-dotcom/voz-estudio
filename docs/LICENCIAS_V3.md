# Licencias y distribución V3

La autorización de la voz propia cubre crear, probar y usar el clon personalmente en ALFRED. No autoriza su publicación. Los WAV humanos, referencias, NPZ y transcripciones privadas quedan fuera del paquete compartible. Las variantes Q4 y Q8 representan la misma persona.

| Componente | Revisión observada | Declaración y alcance |
|---|---|---|
| qwentts.cpp | 2edb35f87b709a070b2d5379f77e5c52a1daa585 | MIT; texto conservado en licenses/v3/qwentts-cpp-LICENSE.txt. |
| GGML | ef4555b7aede4467a5de803b103615e0a5f30dd8 | MIT; texto conservado en licenses/v3/ggml-LICENSE.txt. |
| GGUF Serveurperso/Qwen3-TTS-GGUF | b7ee2e8c7459c3bea99da23e3d178125a7d1713c | Apache-2.0 declarada en metadatos del repositorio; pesos y codec descargados con SHA verificado. No se incluyen en el ZIP. |
| Systran/faster-whisper-small | Fijada en evidence/v3/asr-small-model.json | MIT declarada en la ficha del modelo. Pesos excluidos del ZIP. |
| LLVM-MinGW | 20261202 UCRT x86_64 | Aviso compuesto conservado en licenses/v3/llvm-mingw-LICENSE.txt. Toolchain excluido del ZIP. |
| CMake | 4.5.1 | Herramienta local de compilación; excluida del ZIP. |
| Vulkan SDK | 1.4.363.1 | Instalación local copy_only; términos y avisos del SDK conservados con la instalación. SDK y bibliotecas compiladas excluidos del ZIP. |
| Piper DaveFX / Carlfm | Versiones fijadas en V2 | Se conserva la revisión V2: DaveFX CC0, Carlfm dominio público declarado. Sólo los dos nuevos WAV de estas voces están autorizados por la política del paquete V3. |
| Piper Ald y demás WAV históricos | Evidencias V1/V2 preservadas | No se incluyen WAV históricos en el nuevo ZIP mientras se revisa su procedencia; los archivos locales y paquetes anteriores no se modifican. |

Fuentes: [qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp), [repositorio GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF), [small](https://huggingface.co/Systran/faster-whisper-small), [LLVM-MinGW](https://github.com/mstorsjo/llvm-mingw), [Vulkan SDK](https://vulkan.lunarg.com/doc/view/latest/windows/getting_started.html). Las revisiones, descargas y hashes efectivos están en el ledger V3 y sus archivos de instalación.

La licencia de código o pesos no concede derechos sobre una voz personal. El mapeo individual de todas las DLL transitivas y la procedencia de Ald continúan pendientes; O04 conserva NOT_RUN. No se presenta este inventario como autorización universal para redistribuir motores o voces.

La revocación de la aplicación borra sus muestras, audios, cachés y características gestionadas. Los archivos de diagnóstico de `%LOCALAPPDATA%/AlfredVoiceStudio/data/private-v3`, descargas manuales y grabación original del usuario requieren tratamiento separado. El aviso se devuelve por API y se muestra en la interfaz. No se elimina la grabación original del usuario de forma implícita.
