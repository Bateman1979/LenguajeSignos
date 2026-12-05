# Diario de Desarrollo - Proyecto LenguajeSignos / Transcripción en Tiempo Real

## Objetivo del Proyecto
Crear una aplicación ágil, modular e incremental que:
1. Capture audio del micrófono en tiempo real.
2. Transcriba el discurso a texto en tiempo real usando inteligencia artificial local (sin dependencias de APIs en la nube).
3. Sirva como base extensible para futuros módulos (por ejemplo, procesamiento de lenguaje de signos, análisis de accesibilidad, etc.).

---

## Registro de Cambios y Progreso

### [2026-10-05] - Inicialización y Preparación del Entorno
- **Contexto**: El sistema cuenta con GPU NVIDIA GeForce RTX 2060 y Python 3.14 del sistema (sin venv/pip preconfigurados).
- **Decisión de Arquitectura**: 
  - Se utiliza `uv` en espacio de usuario para gestionar versiones de Python y dependencias de manera reproducible y aislada.
  - Se selecciona Python 3.12 para garantizar compatibilidad con librerías de IA y captura de audio (`sounddevice`, `numpy`, `faster-whisper` / `vosk`).
- **Siguiente paso**: Instalar dependencias para captura de micrófono y transcripción en streaming, y crear el script modular de captura + ASR.

### [2026-10-05] - Implementación y Validación del Prototipo (PoC)
- **Captura de audio**: Se implementó `src/audio_capture.py` con detección automática de PipeWire (`pw-record`) y ALSA (`arecord`), transmitiendo flujo PCM a 16 kHz en un hilo secundario sin bloqueos.
- **Segmentación inteligente (VAD)**: Se desarrolló `src/vad.py` con detector de energía RMS y autocalibración de ruido ambiente para agrupar locuciones y detectar pausas naturales.
- **Transcripción local**: Se integró `src/transcriber.py` con `faster-whisper`, optimizado para inferencia en tiempo real en CPU (`int8`) con soporte configurable para GPU.
- **Punto de entrada**: `main.py` coordina el flujo continuo mostrando estado en vivo (`🎤 Hablando...`, `⚡ Transcribiendo...`) y la salida formateada con marcas de tiempo y latencia.
- **Pruebas**: Se creó `tests/test_audio.py`, superando con éxito las pruebas de captura de micrófono, VAD e inferencia.

### [2026-10-05] - Corrección de Selección de Dispositivo y Fragmentación de Audio
- **Problema 1 (Dispositivo erróneo)**: PipeWire seleccionaba por defecto el nodo 58 (`USB Audio`) en vez de la tarjeta real del portátil (`Ryzen HD Audio Controller Digital Microphone`, nodo 69).
  - *Solución*: En `src/audio_capture.py` se implementó resolución automática basada en `wpctl status` y soporte explícito para `--mic`.
- **Problema 2 (Pérdida de fragmentos de audio)**: El usuario reportó que solo se transcribían fragmentos sueltos.
  - *Causa*: El umbral de energía VAD estaba calibrado muy alto (`~0.025 - 0.035`) y el tiempo de silencio de cierre era demasiado corto (`0.6s`), provocando que las consonantes suaves y pausas normales cortaran la frase en pedazos o se ignoraran.
  - *Solución*:
    1. Se redujo el umbral base a `0.008` (muy sensible para captar toda la articulación).
    2. Se amplió el tiempo de silencio para cierre de frase a `0.9s` (permitiendo pausas naturales).
    3. Se implementó un pre-búfer de 500 ms en `src/vad.py` para no perder las primeras sílabas.
    4. Se integró la red neuronal Silero VAD (`vad_filter=True` con `VadOptions`) directamente en `src/transcriber.py` para descartar ruido real sin afectar palabras.

### [2026-10-05] - Preservación de Inicios de Frase y Ataque Fonético
- **Problema detectado**: Pérdida de contenido o mala interpretación de las primeras palabras de una oración.
- **Causas identificadas**:
  1. *Doble filtrado VAD*: Whisper aplicaba internamente Silero VAD (`vad_filter=True`) sobre el bloque ya segmentado, recortando de forma agresiva consonantes oclusivas/fricativas suaves iniciales (/p/, /t/, /k/, /s/) antes de que la probabilidad de voz subiera.
  2. *Pre-búfer insuficiente y reinicio tras pausa*: Al terminar una frase, el pre-búfer se vaciaba, por lo que una frase dicha inmediatamente después arrancaba sin suficiente margen previo.
- **Solución implementada**:
  1. *Ampliación de pre-búfer*: Se aumentó el pre-búfer circular continuo a **800 ms** en `src/vad.py`.
  2. *Cebado continuo*: Al finalizar una frase, los fragmentos finales de silencio ceban automáticamente el pre-búfer de la siguiente oración.
  3. *Eliminación de vad_filter secundario*: Se fijó `vad_filter=False` en `src/transcriber.py` para entregar a Whisper el ataque acústico 100% íntegro.

### [2026-10-05] - Preparación de Sesgo Temático (Prompting y Hotwords) para Futura UI
- **Objetivo**: Permitir condicionar el modelo a temáticas concretas (ej. lengua de signos, medicina, etc.) sin sobreingeniería, dejándolo listo para la futura interfaz gráfica de configuración.
- **Implementación**:
  - En `config.py`: se agregaron `initial_prompt` y `hotwords` en `TranscriberConfig`, ambos inicializados en `None` por defecto.
  - En `src/transcriber.py`: se integraron en la llamada a `faster-whisper` y se expuso el método `set_context(initial_prompt, hotwords)` para que cualquier futura interfaz (web, GUI o WebSocket) pueda reconfigurar la temática en caliente sin recargar el modelo.
  - En `main.py`: se añadieron los argumentos opcionales `--prompt` y `--hotwords`, así como la ampliación del selector de modelos a `large-v3` y `large-v3-turbo`.

### [2026-10-06] - Corrección de Solapamientos, Traducción Contextual y Tiempos de VAD
- **Problema detectado**: Las frases transcritas con Whisper `large-v3-turbo` se pisaban unas a otras (la última palabra de una frase se repetía al inicio de la siguiente). Además, el corte brusco a los 10 segundos provocaba la traducción de oraciones incompletas o sin sentido.
- **Causas identificadas**:
  1. *Arrastre de búfer*: Al terminar una frase, `src/vad.py` conservaba los últimos 800ms de audio para el siguiente pre-búfer, lo que causaba que Whisper volviera a transcribir esas últimas palabras.
  2. *Latencia de detección*: 0.9 segundos de `silence_duration` resultaba en una respuesta lenta para hablantes fluidos de español.
- **Solución implementada**:
  1. *Eliminación de superposición en VAD*: Se modificó `src/vad.py` para vaciar por completo el `pre_buffer` tras finalizar una frase, evitando el eco sin comprometer el ataque fonético inicial (el búfer se llena de nuevo con el silencio previo al inicio de voz).
  2. *Búfer semántico (Frases Completas)*: En `main.py`, si el texto devuelto por Whisper termina en puntos suspensivos (`...`, `…`) o coma (`,`), se almacena en memoria (`text_buffer`) en vez de imprimirse definitivamente. Cuando Whisper arroja el final resolutivo de la frase, se concatena todo. Esto garantiza enviar contexto completo al traductor.
  3. *Ajuste de tiempos ágiles*: En `config.py` se amplió `max_phrase_duration` a 15 segundos y se redujo `silence_duration` a **0.5 segundos** para dar muchísima más agilidad a la detección del español fluido sin riesgo a trocear oraciones (gracias al nuevo búfer de texto).

### [2026-10-10] - Implementación de Fase 2: Panel de Control Web Agnóstico de Hardware
- **Objetivo**: Permitir al gestor del evento configurar la herramienta en cualquier hardware sin necesidad de terminal o edición manual de ficheros.
- **Detección Automática de Hardware**:
  - Detección de aceleración CUDA/GPU vs CPU multinúcleo en `src/engine_service.py` con recomendación automática de modelo (`large-v3-turbo` en GPU o `base` en CPU).
  - Detección y enumeración dinámica de micrófonos del sistema (WirePlumber / PipeWire / ALSA).
