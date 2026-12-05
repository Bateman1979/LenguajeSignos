# Sistema de Transcripción de Voz en Tiempo Real y LSE

Aplicativo modular en Python para captura de audio desde micrófono, detección de actividad de voz (VAD neuronal), transcripción continua del habla en tiempo real (100% offline y local con `faster-whisper`), y normalización discursiva con LLM para Lengua de Signos Española (LSE).

Diseñado bajo los principios de simplicidad, arquitectura limpia y crecimiento incremental.

---

## Estructura del Proyecto

```text
LenguajeSignos/
├── DIARY.md                   # Diario de desarrollo con registro de hitos y decisiones
├── TECHNICAL_DOCUMENTATION.md # Documentación técnica exhaustiva del pipeline y tiempos
├── IMPROVEMENTS_PLAN.md       # Plan maestro de mejoras arquitectónicas ordenadas
├── ROADMAP.md                 # Visión y fases futuras del proyecto
├── README.md                  # Documentación y guía de uso rápido
├── requirements.txt           # Dependencias fijadas del entorno
├── config.py                  # Única fuente de la verdad para parámetros de audio, VAD, Whisper y LLM
├── main.py                    # Punto de entrada único del servidor web
├── src/
│   ├── audio_capture.py       # Captura de audio en streaming (PipeWire / ALSA)
│   ├── audio_buffer.py        # Búfer maestro continuo circular (ContinuousAudioRingBuffer)
│   ├── vad.py                 # Silero VAD neuronal (segmentación inteligente de habla y pausas)
│   ├── system_detector.py     # Detección agnóstica de hardware (CUDA/CPU) y micrófonos
│   ├── transcriber.py         # Inferencia local con faster-whisper (GPU/CPU)
│   ├── discourse_cleaner.py   # Normalización discursiva con LLM para LSE
│   ├── engine_service.py      # Orquestador del motor (productor-consumidor desacoplado)
│   ├── server.py              # Servidor FastAPI y WebSockets
│   └── web/
│       └── index.html         # Panel de control web interactivo
└── tests/
    └── test_audio.py          # Pruebas de integración de componentes
```

---

## Requisitos y Configuración

El entorno utiliza el entorno virtual `.venv` configurado en el proyecto.

Para activar el entorno virtual:

```bash
source .venv/bin/activate
```

La configuración por defecto se define en `config.py`, que actúa como la **única fuente de la verdad** para parámetros de audio, umbrales de VAD, modelo de Whisper y conexión al LLM.

---

## Cómo Ejecutar el Aplicativo

Inicia el servidor local y accede al Panel de Control Web interactivo con selector de micrófonos, vúmetro en tiempo real, selector dinámico de modelos Whisper (CPU/GPU) y normalizador LLM para LSE:

```bash
.venv/bin/python main.py
```

Opcionalmente puedes indicar otro puerto si lo necesitas:

```bash
.venv/bin/python main.py --port 8000
```

Luego abre en tu navegador:
```
http://localhost:8000
```

Desde el panel interactivo podrás:
- Seleccionar el micrófono activo del sistema.
- Cargar o cambiar en caliente el modelo de Whisper (`base`, `small`, `large-v3-turbo`, etc.) y el dispositivo (`cpu` o `cuda`).
- Ajustar el tiempo de silencio de cierre de frase y el límite máximo de duración.
- Habilitar la corrección discursiva con LLM configurando la API Key y el modelo.
- Iniciar y detener la sesión con monitoreo en directo.

---

## Ejecutar Pruebas

Para verificar que el capturador, el detector Silero VAD y el modelo de IA funcionan correctamente:

```bash
.venv/bin/python tests/test_audio.py
```
