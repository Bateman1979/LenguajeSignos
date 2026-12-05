# Documentación Técnica: Pipeline de Ingesta, VAD, ASR y Normalización LLM

> **Propósito**: Describir el ciclo de vida completo de la señal de audio en tiempo real: desde la captura en el micrófono del sistema hasta la emisión web de la frase estructurada para Lengua de Signos Española (LSE), detallando tiempos, tamaños de búfer y máquinas de estados.

---

## 1. Diagrama de Flujo y Línea Temporal

```mermaid
sequenceDiagram
    autonumber
    actor Orador as 🎙️ Hablante
    participant Capture as AudioCapture (100ms)
    participant VAD as Silero VAD (ONNX)
    participant Engine as EngineManager (Loop)
    participant Whisper as Faster-Whisper ASR
    participant LLM as DiscourseCleaner (API)
    participant UI as Panel Web (WebSocket)

    Note over Orador, Capture: Ingesta en tiempo real (16 kHz, Mono, S16)
    Orador->>Capture: Habla continua
    loop Cada 100 ms (1.600 muestras)
        Capture->>Engine: Fragmento PCM float32 [-1.0, 1.0]
        Engine->>UI: Nivel RMS (Vúmetro continuo ~10 fps)
        Engine->>VAD: process_chunk(chunk)
        VAD->>VAD: Inferencia prob. voz (>0.50) + Pre-búfer 600 ms
    end

    Note over Orador, VAD: El orador concluye la frase
    loop Silencio acumulado (silence_duration = 1.5 s de config.py)
        Capture->>VAD: Bloques sin fonación activa
    end
    VAD-->>Engine: (audio_completo, is_complete=True)

    Note over Engine, Whisper: Inferencia ASR (~150 - 400 ms en GPU)
    Engine->>UI: Estado: "Transcribiendo..."
    Engine->>Whisper: transcribe(audio, prompt, hotwords)
    Whisper-->>Engine: Texto crudo ("vamos a la... al despacho")

    Note over Engine, LLM: Normalización LLM (~250 - 600 ms)
    Engine->>LLM: clean(texto_crudo)
    LLM-->>Engine: Texto canónico ("Vamos al despacho") + Status (modified/unchanged)

    Note over Engine, UI: Publicación WebSocket
    Engine->>UI: Evento JSON completo (texto original, limpio, latencias)
    Engine->>UI: Estado: "Escuchando..."
```

### ⏱️ Desglose Temporal de una Frase Típica (Ej. 4 segundos de voz)

```
0.0s                  4.0s           5.5s               5.75s              6.10s
 |---------------------|--------------|-------------------|------------------|
   El orador habla        Silencio         Whisper ASR        LLM Normalizador   Aparición en UI
      (4.0s)              (1.5s)            (~250 ms)            (~350 ms)
   [AudioCapture + VAD]   [Corte VAD]     [faster-whisper]     [qwen3.8-27b]     [WebSocket]
```

* **Latencia total percibida**: Desde que el orador concluye su última palabra hasta ver el texto en pantalla transcurren **~2,1 segundos**:
  - `1,5 s` de pausa deliberada (`silence_duration` configurable en `config.py` para no cortar frases a mitad).
  - `~0,25 s` de transcripción en GPU.
  - `~0,35 s` de normalización del LLM.

---

## 2. Ingesta del Sonido (`src/audio_capture.py`)

### Parámetros Acústicos
* **Frecuencia de muestreo**: `16.000 Hz` (requisito estándar del procesador de características acústicas Mel de Whisper).
* **Canales**: `1` (Mono).
* **Formato nativo**: Enteros con signo de 16 bits (`s16`, little-endian).
* **Duración del bloque (*chunk*)**: `0,1 s` (100 ms).
* **Tamaño por bloque**:
  $$\text{Muestras} = 16.000 \times 0,1 = 1.600 \text{ muestras}$$
  $$\text{Bytes} = 1.600 \times 2 \text{ bytes} = 3.200 \text{ bytes por bloque}$$

### Mecanismo de Hilo Continuo
1. Se ejecuta en un hilo de fondo (`_capture_loop`).
2. Invoca el subproceso del sistema:
   - **PipeWire**: `pw-record --rate 16000 --channels 1 --format s16 --target <ID> -`
   - **ALSA (fallback)**: `arecord -q -r 16000 -c 1 -f S16_LE -t raw -D <hw:X,Y>`
