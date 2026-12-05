"""
Módulo de Detección de Actividad de Voz (VAD) neuronal basado en el algoritmo
oficial de faster-whisper (get_speech_timestamps).
Opera sobre ventanas continuas del Ring Buffer maestro en streaming,
respetando el contexto acústico del modelo, cortando inteligentemente en micro-pausas
y garantizando cero pérdida de audio entre segmentos contiguos.
"""

import numpy as np
from faster_whisper.vad import get_speech_timestamps, VadOptions
from config import VADConfig


class SileroVAD:
    """
    Detector y segmentador de voz oficial de faster-whisper adaptado para streaming.
    Evalúa ventanas de audio continuas y emite los intervalos [start, end]
    cerrados sin mutilar palabras ni perder fonemas en micro-silencios.
    """

    def __init__(self, config: VADConfig, sample_rate: int = 16000, chunk_duration: float = 0.1):
        self.config = config
        self.sample_rate = sample_rate
        self.chunk_duration = chunk_duration

        # Parámetros oficiales de segmentación de faster-whisper sincronizados con VADConfig
        silence_ms = int(self.config.silence_duration * 1000)
        max_speech_s = float(self.config.max_phrase_duration)

        self.opts = VadOptions(
            threshold=0.35,
            min_silence_duration_ms=silence_ms,
            max_speech_duration_s=max_speech_s,
            speech_pad_ms=300,
            min_speech_duration_ms=int(self.config.min_phrase_duration * 1000),
        )
        self.min_silence_samples = int(self.config.silence_duration * self.sample_rate)

        # Estado del buffer de streaming continuo
        self.uncommitted_start = 0
        self.samples_processed = 0
        self.pending_chunks: list[np.ndarray] = []
        self.last_rms = 0.0
        self.last_speech_prob = 0.0
        self.is_speaking = False

    @staticmethod
    def calculate_rms(chunk: np.ndarray) -> float:
        """Calcula el valor RMS del bloque para el vúmetro."""
        if len(chunk) == 0:
            return 0.0
        return float(np.sqrt(np.mean(chunk**2)))

    def process_chunk(self, chunk: np.ndarray, chunk_end_sample: int | None = None) -> list[tuple[int, int]]:
        """
        Procesa un bloque PCM entrante en streaming.
        Retorna:
            Lista de tuplas [(start_sample, end_sample), ...] con los segmentos confirmados.
            Lista vacía [] si la frase sigue en curso o hay silencio continuo.
        """
        if chunk_end_sample is None:
            chunk_end_sample = self.samples_processed + len(chunk)

        self.samples_processed = chunk_end_sample
        self.last_rms = self.calculate_rms(chunk)
        self.pending_chunks.append(chunk)

        # Evaluar cuando tengamos al menos 1.0 segundo acumulado en la ventana pendiente
        pending_len = sum(len(c) for c in self.pending_chunks)
        if pending_len < int(1.0 * self.sample_rate):
            return []

        window_audio = np.concatenate(self.pending_chunks)
        ts = get_speech_timestamps(window_audio, self.opts)

        if not ts:
            self.is_speaking = False
            self.last_speech_prob = 0.0
            # Si hay más de 2 segundos de puro silencio, limpiar guardando los últimos 300 ms de pad
            if pending_len > int(2.0 * self.sample_rate):
                keep = int(0.3 * self.sample_rate)
                self.uncommitted_start += pending_len - keep
                self.pending_chunks = [window_audio[-keep:]]
            return []

        self.is_speaking = True
        self.last_speech_prob = 0.85  # Indicador de voz activa detectada
        completed: list[tuple[int, int]] = []

        # El turno de voz activo abarca desde el inicio del primer segmento hasta el fin del último
        first_seg_start = ts[0]["start"]
        last_seg_end = ts[-1]["end"]

        trailing_silence = len(window_audio) - last_seg_end
        speech_span_duration = (last_seg_end - first_seg_start) / self.sample_rate

        # Solo cerrar y emitir la frase si:
        # 1. Se ha producido el silencio posterior configurado (silence_duration de config.py)
        # 2. O la duración continua de la locución ha alcanzado el límite máximo (max_phrase_duration de config.py)
        if trailing_silence >= self.min_silence_samples or speech_span_duration >= self.opts.max_speech_duration_s:
            s_abs = self.uncommitted_start + first_seg_start
            e_abs = self.uncommitted_start + last_seg_end
            completed.append((s_abs, e_abs))

            offset = last_seg_end
            self.uncommitted_start += offset
            window_audio = window_audio[offset:]
            if trailing_silence >= self.min_silence_samples:
                self.is_speaking = False

        # Reajustar chunks pendientes con el audio restante de la ventana
        self.pending_chunks = [window_audio] if len(window_audio) > 0 else []
        return completed

    def reset(self):
        """Reinicia el estado del detector."""
        self.uncommitted_start = 0
        self.samples_processed = 0
        self.pending_chunks.clear()
        self.is_speaking = False
        self.last_rms = 0.0
        self.last_speech_prob = 0.0