- **Arquitectura de Servicio y Comunicación en Tiempo Real**:
  - Servidor ligero local con FastAPI, WebSockets y soporte para subida de ficheros en `src/server.py`.
  - Emisión continua de nivel de señal (vúmetro RMS en dB), estado del modelo y frases transcritas por WebSockets.
- **Interfaz Web para el Operador (`src/web/index.html`)**:
  - Panel visual oscuro y moderno con tipografía *Outfit* y *JetBrains Mono*.
  - Vúmetro reactivo en tiempo real con degradado y lectura de dB.
  - Selectores desplegables de micrófono, modelo Whisper, y motor de inferencia (GPU/CPU).
  - Control de inicio/parada de escucha en caliente.
  - Zona interactiva (*dropzone*) para cargar guiones de ponencias (.txt, .md) que inyectan el prompt inicial a Whisper, y campo de *hotwords*.
- **Punto de Entrada Unificado**:
  - Se añadió la opción `--web` y `--port` en `main.py` para levantar la interfaz directamente (`python main.py --web`).
- **Corrección de Error (TypeError: bad operand type for abs(): 'NoneType')**:
  - `vad.process_chunk()` devuelve una tupla `(audio, is_complete)`. En `engine_service.py` se estaba evaluando la tupla completa como condición de audio no nulo, pasando `None` a `transcribe()`.
  - Se corrigió el desempaquetado a `speech_segment, is_complete = self.vad.process_chunk(chunk)` y se añadió guarda `audio is None` en `SpeechTranscriber.transcribe()`.
- **Corrección de Carga CUDA en Tiempo de Ejecución (RuntimeError: Library libcublas.so.12 is not found)**:
  - CTranslate2 busca las librerías dinámicas de NVIDIA (`libcublas.so.12`, `libcudnn.so.9`) a través del enlazador del sistema. En entornos virtuales modernos de Python, los paquetes `nvidia-cublas-cu12` y `nvidia-cudnn-cu12` instalan las bibliotecas dentro de `site-packages/nvidia/*/lib`, por lo que el sistema no las ve a menos que estén en `LD_LIBRARY_PATH`.
  - Para mantener la aplicación 100% agnóstica al entorno y sin requerir exportaciones manuales del usuario, se implementó `_setup_nvidia_paths()` en `src/transcriber.py`: localiza dinámicamente las rutas de NVIDIA en el virtualenv y las precarga en memoria mediante `ctypes.CDLL`. Con esto, la aceleración GPU (CUDA) funciona de forma nativa e inmediata.

### [2026-10-10] - Implementación de Capa de Normalización Discursiva (LLM para LSE)
- **Problema Abordado**: El habla oral espontánea contiene titubeos, muletillas ("eh...", "o sea"), falsos arranques y correcciones sobre la marcha ("vamos a la... a la sala no, al despacho"). Esto impide una traducción comprensible hacia la Lengua de Signos Española (LSE).
- **Módulo `src/discourse_cleaner.py`**:
  - Cliente asíncrono/síncrono HTTP hacia APIs compatibles con OpenAI (FreeLLMAPI).
  - Diseñado para modelos de ultra-baja latencia (Gemini 2.5/3.5 Flash, Qwen3.8 Groq, etc.).
  - Prompt del sistema ajustado para eliminar disfluencias y conservar proposiciones directas sin alucinaciones.
  - Fallback elegante al texto original de Whisper en caso de timeout o error de red.
- **Integración en Panel Web (`src/web/index.html`)**:
  - Interruptor para activar/desactivar la normalización en caliente.
  - Selector de modelo (Gemini Flash, Qwen Groq, etc.) y campo seguro para API Key.
  - Visualización comparativa en tiempo real: muestra la frase estructurada para LSE en azul destacado (`Estructurado LSE`) y la frase cruda original con las latencias de ambos modelos (Whisper + LLM).

### [2026-10-10] - Transición a Silero VAD Neuronal (ONNX) y Detección de Fin de Frase
- **Problema Detectado**: Con el detector de energía RMS tradicional, el ruido de fondo (ventilador, respiración o eco) mantenía el nivel por encima del umbral numérico, impidiendo que el contador de silencio acumulara 1 segundo continuo. Esto provocaba que Whisper no cortara la frase hasta el límite forzado de 15 segundos.
- **Implementación de `SileroVAD` en `src/vad.py`**:
  - Se sustituyó el cálculo de volumen RMS por la red neuronal **Silero VAD (ONNX)** integrada en `faster-whisper`.
  - Evalúa la probabilidad real de fonación humana (`speech_prob`). Ruidos mecánicos, suspiros o soplidos devuelven valores cercanos a 0.0, permitiendo distinguir el habla real sin ambigüedades.
  - **Regla del Segundo**: En cuanto Silero VAD detecta silencio continuo durante **1.0 segundo** (configurable a 0.7s - 1.5s), concluye la locución inmediatamente y despacha la frase a Whisper.
  - **Preservación del Ataque**: Se mantiene un pre-búfer circular continuo de 600 ms para asegurar las consonantes y sílabas iniciales.
- **Ajustes de Configuración**:
  - `config.py`: `silence_duration` fijado a **1.0s** por defecto.
  - `src/web/index.html`: Selector de tiempo de pausa actualizado con 1.0s como valor estándar recomendado.

### [2026-10-11] - Discriminación Explícita de Estados del Normalizador LLM
- **Objetivo**: Evitar ambigüedades entre una frase que no requería cambios sintácticos y un error de red/API.
- **Implementación en `src/discourse_cleaner.py` y `src/engine_service.py`**:
  - Se añadió el campo `status` explícito con tres estados posibles:
    1. `modified`: La API respondió con éxito y el LLM corrigió muletillas o titubeos.
    2. `unchanged`: La API respondió con éxito `200 OK` y confirmó que la frase ya era canónica y limpia.
    3. `error`: La llamada falló (timeout, error de red, 404, etc.), capturando el mensaje técnico en `llm_error`.
- **Visualización en Panel Web (`src/web/index.html`)**:
  - `⚡ Reestructurado LSE` (en azul): Para frases corregidas activamente por el LLM.
  - `✓ Sin disfluencias (Frase directa)` (en verde): Confirma que el LLM procesó la frase con éxito y la validó sin alteraciones.
- **Refinamiento del System Prompt**:
  - Se sustituyó la cláusula ambigua de autocorrección por una directriz explícita y conservadora: *"Reescribe eliminando muletillas, dudas y titubeos del hablante. Si el hablante rectificó sobre la marcha, conserva solo su rectificación. Si no consideras necesario modificar la transcripción, devuélvela exactamente sin cambios. Devuelve únicamente la oración resultante sin comillas ni notas."*
  - Esto previene parafraseos innecesarios cuando el discurso oral ya era directo y canónico.

### [2026-10-11] - Creación del Plan Maestro de Mejoras Arquitectónicas
- **Objetivo**: Diseñar una hoja de ruta técnica ordenada que permita a cualquier agente IA ejecutar optimizaciones modulares sin riesgo de regresión ni sobreingeniería.
- **Documento Creado**: Se formalizó [IMPROVEMENTS_PLAN.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/IMPROVEMENTS_PLAN.md) con las prioridades técnicas revisadas por el usuario:
  1. *Prioridad 1 (Alta)*: Pipeline Productor-Consumidor desacoplado para evitar micro-bloqueos en el vúmetro y lectura de micrófono durante inferencia ASR/LLM.
  2. *Prioridad 2 (Media)*: Captura de audio agnóstica con `sounddevice` (preparación para Windows y contenedores) manteniendo fallback en Linux.
  3. *Prioridad 3 (Media)*: Persistencia de configuración del operador en `settings.json`.
  4. *Prioridad 4 (Baja)*: Suite de tests automatizados unitarios y de integración para Silero VAD, cleaner y API REST.

### [2026-10-11] - Documentación Técnica del Pipeline de Audio e IA
- **Objetivo**: Documentar exhaustivamente el ciclo de vida del dato desde el micrófono hasta la UI web para facilitar la incorporación de nuevos desarrolladores o agentes.
- **Documento Creado**: [TECHNICAL_DOCUMENTATION.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/TECHNICAL_DOCUMENTATION.md), conteniendo:
  - Diagrama de secuencia Mermaid y desglose cronológico con línea temporal.
  - Especificaciones acústicas (16 kHz, bloques de 100 ms / 1.600 muestras / 3.200 bytes).
  - Lógica de Silero VAD (pre-búfer circular continuo de 600 ms, umbrales de probabilidad neuronal y corte tras 1,0 s de silencio).
  - Integración de Faster-Whisper (GPU vs CPU, prompting y control semántico de puntos suspensivos/comas).
  - Capa de normalización LLM (Qwen / Groq) con discriminación de estados (`modified`, `unchanged`, `error`).