3. Lee periódicamente `3.200 bytes` de `stdout`.
4. Convierte los bytes a un array NumPy `float32` escalado en el rango $[-1.0, 1.0]$ dividiendo por $32.768,0$:
   ```python
   samples = np.frombuffer(raw_data, dtype=np.int16).astype(np.float32) / 32768.0
   self.audio_queue.put(samples)
   ```

---

## 3. Detección y Segmentación de Frases (`src/vad.py` - Silero VAD)

El hilo de captura deposita continuamente las muestras en el `ContinuousAudioRingBuffer` de 30 segundos y notifica al detector Silero VAD.

### 3.1. Cálculo del Vúmetro
Se calcula la raíz del valor cuadrático medio (RMS) sobre cada bloque entrante:
$$\text{RMS} = \sqrt{\frac{1}{N} \sum_{i=1}^{N} x_i^2}$$
Este valor se despacha 10 veces por segundo vía WebSocket para animar el vúmetro del panel web de forma continua, sin interrupciones durante la inferencia de Whisper o del LLM.

### 3.2. Clasificación Neuronal con Silero VAD (`faster-whisper.vad`)
Utiliza la implementación oficial `get_speech_timestamps` de Silero VAD integrada en `faster-whisper`, adaptada para ventanas continuas de streaming:
1. **Configuración sincronizada con `config.py`**:
   - `min_silence_duration_ms`: Determinado por `vad_cfg.silence_duration` (por defecto 1.500 ms / 1,5 s).
   - `max_speech_duration_s`: Sincronizado con `vad_cfg.max_phrase_duration` (15,0 s).
   - `speech_pad_ms`: `300 ms` de margen acústico para preservar fonemas iniciales y finales.
   - `min_speech_duration_ms`: Sincronizado con `vad_cfg.min_phrase_duration` (300 ms).
   - `threshold`: `0.35` para sensibilidad óptima en voz hablada en español.

### 3.3. Segmentación y Cierre de Frases
* **Evaluación en Streaming**:
  - El VAD acumula bloques en una ventana deslizante continua (mínimo 1,0 s).
  - Al detectar habla, marca el estado `is_speaking = True`.
* **Consolidación del Turno Completo**:
  - En lugar de fragmentar oraciones en cada micro-pausa de respiración, el segmentador abarca desde el inicio del primer fonema detectado (`first_seg_start`) hasta el final de la locución (`last_seg_end`).
* **Condiciones de Cierre y Emisión**:
  - La frase se da por cerrada y se emite como segmento confirmado `[(start_sample, end_sample)]` cuando:
    1. El silencio posterior acumulado alcanza o supera `silence_duration` (1,5 s configurables).
    2. O la duración total del habla alcanza `max_phrase_duration` (15,0 s, salvaguarda contra frases infinitas).
  - El audio final se extrae limpiamente como un *slice* continuo directo del `ContinuousAudioRingBuffer`, sin concatenación manual ni riesgo de distorsión en las uniones.

---

## 4. Transcripción con Faster-Whisper (`src/transcriber.py`)

Al recibir `is_complete=True`, el audio consolidado entra directamente a Whisper:

1. **Acondicionamiento de Ganancia**:
   - Si el valor pico supera 0,95, se escala al 90% para prevenir artefactos de saturación en la red neuronal.
2. **Inferencia ASR**:
   - Motor: `faster-whisper` (`WhisperModel`) basado en CTranslate2.
   - Idioma: Forzado a español (`language='es'`).
   - Algoritmo de decodificación: `beam_size=2`, `temperature=0.0` (determinista).
   - `vad_filter=False`: Se desactiva el VAD interno de Whisper para no provocar doble recorte sobre el audio ya filtrado por Silero.
   - **Sesgo contextual y jerga**: Inyección dinámica de `initial_prompt` (guiones o actas del evento) y `hotwords` (palabras técnicas, acrónimos o nombres propios).
3. **Rendimiento**:
   - **GPU (NVIDIA RTX 2060 con `large-v3-turbo` en float16)**: **150 ms - 400 ms**.
   - **CPU (Modelo `base` en int8)**: **300 ms - 700 ms**.
4. **Acumulación de Fragmentos Semánticos**:
   - Si la frase transcrita concluye en puntos suspensivos (`...`, `…`) o coma (`,`), el sistema entiende que la idea continúa abierta.
   - Almacena el fragmento en `text_buffer` y emite un evento parcial `is_partial: True`.
   - Cuando el orador pronuncia el remate de la frase, se concatenan ambos fragmentos antes de enviarlos al normalizador.

