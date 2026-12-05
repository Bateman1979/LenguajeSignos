"""
Servidor web local y API REST / WebSockets para el Panel de Control del Gestor.
Permite configurar el sistema de forma agnóstica al hardware y visualizar el estado en tiempo real.
"""

import asyncio
import json
import os
from typing import Set
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.engine_service import EngineManager
from src.system_detector import SystemDetector
from config import VADConfig, LLMConfig

app = FastAPI(title="Panel de Control - Transcripción y LSE")

# Instancia del gestor del motor
engine = EngineManager()

# Conjunto de clientes WebSocket conectados (para vúmetro, estado y transcripción)
connected_clients: Set[WebSocket] = set()
loop: asyncio.AbstractEventLoop | None = None


def notify_clients(event_type: str, data: dict | str | float):
    """Encola un mensaje JSON a todos los clientes WebSocket conectados."""
    if not connected_clients or not loop:
        return
    message = json.dumps({"type": event_type, "data": data})
    for client in list(connected_clients):
        try:
            asyncio.run_coroutine_threadsafe(client.send_text(message), loop)
        except Exception:
            pass


# Configuración de callbacks del motor
engine.on_transcription = lambda data: notify_clients("transcription", data)
engine.on_audio_level = lambda level: notify_clients("audio_level", level)
engine.on_status_change = lambda status: notify_clients("status", status)


@app.on_event("startup")
async def startup_event():
    global loop
    loop = asyncio.get_running_loop()


@app.get("/api/system/info")
async def get_system_info():
    """Devuelve las capacidades de hardware detectadas (CPU, GPU CUDA, etc.)."""
    hw_info = SystemDetector.get_hardware_info()
    devices = SystemDetector.get_audio_devices()
    return {
        "hardware": hw_info,
        "audio_devices": devices,
        "engine_state": {
            "is_running": engine.is_running,
            "current_model": engine.transcriber_cfg.model_size,
            "current_device": engine.transcriber_cfg.device,
            "current_compute": engine.transcriber_cfg.compute_type,
            "has_transcriber": engine.transcriber is not None,
            "selected_mic": engine.audio_capture.selected_device_name if engine.audio_capture else None,
            "vad": {
                "silence_duration": engine.vad_cfg.silence_duration,
                "max_phrase_duration": engine.vad_cfg.max_phrase_duration,
                "energy_threshold": engine.vad_cfg.energy_threshold,
            },
            "llm": {
                "enabled": engine.llm_cfg.enabled,
                "model": engine.llm_cfg.model,
                "base_url": engine.llm_cfg.base_url,
                "api_key": engine.llm_cfg.api_key,
                "has_api_key": bool(engine.llm_cfg.api_key),
            }
        },
        "signs_stats": engine.sign_mapper.get_stats(),
    }


class ModelConfigRequest(BaseModel):
    model_size: str
    device: str
    compute_type: str
    initial_prompt: str | None = None
    hotwords: str | None = None


@app.post("/api/engine/load_model")
async def load_model(cfg: ModelConfigRequest):
    """Carga o cambia el modelo de Whisper con el hardware indicado."""
    was_running = engine.is_running
    mic_id = engine.audio_cfg.device_target if was_running else None

    if was_running:
        engine.stop()

    engine.load_transcriber(
        model_size=cfg.model_size,
        device=cfg.device,
        compute_type=cfg.compute_type,
        initial_prompt=cfg.initial_prompt,
        hotwords=cfg.hotwords,
    )

    if was_running:
        engine.start(device_id=mic_id)

    return {"status": "ok", "message": f"Modelo {cfg.model_size} cargado con éxito en {cfg.device}."}


class StartEngineRequest(BaseModel):
    mic_id: str | None = None
    silence_duration: float = VADConfig().silence_duration


@app.post("/api/engine/start")
async def start_engine(req: StartEngineRequest):
    """Inicia la captura y transcripción."""
    engine.start(device_id=req.mic_id, silence_duration=req.silence_duration)
    return {"status": "ok", "message": "Motor iniciado"}


@app.post("/api/engine/stop")
async def stop_engine():
    """Detiene la captura de audio y transcripción."""
    engine.stop()
    return {"status": "ok", "message": "Motor detenido"}


class ContextRequest(BaseModel):
    initial_prompt: str | None = None
    hotwords: str | None = None


class LLMSetupRequest(BaseModel):
    enabled: bool = LLMConfig().enabled
    api_key: str = LLMConfig().api_key
    model: str = LLMConfig().model
    base_url: str = LLMConfig().base_url


@app.get("/api/engine/fetch_models")
async def fetch_available_models(api_key: str | None = None, base_url: str | None = None):
    """Consulta directamente a la API el listado de modelos disponibles."""
    url = (base_url or engine.llm_cfg.base_url).rstrip("/") + "/models"
    key = api_key or engine.llm_cfg.api_key
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                models = [m.get("id") for m in data.get("data", []) if m.get("id")]
                return {"status": "ok", "models": models}
    except Exception as e:
        return {"status": "error", "message": str(e), "models": []}
    return {"status": "ok", "models": ["auto"]}


