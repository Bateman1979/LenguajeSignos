"""
Pruebas unitarias para el componente SignMapper (Mapeo de Glosas a Signos).
"""

import unittest
from src.sign_mapper import SignMapper, normalize_token


class TestSignMapper(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.mapper = SignMapper()

    def test_stats(self):
        stats = self.mapper.get_stats()
        self.assertGreater(stats["total_lexical_signs"], 200)
        self.assertEqual(stats["total_dactylology_letters"], 26)
        self.assertIn("saludos", stats["categories"])
        self.assertIn("verbos", stats["categories"])

    def test_normalize_token(self):
        self.assertEqual(normalize_token("¡Hola!"), "HOLA")
        self.assertEqual(normalize_token("MAMÁ"), "MAMA")
        self.assertEqual(normalize_token("niño"), "NINO")
        self.assertEqual(normalize_token("D-A-V-I-D"), "D-A-V-I-D")

    def test_lexical_sign_lookup(self):
        # Probar signo directo conocido
        result = self.mapper.map_gloss("HOLA")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "sign")
        self.assertEqual(result[0]["matched_key"], "HOLA")
        self.assertIsNotNone(result[0]["photo"])
        self.assertIsNotNone(result[0]["drawing"])

    def test_gender_alias_lookup(self):
        # Desdoble de género del catálogo local para variantes sin entrada individual (AMIGA -> AMIGOAMIGA)
        result = self.mapper.map_gloss("AMIGA")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "sign")
        self.assertEqual(result[0]["matched_key"], "AMIGOAMIGA")

        # ABUELO ahora dispone de signo y vídeo individual oficial en ARASAAC
        res_abuelo = self.mapper.map_gloss("ABUELO")
        self.assertEqual(len(res_abuelo), 1)
        self.assertEqual(res_abuelo[0]["source"], "arasaac")
        self.assertEqual(res_abuelo[0]["matched_key"], "ABUELO")

    def test_multiword_sign_lookup(self):
        # BUENOS DIAS debe agruparse en un solo signo
        result = self.mapper.map_gloss("BUENOS DIAS")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "sign")
        self.assertEqual(result[0]["matched_key"], "BUENOS_DIAS")

    def test_explicit_dactylology(self):
        # D-A-V-I-D debe descomponerse en 5 letras
        result = self.mapper.map_gloss("D-A-V-I-D")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "dactylology")
        self.assertTrue(result[0]["is_spelled"])
        self.assertEqual(len(result[0]["letters"]), 5)
        self.assertEqual(result[0]["letters"][0]["letter"], "D")
        self.assertTrue(result[0]["letters"][0]["image"].endswith("d-sinlogo.png"))

    def test_fallback_dactylology(self):
        # Término que no existe en local ni en ARASAAC debe deletrearse en dactilológico
        result = self.mapper.map_gloss("XYZW123")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "dactylology")
        self.assertTrue(result[0].get("is_fallback", False))

    def test_dilse_lookup_and_video(self):
        # FISICA y OTRO se resuelven directamente en el catálogo de DILSE
        result = self.mapper.map_gloss("FISICA")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "sign")
        self.assertEqual(result[0]["source"], "dilse")
        self.assertTrue(result[0]["has_video"])
        self.assertTrue("fisica" in result[0]["video"])

        # Desambiguación morfológica: plural CONDICIONES -> CONDICION
        res_plural = self.mapper.map_gloss("CONDICIONES")
        self.assertEqual(len(res_plural), 1)
        self.assertEqual(res_plural[0]["type"], "sign")
        self.assertEqual(res_plural[0]["source"], "dilse")

    def test_arasaac_lookup_and_video(self):
        # CUENTO no está en local ni en DILSE pero sí en ARASAAC
        result = self.mapper.map_gloss("CUENTO")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "sign")
        self.assertEqual(result[0]["source"], "arasaac")
        self.assertTrue(result[0]["has_video"])
        self.assertTrue("12369.mp4" in result[0]["video"] or "CUENTO.mp4" in result[0]["video"])

    def test_arasaac_offline_local_paths(self):
        # Verificar resolución local offline y soporte de términos compuestos
        result = self.mapper.map_gloss("SERRUCHO MAQUINA DE COSER")
        self.assertEqual(len(result), 2)
        
        # SERRUCHO
        serrucho = result[0]
        self.assertEqual(serrucho["source"], "arasaac")
        self.assertTrue(serrucho["photo"].startswith("/lse-data/LSE_images/"))
        self.assertTrue(serrucho["video"].startswith("/lse-data/LSE_acepciones/"))
        self.assertTrue(serrucho["is_cached"])
        self.assertTrue(len(serrucho["desc"]) > 0)

        # MAQUINA DE COSER (compuesto)
        maquina = result[1]
        self.assertEqual(maquina["source"], "arasaac")
        self.assertTrue(maquina["photo"].startswith("/lse-data/LSE_images/"))
        self.assertTrue(maquina["video"].startswith("/lse-data/LSE_acepciones/"))
        self.assertTrue(maquina["is_cached"])


if __name__ == "__main__":
    unittest.main()
