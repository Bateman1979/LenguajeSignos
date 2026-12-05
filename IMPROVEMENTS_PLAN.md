# Plan de Acción y Mejoras Arquitectónicas

> **Propósito del Documento**:  
> Este documento sirve como guía técnica estructurada para la optimización y robustecimiento incremental del sistema de transcripción en tiempo real y adaptación para Lengua de Signos Española (LSE).  
> Cada tarea está diseñada para ser abordada de forma aislada, modular y verificable por un asistente de desarrollo IA.

---

## Índice de Mejoras

1. [Protocolo de Trabajo para Agentes IA](#protocolo-de-trabajo-para-agentes-ia)
2. [Prioridad 1 (Alta): Pipeline Desacoplado con Búfer Maestro Continuo (Ring Buffer) y Timestamps](#1-prioridad-1-alta-pipeline-desacoplado-con-búfer-maestro-continuo-ring-buffer-y-timestamps)
3. [Prioridad 2 (Media): Captura de Audio Multiplataforma y Agnóstica (Preparación Windows/Docker)](#2-prioridad-2-media-captura-de-audio-multiplataforma-y-agnóstica-preparación-windowsdocker)
4. [Prioridad 3 (Media): Persistencia Local de Configuración del Gestor](#3-prioridad-3-media-persistencia-local-de-configuración-del-gestor)
5. [Prioridad 4 (Baja): Suite de Pruebas Automatizadas y Validación Continua](#4-prioridad-4-baja-suite-de-pruebas-automatizadas-y-validación-continua)

---

## Protocolo de Trabajo para Agentes IA

Cualquier agente IA que retome este proyecto debe seguir este flujo sin saltarse ningún paso:

1. **Aislamiento de Tarea**: Elegir una sola prioridad a la vez. No mezclar refactorizaciones de distintos módulos en un mismo ciclo.
2. **Propuesta Previa Obligatoria**: Antes de editar código en caliente, explicar brevemente al usuario la estrategia técnica y los ficheros afectados.
3. **Cero Regresiones**: Comprobar que el arranque con `.venv/bin/python main.py --web` y el flujo por WebSocket hacia la interfaz sigan funcionando sin romper dependencias.
4. **Comentarios y Documentación**:
   - Todo el código nuevo debe contener comentarios concisos y claros en **castellano**.
   - Tras completar y validar la mejora, cambiar el estado en la tabla de este documento (`⏳ Pendiente` $\rightarrow$ `✅ Completado`).
   - Registrar un resumen en [DIARY.md](file:///home/valentin/Escritorio/Proyectos/LenguajeSignos/DIARY.md).

---

## 1. Prioridad 1 (Alta): Pipeline Desacoplado con Búfer Maestro Continuo (Ring Buffer) y Timestamps

### 📌 Diagnóstico Actual
Actualmente en `src/engine_service.py`:
1. El hilo de captura lee fragmentos de 100 ms y los apila en un búfer (`audio_buffer.append(chunk)`).
2. Aunque las muestras son matemáticamente contiguas, apilar y concatenar bloques discretos genera dependencia del scheduler del sistema operativo (riesgo de micro-jitter en uniones). Además, Whisper y el LLM corren en el mismo hilo, bloqueando la lectura del micrófono y congelando el vúmetro mientras dura la inferencia (~0,6 - 1,5 s).

### 🎯 Objetivo
Desacoplar la captura del análisis e inferencia mediante un **Búfer Maestro Continuo (*Ring Buffer*) en memoria** con indexación por marcas de tiempo (*timestamps*):
- La captura vierte el audio de forma ininterrumpida en una cinta continua circular.
- Silero VAD identifica los instantes exactos de inicio ($T_{\text{inicio}}$) y fin ($T_{\text{fin}}$) de cada frase.
- Se extrae una rebanada (*slice*) pura y continua del audio maestro sin ensamblados intermedios.
- Un hilo de inferencia asíncrono procesa Whisper y el LLM sin afectar a la captura.

### 🛠️ Pasos de Implementación
1. **Implementar `ContinuousAudioRingBuffer` en memoria (`src/audio_buffer.py` o módulo interno):**
   * Búfer circular prealocado (ej. últimos 30 segundos a 16 kHz = 480.000 muestras `float32`).
   * Puntero monotónico lineal absoluto (`total_samples_written`).
   * Métodos seguros contra concurrencia:
     - `write(samples: np.ndarray)`: Escribe el flujo continuo sin pausas.
     - `slice(start_sample: int, end_sample: int) -> np.ndarray`: Extrae el audio real continuo entre dos índices exactos.
2. **VAD con Timestamps e Índices de Muestra:**
   * El hilo de análisis calcula el vúmetro y evalúa probabilidad de habla con Silero VAD.
   * Al detectar habla tras reposo, anota la muestra de inicio: `start_idx = current_sample - pre_buffer_samples` (preservando 600 ms de fonación previa).
   * Al acumular 1.0 s de silencio continuo, anota la muestra de fin: `end_idx = current_sample`.
   * Extrae la rebanada real contigua del Ring Buffer y la deposita en una cola de inferencia:
     ```python
     phrase_audio = ring_buffer.slice(start_idx, end_idx)
     inference_queue.put(phrase_audio)
     ```
3. **Hilo Consumidor de Inferencia (`_inference_worker`):**
   * Consume `phrase_audio` de la cola.
   * Ejecuta `transcriber.transcribe(phrase_audio)` sobre audio 100% continuo.
   * Ejecuta `cleaner.clean(text)`.
   * Emite el evento WebSocket final (`transcription`) a los clientes web.
4. **Control de concurrencia y parada limpia:**
   * Al detener el motor (`engine.stop()`), sincronizar ambos hilos y vaciar buffers sin bloquear el servidor.

### ✅ Criterios de Aceptación
- El audio que llega a Whisper procede de un recorte continuo directo del búfer maestro, eliminando cualquier manipulación por trozos sueltos.
- Durante la transcripción de una frase larga o llamada al LLM, el vúmetro en la UI web responde en tiempo real con 0 micro-cortes.
- Si el orador encadena varias frases seguidas, ninguna pierde su ataque inicial ni sufre retraso acumulativo.

---

## 2. Prioridad 2 (Media): Captura de Audio Multiplataforma y Agnóstica (Preparación Windows/Docker)

### 📌 Diagnóstico Actual
`src/audio_capture.py` invoca subprocesos del sistema Linux mediante `pw-record` (PipeWire) y `arecord` (ALSA). No es compatible de forma nativa con Windows ni macOS, y dificulta la creación de ejecutables `.exe` o despliegues en contenedores Docker sin paso de sockets.

### 🎯 Objetivo
Hacer la captura de audio 100% agnóstica al sistema operativo utilizando librerías estándar nativas (`sounddevice`), conservando PipeWire/ALSA como alternativa para Linux headless.

### 🛠️ Pasos de Implementación
1. **Implementar backend primario `sounddevice` en `AudioCapture`:**
   * Utilizar `sounddevice.InputStream` con callback de bajo retardo.
   * Enumerar dispositivos de entrada con `sounddevice.query_devices()` para listar micrófonos de manera idéntica en Windows (WASAPI/MME) y Linux (ALSA/Pulse/PipeWire).
2. **Mecanismo de fallback transparente:**
   * Si `sounddevice` está disponible $\rightarrow$ Usar backend nativo `sounddevice`.
   * Si falla en Linux por permisos o configuración de servidor de sonido $\rightarrow$ Conmutar automáticamente a `pw-record` / `arecord`.

### ✅ Criterio de Aceptación
- La detección y captura de dispositivos de audio funciona de forma transparente tanto en Linux como en Windows sin requerir binarios externos de sistema.

---

## 3. Prioridad 3 (Media): Persistencia Local de Configuración del Gestor

### 📌 Diagnóstico Actual
Actualmente, los ajustes seleccionados por el operador en el panel web (micrófono elegido, modelo de Whisper, modelo de LLM, API Key, tiempo de pausa VAD) residen solo en memoria o requieren editar manualmente el archivo `config.py`. Al reiniciar el servidor, la web vuelve a los valores predeterminados del código.

### 🎯 Objetivo
Permitir que el panel de control guarde y cargue automáticamente las preferencias del operador en un fichero de configuración local persistente (`settings.json`).

### 🛠️ Pasos de Implementación
1. **Gestor de configuración persistente (`src/settings_manager.py`):**
   * Crear funciones para serializar y deserializar las configuraciones en un archivo local `data/settings.json` (o similar).
2. **Actualización desde la API REST (`src/server.py`):**
   * Al recibir peticiones en `/api/engine/load_model`, `/api/engine/llm_config` o al cambiar de micrófono, guardar automáticamente el nuevo estado en disco.
3. **Carga al arranque:**
   * Al iniciar `main.py --web`, cargar los valores previos guardados en `settings.json` para que el panel web aparezca exactamente como el gestor lo dejó en la última sesión.

### ✅ Criterio de Aceptación
- Al reiniciar el servidor web, el micrófono preferido, el modelo seleccionado y la API Key se mantienen guardados sin intervención manual.

---

## 4. Prioridad 4 (Baja): Suite de Pruebas Automatizadas y Validación Continua

### 📌 Diagnóstico Actual
El único test existente (`tests/test_audio.py`) está desactualizado respecto a la arquitectura actual (no valida `SileroVAD`, `DiscourseCleaner` ni los endpoints de `FastAPI`).

### 🎯 Objetivo
Disponer de una suite de pruebas rápida y reproducible para validar que futuros cambios no rompan componentes críticos.

### 🛠️ Pasos de Implementación
1. **Test unitario para `SileroVAD`:**
   * Validar que rechaza silencio puro y detecta correctamente inicio y fin de locución.
2. **Test unitario para `DiscourseCleaner`:**
   * Validar comportamiento ante texto limpio, rectificaciones, fallback local y formato de respuestas.
3. **Test de integración para FastAPI (`TestClient`):**
   * Probar que `/api/system/info`, `/api/engine/start` y `/api/engine/stop` devuelven códigos HTTP válidos sin errores de esquema.

### ✅ Criterio de Aceptación
- Ejecutar `pytest` o `python -m unittest discover tests` pasa al 100% en menos de 5 segundos.

---

## 📝 Registro de Estado de las Mejoras

| # | Mejora | Estado | Responsable / Rama |
| :-: | :--- | :---: | :---: |
| **1** | Pipeline Desacoplado con Búfer Maestro (Ring Buffer) y Timestamps | ✅ Completado | Implementado y validado |
| **2** | Captura de Audio Multiplataforma (`sounddevice`) | ⏳ Pendiente | Por iniciar |
| **3** | Persistencia de Configuración (`settings.json`) | ⏳ Pendiente | Por iniciar |
| **4** | Suite de Pruebas Automatizadas | ⏳ Pendiente | Por iniciar |