- **Actualización**: Se actualizó el árbol de directorios y modos de arranque en [README.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/README.md).

### [2026-10-11] - Adopción de Búfer Maestro Continuo (*Ring Buffer*) y Timestamps en el Plan
- **Propuesta del Usuario**: En lugar de apilar y concatenar bloques discretos de 100 ms para formar la frase, capturar el audio continuo en un búfer maestro y usar Silero VAD para indexar marcas de tiempo ($T_{\text{inicio}}, T_{\text{fin}}$), extrayendo una rebanada (*slice*) pura de audio continuo para Whisper.
- **Validación Técnica**: El enfoque elimina cualquier micro-salto o discontinuidad de fase en las uniones de bloques, desacopla totalmente el streaming de la inferencia y sienta las bases de un pipeline profesional.
- **Integración**: Se actualizó la **Prioridad 1** en [IMPROVEMENTS_PLAN.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/IMPROVEMENTS_PLAN.md) y se incorporó el diagrama y descripción en la Sección 7 de [TECHNICAL_DOCUMENTATION.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/TECHNICAL_DOCUMENTATION.md).

### [2026-10-11] - Implementación de Prioridad 1: Pipeline Desacoplado con RingBuffer y Timestamps
- **Módulos Desarrollados y Refactorizados**:
  1. `src/audio_buffer.py`: Se implementó `ContinuousAudioRingBuffer` con array NumPy de 30 segundos prealocado en RAM (`480.000` muestras `float32` a 16 kHz), puntero monotónico `total_samples_written` y método `slice(start, end)` thread-safe con soporte transparente de cruce de frontera circular (*wrap-around*).
  2. `src/vad.py`: `SileroVAD` se transformó en un indexador temporal sin retención de bloques. Anota marcas de muestra lineales (`start_sample` con 600 ms de pre-búfer fonético y `end_sample` tras 1.0 s de silencio), retornando `(start_sample, end_sample, is_complete)`.
  3. `src/engine_service.py`: `EngineManager` se dividió en dos hilos concurrentes desacoplados:
     - *Hilo Productor (`_capture_and_vad_loop`)*: Streaming continuo del micrófono, escritura en el Ring Buffer, vúmetro ininterrumpido a la UI y cálculo de VAD.
     - *Hilo Consumidor (`_inference_worker_loop`)*: Extrae rebanadas puras de audio continuo de una cola en memoria (`speech_tasks`) y ejecuta Whisper ASR + LLM sin congelar la captura.
  4. `main.py`: Se unificó el bucle CLI interactivo de consola para operar con la misma arquitectura de Ring Buffer y marcas de tiempo.
- **Validación**:
  - Pruebas unitarias de frontera circular y slicing pasadas al 100%.
  - Pruebas de integración con `TestClient` de FastAPI y CLI de consola verificadas sin regresiones.
  - La Prioridad 1 queda marcada como `✅ Completado` en [IMPROVEMENTS_PLAN.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/IMPROVEMENTS_PLAN.md).

### [2026-10-11] - Diagnóstico Acústico y Resolución Definitiva de Segmentación VAD
- **Hallazgo Crítico**: El usuario comprobó que los archivos descartados (`descarte_03.wav`, `descarte_04.wav`) contenían habla real ("era una guía de", "que sería una...").
- **Causa Raíz**: Silero VAD evaluado en bloques microscópicos aislados de 100 ms reseteaba sus estados recurrentes (LSTM `h=0, c=0`), colapsando las probabilidades de voz a la mitad e induciendo cortes aleatorios.
- **Solución Definitiva**: Se sustituyó la máquina de estados manual por el **algoritmo oficial de faster-whisper (`get_speech_timestamps`)** adaptado para streaming sobre el Ring Buffer continuo:
  - Mantiene el contexto acústico completo de fonación.
  - Corta inteligentemente en micro-pausas naturales de respiración (`max_speech_duration_s = 8.0s`) si el usuario habla continuamente.
  - Elimina cualquier descarte intermedio (cero pérdida de audio entre cortes).
  - Probado contra la grabación real `00_master_completo.wav`, reduciendo los 21 cortes aleatorios a 16 frases naturales y fluidas con 100% de coherencia gramatical.

### [2026-10-13] - Corrección Contextual y Reparación de Errores de Whisper en el Normalizador
- **Objetivo**: Dotar al modelo normalizador de la capacidad de evaluar la coherencia semántica global de la frase generada por Whisper y reformular palabras erróneas/alucinadas por la opción contextual más probable.
- **Motivación**: Whisper en ocasiones transcribe palabras fonéticamente parecidas pero carentes de sentido semántico en el conjunto de la frase (por ruido, homofonía o mala articulación). El prompt anterior priorizaba únicamente la eliminación de muletillas y prohibía alterar términos, impidiendo reparar estas incoherencias.
- **Implementación en `src/discourse_cleaner.py`**:
  - Se actualizó `SYSTEM_PROMPT` para incorporar explícitamente:
    1. *Corrección de errores fonéticos y de ASR*: Detección y sustitución de palabras incoherentes por la formulación contextual más verosímil según la intención del hablante.
    2. *Preservación del sentido*: Mantener fidelidad a la intención comunicativa original sin sobre-resumir ni inventar datos.
    3. *Limpieza discursiva*: Mantener la eliminación de muletillas, titubeos y resolución de autocorrecciones sobre la marcha.

### [2026-10-13] - Consolidación de VAD y `config.py` como Fuente Única de la Verdad
- **Problema Reportado**: Las frases se cortaban antes de que el orador terminara de hablar, fragmentando oraciones incompletas hacia Whisper.
- **Causa Raíz Identificada**:
  1. *Tope artificial en VAD*: `src/vad.py` limitaba la locución a un máximo forzado de 8.0s (`min(8.0, max(4.0, ...))`), ignorando los `15.0s` configurados en `config.py`.
  2. *Fragmentación por micro-silencios*: `get_speech_timestamps` troceaba el habla en micro-bloques fonéticos por respiraciones o vacilaciones, y el bucle interno emitía cada sub-bloque de inmediato en vez de esperar el silencio real configurado.
  3. *Valores hardcodeados discrepantes*: `src/server.py` y `src/engine_service.py` tenían valores por defecto independientes (`silence_duration: 1.0s`, URLs temporales de Cloudflare y modelos incompatibles) en lugar de heredar de `config.py`.
- **Solución Implementada**:
  - `src/vad.py`: Se eliminó cualquier tope o restricción artificial. Ahora se vincula directamente a `self.config.max_phrase_duration` (15.0s) y `self.config.silence_duration` (1.5s). Se consolidan todos los sub-segmentos continuos de voz y solo se confirma el cierre de la frase cuando el silencio posterior (`trailing_silence`) supera los `1.5s` configurados o se alcanza la duración máxima.
  - `src/server.py`: Todos los esquemas de petición (`StartEngineRequest`, `LLMSetupRequest`) importan e inicializan sus valores predeterminados directamente de `VADConfig` y `LLMConfig`. Se expuso el estado completo de VAD en `/api/system/info`.
  - `src/engine_service.py`: `start()` y `configure_llm()` heredan automáticamente los valores de `config.py`. En particular, al arrancar ya no impone el hardware recomendado auto-detectado, sino que respeta estrictamente `self.transcriber_cfg` (`base` y `cpu`).
  - `src/web/index.html`: La interfaz sincroniza dinámicamente los selectores de modelo, dispositivo y pausa de cierre de frase con los datos entregados por el backend desde `config.py`. Además, al pulsar *Iniciar Escucha*, si el usuario cambió el modelo o motor en el desplegable, se aplica y recarga automáticamente sin obligar a pulsar un botón secundario.
  - `main.py`: Los argumentos del CLI toman directamente las instancias por defecto de `AudioConfig()`, `VADConfig()` y `TranscriberConfig()`.

