"""
Script de diagnóstico y validación acústica de segmentación VAD.
Graba audio del micrófono, aplica la segmentación VAD actual y guarda:
  1. Cada frase detectada en un archivo .wav independiente (segment_XX.wav).
  2. Los fragmentos intermedios descartados (descarte_XX.wav) para verificar si se perdió voz.
  3. La grabación continua íntegra de la sesión (00_master_completo.wav).
  4. La transcripción con Whisper de cada segmento para contrastar audio vs texto.
"""

import argparse
import os
import sys
import time
import wave
import numpy as np

# Asegurar importación de módulos del proyecto
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import AudioConfig, VADConfig, TranscriberConfig
from src.audio_capture import AudioCapture
from src.audio_buffer import ContinuousAudioRingBuffer
from src.vad import SileroVAD
from src.transcriber import SpeechTranscriber


def save_wav(filepath: str, audio: np.ndarray, sample_rate: int = 16000):
    """Guarda un array float32 [-1.0, 1.0] como archivo WAV PCM de 16 bits."""
    if len(audio) == 0:
        return
    pcm16 = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


def run_diagnostic_test(
    output_dir: str = "debug_recordings",
    duration: float = 0.0,
    mic: str | None = None,
    silence_duration: float = 1.0,
    transcribe: bool = True,
    model_size: str = "base",
):
    os.makedirs(output_dir, exist_ok=True)
    # Limpiar archivos previos en el directorio para evitar confusión
    for f in os.listdir(output_dir):
        if f.endswith(".wav") or f.endswith(".txt"):
            try:
                os.remove(os.path.join(output_dir, f))
            except Exception:
                pass

    print("=" * 75)
    print("🔬 TEST DE DIAGNÓSTICO ACÚSTICO: SEGMENTACIÓN DE AUDIO Y VAD")
    print("=" * 75)
    print(f"📁 Directorio de salida:   {os.path.abspath(output_dir)}")
    print(f"⏱️  Pausa VAD configurada:  {silence_duration}s")
    print(f"🎙️  Micrófono objetivo:     {mic or 'Predeterminado del sistema'}")
    print(f"🤖 Transcripción Whisper:  {'Activada (' + model_size + ')' if transcribe else 'Desactivada'}")
    print("-" * 75)

    # 1. Configuración de Audio y VAD
    audio_cfg = AudioConfig(device_target=mic)
    vad_cfg = VADConfig(silence_duration=silence_duration)
    
    capture = AudioCapture(audio_cfg)
    ring_buffer = ContinuousAudioRingBuffer(sample_rate=audio_cfg.sample_rate, capacity_seconds=60.0)
    vad = SileroVAD(vad_cfg, sample_rate=audio_cfg.sample_rate)

    transcriber = None
    if transcribe:
        print("[Inferencia] Cargando modelo Whisper para verificación...")
        trans_cfg = TranscriberConfig(model_size=model_size, device="cpu", compute_type="int8")
        transcriber = SpeechTranscriber(trans_cfg)

    print("\n🟢 GRABANDO. Habla normalmente (pausa para crear frases).")
    print("   Presiona Ctrl+C en cualquier momento para finalizar y ver el informe.\n")

    capture.start()
    session_start_time = time.time()
    all_session_chunks: list[np.ndarray] = []

    segment_count = 0
    discarded_count = 0
    last_end_sample = 0

    log_entries: list[dict] = []

    try:
        while True:
            if duration > 0 and (time.time() - session_start_time) >= duration:
                print("\n⏰ Duración programada alcanzada.")
                break

            chunk = capture.get_chunk(timeout=0.1)
            if chunk is None:
                continue

            all_session_chunks.append(chunk)

            # Escribir en RingBuffer maestro y procesar con VAD
            start_sample, end_sample = ring_buffer.write(chunk)
            completed_segments = vad.process_chunk(chunk, chunk_end_sample=end_sample)

            # Barra de estado en consola en vivo
            prob = vad.last_speech_prob
            rms = vad.last_rms
            bar_len = int(prob * 15)
            prob_bar = "█" * bar_len + "░" * (15 - bar_len)
            state_str = "🔴 HABLANDO" if vad.is_speaking else "⚪ SILENCIO "
            elapsed = time.time() - session_start_time

            status_line = (
                f"\r[{elapsed:05.1f}s] {state_str} | Prob: {prob:0.2f} [{prob_bar}] | "
                f"RMS: {rms:.4f} | Segmentos: {segment_count}"
            )
            sys.stdout.write(status_line)
            sys.stdout.flush()

            # Frases detectadas y cerradas por VAD
            for p_start, p_end in completed_segments:
                segment_count += 1
                phrase_audio = ring_buffer.slice(p_start, p_end)
                phrase_duration = len(phrase_audio) / audio_cfg.sample_rate

                # Guardar el audio del segmento detectado
                seg_filename = f"segmento_{segment_count:02d}.wav"
                seg_path = os.path.join(output_dir, seg_filename)
                save_wav(seg_path, phrase_audio, sample_rate=audio_cfg.sample_rate)

                # Verificar si hubo audio descartado antes de este segmento
                discarded_info = ""
                if p_start > last_end_sample:
                    discarded_audio = ring_buffer.slice(last_end_sample, p_start)
                    discarded_dur = len(discarded_audio) / audio_cfg.sample_rate
                    if discarded_dur >= 0.2:
                        discarded_count += 1
                        disc_filename = f"descarte_{discarded_count:02d}.wav"
                        disc_path = os.path.join(output_dir, disc_filename)
                        save_wav(disc_path, discarded_audio, sample_rate=audio_cfg.sample_rate)
                        discarded_info = f" | ⚠️ Descarte previo: {disc_filename} ({discarded_dur:.2f}s)"

                last_end_sample = p_end

                # Transcribir con Whisper si está activado
                whisper_text = ""
                if transcriber:
                    whisper_text = transcriber.transcribe(phrase_audio)

                print(f"\n\n👉 [SEGMENTO #{segment_count}] Duración: {phrase_duration:.2f}s | Guardado: {seg_filename}{discarded_info}")
                if whisper_text:
                    print(f"   📝 Whisper: \"{whisper_text}\"")
                else:
                    print("   📝 Whisper: (vacío o no detectó palabras)")
                print("-" * 75)



    except KeyboardInterrupt:
        print("\n\n⏹️  Detención manual solicitada por el usuario.")
    finally:
        capture.stop()

    total_session_duration = time.time() - session_start_time

    # Guardar la grabación maestra continua de toda la sesión
    master_path = os.path.join(output_dir, "00_master_completo.wav")
    if all_session_chunks:
        full_audio = np.concatenate(all_session_chunks)
        save_wav(master_path, full_audio, sample_rate=audio_cfg.sample_rate)

    print("\n" + "=" * 75)
    print("📊 INFORME DE DIAGNÓSTICO ACÚSTICO FINAL")
    print("=" * 75)
    print(f"⏱️  Tiempo total de sesión:       {total_session_duration:.2f}s")
    print(f"🎙️  Grabación íntegra maestra:    {master_path}")
    print(f"📦 Segmentos detectados (frases): {segment_count}")
    print(f"🗑️  Fragmentos descartados (sil): {discarded_count}")
    print("-" * 75)
    print("🎧 CÓMO ESCUCHAR LOS RESULTADOS PARA COMPARAR:")
    print("  1. Escucha '00_master_completo.wav' para oír todo lo que dijiste.")
    print("  2. Escucha 'segmento_01.wav', 'segmento_02.wav', etc., para comprobar si:")
    print("     - Falta el inicio de alguna frase (corte prematuro).")
    print("     - Falta el final de alguna palabra antes del silencio.")
    print("     - Se dividió una sola idea en varios trozos.")
    print("  3. Escucha 'descarte_01.wav' para verificar si ahí se coló voz humana que el VAD ignoró.")
    print("\nComando rápido en terminal para reproducir:")
    print(f"  paplay {os.path.join(output_dir, 'segmento_01.wav')}")
    print(f"  o ábrelos con tu reproductor favorito desde la carpeta: {os.path.abspath(output_dir)}")
    print("=" * 75)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test de diagnóstico acústico para segmentación VAD")
    parser.add_argument("--dir", default="debug_recordings", help="Directorio donde guardar los WAVs")
    parser.add_argument("--duration", type=float, default=0.0, help="Duración en segundos (0 para parar con Ctrl+C)")
    parser.add_argument("--mic", default=None, help="Nombre o ID del micrófono")
    parser.add_argument("--silence", type=float, default=1.5, help="Tiempo de silencio VAD en segundos (por defecto: 1.5)")
    parser.add_argument("--no-transcribe", action="store_true", help="Desactivar transcripción Whisper")
    parser.add_argument("--model", default="base", help="Modelo Whisper para el test (tiny, base, etc.)")
    args = parser.parse_args()

    run_diagnostic_test(
        output_dir=args.dir,
        duration=args.duration,
        mic=args.mic,
        silence_duration=args.silence,
        transcribe=not args.no_transcribe,
        model_size=args.model,
    )
