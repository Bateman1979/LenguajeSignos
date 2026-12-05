"""
Pruebas unitarias para el módulo de Transcripción a GLOSA LSE (LSEGlosser).
Verifica inicialización, modo deshabilitado, manejo de texto vacío y estructura de respuesta.
"""

import os
import sys

# Asegurar que la raíz del proyecto esté en sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import LLMConfig
from src.lse_glosser import LSEGlosser, SYSTEM_PROMPT


def test_glosser_init():
    """Verifica que LSEGlosser se inicialice correctamente con la configuración."""
    cfg = LLMConfig(enabled=True, model="gpt-4o-mini")
    glosser = LSEGlosser(cfg)
    assert glosser.config.model == "gpt-4o-mini"
    assert "GLOSA" in SYSTEM_PROMPT
    assert "Tiempo / Lugar" in SYSTEM_PROMPT
    assert "dactilológico" in SYSTEM_PROMPT


def test_glosser_disabled():
    """Verifica que si LLMConfig.enabled=False, no intente realizar llamadas HTTP."""
    cfg = LLMConfig(enabled=False)
    glosser = LSEGlosser(cfg)
    result = glosser.to_gloss("Mañana voy al hospital.")
    assert result["status"] == "disabled"
    assert result["gloss_text"] == ""
    assert result["latency"] == 0.0
    assert result["error"] is None


def test_glosser_empty_input():
    """Verifica que texto vacío o con solo espacios retorne estado empty."""
    cfg = LLMConfig(enabled=True, api_key="sk-dummy")
    glosser = LSEGlosser(cfg)
    result = glosser.to_gloss("   ")
    assert result["status"] == "empty"
    assert result["gloss_text"] == ""


def test_glosser_network_error_graceful_handling():
    """Verifica que un fallo de conexión o URL inválida no lance excepciones no controladas."""
    cfg = LLMConfig(enabled=True, api_key="sk-dummy", base_url="http://127.0.0.1:59999/v1", timeout=0.5)
    glosser = LSEGlosser(cfg)
    result = glosser.to_gloss("Hola mundo.")
    assert result["status"] == "error"
    assert result["gloss_text"] == ""
    assert result["error"] is not None
    assert "ConnectError" in result["error"] or "ConnectTimeout" in result["error"] or "error" in result["error"].lower()


def test_glosser_success_mock():
    """Verifica el flujo exitoso de respuesta del LLM, extracción de choice y normalización de verbos."""
    from unittest.mock import MagicMock, patch

    cfg = LLMConfig(enabled=True, api_key="sk-test", base_url="https://api.openai.com/v1")
    glosser = LSEGlosser(cfg)

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "AYER MADRID NOSOTROS IR Y DESPUÉS CENAR"
                }
            }
        ]
    }

    with patch("httpx.Client.post", return_value=mock_resp):
        res = glosser.to_gloss("Ayer fuimos a Madrid y después cenamos.")
        assert res["status"] == "ok"
        assert res["error"] is None
        assert res["gloss_text"] == "AYER MADRID NOSOTROS IR Y DESPUÉS CENAR"


if __name__ == "__main__":
    test_glosser_init()
    test_glosser_disabled()
    test_glosser_empty_input()
    test_glosser_network_error_graceful_handling()
    test_glosser_success_mock()
    print("✅ Todas las pruebas de LSEGlosser completadas con éxito.")