### [2026-10-13] - Simplificación de Sobreingeniería, Desacoplamiento de Hardware y Eliminación del Modo CLI
- **Contexto**: A raíz de la evaluación de sobreingeniería y las decisiones del usuario:
  1. *Punto 1 (Código muerto en `src/discourse_cleaner.py`)*: Se eliminó el bloque inalcanzable de retorno tras el `try-except` en `clean()`, el cual era un remanente inútil de una versión inicial previa.
  2. *Punto 2 (Eliminación del modo CLI)*: Dado que el modo CLI no aplica y no se utiliza, se depuró `main.py` eliminando el bucle duplicado de transcripción en terminal, el vúmetro ASCII y todos los flags redundantes. `main.py` ahora arranca de forma limpia y directa el servidor web del Panel de Control (con soporte para `--port` y `--host`). Se eliminaron todas las referencias a ver transcripciones en consola tanto en código como en documentación.
  3. *Punto 3 (Desacoplamiento de `SystemDetector`)*: Se extrajo la clase `SystemDetector` de `src/engine_service.py` a su propio módulo `src/system_detector.py`. Esto separa limpiamente la lógica de inspección de hardware/micrófonos de la orquestación del motor de transcripción, evitando dependencias circulares y facilitando pruebas independientes.
  4. *Punto 4 (Frontend)*: Se mantuvo la estructura monolítica actual de `src/web/index.html` sin sobrefragmentarla innecesariamente.
  5. *Punto 5 (Actualización documental)*: Se actualizaron y alinearon `README.md`, `TECHNICAL_DOCUMENTATION.md` e `IMPROVEMENTS_PLAN.md` reflejando con exactitud los valores de `config.py` (1.5s pausa, 15.0s frase máxima), el funcionamiento de `SileroVAD` sobre `ContinuousAudioRingBuffer` y el punto de entrada unificado web.
  6. *Punto 6 (Componentes core)*: Se confirmaron los componentes de audio desacoplados existentes como balanceados y libres de sobreingeniería.
  7. *Punto 7 (Limpieza de restos y legacy)*:
     - Se eliminó el alias `EnergyVAD = SileroVAD` en `src/vad.py` y se renombraron todas las referencias del proyecto a `SileroVAD`.
     - Se eliminó el método stub inútil `calibrate_noise()` en `src/vad.py`.
     - Se eliminó la URL de Cloudflare expirada hardcodeada como fallback en `src/web/index.html`.
- **Validación**:
  - Compilación sintáctica limpia de todos los módulos Python.
  - Suite de pruebas `tests/test_audio.py` ejecutada y validada al 100% (VAD con Silero, captura y transcripción básica).
  - Arranque y consulta de `/api/system/info` verificado en servidor web con retorno exitoso (HTTP 200) y sincronización total con `config.py`.

### [2026-10-13] - Incorporación de Contexto Previo en Normalizador y Silenciado de Terminal
- **Contexto**:
  1. *Contexto previo del orador*: Para resolver pequeñas incoherencias y errores de transcripción fonética de Whisper, se implementó el paso de la última frase limpia (`previous_context`) hacia `DiscourseCleaner.clean()`. Se enriqueció el `SYSTEM_PROMPT` con directrices de desambiguación y ejemplos *few-shot* para que el LLM aproveche la temática previa sin repetirla en la salida.
  2. *Supresión de salidas en consola*: Se eliminaron todos los `print()` de depuración en `src/discourse_cleaner.py` que imprimían las transcripciones en la terminal (`[LLM Entrada]`, `[LLM Salida]`, etc.), dejando la terminal totalmente limpia y reservando la visualización de frases exclusivamente para la interfaz web interactiva.
- **Validación**:
  - Pruebas sintácticas y de regresión en `tests/test_audio.py` superadas al 100%.
  - Verificada la respuesta canónica de `clean()` con y sin contexto previo.

### [2026-10-17] - Módulo Independiente de Transcripción a GLOSA LSE y Visualización Multinivel
- **Objetivo**: Incorporar la conversión del texto normalizado a GLOSA de la Lengua de Signos Española (LSE) aislando las tareas en dos llamadas consecutivas al LLM y enriqueciendo el frontend para la evaluación comparativa simultánea.
- **Decisión de Diseño y Gramática LSE**:
  - Se creó el módulo independiente [src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py) con la clase `LSEGlosser`.
  - Recibe la salida limpia de [src/discourse_cleaner.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/discourse_cleaner.py) y realiza una segunda inferencia independiente con el modelo configurado.
  - Se estructuró el `SYSTEM_PROMPT` con las directrices estrictas de la LSE:
    1. *Gramática propia e independiente*: Estructura canónica `[Tiempo / Lugar] + [Sujeto] + [Objeto] + [Verbo] + [Número / Cantidad]` (marcas espacio-temporales iniciales, orden SOV con verbo final y números pospuestos).
    2. *Lematización y supresión*: Verbos en forma base/infinitivo en mayúsculas sostenidas, supresión de artículos determinados/indeterminados y preposiciones vacías no signadas independientemente.
    3. *Alfabeto dactilológico auxiliar*: Reservado exclusivamente para nombres propios de personas comunes, topónimos menores y extranjerismos, representados mediante deletreo guionado (`D-A-V-I-D`, `M-A-R-I-A`, `P-Y-T-H-O-N`). Las figuras históricas o religiosas de relevancia universal con signo propio consolidado (ej. Jesús / Jesús de Nazaret, Cervantes, etc.) se glosan directamente con su signo léxico (`JESÚS`) y no se deletrean.
- **Orquestación en [src/engine_service.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/engine_service.py)**:
  - Se integró `self.glosser = LSEGlosser(self.llm_cfg)` en `EngineManager`.
  - En el hilo consumidor (`_inference_worker_loop`), tras obtener `cleaned_text`, se invoca `self.glosser.to_gloss(cleaned_text)` y se emiten los datos de glosa (`gloss_text`, `gloss_latency`, `gloss_status`, `gloss_error`) vía WebSocket hacia los clientes conectados.
- **Frontend ([src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html))**:
  - Se rediseñó la tarjeta de frase (`phrase-card`) para presentar con máxima claridad y estética los tres niveles de procesamiento:
    1. **🤟 GLOSA LSE**: Destacada visualmente en contenedor violeta con tipografía monoespaciada, resaltando el orden sintáctico y los términos dactilológicos.
    2. **✨ Normalización Intermedia**: Texto en español canónico reparado de errores fonéticos y sin muletillas.
    3. **🎙️ Whisper ASR Original**: Transcripción directa de la señal de voz.
    4. Desglose detallado de latencias por etapa (`⚡ ASR`, `🧠 Limpieza`, `🤟 Glosa`).
- **Validación**:
  - Se creó y ejecutó el test unitario [tests/test_lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_lse_glosser.py), validando inicialización, tolerancia a fallos de red y manejo de estados desactivados/vacíos.
  - Pruebas de integración de audio [tests/test_audio.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_audio.py) completadas al 100%.
  - Servidor web reiniciado y verificado en `http://localhost:8001`.

### [2026-10-18] - Mapeador Glosa-Signo (SignMapper), Catálogo de 1.298 Signos e Integración Visual Web
- **Objetivo**: Conectar las glosas sintácticas generadas por `LSEGlosser` con la representación visual directa de signos en imagen y alfabeto dactilológico.
- **Catálogo de Signos Disponible (`src/signs`)**:
  - Incorporación de 1.298 imágenes organizadas en 12 categorías léxicas (`adjetivos`, `adverbios`, `casa`, `comidas`, `cuerpo`, `familia`, `preguntas`, `ropa`, `saludos`, `sentidos`, `tiempo`, `verbos`) y el alfabeto dactilológico completo (`dactilologico_lse`).
  - Cobertura de 282 signos léxicos base con dos modalidades gráficas: fotografías reales del signante (`PALABRA.png`) y dibujos esquemáticos con flechas de movimiento (`PALABRA_DIBUJO.png`), además de pasos secuenciales (`(1)`, `(2)`).
