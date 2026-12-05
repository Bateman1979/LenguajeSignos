"""
Módulo de Normalización Discursiva en Tiempo Real mediante LLM.
Limpia muletillas, pausas, falsos arranques y autocorrecciones del habla espontánea,
reparando incoherencias de ASR con apoyo del contexto previo para LSE.
"""

import time
import httpx
from config import LLMConfig


SYSTEM_PROMPT = """Eres un asistente especializado en normalización discursiva y corrección de transcripciones orales en español.
Tu objetivo es tomar la transcripción directa generada por Whisper y devolver una oración limpia, canónica y gramaticalmente coherente en español estándar, eliminando muletillas, autocorrecciones y errores fonéticos de ASR.
(Nota: La adaptación a glosa LSE con infinitivos y orden témporo-espacial se realiza en la siguiente fase de glosado; en esta etapa debes devolver español estándar bien redactado).

Reglas estrictas:
1. **Corrección de errores de ASR y fonéticos**: Whisper a menudo comete errores por homofonía, ruido ambiental o mala articulación (palabras que no encajan semánticamente en la frase). Evalúa el significado global y el contexto previo para sustituir términos erróneos por la opción real más verosímil que el orador intentó decir.
2. **Uso del contexto previo**: Si se proporciona un "Contexto previo", úsalo ÚNICAMENTE como referencia temática y semántica para desambiguar términos confusos de la frase actual. NUNCA incluyas ni repitas el contexto previo en tu respuesta.
3. **Eliminación de muletillas y vacilaciones**: Suprime muletillas orales ("eh", "este", "bueno", "o sea", "digamos", "pues", "la verdad"), repeticiones por vacilación ("en el... en el") y falsos arranques.
4. **Resolución de autocorrecciones**: Si el hablante rectifica sobre la marcha ("vamos a la sala... a la sala no, al despacho"), conserva únicamente la rectificación final ("Vamos al despacho").
5. **Preservación estricta del significado**: No resumas en exceso ni agregues ideas que el orador no haya pretendido transmitir.
6. **Formato de salida**: Devuelve ÚNICAMENTE la oración final en texto plano. No incluyas comillas, introducciones, etiquetas ni comentarios.

Ejemplos:
Entrada: bueno eh vamos a reunirnos mañana en el en el despacho de dirección
Salida: Vamos a reunirnos mañana en el despacho de dirección.

Contexto previo: "Estamos revisando los presupuestos del departamento."
Entrada: y por eso las partidas del año que viene se recortan un dies por ciento
Salida: Y por eso las partidas del año que viene se recortan un 10%.

Contexto previo: "El paciente presenta dificultad respiratoria."
Entrada: le aplicaremos una nebulosa... no, una nebulización cada ocho horas
Salida: Le aplicaremos una nebulización cada ocho horas.

Entrada: Fuimos al parque y después cenamos en casa.
Salida: Fuimos al parque y después cenamos en casa.
"""


class DiscourseCleaner:
    """
    Cliente para normalización discursiva mediante APIs compatibles con OpenAI.
    Mantiene silencio en terminal para no duplicar eventos con la interfaz web.
    """

    def __init__(self, config: LLMConfig):
        self.config = config

    def clean(self, raw_text: str, previous_context: str | None = None) -> dict:
        """
        Envía el texto crudo transcrito por Whisper a la API del LLM junto con el contexto previo.
        Retorna un diccionario con el texto normalizado, latencia y estado.
        """
        if not self.config.enabled or not self.config.api_key or not raw_text.strip():
            return {
                "cleaned_text": raw_text.strip(),
                "latency": 0.0,
                "is_cleaned": False,
                "status": "disabled",
                "error": None,
            }

        endpoint = f"{self.config.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

        # Construir el contenido de usuario enriquecido con contexto previo si existe
        if previous_context and previous_context.strip():
            user_content = f"Contexto previo: \"{previous_context.strip()}\"\nEntrada: \"{raw_text.strip()}\""
        else:
            user_content = raw_text.strip()

        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": 160,
            "temperature": self.config.temperature,
        }

        t0 = time.time()
        try:
            with httpx.Client(timeout=self.config.timeout) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
                choice = data.get("choices", [{}])[0]
                cleaned = choice.get("message", {}).get("content", "").strip()

                latency = round(time.time() - t0, 3)

                # Diferenciar si el LLM modificó la frase o si la consideró ya perfecta
                is_different = bool(cleaned and cleaned.lower() != raw_text.strip().lower())
                status = "modified" if is_different else "unchanged"

                return {
                    "cleaned_text": cleaned or raw_text.strip(),
                    "latency": latency,
                    "is_cleaned": True,
                    "status": status,
                    "error": None,
                }
        except Exception as e:
            latency = round(time.time() - t0, 3)
            error_msg = f"{type(e).__name__}: {str(e)}"
            if isinstance(e, httpx.HTTPStatusError):
                try:
                    err_json = e.response.json()
                    detail = err_json.get("error", {}).get("message")
                    if detail:
                        error_msg = f"HTTP {e.response.status_code}: {detail}"
                except Exception:
                    pass
            return {
                "cleaned_text": raw_text.strip(),
                "latency": latency,
                "is_cleaned": False,
                "status": "error",
                "error": error_msg,
            }
