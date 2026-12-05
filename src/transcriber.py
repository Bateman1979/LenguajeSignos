"""
Módulo de transcripción automática del habla (ASR) utilizando faster-whisper.
Soporta condicionamiento temático (initial_prompt) e impulso de palabras clave (hotwords)
preparado para ser configurado dinámicamente por interfaces de usuario o scripts.
"""

import ctypes
import glob
import os
import sys
import numpy as np
from config import TranscriberConfig


def _setup_nvidia_paths():
    """
    Configura y precarga dinámicamente las bibliotecas nativas de CUDA (cuBLAS, cuDNN)
    empaquetadas en el entorno virtual para que CTranslate2 las encuentre sin requerir
    configuraciones manuales de LD_LIBRARY_PATH en el sistema operativo.
    """
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
        nvidia_dirs = glob.glob(os.path.join(base_dir, "lib", "python*", "site-packages", "nvidia", "*", "lib"))
        
        # Añadir a LD_LIBRARY_PATH en entorno
        current_ld = os.environ.get("LD_LIBRARY_PATH", "")
        for p in nvidia_dirs:
            if p not in current_ld:
                current_ld = f"{p}:{current_ld}"
        os.environ["LD_LIBRARY_PATH"] = current_ld

        # Precargar explícitamente en el proceso vía ctypes para asegurar visibilidad en CTranslate2
        for d in nvidia_dirs:
            if not os.path.isdir(d):
                continue
            for f in sorted(os.listdir(d)):
                if f.endswith(".so") or ".so." in f:
                    try:
                        ctypes.CDLL(os.path.join(d, f))
                    except Exception:
                        pass
    except Exception:
        pass


_setup_nvidia_paths()
from faster_whisper import WhisperModel


class SpeechTranscriber:
    """
    Gestor de Whisper local con soporte para sesgo contextual (temática) y palabras clave (hotwords).
    """

    def __init__(self, config: TranscriberConfig):
        self.config = config
        print(f"[Transcriber] Cargando modelo '{config.model_size}' en {config.device} ({config.compute_type})...")
        
        self.model = WhisperModel(
            model_size_or_path=config.model_size,
            device=config.device,
            compute_type=config.compute_type,
        )
        # Parámetros de sesgo contextual (por defecto None / sin asignar)
        self.initial_prompt = config.initial_prompt
        self.hotwords = config.hotwords

        if self.initial_prompt:
            print(f"[Transcriber] Prompt temático configurado: '{self.initial_prompt}'")
        if self.hotwords:
            print(f"[Transcriber] Palabras clave (hotwords) configuradas: '{self.hotwords}'")

        print("[Transcriber] Modelo cargado y listo.")

    def set_context(self, initial_prompt: str | None = None, hotwords: str | None = None):
        """
        Permite actualizar dinámicamente en caliente la temática o las palabras clave,
        útil para cuando se conecte con la interfaz de configuración gráfica o web.
        """
        self.initial_prompt = initial_prompt
        self.hotwords = hotwords

    def transcribe(self, audio: np.ndarray | None) -> str:
        """
        Transcribe un segmento de audio normalizado (float32 a 16 kHz).
        Aplica los sesgos de temática y hotwords si están definidos.
        """
        if audio is None or len(audio) == 0:
            return ""

        # Normalización suave de pico si la señal llega al límite de saturación
        max_val = np.max(np.abs(audio))
        if max_val > 0.95:
            audio = audio / max_val * 0.90

        # Inferencia con faster-whisper
        segments, info = self.model.transcribe(
            audio,
            language=self.config.language,
            beam_size=2,
            temperature=0.0,
            initial_prompt=self.initial_prompt,
            hotwords=self.hotwords,
            condition_on_previous_text=False,
            vad_filter=False,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
        )

        valid_texts = []
        for seg in segments:
            if getattr(seg, 'no_speech_prob', 0.0) > 0.8:
                continue
            text = seg.text.strip()
            if text:
                valid_texts.append(text)

        return " ".join(valid_texts).strip()