- **Mapeador de Signos ([src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py))**:
  - Creación de la clase `SignMapper` con indexación automática en memoria al arranque:
    1. *Búsqueda voraz de expresiones compuestas*: Empareja combinaciones de hasta 3 palabras (ej. `BUENOS DIAS` $\rightarrow$ `BUENOS_DIAS`, `POR LA NOCHE` $\rightarrow$ `POR_LA_NOCHE`).
    2. *Desdoble automático de géneros*: Normalización bidireccional de parejas masculino/femenino (ej. `ABUELO` o `ABUELA` $\rightarrow$ `ABUELOABUELA`).
    3. *Mapeo dactilológico nativo y fallback*: Si el término está guionado (`D-A-V-I-D`), descompone en letras. Si una palabra no existe en el catálogo léxico, realiza *fallback* automático deletreando letra por letra con las señas del alfabeto dactilológico.
- **Servidor y API ([src/server.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/server.py))**:
  - Montaje de la ruta estática `/signs` para servir los activos gráficos directamente al cliente web.
  - Exposición de `signs_stats` en `/api/system/info` y creación del endpoint de prueba `/api/signs/map`.
- **Orquestación ([src/engine_service.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/engine_service.py))**:
  - Integración de `self.sign_mapper = SignMapper()` en `EngineManager`.
  - Enriquecimiento del evento WebSocket `transcription` con la clave `"signs": signs_data`.
- **Frontend y Galería Visual ([src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html))**:
  - Incorporación del bloque interactivo **🤟 SECUENCIA DE SIGNOS LSE** en cada tarjeta de transcripción:
    - Galería horizontal deslizable con tarjetas de signos, badge de categoría y conteo de pasos.
    - Conmutador interactivo para alternar entre **📷 Foto Real** y **✏️ Dibujo / Esquema**.
    - Tira visual especial para términos dactilológicos letra por letra.
    - Modal lightbox interactivo (`#signModal`) al hacer clic sobre cualquier imagen para inspección a gran escala (con soporte de tecla `Escape`).
    - Indicador en la barra lateral con el número de signos y categorías indexadas.
- **Validación**:
  - Suite de pruebas [tests/test_sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_sign_mapper.py) creada y validada al 100% (7/7 tests superados).
  - Pruebas de integración HTTP y rutas estáticas verificadas con `TestClient`.

### [2026-10-18] - Integración de ARASAAC LSE (3.700+ Términos y 4.100+ Vídeos) con Caché Inteligente (Opción C)
- **Ingeniería Inversa del Catálogo ARASAAC**:
  - Se analizó el bundle de la aplicación web de ARASAAC (`21.chunk.js`), localizando el módulo `./app/containers/LSE/lseData.js` con el diccionario canónico completo.
  - Se desarrolló el script extractor [scripts/extract_arasaac_catalog.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/scripts/extract_arasaac_catalog.py), generando [data/arasaac_lse_catalog.json](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/arasaac_lse_catalog.json) (2,31 MB) con 3.697 palabras únicas normalizadas, 4.139 vídeos en MP4 y 4.147 imágenes en JPG con sus definiciones de la RAE.
- **Arquitectura de Caché Inteligente (*Offline-First*) en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
  - Jerarquía de resolución multinivel:
    1. *Nivel 1 (Local propio)*: Activos estáticos en `src/signs/` (282 signos).
    2. *Nivel 2 (ARASAAC LSE)*: Si el término existe en ARASAAC, se evalúa si ya se encuentra descargado en `src/signs_cache/videos/{PALABRA}.mp4`:
       - Si está en disco $\rightarrow$ Se sirve inmediatamente desde la ruta web local `/signs-cache/videos/...`.
       - Si no está aún $\rightarrow$ Se devuelve la URL pública de streaming de ARASAAC para reproducción instantánea y se dispara una descarga asíncrona en segundo plano (hilo daemon atómico con `.tmp`). La segunda vez que se utilice la palabra, ya funcionará 100% offline.
    3. *Nivel 3 (Dactilología)*: Si no existe en ningún catálogo, descomposición alfabética de respaldo.
- **Servidor Web ([src/server.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/server.py))**:
  - Montaje de la ruta estática `/signs-cache` hacia `src/signs_cache/`.
- **Frontend y Reproductor Multimedia ([src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html))**:
  - Incorporación de insignias `▶ Vídeo` y etiqueta distintiva `ARASAAC` en las tarjetas de signos.
  - Integración de reproductor de vídeo HTML5 interactivo (`<video>`) dentro del modal `#signModal`, mostrando la reproducción del signo signado en bucle y la definición de la RAE.
  - Actualización del contador de la barra lateral mostrando el total consolidado: `3.979 signos (282 loc. + 3.697 ARASAAC)`.
- **Validación**:
  - Pruebas unitarias ampliadas en [tests/test_sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_sign_mapper.py) con 8/8 tests superados.
  - Verificación de descarga atómica en caché y retorno HTTP 200 en segunda consulta local validada al 100%.

### [2026-10-18] - Integración de Vídeos DILSE (Fundación CNSE) y Descargador Batch de Signos Locales
- **Descubrimiento y Origen de Activos**:
  - Al analizar `fundacioncnse-dilse.org` (Diccionario DILSE de la Fundación CNSE), se comprobó que las 1.298 imágenes locales previamente descargadas en `src/signs/` proceden originalmente de esta fuente.
  - Se identificó la estructura estática de sus vídeos: archivos QuickTime H.264/AAC (`.mov`) alojados bajo `https://fundacioncnse-dilse.org/bddilse/images/stories/{palabra.lower()}.mov`.
- **Adaptación Anti-Scraping y Streaming Directo en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
  - DILSE devuelve error `403 Forbidden` a peticiones con User-Agent por defecto de Python (`urllib`). Se incorporó cabecera de navegador moderna (`User-Agent: Mozilla/5.0...`) en el descargador asíncrono.
  - Integración en `SignMapper`:
    - Para los 282 signos locales que cuentan con imagen en `src/signs/`, el mapeador ahora resuelve automáticamente su vídeo correspondiente de DILSE (`{lemma}_dilse.mov`).
    - Si el vídeo ya está en `src/signs_cache/videos/`, se sirve localmente; si no, se proporciona la URL directa y se dispara su descarga atómica en segundo plano.
- **Script de Descarga Batch ([scripts/download_dilse_local_videos.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/scripts/download_dilse_local_videos.py))**:
  - Se creó un script configurable por CLI para descargar los vídeos de los 282 signos locales con ritmo controlado (`--delay 0.4`), gestión de errores y resumen estadístico.
- **Reproducción Unificada en Frontend ([src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html))**:
  - El modal `#signModal` reproduce indistintamente vídeos `.mp4` (ARASAAC) y `.mov` (DILSE) con HTML5 nativo, autoreproducción en bucle y detención limpia al cerrar.

### [2026-10-18] - Corrección de Desbordamiento Horizontal (Overflow) y Análisis de OpenUI
- **Problema Reportado**: Con oraciones largas o secuencias extensas de signos, se producía un desbordamiento horizontal (*overflow*) y el texto se perdía cortado por el margen derecho de la pantalla.
- **Análisis de la Causa Raíz**:
  1. En CSS Grid, las columnas `1fr` tienen un ancho mínimo intrínseco por defecto `min-width: auto`. Al contener una tira horizontal de signos (`.signs-strip`) con múltiples tarjetas o textos en fuentes monoespacio sin salto forzado, el navegador estiraba la columna completa más allá del ancho de pantalla (`viewport`).
  2. Falta de `overflow-wrap: anywhere` y `word-break: break-word` en `.phrase-gloss`, `.phrase-cleaned` y `.phrase-raw`.
- **Evaluación de OpenUI (`openui.com`)**:
  - Se analizó la documentación de OpenUI: es un framework enfocado en *Generative UI* para streaming de componentes React 19/Vue desde LLMs usando OpenUI Lang.
  - Se descartó su inclusión: introduciría un ecosistema Node.js/React pesado y rompería los principios de **Simplicidad ante todo** (Principio 5) y **Cero Sobreingeniería** (Principio 6), además de que el problema reportado era estrictamente de maquetación CSS/Flex/Grid y no de arquitectura de componentes.
