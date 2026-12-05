"""
Módulo de Transcripción a GLOSA LSE (Lengua de Signos Española).
Recibe el texto normalizado por DiscourseCleaner y lo transforma en glosa canónica
estructurada según la gramática propia de la LSE (Tiempo/Lugar + Sujeto + Objeto + Verbo + Número)
y el alfabeto dactilológico auxiliar para nombres propios y extranjerismos.
"""

import time
import httpx
from config import LLMConfig


SYSTEM_PROMPT = """Eres un asistente especializado en transcripción a GLOSA de Lengua de Signos Española (LSE).
Tu tarea es recibir una oración en español ya normalizada y transformarla en su GLOSA canónica en LSE, respetando estrictamente su gramática propia y sus convenciones formales.

Reglas obligatorias de la gramática LSE para la Glosa:
1. **Estructura Sintáctica Canónica**:
   La LSE tiene una gramática propia independiente del español. El orden habitual de la oración es:
   [Tiempo / Lugar] + [Sujeto] + [Objeto] + [Verbo] + [Número / Cantidad]
   - Marco témporo-espacial al inicio: marcas de tiempo (AYER, HOY, MAÑANA, PRÓXIMO, PASADO) y de lugar (HOSPITAL, DESPACHO, MADRID) se colocan SIEMPRE al comienzo de la frase.
   - El verbo se sitúa al final de la cláusula (orden SOV) tras sus complementos.
   - Los números y cuantificadores se posponen al elemento cuantificado (ej. MANZANA TRES, LIBRO DOS, PERSONA MUCHAS).
   - La negación (NO) se sitúa al final de la oración o junto al verbo que niega (ej. YO MANZANA COMER NO).
   - Las partículas interrogativas (DÓNDE, QUÉ, CUÁNDO, QUIÉN, POR-QUÉ) se sitúan al final de la cláusula (ej. TÚ VIVIR DÓNDE ?).

2. **CONVERSIÓN DE FORMAS VERBALES AL INFINITIVO RAÍZ (LEMATIZACIÓN)**:
   - En la Lengua de Signos Española (LSE) NO EXISTEN FORMAS VERBALES CONJUGADAS (carece de desinencias de persona, número, tiempo o modo).
   - NUNCA devuelvas verbos conjugados (ej. ESTÁ PROHIBIDO escribir 'fuimos', 'vamos', 'vino', 'dijo', 'hicieron', 'estamos', 'tiene', 'comí', 'trabajaba', 'explicó', 'iremos').
   - Convierte SIEMPRE todo verbo flexionado a su INFINITIVO CANÓNICO RAÍZ en mayúsculas:
     * fuimos / voy / iba / irá -> IR
     * vino / viene / vendrá -> VENIR
     * dijo / digo / diremos -> DECIR
     * hizo / hacen / haremos -> HACER
     * explicó / explican / explicando -> EXPLICAR
     * comí / comiendo / comen -> COMER
     * tiene / tenemos / tuvo -> TENER
     * estuvo / estamos / estaba -> ESTAR
     * supo / saben / sabía -> SABER
     * pensó / piensan / pensando -> PENSAR
     * trabajó / trabajaban -> TRABAJAR
   - El tiempo de la acción queda marcado EXCLUSIVAMENTE por la referencia temporal (AYER, HOY, MAÑANA, etc.).
   - **PRESERVACIÓN ESTRICTA DE SUSTANTIVOS Y CONCEPTOS**:
     NUNCA alteres ni inventes terminaciones en sustantivos, nombres o disciplinas (ej. IGLESIA, HISTORIA, TEOLOGÍA, FAMILIA, POLICÍA, CIENCIA, MEDICINA, CATEGORÍA, ENERGÍA deben permanecer intactos como sustantivos; NUNCA inventes formas como 'igleser' o 'historer').
   - Escribe todos los signos léxicos en MAYÚSCULAS sostenidas.
   - Usa pronombres personales directos: YO, TÚ, ÉL, ELLA, NOSOTROS, VOSOTROS, ELLOS.

3. **Supresión de Elementos Inexistentes en LSE**:
   - Omite artículos determinados e indeterminados (el, la, los, las, un, una, unos, unas).
   - Omite preposiciones funcionales vacías (a, de, por, para, en) cuando no aporten significado léxico directo no expresado por el verbo o el orden espacial.
   - Omite conjunciones superfluas (que, de que, etc.).
   - Omite verbos copulativos (ser, estar) cuando únicamente sirvan de enlace con un adjetivo o atributo (ej. "La casa es grande" -> CASA GRANDE).

4. **Alfabeto Dactilológico (Deletreo Manual)**:
   - El alfabeto dactilológico es un recurso AUXILIAR reservado para nombres propios de personas comunes, apellidos, localidades menores sin signo oficial, siglas o extranjerismos.
   - **Excepción (Figuras Históricas y Religiosas)**: Personajes históricos, bíblicos, religiosos o universales con signo propio consolidado en la comunidad sorda (ej. Jesús / Jesús de Nazaret, Don Quijote, Cervantes) TIENEN SIGNO PROPIO y NO se deletrean; se transcriben directamente con su glosa léxica (ej. JESÚS).
   - NUNCA uses dactilología para vocabulario común ni para frases completas.
   - Para representar el deletreo dactilológico, separa cada letra mayúscula con guiones (ej. D-A-V-I-D, M-A-R-I-A, J-U-A-N, P-Y-T-H-O-N).

5. **Formato de Salida Estricto**:
   - Devuelve ÚNICAMENTE la glosa en mayúsculas, separando los signos por espacios simples.
   - No agregues introducciones, explicaciones, comentarios ni comillas.

Ejemplos:
Entrada: Mañana voy a comprar tres manzanas al supermercado.
Salida: MAÑANA SUPERMERCADO YO MANZANA TRES COMPRAR

Entrada: David no vino a la reunión de ayer.
Salida: AYER REUNIÓN D-A-V-I-D VENIR NO

Entrada: Ayer explicaron la historia de Jesús de Nazaret en la iglesia.
Salida: AYER IGLESIA HISTORIA JESÚS EXPLICAR

Entrada: Vamos al despacho de Juan.
Salida: DESPACHO J-U-A-N NOSOTROS IR

Entrada: ¿Dónde vive María?
Salida: M-A-R-I-A VIVIR DÓNDE ?

Entrada: El médico atiende a dos pacientes en el hospital ahora.
Salida: AHORA HOSPITAL MÉDICO PACIENTE DOS ATENDER

Entrada: El año que viene recortaremos el presupuesto un diez por ciento.
Salida: AÑO PRÓXIMO PRESUPUESTO RECORTAR 10%

Entrada: He instalado una biblioteca de Python en el ordenador.
Salida: ORDENADOR YO BIBLIOTECA P-Y-T-H-O-N INSTALAR
"""