@app.post("/api/engine/llm_config")
async def update_llm_config(req: LLMSetupRequest):
    """Actualiza la configuración del normalizador discursivo LLM."""
    engine.configure_llm(
        enabled=req.enabled,
        api_key=req.api_key.strip(),
        model=req.model.strip(),
        base_url=req.base_url.strip(),
    )
    status_str = "activada" if req.enabled else "desactivada"
    return {"status": "ok", "message": f"Normalización LLM {status_str} ({req.model})."}


@app.post("/api/engine/context")
async def update_context(req: ContextRequest):
    """Actualiza en caliente el guión o palabras clave."""
    engine.update_context(initial_prompt=req.initial_prompt, hotwords=req.hotwords)
    return {"status": "ok", "message": "Contexto actualizado en caliente"}


@app.post("/api/upload_script")
async def upload_script(file: UploadFile = File(...)):
    """Sube un guión en texto o markdown para pre-cargar el contexto de la ponencia."""
    content_bytes = await file.read()
    try:
        text_content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text_content = content_bytes.decode("latin-1")

    # Tomar las primeras palabras clave o resumen inicial para el prompt
    clean_lines = [l.strip() for l in text_content.splitlines() if l.strip()]
    preview_prompt = " ".join(clean_lines[:5])[:400]

    engine.update_context(initial_prompt=preview_prompt, hotwords=None)

    return {
        "filename": file.filename,
        "characters": len(text_content),
        "lines": len(clean_lines),
        "injected_prompt": preview_prompt,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Canal WebSocket bidireccional para métricas y transcripción en vivo."""
    await websocket.accept()
    connected_clients.add(websocket)
    try:
        while True:
            # Mantener conexión activa y recibir comandos si fuera necesario
            await websocket.receive_text()
    except WebSocketDisconnect:
        connected_clients.remove(websocket)
    except Exception:
        connected_clients.discard(websocket)


class CaseInsensitiveStaticFiles(StaticFiles):
    """
    Subclase de StaticFiles que permite servir archivos ignorando mayúsculas/minúsculas en Linux.
    Si la búsqueda por coincidencia exacta falla, busca de forma insensible a mayúsculas
    componente a componente, manteniendo la seguridad y protección de directorio.
    """
    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        full_path, stat_result = super().lookup_path(path)
        if stat_result is not None:
            return full_path, stat_result

        if path.startswith(("/", "\\")):
            return "", None

        parts = os.path.normpath(path).split(os.sep)
        for directory in self.all_directories:
            curr = os.path.abspath(directory)
            matched = True
            for part in parts:
                if part in (".", ""):
                    continue
                if part == "..":
                    matched = False
                    break
                part_lower = part.lower()
                try:
                    entries = os.listdir(curr)
                except OSError:
                    matched = False
                    break
                found_name = next((e for e in entries if e.lower() == part_lower), None)
                if not found_name:
                    matched = False
                    break
                curr = os.path.join(curr, found_name)

            if matched:
                try:
                    real_path = os.path.realpath(curr)
                    dir_real = os.path.realpath(directory)
                    if os.path.commonpath([real_path, dir_real]) == dir_real:
                        return real_path, os.stat(real_path)
                except (FileNotFoundError, NotADirectoryError, OSError):
                    continue

        return "", None


# Servir catálogo de imágenes de signos LSE con soporte case-insensitive
SIGNS_DIR = os.path.join(os.path.dirname(__file__), "signs")
if os.path.exists(SIGNS_DIR):
    app.mount("/signs", CaseInsensitiveStaticFiles(directory=SIGNS_DIR), name="signs")

# Servir caché local de vídeos e imágenes de ARASAAC y DILSE con soporte case-insensitive
SIGNS_CACHE_DIR = os.path.join(os.path.dirname(__file__), "signs_cache")
os.makedirs(SIGNS_CACHE_DIR, exist_ok=True)
app.mount("/signs-cache", CaseInsensitiveStaticFiles(directory=SIGNS_CACHE_DIR), name="signs-cache")

# Servir catálogo offline oficial de ARASAAC LSE (vídeos e imágenes locales de data/LSE-data)
LSE_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "LSE-data")
if os.path.exists(LSE_DATA_DIR):
    app.mount("/lse-data", CaseInsensitiveStaticFiles(directory=LSE_DATA_DIR), name="lse-data")


class MapGlossRequest(BaseModel):
    gloss_text: str


@app.post("/api/signs/map")
async def map_gloss_endpoint(req: MapGlossRequest):
    """Mapea una cadena de glosas a sus signos correspondientes."""
    return {
        "gloss_text": req.gloss_text,
        "signs": engine.sign_mapper.map_gloss(req.gloss_text)
    }


# Servir interfaz web principal
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "web")
os.makedirs(FRONTEND_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", response_class=HTMLResponse)
async def get_index():
    index_file = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index_file):
        with open(index_file, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>Panel de Control no inicializado</h1>"