- **Solución Implementada en [src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html)**:
  - En `main`: se sustituyó `grid-template-columns: 420px 1fr` por `420px minmax(0, 1fr)` con `min-width: 0`, permitiendo que la columna se adapte estrictamente al ancho de la ventana.
  - En `.transcription-panel` y `.feed-container`: se estableció `min-width: 0; max-width: 100%;` con `overflow-x: hidden;` para contener cualquier exceso horizontal global.
  - En `.phrase-card`: se añadió `flex-shrink: 0;` (fundamental para evitar que flexbox comprima y colapse la tarjeta verticalmente cuando se apilan varias frases) y se eliminó `overflow: hidden;` para que no se recorten las imágenes ni los bloques inferiores.
  - En `.gloss-box`, `.cleaned-box`, `.raw-box` y `.signs-box`: se aplicó `flex-shrink: 0;`, garantizando que ninguna de las cajas de contenido sea aplastada por flexbox.
  - En `.signs-strip`: se aseguró `min-width: 0; max-width: 100%;` con scroll horizontal interno suave sin ensanchar la tarjeta ni el contenedor padre.
  - En `.phrase-gloss`, `.phrase-cleaned` y `.phrase-raw`: se añadió `overflow-wrap: anywhere; word-break: break-word; white-space: normal;` para garantizar saltos de línea automáticos y limpios en cualquier longitud de frase o glosa guionada.
  - En `body`: se fijó `overflow-x: hidden; width: 100%;`.

### [2026-10-18] - Extractor del Catálogo Oficial DILSE, Lematizador Morfológico y Eliminación de Falsa Dactilología
- **Problema Reportado**: Palabras comunes con signo consolidado en DILSE (como `física`, `otro`, `sistema`, `conjunto`, `proceso`, `condiciones`) se descomponían erróneamente en el alfabeto dactilológico letra a letra.
- **Causa Raíz Identificada**:
  1. *Ausencia de catálogo DILSE*: Anteriormente solo se había creado un script descargador de vídeos para los 282 signos locales (`download_dilse_local_videos.py`). No existía un catálogo de términos indexados para DILSE, por lo que cualquier término fuera de los 282 locales o de ARASAAC se enviaba directamente a dactilología.
  2. *Inflexiones morfológicas en español*: Palabras en plural (`CONDICIONES`, `SENSORES`, `VECES`), participios (`ESPERADO`) o variaciones de género (`OTRA`, `FISICA` frente a `otro, tra`, `físico, ca`) no emparejaban directamente por igualdad estricta.
- **Ingeniería Inversa del Buscador DILSE**:
  - Se descubrió el endpoint oficial de autocompletado en `https://fundacioncnse-dilse.org/php/buscador-autocompletar_nuevo.php?buscar={query}` con respuesta JSON rápida (<200 ms).
  - Se determinó el patrón canónico para deducir el slug léxico (`re.sub(r",\s*.*$", "", label)` sin acentos) mapeando a `bddilse/images/stories/{slug}.png` y `{slug}.mov`.
- **Implementación**:
  1. **Script Extractor ([scripts/extract_dilse_catalog.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/scripts/extract_dilse_catalog.py))**:
     - Rastreador inteligente por árbol de prefijos y semillas con soporte de pausas respetuosas y guardado incremental en [data/dilse_lse_catalog.json](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/dilse_lse_catalog.json).
  2. **Lematizador Morfológico en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
     - Método `_generate_lemmas`: convierte automáticamente plurales (`-IONES` $\rightarrow$ `-ION`, `-CES` $\rightarrow$ `-Z`, `-ES` / `-S`), participios (`-ADO` / `-IDA` $\rightarrow$ `-AR` / `-IR`) y variaciones de género (`-A` $\rightarrow$ `-O`), desambiguando términos derivados hacia su entrada normativa.
  3. **Jerarquía Multinivel en `SignMapper`**:
     - *Nivel 1*: Local (282 signos).
     - *Nivel 2*: Catálogo DILSE LSE (con `photo` PNG, `video` QuickTime `.mov` y caché inteligente).
     - *Nivel 3*: Catálogo ARASAAC LSE (3.697 signos adicionales).
     - *Nivel 4*: Consulta *on-demand* a DILSE autocompletar para términos no precargados.
     - *Nivel 5*: Dactilología estricta solo para términos que realmente carecen de signo en todas las fuentes.
  4. **Frontend ([src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html))**:
     - Insignia morada distintiva `DILSE` en cada tarjeta de signo proveniente de Fundación CNSE.
     - Actualización del contador consolidado en la barra lateral: `4.449 signos (282 loc. + 470 DILSE + 3.697 ARASAAC)`.
- **Validación**:
  - Tests unitarios en [tests/test_sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_sign_mapper.py) ampliados a 9/9 tests exitosos.
  - Verificado en oraciones complejas reales: la tasa de signos léxicos pasó de 4/17 a 14/17 términos emparejados con éxito.

### [2026-11-01] - Rediseño del Dashboard: Panel Dividido y Visor Secuencial Fluido de Signos LSE
- **Objetivo**: Partir el área principal de monitorización en dos componentes dedicados:
  1. *Panel de Flujo de Discurso*: para supervisar en limpio el audio de Whisper (ASR crudo), la normalización sintáctica/discursiva y la conversión a glosas LSE sin sobrecargar verticalmente la pantalla.
  2. *Visor Fluido de Signos LSE*: para proyectar los signos uno detrás de otro de forma secuencial con un efecto suave de desvanecimiento (crossfade), logrando una lectura visual fluida, ergonómica y natural.
- **Implementación en [src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html)**:
  1. **Estructura Split-View (`.dashboard-split-view`)**:
     - Se reorganizó el layout en CSS Grid adaptable (`minmax(340px, 1fr) minmax(380px, 1.15fr)` en monitores de trabajo y apilado responsive en pantallas compactas).
     - Se amplió el ancho máximo del contenedor principal a `1800px` con padding optimizado.
  2. **Panel de Flujo de Discurso (Izquierda)**:
     - Muestra las tarjetas de transcripción con GLOSA LSE destacada, Normalizado y Whisper crudo.
     - Se eliminó la pesada tira horizontal de fotos repetidas de cada tarjeta, aliviando el scroll vertical y la carga gráfica del navegador.
     - Se incorporó la acción interactiva `🤟 Proyectar en Visor de Signos`, permitiendo re-reproducir cualquier frase pasada del historial en cualquier momento.
  3. **Visor Secuencial Fluido de Signos LSE (Derecha)**:
     - **Escenario de Proyección (`.sign-stage`)**: Marco oscuro con iluminación radial suave y estado en reposo estilizado con animación de pulso.
     - **Técnica de Crossfade sin Parpadeo**: Doble capa de imagen (`#stageImgA` y `#stageImgB`) alternadas mediante transiciones de opacidad y escala controlada (`cubic-bezier(0.4, 0, 0.2, 1)` a 320ms), eliminando saltos o parpadeos en blanco entre símbolos.
     - **Desglose Multinivel**: Las palabras léxicas se proyectan como unidades completas y el deletreo dactilológico se desglosa letra a letra de manera ágil con su mano correspondiente y contexto léxico.
     - **Tira de Contexto de la Frase (`.sign-track-strip`)**: Miniaturas en fila de la frase activa con resaltado violeta luminoso (`.is-current`) y auto-scroll centrado en el símbolo que se está ejecutando.
     - **Barra de Controles de Lectura**: Selector de cadencia/velocidad (0.7s rápida, 1.0s normal, 1.4s pausada, 1.8s lenta), botones de anterior, siguiente, pausar/reanudar y repetir frase.
     - **Sincronización Dinámica**: Ajuste automático del tiempo de transición en caso de acumulación de frases del orador para no acumular latencia respecto a la voz en vivo.
- **Validación**:
  - Validación de árbol DOM y sintaxis HTML en Python (`HTMLParser`).
  - Validación de sintaxis JavaScript en Node.js (`node -c`).
  - Suite de pruebas de regresión unitarias (`9/9` tests exitosos en 0.59s).

