"""
Configuración general del aplicativo de transcripción de voz en tiempo real.
Permite ajustar parámetros de audio, selección de micrófono, modelo y detección de silencio.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(env_path: Path = Path(__file__).resolve().parent / ".env") -> None:
    """Carga variables KEY=VALUE desde .env a os.environ sin sobrescribir las existentes."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()


@dataclass
class AudioConfig:
    # Frecuencia de muestreo (Whisper espera audio a 16.000 Hz)
    sample_rate: int = 16000
    # Canales de audio (1 = Mono)
    channels: int = 1
    # Formato de muestra: enteros de 16 bits
    format_str: str = "s16"
    # Duración de cada fragmento procesado en segundos (100 ms)
    chunk_duration: float = 0.1
    # ID o nombre del dispositivo de entrada (None para usar el predeterminado del sistema)
    device_target: str | None = None


@dataclass
class VADConfig:
    # Umbral de energía RMS para considerar que hay voz activa
    # 0.008 es sensible para captar consonantes suaves y voz natural a distancia normal
    energy_threshold: float = 0.008
    # Silencio mínimo en segundos tras el habla para dar por cerrada una frase
    # 1.5s garantiza que las pausas naturales de conversación no fragmenten las oraciones
    silence_duration: float = 1.5
    # Duración máxima de una frase continua en segundos antes de transcribirla
    max_phrase_duration: float = 15.0
    # Duración mínima de audio en segundos para enviar al modelo
    min_phrase_duration: float = 0.3


@dataclass
class TranscriberConfig:
    # Modelo de Whisper a utilizar: 'tiny', 'base', 'small', etc.
    model_size: str = "base"
    # Dispositivo de ejecución ('cpu' o 'cuda')
    device: str = "cpu"
    # Tipo de cuantización ('int8' para CPU, 'float16' para GPU)
    compute_type: str = "int8"
    # Idioma objetivo ('es' para español)
    language: str = "es"
    # Prompt contextual inicial para sesgo semántico / temático (None por defecto)
    initial_prompt: str | None = None
    # Palabras clave prioritarias para impulso de probabilidad / hotwords (None por defecto)
    hotwords: str | None = None


@dataclass
class LLMConfig:
    # Activar o desactivar la normalización discursiva vía API
    enabled: bool = True
    # Endpoint base de la API compatible con OpenAI
    base_url: str = "https://api.openai.com/v1"
    # Clave de API (leída desde la variable de entorno OPENAI_API_KEY)
    api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    # Modelo a utilizar (identificador técnico activo)
    model: str = "gpt-4o-mini"
    # Temperatura baja para garantizar corrección factual sin inventar contenido
    temperature: float = 0.1
    # Tiempo máximo de espera en segundos por petición
    timeout: float = 4.0

