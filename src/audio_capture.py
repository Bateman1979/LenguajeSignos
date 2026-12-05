"""
Módulo de captura de audio desde el micrófono en tiempo real.
Permite listar dispositivos, autoseleccionar el micrófono predeterminado del sistema
(WirePlumber / PipeWire / ALSA) o fijar uno concreto como 'Ryzen HD Audio Controller Digital Microphone'.
"""

import collections
import os
import queue
import re
import shutil
import subprocess
import threading
import numpy as np
from config import AudioConfig


class AudioCapture:
    """
    Capturador de audio en streaming continuo.
    Transfiere bloques de audio en punto flotante [-1.0, 1.0] a una cola en memoria.
    """

    def __init__(self, config: AudioConfig):
        self.config = config
        self.bytes_per_sample = 2  # 16-bit = 2 bytes
        self.chunk_samples = int(self.config.sample_rate * self.config.chunk_duration)
        self.chunk_bytes = self.chunk_samples * self.bytes_per_sample

        self.audio_queue: queue.Queue[np.ndarray] = queue.Queue()
        self.is_running = False
        self._thread: threading.Thread | None = None
        self._process: subprocess.Popen | None = None

        # Detección de backend y resolución de dispositivo
        self.backend = self._detect_backend()
        self.selected_device_id, self.selected_device_name = self._resolve_target_device(config.device_target)

    @staticmethod
    def _detect_backend() -> str:
        """Determina la herramienta de grabación disponible en el sistema."""
        if shutil.which("pw-record"):
            return "pipewire"
        elif shutil.which("arecord"):
            return "alsa"
        raise RuntimeError("No se encontró ningún grabador compatible (pw-record o arecord).")

    @classmethod
    def list_devices(cls) -> list[dict]:
        """
        Lista las fuentes de audio disponibles detectadas en el sistema.
        Retorna lista de diccionarios: [{'id': ..., 'name': ..., 'is_default': ...}]
        """
        devices = []
        if shutil.which("wpctl"):
            try:
                out = subprocess.check_output(["wpctl", "status"], text=True)
                in_sources = False
                for line in out.splitlines():
                    if "Sources:" in line:
                        in_sources = True
                        continue
                    if in_sources:
                        if any(header in line for header in ["Filters:", "Streams:", "Sinks:"]):
                            break
                        # Ejemplo: ' │  *   69. Ryzen HD Audio Controller Digital Microphone [vol: 1.00]'
                        match = re.search(r"(\*?)\s+(\d+)\.\s+([^\[]+)", line)
                        if match:
                            is_def = bool(match.group(1))
                            node_id = match.group(2).strip()
                            name = match.group(3).strip()
                            devices.append({"id": node_id, "name": name, "is_default": is_def})
                return devices
            except Exception:
                pass

        # Fallback a arecord si no hay wpctl o no arrojó fuentes
        if shutil.which("arecord"):
            try:
                out = subprocess.check_output(["arecord", "-l"], text=True)
                for line in out.splitlines():
                    # Ejemplo: 'tarjeta 3: acp [acp], dispositivo 0: DMIC capture...'
                    match = re.search(r"tarjeta\s+(\d+):.*dispositivo\s+(\d+):\s+([^\[]+)", line)
                    if match:
                        card, dev, name = match.group(1), match.group(2), match.group(3).strip()
                        hw_id = f"hw:{card},{dev}"
                        devices.append({"id": hw_id, "name": name, "is_default": len(devices) == 0})
            except Exception:
                pass

        return devices

    def _resolve_target_device(self, target: str | None) -> tuple[str | None, str]:
        """
        Resuelve el dispositivo de entrada.
        Si 'target' es None, toma automáticamente el dispositivo marcado por defecto por el sistema.
        Si se especifica un texto (ej. 'Ryzen', '69'), busca coincidencia.
        """
        devices = self.list_devices()
        if not devices:
            return None, "Dispositivo predeterminado del sistema"

        # 1. Si el usuario especificó un ID o texto
        if target:
            target_lower = str(target).lower()
            for dev in devices:
                if target_lower == dev["id"].lower() or target_lower in dev["name"].lower():
                    return dev["id"], dev["name"]

        # 2. Si no se especificó o no hubo coincidencia, buscar el marcado por defecto ('is_default')
        for dev in devices:
            if dev["is_default"]:
                return dev["id"], dev["name"]

        # 3. Primer dispositivo disponible
        return devices[0]["id"], devices[0]["name"]

    def _get_command(self) -> list[str]:
        """Genera el comando adecuado según el backend y dispositivo resuelto."""
        if self.backend == "pipewire":
            cmd = [
                "pw-record",
                "--rate", str(self.config.sample_rate),
                "--channels", str(self.config.channels),
                "--format", "s16",
            ]
            if self.selected_device_id:
                cmd.extend(["--target", str(self.selected_device_id)])
            cmd.append("-")
            return cmd
        else:
            cmd = [
                "arecord",
                "-q",
                "-r", str(self.config.sample_rate),
                "-c", str(self.config.channels),
                "-f", "S16_LE",
                "-t", "raw",
            ]
            if self.selected_device_id and self.selected_device_id.startswith("hw:"):
                cmd.extend(["-D", self.selected_device_id])
            return cmd

    def _capture_loop(self):
        """Bucle en hilo secundario que lee bytes del proceso de captura."""
        cmd = self._get_command()
        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=self.chunk_bytes * 4,
            )

            while self.is_running and self._process.stdout:
                raw_data = self._process.stdout.read(self.chunk_bytes)
                if not raw_data:
                    break

                # Convertir bytes int16 a numpy float32 normalizado entre -1.0 y 1.0
                samples = np.frombuffer(raw_data, dtype=np.int16).astype(np.float32) / 32768.0
                self.audio_queue.put(samples)

        except Exception as e:
            if self.is_running:
                print(f"[AudioCapture] Error en captura de audio: {e}")
        finally:
            self._cleanup_process()

    def start(self):
        """Inicia el proceso de grabación en segundo plano."""
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()

    def stop(self):
        """Detiene la grabación y limpia los recursos."""
        self.is_running = False
        self._cleanup_process()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _cleanup_process(self):
        """Termina el proceso del sistema de forma segura."""
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=0.5)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None

    def get_chunk(self, timeout: float = 0.5) -> np.ndarray | None:
        """Obtiene el siguiente fragmento de audio de la cola."""
        try:
            return self.audio_queue.get(timeout=timeout)
        except queue.Empty:
            return None