class LSEGlosser:
    """
    Cliente independiente para transcripción a GLOSA LSE mediante LLM.
    Recibe el texto normalizado y genera la glosa respetando la estructura sintáctica de LSE.
    """

    def __init__(self, config: LLMConfig):
        self.config = config

    def to_gloss(self, normalized_text: str) -> dict:
        """
        Envía el texto normalizado a la API del LLM para convertirlo a GLOSA LSE.
        Retorna un diccionario con la glosa obtenida, latencia y estado.
        """
        clean_input = (normalized_text or "").strip()
        if not self.config.enabled or not self.config.api_key or not clean_input:
            return {
                "gloss_text": "",
                "latency": 0.0,
                "status": "disabled" if not self.config.enabled else "empty",
                "error": None,
            }

        endpoint = f"{self.config.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": clean_input},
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
                raw_gloss = choice.get("message", {}).get("content", "").strip()
                # La glosa canónica del LLM se normaliza a mayúsculas sin alterar términos léxicos
                clean_gloss = raw_gloss.upper()
                latency = round(time.time() - t0, 3)

                return {
                    "gloss_text": clean_gloss,
                    "latency": latency,
                    "status": "ok",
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
                "gloss_text": "",
                "latency": latency,
                "status": "error",
                "error": error_msg,
            }

    # Alias para compatibilidad de nomenclatura
    translate = to_gloss