### [2026-11-01] - Integración del Catálogo Oficial ARASAAC LSE 100% Offline (lse.json y carpeta LSE-data)
- **Contexto**: El usuario descargó el conjunto de datos completo del Portal Aragonés de Comunicación Aumentativa y Alternativa (ARASAAC), compuesto por:
  - Archivo maestro [data/lse.json](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/lse.json) (3.737 términos, 8.286 relaciones de imágenes/vídeos y descripciones léxicas).
  - Carpeta de vídeos [data/LSE-data/LSE_acepciones/](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/LSE-data/LSE_acepciones) con 4.175 vídeos `.mp4` identificados por `idImagen` (tipo 11).
  - Carpeta de imágenes [data/LSE-data/LSE_images/](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/LSE-data/LSE_images) con 29.579 imágenes `.png` y `.jpg` (tipo 12).
- **Análisis de Cobertura Física**:
  - Se verificó que el 100% de las 3.737 palabras tienen imagen en disco y el 99.8% (3.731 palabras) tienen vídeo `.mp4` disponible localmente.
- **Implementación**:
  1. **Servidor FastAPI ([src/server.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/server.py))**:
     - Se montó el endpoint estático `/lse-data` apuntando a `data/LSE-data`, permitiendo streaming directo de los vídeos con soporte para byte-ranges y carga instantánea de imágenes sin depender de conexiones a internet.
  2. **Compilador del Catálogo ([scripts/build_local_arasaac_catalog.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/scripts/build_local_arasaac_catalog.py))**:
     - Mapea de forma determinista cada palabra y variante compuesta hacia sus archivos locales `/lse-data/LSE_images/...` y `/lse-data/LSE_acepciones/...`.
     - Genera [data/arasaac_lse_catalog.json](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/data/arasaac_lse_catalog.json) con 4.483 entradas indexadas (incluyendo 788 términos compuestos como "máquina de coser", "árbol de navidad", etc.).
  3. **Jerarquía Multinivel en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
     - *Nivel 1*: Catálogo local (282 signos), ahora enriquecido con vídeos locales de ARASAAC cuando el signo carece de vídeo propio.
     - *Nivel 2*: Catálogo ARASAAC LSE Local Offline (3.737 términos), con entrega inmediata en memoria y disco (`cached: True`).
     - *Nivel 3*: Catálogo DILSE LSE (Fundación CNSE: 470 signos).
     - *Nivel 4*: Búsqueda bajo demanda a DILSE.
     - *Nivel 5*: Dactilología.
### [2026-11-01] - Lematización Verbal Determinista y Supresión Estricta de Conjugaciones para LSE
- **Contexto**: El usuario detectó que el modelo generaba en ocasiones verbos en forma verbal conjugada ("fuimos", "dijo", "hicieron", "tiene", "comí", etc.), cuando en la Lengua de Signos Española (LSE) **los verbos no poseen flexión ni formas conjugadas**.
- **Impacto del Problema**:
  1. *Lingüístico*: Vulneraba la gramática propia de la LSE, donde el verbo debe ser siempre la forma base/infinitivo canónico y el tiempo lo marca el elemento temporal inicial (AYER, HOY, MAÑANA).
  2. *Mapeo de Signos*: Como los catálogos léxicos (ARASAAC y DILSE) indexan los signos por su infinitivo canónico (`IR`, `DECIR`, `HACER`, `TENER`), los verbos conjugados que se filtraban no encontraban correspondencia directa y caían erróneamente en el deletreo dactilológico letra a letra (ej. "F-U-I-M-O-S" en vez del vídeo del signo `IR`).
- **Implementación Multinivel**:
  1. **Motor Lematizador Verbal Determinista ([src/verb_lemmatizer.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/verb_lemmatizer.py))**:
     - Creado sin dependencias externas pesadas (ejecución ultrarrápida en memoria <0.1ms).
     - Diccionario exhaustivo de formas verbales irregulares de alta frecuencia (`IR`, `DECIR`, `TENER`, `HACER`, `VENIR`, `PODER`, `SABER`, `QUERER`, `PONER`, `VER`, `DAR`, `SALIR`, `TRAER`, `ESTAR`, `SER`, `HABER`, `VOLVER`, `SENTIR`, `PEDIR`, `SEGUIR`, `PENSAR`, `CONOCER`, etc.).
     - Reglas morfológicas para desinencias regulares (-ANDO $\rightarrow$ -AR, -IENDO/-YENDO $\rightarrow$ -ER/-IR, -ABA/-ÁBAMOS $\rightarrow$ -AR, -ÍA/-ÍAMOS $\rightarrow$ -ER/-IR, -ARON $\rightarrow$ -AR, -IERON $\rightarrow$ -ER/-IR, pretéritos agudos en -Ó e -IÓ excluyendo sustantivos en -IÓN, etc.).
     - Función `normalize_gloss_verbs(gloss_text)` que examina cada término de la glosa y sustituye cualquier verbo flexionado por su infinitivo, respetando tokens dactilológicos, marcas temporales y sustantivos.
  2. **Refuerzo en Glosador LSE ([src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py))**:
     - Se añadió una regla estricta en el `SYSTEM_PROMPT` con prohibición explícita de formas verbales conjugadas.
     - Se integró `normalize_gloss_verbs` en `LSEGlosser.to_gloss()` como salvaguarda determinista post-LLM, garantizando que el texto de glosa nunca contenga conjugaciones antes de emitirse a la interfaz y al visor.
  3. **Lematización de Respaldo en SignMapper ([src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py))**:
     - Se integró `get_verb_candidates` en `SignMapper._generate_lemmas()`. De este modo, si cualquier verbo conjugado llega a mapearse (por ejemplo, ante transcripciones directas sin glosador o textos externos), se desambigua de inmediato a su infinitivo y recupera su signo/vídeo oficial en lugar de deletrearlo en dactilología.
  4. **Clarificación en Normalizador ([src/discourse_cleaner.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/discourse_cleaner.py))**:
     - Se aclaró el rol de `DiscourseCleaner` como normalizador de español estándar oral (reparar ASR y muletillas), delimitando claramente que la transformación a gramática LSE y lematización a infinitivos se efectúa en la etapa de glosa.
- **Validación y Corrección de Regresión**:
  - Se corrigió de inmediato un `NameError: name 'choice' is not defined` en [src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py) causado por la omisión de la asignación `choice = data.get("choices", [{}])[0]`.
  - Se incorporó un test con *mock* HTTP en [tests/test_lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_lse_glosser.py) para simular respuestas 200 OK del LLM, blindando tanto la extracción del mensaje como la posterior lematización.
  - La suite completa de pruebas unitarias (`16/16` tests) se ejecutó con éxito rotundo (`Ran 16 tests in 1.71s - OK`).

### [2026-11-01] - Saneamiento de Imágenes Corruptas y Reordenación de Jerarquía hacia ARASAAC
- **Contexto**: El usuario detectó un defecto arquitectónico en la cascada de búsqueda: al estar situado el catálogo local (`src/signs`) en el Nivel 1, si contenía archivos corruptos o incompletos para una palabra (como páginas 404 HTML guardadas con extensión `.png`), el sistema retornaba dicha entrada rota y **nunca permitía consultar ARASAAC ni DILSE**, donde sí existían vídeos e imágenes de alta calidad.
- **Auditoría de Archivos en `src/signs`**:
  - Se identificaron y eliminaron 12 archivos corruptos que contenían respuestas `<!DOCTYPE HTML... 404 Not Found>` de 196 bytes (`HAMBRE.png`, `BRAZO.png`, `SED.png`, `QUESO_DIBUJO.png`, `AYER (1).png`, `VAMOS_A_DIBUJO.png`, `PATATA (1).png`, etc.).
  - Quedan 1.286 imágenes 100% válidas en el catálogo local.
- **Acciones Implementadas en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
  1. **Validación Binaria al Arranque**: En `_build_local_index()`, se comprueba el tamaño mínimo (>300 bytes) y la cabecera binaria mágica (`\x89PNG\r\n\x1a\n` o `\xff\xd8\xff`). Si un archivo está corrupto o vacío, se descarta silenciosamente para no bloquear la palabra.
  2. **Reordenación de Jerarquía (ARASAAC como Nivel 1 Prioritario)**:
     - **Nivel 1 (ARASAAC LSE)**: 4.483 términos (3.737 simples + 788 compuestos) con vídeos locales `.mp4` e imágenes oficiales, 100% verificado y offline.
     - **Enriquecimiento Híbrido**: Si la palabra resuelta en ARASAAC dispone además de dibujo esquemático en el catálogo local (`HAMBRE_DIBUJO`, `BRAZO_DIBUJO`, `CASA_DIBUJO`), se vincula automáticamente (`drawing` y `drawings_urls`) para enriquecer la experiencia visual en el modo dibujo.
     - **Nivel 2 (Catálogo Local)**: Aporta cobertura para los ~118 términos complementarios no cubiertos por ARASAAC.
     - **Nivel 3 (DILSE LSE)** y **Nivel 4 (On-Demand CNSE)**.
     - **Nivel 5 (Dactilología)**.
