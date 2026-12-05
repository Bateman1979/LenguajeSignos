"""
Servicio orquestador del sistema de transcripción en tiempo real.
Coordina la captura de audio, el procesamiento VAD y la inferencia ASR.
Expone eventos y métricas de nivel de audio y transcripciones para la interfaz web.
"""

import asyncio
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from typing import Callable
import numpy as np

from config import AudioConfig, VADConfig, TranscriberConfig, LLMConfig
from src.audio_capture import AudioCapture
from src.audio_buffer import ContinuousAudioRingBuffer
from src.vad import SileroVAD
from src.transcriber import SpeechTranscriber
from src.discourse_cleaner import DiscourseCleaner
from src.lse_glosser import LSEGlosser
from src.sign_mapper import SignMapper
from src.system_detector import SystemDetector


class EngineManager:
    """
    Administrador del motor de transcripción en tiempo real.
    Implementa una arquitectura desacoplada Productor-Consumidor:
      - Hilo 1 (Captura + VAD): Flujo continuo al Ring Buffer, vúmetro ininterrumpido y Silero VAD.
      - Hilo 2 (Inferencia): Whisper ASR + LLM procesan rebanadas continuas sin frenar la captura.
    """

    def __init__(self):
        self.is_running = False
        self.audio_capture: AudioCapture | None = None
        self.vad: SileroVAD | None = None
        self.transcriber: SpeechTranscriber | None = None

        # Configuración activa
        self.audio_cfg = AudioConfig()
        self.vad_cfg = VADConfig()
        self.transcriber_cfg = TranscriberConfig()
        self.llm_cfg = LLMConfig()
        self.cleaner = DiscourseCleaner(self.llm_cfg)
        self.glosser = LSEGlosser(self.llm_cfg)
        self.sign_mapper = SignMapper()

        # Búfer maestro continuo (30 segundos de capacidad en RAM) y cola de inferencia
        self.ring_buffer = ContinuousAudioRingBuffer(
            sample_rate=self.audio_cfg.sample_rate,
            capacity_seconds=30.0,
        )
        self.inference_queue: queue.Queue[np.ndarray | None] = queue.Queue()

        # Callbacks para comunicación con UI (WebSockets)
        self.on_transcription: Callable[[dict], None] | None = None
        self.on_audio_level: Callable[[float], None] | None = None
        self.on_status_change: Callable[[str], None] | None = None

        # Control de hilos concurrentes
        self._capture_thread: threading.Thread | None = None
        self._inference_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.text_buffer = ""
        self.previous_context = ""

    def load_transcriber(self, model_size: str, device: str, compute_type: str, initial_prompt: str | None = None, hotwords: str | None = None):
        """Inicializa o recarga el modelo de Whisper."""
        self.transcriber_cfg.model_size = model_size
        self.transcriber_cfg.device = device
        self.transcriber_cfg.compute_type = compute_type
        self.transcriber_cfg.initial_prompt = initial_prompt
        self.transcriber_cfg.hotwords = hotwords

        if self.on_status_change:
            self.on_status_change(f"Cargando modelo '{model_size}' en {device} ({compute_type})...")

        self.transcriber = SpeechTranscriber(self.transcriber_cfg)

        if self.on_status_change:
            self.on_status_change("Listo")

    def update_context(self, initial_prompt: str | None, hotwords: str | None):
        """Actualiza el contexto del guión o palabras clave en caliente."""
        self.transcriber_cfg.initial_prompt = initial_prompt
        self.transcriber_cfg.hotwords = hotwords
        if self.transcriber:
            self.transcriber.set_context(initial_prompt=initial_prompt, hotwords=hotwords)

    def configure_llm(
        self,
        enabled: bool = LLMConfig().enabled,
        api_key: str = LLMConfig().api_key,
        model: str = LLMConfig().model,
        base_url: str = LLMConfig().base_url,
    ):
        """Configura los parámetros del normalizador discursivo LLM."""
        self.llm_cfg.enabled = enabled
        self.llm_cfg.api_key = api_key
        self.llm_cfg.model = model
        self.llm_cfg.base_url = base_url
        self.cleaner = DiscourseCleaner(self.llm_cfg)
        self.glosser = LSEGlosser(self.llm_cfg)

    def start(self, device_id: str | None = None, silence_duration: float | None = None):
        """Inicia el ciclo de captura y procesamiento en tiempo real con hilos desacoplados."""
        if self.is_running:
            return

        if not self.transcriber:
            self.load_transcriber(
                model_size=self.transcriber_cfg.model_size,
                device=self.transcriber_cfg.device,
                compute_type=self.transcriber_cfg.compute_type,
                initial_prompt=self.transcriber_cfg.initial_prompt,
                hotwords=self.transcriber_cfg.hotwords,
            )

        self.audio_cfg.device_target = device_id
        if silence_duration is not None:
            self.vad_cfg.silence_duration = silence_duration

        # Limpiar búfer maestro continuo y vaciar cola previa de inferencia
        self.ring_buffer.clear()
        while not self.inference_queue.empty():
            try:
                self.inference_queue.get_nowait()
            except queue.Empty:
                break

        self.audio_capture = AudioCapture(self.audio_cfg)
        self.vad = SileroVAD(self.vad_cfg, sample_rate=self.audio_cfg.sample_rate)

        self._stop_event.clear()
        self.text_buffer = ""
        self.previous_context = ""
        self.audio_capture.start()

        self.is_running = True

        # Hilo 1 (Productor): Streaming de micrófono, escritura en Ring Buffer, vúmetro y Silero VAD
        self._capture_thread = threading.Thread(target=self._capture_and_vad_loop, daemon=True)
        self._capture_thread.start()

        # Hilo 2 (Consumidor): Inferencia Whisper y LLM en segundo plano sin congelar la captura
        self._inference_thread = threading.Thread(target=self._inference_worker_loop, daemon=True)
        self._inference_thread.start()

        if self.on_status_change:
            self.on_status_change(f"Escuchando ({self.audio_capture.selected_device_name})")

    def stop(self):
        """Detiene la captura y procesamiento de forma limpia y sincronizada."""
        if not self.is_running:
            return

        self.is_running = False
        self.previous_context = ""
        self._stop_event.set()

        # Señal centinela para desbloquear el consumidor si está esperando
        self.inference_queue.put(None)

        if self.audio_capture:
            self.audio_capture.stop()
            self.audio_capture = None

        if self._capture_thread and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=1.5)
            self._capture_thread = None

        if self._inference_thread and self._inference_thread.is_alive():
            self._inference_thread.join(timeout=1.5)
            self._inference_thread = None

        if self.on_status_change:
            self.on_status_change("Detenido")

    def _capture_and_vad_loop(self):
        """
        Hilo Productor continuo:
        Lee bloques PCM de 100 ms, los escribe en el Ring Buffer maestro en memoria,
        emite las lecturas RMS del vúmetro a la web (10 fps ininterrumpidos) y
        evalúa las marcas de inicio y fin de frase con Silero VAD.
        Al completar una frase, extrae la rebanada continua pura del Ring Buffer
        y la deposita en la cola de inferencia sin detenerse a esperar a Whisper.
        """
        while not self._stop_event.is_set():
            if not self.audio_capture:
                break
            chunk = self.audio_capture.get_chunk(timeout=0.2)
            if chunk is None or len(chunk) == 0:
                continue

            # 1. Escribir en el Búfer Maestro Continuo
            start_sample, end_sample = self.ring_buffer.write(chunk)

            # 2. Métrica instantánea para el vúmetro (nunca se congela)
            rms = float(np.sqrt(np.mean(chunk**2)))
            if self.on_audio_level:
                self.on_audio_level(rms)

            # 3. Silero VAD oficial calcula marcas de tiempo exactas sobre el flujo continuo
            completed_segments = self.vad.process_chunk(chunk, chunk_end_sample=end_sample)
            for p_start, p_end in completed_segments:
                # 4. Extraer rebanada continua pura de memoria sin gaps ni uniones
                phrase_audio = self.ring_buffer.slice(p_start, p_end)
                if len(phrase_audio) > 0:
                    self.inference_queue.put(phrase_audio)

    def _inference_worker_loop(self):
        """
        Hilo Consumidor asíncrono:
        Toma rebanadas de audio continuas de la cola y ejecuta la inferencia de Whisper
        y la posterior normalización del LLM, emitiendo el evento final a la web.
        """
        while not self._stop_event.is_set():
            try:
                phrase_audio = self.inference_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            # Señal centinela para apagado limpio
            if phrase_audio is None:
                break

            duration_sec = len(phrase_audio) / self.audio_cfg.sample_rate

            if self.on_status_change:
                self.on_status_change("Transcribiendo...")

            t0 = time.time()
            text = self.transcriber.transcribe(phrase_audio)
            latency = time.time() - t0

            if self.on_status_change:
                self.on_status_change("Escuchando...")

            clean_text = text.strip()
            if not clean_text:
                continue

            # Control de fragmentos semánticos (búfer para puntos suspensivos o comas)
            is_incomplete = clean_text.endswith("...") or clean_text.endswith("…") or clean_text.endswith(",")

            if self.text_buffer:
                full_text = f"{self.text_buffer} {clean_text}"
            else:
                full_text = clean_text

            if is_incomplete:
                self.text_buffer = full_text
                if self.on_transcription:
                    self.on_transcription({
                        "text": full_text,
                        "is_partial": True,
                        "latency": round(latency, 2),
                        "duration": round(duration_sec, 2),
                        "timestamp": time.strftime("%H:%M:%S"),
                    })
            else:
                self.text_buffer = ""
                # Normalización discursiva con LLM usando la frase anterior como contexto semántico
                cleaned_result = self.cleaner.clean(full_text, previous_context=self.previous_context)
                cleaned_text = cleaned_result.get("cleaned_text", full_text)
                
                # Almacenar la frase canónica para contextualizar la siguiente frase del orador
                if cleaned_text:
                    self.previous_context = cleaned_text

                llm_latency = cleaned_result.get("latency", 0.0)
                is_cleaned = cleaned_result.get("is_cleaned", False)
                llm_status = cleaned_result.get("status", "disabled" if not self.llm_cfg.enabled else "unchanged")
                llm_error = cleaned_result.get("error", None)

                # 2. Transcripción a GLOSA LSE (segunda llamada aislada con el modelo sobre el texto normalizado)
                gloss_result = self.glosser.to_gloss(cleaned_text)
                gloss_text = gloss_result.get("gloss_text", "")
                gloss_latency = gloss_result.get("latency", 0.0)
                gloss_status = gloss_result.get("status", "disabled" if not self.llm_cfg.enabled else "ok")
                gloss_error = gloss_result.get("error", None)

                # 3. Mapeo de GLOSA LSE a Signos visuales (imágenes y dactilología)
                signs_data = self.sign_mapper.map_gloss(gloss_text) if gloss_text else []

                if self.on_transcription:
                    self.on_transcription({
                        "text": full_text,
                        "cleaned_text": cleaned_text,
                        "is_cleaned": is_cleaned,
                        "llm_status": llm_status,
                        "llm_error": llm_error,
                        "gloss_text": gloss_text,
                        "gloss_latency": round(gloss_latency, 2),
                        "gloss_status": gloss_status,
                        "gloss_error": gloss_error,
                        "signs": signs_data,
                        "is_partial": False,
                        "latency": round(latency, 2),
                        "llm_latency": round(llm_latency, 2),
                        "duration": round(duration_sec, 2),
                        "timestamp": time.strftime("%H:%M:%S"),
                    })
