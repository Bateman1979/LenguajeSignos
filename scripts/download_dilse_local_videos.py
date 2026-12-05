"""
Descargador de vídeos oficiales LSE de Fundación CNSE (DILSE).
Descarga los clips de vídeo (.mov) correspondientes a los signos locales
guardándolos en src/signs_cache/videos/ para disponibilidad 100% offline.
"""

import os
import sys
import time
import urllib.request

# Asegurar path de importación
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from src.sign_mapper import SignMapper


def download_dilse_videos(max_items: int = None, delay_sec: float = 0.5):
    mapper = SignMapper()
    cache_videos_dir = mapper.cache_videos_dir
    os.makedirs(cache_videos_dir, exist_ok=True)

    words = sorted(list(mapper.lexical_signs.keys()))
    if max_items:
        words = words[:max_items]

    total = len(words)
    print(f"Iniciando comprobación y descarga de {total} signos desde DILSE...")
    print(f"Destino: {cache_videos_dir}\n")

    downloaded = 0
    already_present = 0
    not_found = 0

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    for idx, word in enumerate(words, 1):
        target_file = os.path.join(cache_videos_dir, f"{word}_dilse.mov")

        if os.path.exists(target_file) and os.path.getsize(target_file) > 0:
            already_present += 1
            print(f"[{idx}/{total}] {word} -> Ya en caché local.")
            continue

        url = f"https://fundacioncnse-dilse.org/bddilse/images/stories/{word.lower()}.mov"
        temp_file = target_file + ".tmp"

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status == 200:
                    with open(temp_file, "wb") as f:
                        f.write(resp.read())
                    os.replace(temp_file, target_file)
                    size_kb = round(os.path.getsize(target_file) / 1024, 1)
                    downloaded += 1
                    print(f"[{idx}/{total}] {word} -> Descargado ({size_kb} KB).")
                else:
                    not_found += 1
                    print(f"[{idx}/{total}] {word} -> No disponible (HTTP {resp.status}).")
        except urllib.error.HTTPError as e:
            not_found += 1
            print(f"[{idx}/{total}] {word} -> No disponible ({e.code}).")
        except Exception as e:
            not_found += 1
            print(f"[{idx}/{total}] {word} -> Error: {e}")
        finally:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass

        # Pausa respetuosa para no saturar el servidor de Fundación CNSE
        time.sleep(delay_sec)

    print("\n" + "=" * 50)
    print("Resumen de descarga DILSE:")
    print(f" - Ya en caché: {already_present}")
    print(f" - Descargados ahora: {downloaded}")
    print(f" - No encontrados / omitidos: {not_found}")
    print(f" - Total procesados: {total}")
    print("=" * 50)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Descargar vídeos DILSE para signos locales.")
    parser.add_argument("--limit", type=int, default=None, help="Límite máximo de palabras a descargar.")
    parser.add_argument("--delay", type=float, default=0.4, help="Pausa en segundos entre peticiones (por defecto: 0.4s).")
    args = parser.parse_args()

    download_dilse_videos(max_items=args.limit, delay_sec=args.delay)
