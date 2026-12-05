# Roadmap y Arquitectura Futura: Traducción a Lengua de Signos en Auditorio

## Visión General del Proyecto
El objetivo final del sistema es traducir en tiempo real el discurso de un orador en un auditorio a **Lengua de Signos Española (LSE)** (mediante glosas y/o un avatar 3D virtual en pantalla).

En auditorios con acústica compleja (eco, distancia al micrófono, público), contar con un **guión previo de la ponencia o discurso** permite transformar un problema de transcripción abierta en un sistema de **seguimiento, anclaje y sincronización canónica**.

---

## 1. Arquitectura con Base de Datos Vectorial (RAG para ASR)

### Concepto
Ingestar el documento o guión oficial antes del evento en una base de datos vectorial local (ej. `ChromaDB` o `FAISS`) dividida en fragmentos semánticos (*chunks*) con embeddings locales ultrarrápidos (<5 ms de latencia).

### Funcionalidades Clave

1. **Corrección Semántica y Anclaje (Fuzzy Alignment)**:
   - Whisper transcribe el flujo de voz del micrófono en tiempo real.
   - La transcripción actúa como consulta (*query*) contra la base de datos vectorial.
   - Si la coincidencia supera un umbral de confianza (ej. >80%), el sistema **corrige automáticamente el texto transcrito con el texto canónico del guión oficial**, eliminando deformaciones por eco o mala vocalización.

2. **Ventana Predictiva Deslizante (*Sliding Window Prompting*)**:
   - Al identificar en qué fragmento del discurso se encuentra el orador, el sistema toma las 2 o 3 frases siguientes del guión.
   - Se inyectan dinámicamente como `initial_prompt` a Whisper para el siguiente bloque de audio.
   - Whisper "espera" escuchar esas palabras exactas, reduciendo las alucinaciones prácticamente a cero.

---

## 2. Traducción y Sincronización con Lengua de Signos (LSE)

La Lengua de Signos no es una transcripción literal palabra por palabra del español oral (posee estructura gramatical propia: Tiempo-Lugar-Objeto-Sujeto-Verbo, morfología visoespacial y clasificadores).

### Ventaja del Guión Previo:
* **Pre-traducción validada**: Antes del evento, el guión puede pre-procesarse para generar las secuencias de glosas y movimientos gestuales validados por intérpretes.
* **Whisper como 'Timeline Tracker'**: Durante la ponencia, Whisper funciona como un marcador de posición temporal: detecta qué frase está diciendo el ponente y sincroniza en pantalla la animación de signos correspondiente.
* **Detección de improvisación**: Si el orador se sale del guión (un chiste, una respuesta a una pregunta), la distancia vectorial aumenta drásticamente. El sistema conmuta automáticamente a transcripción abierta y traducción generativa en tiempo real.

---

## 3. Módulos y Fases de Implementación

```text
[ FASE 1: Transcripción Base ] (Completada)
  • Captura PipeWire / ALSA en tiempo real
  • VAD de alta sensibilidad con pre-búfer continuo
  • Motor faster-whisper local con soporte para prompt y hotwords

[ FASE 2: Interfaz de Configuración y Control ] (Completada)
  • Panel de control web agnóstico de hardware para el operador
  • Selector interactivo de micrófonos, vúmetro en vivo y selector de modelos (GPU/CPU)
  • Ingesta inicial de guión de la ponencia y palabras clave (hotwords)

[ FASE 2.5: Normalización Discursiva y Puente LSE ] (Completada)
  • Filtro de disfluencias, muletillas y autocorrecciones vía LLM ultra-rápido (FreeLLMAPI)
  • Modo comparativo en tiempo real (transcripción cruda vs texto estructurado canónico)

[ FASE 3: Motor RAG y Seguimiento de Guión ]
  • Base de datos vectorial embebida (ChromaDB / FAISS)
  • Algoritmo de alineación difusa y feedback loop de prompts

[ FASE 4: Módulo de Lengua de Signos ]
  • Generador de glosas LSE
  • Conector con avatar 3D / visualizador de signos
```