---

## 5. Normalización Discursiva para LSE (`src/discourse_cleaner.py`)

El texto en bruto generado por Whisper se envía al modelo de lenguaje:

1. **Petición HTTP**:
   - Llamada `POST` compatible con la API de OpenAI (FreeLLMAPI / Groq con `qwen3.8-27b`).
   - Parámetros: `temperature: 0.1`, `max_tokens: 160`, `timeout: 4.0s`.
2. **Directiva del System Prompt**:
   - Suprimir muletillas orales (*"eh...", "bueno", "o sea", "digamos"*).
   - Resolver rectificaciones sobre la marcha: si el orador dijo *"vamos al salón... al salón no, a la cocina"*, retener únicamente la versión final (*"Vamos a la cocina"*).
   - No resumir ni inventar información.
   - **Regla canónica**: Si la frase original ya era limpia y sin disfluencias, devolverla idéntica sin alterar la redacción.
3. **Latencia**:
   - Con proveedores de inferencia acelerada (Groq / LPUs): **250 ms - 600 ms**.
4. **Estados Notificados**:
   - `modified`: El LLM corrigió muletillas o reestructuró la oración (se destaca en la UI en color azul: `⚡ Reestructurado LSE`).
   - `unchanged`: La API confirmó que la frase ya era canónica y no requirió cambios (se destaca en verde: `✓ Sin disfluencias`).
   - `error`: Fallo de conexión o límite de cuota (429); el sistema hace fallback al texto original de Whisper sin interrumpir la experiencia.

---

## 6. Salida y Notificación por WebSocket (`src/server.py`)

El evento consolidado final se difunde a todos los clientes web conectados:

```json
{
  "text": "vamos a... a la reunión no, al despacho",
  "cleaned_text": "Vamos al despacho",
  "is_cleaned": true,
  "status": "modified",
  "llm_error": null,
  "is_partial": false,
  "latency": 0.28,
  "llm_latency": 0.35,
  "duration": 4.20,
  "timestamp": "08:15:30"
}
```

La interfaz web añade la fila a la tabla histórica, actualiza los marcadores de latencia y vuelve a mostrar el estado `Escuchando...`.

---

## 7. Arquitectura Desacoplada: Búfer Maestro Continuo (*Ring Buffer*) y Timestamps

El sistema opera bajo un diseño desacoplado de dos hilos (Productor-Consumidor) implementado en `ContinuousAudioRingBuffer` (`src/audio_buffer.py`) y `EngineManager` (`src/engine_service.py`):

```
[Micrófono en Streaming] 
       │  (Flujo continuo e ininterrumpido en Hilo 1)
       ▼
[Búfer Maestro Continuo (Ring Buffer de 30s en RAM)] ───► Muestra absoluta #N
       │                                                               │
       ├─► [Hilo VAD Neuronal]                                         │
       │     Analiza el audio y anota timestamps exactos:              │
       │     • Muestra inicio: start_sample                            │
       │     • Muestra fin:    end_sample                              │
       │                                                               │
       └─► [Extractor de Segmento Real Contiguo] ◄─────────────────────┘
             Slice directo: audio_master[start_sample : end_sample]
             │
             └──► [Cola de Inferencia: Whisper ASR + LLM en Hilo Asíncrono 2]
```

### Principio Operativo:
1. **Captura Ciega (Hilo Productor)**: El hilo de captura solo escribe en un array circular en memoria sin conocimiento de pausas ni frases, actualizando un puntero lineal de muestras.
2. **VAD como Indexador**: Silero VAD no trocea ni almacena bloques; simplemente marca los índices de muestra donde comienza y termina cada frase.
3. **Corte Nativo (*Slice*)**: Whisper recibe un segmento de memoria contiguo extraído directamente del flujo maestro, garantizando continuidad de fase y cero artefactos acústicos.
4. **Vúmetro Reactivo**: El vúmetro se alimenta del flujo continuo a ~10 fps sin sufrir micro-pausas durante la inferencia de Whisper o del LLM.
5. **Detección de Sistema Aislada**: La clase `SystemDetector` (`src/system_detector.py`) analiza el hardware (CUDA/CPU) y los micrófonos disponibles de forma independiente, sirviendo tanto a la API REST como a la configuración del motor.

