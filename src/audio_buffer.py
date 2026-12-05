"""
Módulo de Búfer Maestro Continuo (Ring Buffer) en memoria para audio en tiempo real.
Permite la escritura ininterrumpida de muestras PCM y la extracción contigua de
segmentos de audio mediante marcas de tiempo o índices absolutos de muestra,
eliminando discontinuidades de fase y desacoplando la captura de la inferencia.
"""

import threading
import numpy as np


class ContinuousAudioRingBuffer:
    """
    Búfer circular continuo de audio en memoria (thread-safe).
    Mantiene un historial continuo prealocado y un contador lineal monotónico
    de muestras escritas (sample_cursor).
    """

    def __init__(self, sample_rate: int = 16000, capacity_seconds: float = 30.0):
        self.sample_rate = sample_rate
        self.capacity_seconds = capacity_seconds
        self.capacity = int(sample_rate * capacity_seconds)

        # Búfer prealocado en memoria (float32)
        self._buffer = np.zeros(self.capacity, dtype=np.float32)
        self._write_pos = 0
        self.total_samples_written = 0
        self._lock = threading.Lock()

    def write(self, samples: np.ndarray) -> tuple[int, int]:
        """
        Escribe un bloque continuo de muestras en el búfer circular.
        Retorna:
            (start_sample, end_sample): Índices lineales absolutos del bloque escrito.
        """
        if len(samples) == 0:
            return self.total_samples_written, self.total_samples_written

        # Asegurar formato float32 unidimensional
        if samples.dtype != np.float32:
            samples = samples.astype(np.float32)
        if samples.ndim > 1:
            samples = samples.flatten()

        n = len(samples)

        with self._lock:
            start_sample = self.total_samples_written
            end_sample = start_sample + n

            if n >= self.capacity:
                # Si el bloque entrante es mayor que toda la capacidad, conservar solo los últimos
                samples_to_write = samples[-self.capacity:]
                self._buffer[:] = samples_to_write
                self._write_pos = 0
            else:
                first_part = min(n, self.capacity - self._write_pos)
                second_part = n - first_part

                self._buffer[self._write_pos : self._write_pos + first_part] = samples[:first_part]
                if second_part > 0:
                    self._buffer[0:second_part] = samples[first_part:]

                self._write_pos = (self._write_pos + n) % self.capacity

            self.total_samples_written = end_sample
            return start_sample, end_sample

    def slice(self, start_sample: int, end_sample: int) -> np.ndarray:
        """
        Extrae un segmento contiguo puro entre dos índices absolutos de muestra.
        Garantiza continuidad de fase y cero artefactos acústicos.
        """
        with self._lock:
            total = self.total_samples_written

            if end_sample <= start_sample or total == 0:
                return np.zeros(0, dtype=np.float32)

            # Ajustar límites a los datos reales disponibles en memoria
            oldest_available = max(0, total - self.capacity)
            start_clamped = max(oldest_available, start_sample)
            end_clamped = min(total, end_sample)

            if end_clamped <= start_clamped:
                return np.zeros(0, dtype=np.float32)

            length = end_clamped - start_clamped
            if length > self.capacity:
                start_clamped = end_clamped - self.capacity
                length = self.capacity

            # Calcular posiciones dentro del anillo circular
            start_idx = start_clamped % self.capacity
            end_idx = end_clamped % self.capacity

            if start_idx < end_idx:
                # Segmento continuo directo sin cruce de frontera
                return self._buffer[start_idx:end_idx].copy()
            else:
                # Cruza el final del búfer circular: concatenar las dos mitades
                part1 = self._buffer[start_idx : self.capacity]
                part2 = self._buffer[0:end_idx]
                return np.concatenate([part1, part2])

    def get_current_sample(self) -> int:
        """Retorna el índice lineal absoluto de la última muestra escrita."""
        with self._lock:
            return self.total_samples_written

    def clear(self):
        """Reinicia el búfer y contadores a cero."""
        with self._lock:
            self._buffer.fill(0)
            self._write_pos = 0
            self.total_samples_written = 0
