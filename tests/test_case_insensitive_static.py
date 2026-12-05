import unittest
from fastapi.testclient import TestClient
from src.server import app


class TestCaseInsensitiveStaticFiles(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_case_insensitive_signs_cache(self):
        """Verifica que imágenes en signs-cache respondan con 200 OK tanto en mayúsculas como minúsculas."""
        # humor.png existe en disco como humor.png
        res_lower = self.client.get("/signs-cache/images/humor.png")
        self.assertEqual(res_lower.status_code, 200)

        res_upper = self.client.get("/signs-cache/images/HUMOR.png")
        self.assertEqual(res_upper.status_code, 200)

        # maravilloso.png
        res_maravilloso_upper = self.client.get("/signs-cache/images/MARAVILLOSO.png")
        self.assertEqual(res_maravilloso_upper.status_code, 200)

        # increible.png
        res_increible_upper = self.client.get("/signs-cache/images/INCREIBLE.png")
        self.assertEqual(res_increible_upper.status_code, 200)

    def test_case_insensitive_local_signs(self):
        """Verifica que signos locales respondan sin importar el casing."""
        res = self.client.get("/signs/preguntas/por_que.png")
        # En disco está POR_QUE.png
        self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