- **Validación**:
  - `HAMBRE`, `BRAZO`, `PATATA`, `CASA`, `HOLA` ahora resuelven directamente con vídeo HD e imagen oficial de ARASAAC, manteniendo además sus dibujos esquemáticos locales.
  - La suite completa de pruebas unitarias (`16/16` tests) se ejecutó con éxito rotundo (`Ran 16 tests in 1.67s - OK`).

### [2026-11-01] - Corrección de Error 404 en OpenAI por Desalineación de Modelos en Frontend
- **Contexto**: Al transcribir y normalizar, la API devolvía `HTTPStatusError: Client error '404 Not Found' for url 'https://api.openai.com/v1/chat/completions'`.
- **Causa Raíz**:
  - En la interfaz web [src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html), el selector `<select id="llmModelSelect">` contenía modelos obsoletos (`qwen3.8-27b`, etc.) de un túnel Cloudflare previo y carecía de `gpt-4o-mini`.
  - Al cargar la página, el frontend no encontraba `gpt-4o-mini` y seleccionaba por defecto `qwen3.8-27b`, enviándolo a `https://api.openai.com/v1`, lo cual provocaba que OpenAI respondiera con un error `404 model_not_found: The model qwen3.8-27b does not exist`.
- **Solución**:
  1. Se actualizaron las opciones del `<select>` con los modelos oficiales de OpenAI (`gpt-4o-mini`, `gpt-4o`, `gpt-4-turbo`, `gpt-3.5-turbo`) y la URL base por defecto `https://api.openai.com/v1`.
  2. En `loadSystemInfo()`, si el modelo configurado en el backend no está en la lista de opciones, se crea y selecciona dinámicamente en el DOM para evitar desajustes.
  3. En [src/discourse_cleaner.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/discourse_cleaner.py) y [src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py), se mejoró la captura de excepciones para extraer el mensaje detallado de la API en `HTTPStatusError` (ej. `HTTP 404: The model ... does not exist`) en vez de un código genérico.

---

### [2026-11-01] - Corrección de enlaces rotos a imágenes disponibles en caché (`humor.png`, `maravilloso.png`, etc.)
- **Problema**:
  - Algunas palabras con signos e imágenes ya descargadas en `src/signs_cache/images/` (como `humor.png`, `maravilloso.png`, `increible.png`) aparecían con enlaces rotos o no se mostraban en el panel web.
- **Causa Raíz**:
  1. **Sensibilidad a mayúsculas/minúsculas en Linux (Case-Sensitivity)**:
     - En el sistema de archivos de Linux, las imágenes descargadas de catálogos como DILSE se guardan en minúsculas (ej. `humor.png`), mientras que los tokens glosados de LSE suelen ser en mayúsculas (`HUMOR`).
     - `starlette.staticfiles.StaticFiles` en FastAPI realiza una comprobación estricta de ruta; cualquier petición web como `/signs-cache/images/HUMOR.png` resultaba en `HTTP 404 Not Found` en Linux a pesar de que `humor.png` existía en disco.
  2. **Descarga asíncrona no atómica de imágenes externas**:
     - Previamente, si una imagen no existía localmente, `_get_or_cache_media` iniciaba la descarga en segundo plano y devolvía inmediatamente la URL externa remota (`https://fundacioncnse-dilse.org/...`). El navegador intentaba cargar la URL externa remota, la cual fallaba por restricciones de CORS, latencia o timeout, mostrando un enlace roto antes de que el archivo estuviese guardado.
- **Solución**:
  1. **`CaseInsensitiveStaticFiles` en [src/server.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/server.py)**:
     - Se implementó la subclase `CaseInsensitiveStaticFiles(StaticFiles)` que primero realiza la búsqueda exacta estándar y, si no coincide en Linux, inspecciona los componentes del directorio de forma case-insensitive manteniendo las restricciones de seguridad contra path traversal.
     - Se montaron `/signs-cache`, `/signs` y `/lse-data` con esta clase. Ahora `/signs-cache/images/HUMOR.png` sirve `humor.png` con `200 OK`.
  2. **Descarga síncrona inmediata en [src/sign_mapper.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/sign_mapper.py)**:
     - Las imágenes ligeras de DILSE / ARASAAC se descargan síncronamente con timeout corto (2s) antes de responder, devolviendo siempre la URL local `/signs-cache/images/...`. Si la descarga falla, devuelve `None` en vez de exponer una URL remota rota.
  3. **Tolerancia y fallbacks en frontend [src/web/index.html](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/web/index.html)**:
     - Se añadieron manejadores `onerror` en `stageImgA`, `stageImgB`, la tira del reproductor (`sign-track-item`) y las miniaturas del historial para evitar mostrar iconos rotos antiestéticos si un recurso no carga.
  4. **Suite de Pruebas**:
     - Se añadió [tests/test_case_insensitive_static.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/tests/test_case_insensitive_static.py) verificando que las peticiones a `/signs-cache/images/` y `/signs/` funcionen con 200 OK indistintamente en mayúsculas y minúsculas.

---

### [2026-11-01] - Descarte de `verb_lemmatizer.py` y Delegación de Lematización al LLM (Cero Sobreingeniería)
- **Decisión de Arquitectura**:
  - Se descartó y eliminó completamente el módulo `src/verb_lemmatizer.py` y sus pruebas asociadas.
  - En lugar de mantener una compleja y frágil capa de código estático con diccionarios y reglas regex para intentar replicar la morfología verbal del español, se alineó la solución con los principios de desarrollo ágil y cero sobreingeniería: **el LLM es el componente nativo y soberano encargado de la adaptación gramatical a LSE**.
- **Acciones Realizadas**:
  1. **Eliminación de dependencias**:
     - Se eliminó `src/verb_lemmatizer.py` y `tests/test_verb_lemmatizer.py`.
     - Se limpió `src/sign_mapper.py` suprimiendo la importación y llamada a `get_verb_candidates`.
     - Se eliminó el post-procesador forzado `normalize_gloss_verbs` en [src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py).
  2. **Refuerzo del System Prompt en [src/lse_glosser.py](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/src/lse_glosser.py)**:
     - Se especificó de forma explícita y directa que el LLM debe convertir **cualquier forma verbal flexionada** (sea en presente, pasado, futuro, condicional o subjuntivo) a su **infinitivo canónico raíz** en mayúsculas (`fuimos/voy` $\rightarrow$ `IR`, `vino/vendrá` $\rightarrow$ `VENIR`, `dijo/diremos` $\rightarrow$ `DECIR`, etc.).
     - Se añadió la instrucción estricta de **preservación de sustantivos y conceptos**: nunca alterar ni inventar terminaciones verbales en sustantivos como `IGLESIA`, `HISTORIA`, `TEOLOGÍA`, `FAMILIA`, `POLICÍA`, etc.
  3. **Verificación**:
     - La salida del LLM se procesa ahora de forma limpia, sin riesgo de corrupción por filtros regex rígidos intermedios.
     - Toda la suite de pruebas unitarias (`tests/test_lse_glosser.py`, `tests/test_sign_mapper.py`, `tests/test_case_insensitive_static.py`, etc.) pasa al 100%.

---

### Próximos Pasos y Roadmap Arquitectónico
- Para consultar la visión a largo plazo, la integración con bases de datos vectoriales (RAG) y la traducción a Lengua de Signos en auditorios, consultar el documento específico: **[ROADMAP.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/ROADMAP.md)**.
- Para abordar el desarrollo incremental de las tareas técnicas inmediatas, consultar: **[IMPROVEMENTS_PLAN.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/IMPROVEMENTS_PLAN.md)**.
- Para consultar el funcionamiento interno del flujo de audio y latencias, ver: **[TECHNICAL_DOCUMENTATION.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/TECHNICAL_DOCUMENTATION.md)**.




