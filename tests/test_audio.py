"""
Prueba unitaria / de integración para verificar el funcionamiento de los componentes
de captura, VAD y transcripción.
"""

import sys
import os
import time
import numpy as np

# Asegurar que el directorio raíz del proyecto esté en sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import AudioConfig, VADConfig, TranscriberConfig
from src.audio_capture import AudioCapture
from src.vad import SileroVAD
from src.transcriber import SpeechTranscriber


def test_components():
    print("=== Probando componentes ===")

    # 1. Probar VAD con datos sintéticos
    print("1. Probando VAD...")
    vad_cfg = VADConfig()
    vad = SileroVAD(vad_cfg, sample_rate=16000)

    # Simular 1.2s de silencio (12 bloques de 1600 muestras)
    silence_chunk = np.zeros(1600, dtype=np.float32)
    for _ in range(12):
        vad.process_chunk(silence_chunk)

    assert not vad.is_speaking, "El silencio puro no debería activar el habla"
    print("   ✓ VAD reconoce silencio correctamente.")

    # 2. Probar Captura de Audio del micrófono durante 1 segundo
    print("2. Probando AudioCapture (captura de 1 segundo del micrófono)...")
    audio_cfg = AudioConfig()
    capture = AudioCapture(audio_cfg)
    capture.start()

    chunks_received = 0
    t0 = time.time()
    while time.time() - t0 < 1.0:
        chunk = capture.get_chunk(timeout=0.2)
        if chunk is not None:
            chunks_received += 1
    capture.stop()

    assert chunks_received > 0, "No se recibieron bloques de audio del micrófono"
    print(f"   ✓ AudioCapture recibió {chunks_received} fragmentos correctamente ({capture.backend}).")

    # 3. Probar Transcriptor con modelo 'tiny'
    print("3. Probando SpeechTranscriber con modelo 'tiny'...")
    trans_cfg = TranscriberConfig(model_size="tiny", device="cpu", compute_type="int8")
    transcriber = SpeechTranscriber(trans_cfg)
    
    # Inferencia con 1s de audio
    dummy_audio = np.zeros(16000, dtype=np.float32)
    result = transcriber.transcribe(dummy_audio)
    print(f"   ✓ SpeechTranscriber ejecutó inferencia con éxito (resultado vacío para silencio: '{result}').")

    print("\n✅ TODAS LAS PRUEBAS COMPLETADAS CON ÉXITO.")


if __name__ == "__main__":
    test_components()
