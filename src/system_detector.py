"""
Módulo para la detección agnóstica de hardware de cómputo y dispositivos de audio.
Proporciona información del sistema tanto para la API REST como para la inicialización de motores.
"""

import os
from src.audio_capture import AudioCapture

try:
    import ctranslate2
except ImportError:
    ctranslate2 = None


class SystemDetector:
    """Detecta las capacidades de hardware disponibles de forma agnóstica."""

    @staticmethod
    def get_hardware_info() -> dict:
        """Retorna dispositivos de cómputo disponibles y recomendación."""
        cuda_available = False
        cuda_count = 0
        if ctranslate2:
            try:
                cuda_count = ctranslate2.get_cuda_device_count()
                cuda_available = cuda_count > 0
            except Exception:
                cuda_available = False

        cpu_count = os.cpu_count() or 4

        # Perfiles recomendados según hardware disponible
        recommended_device = "cuda" if cuda_available else "cpu"
        recommended_compute = "float16" if cuda_available else "int8"
        recommended_model = "large-v3-turbo" if cuda_available else "base"

        return {
            "cuda_available": cuda_available,
            "cuda_devices": cuda_count,
            "cpu_cores": cpu_count,
            "recommended_device": recommended_device,
            "recommended_compute": recommended_compute,
            "recommended_model": recommended_model,
        }

    @staticmethod
    def get_audio_devices() -> list[dict]:
        """Obtiene la lista de micrófonos detectados en el sistema."""
        return AudioCapture.list_devices()
