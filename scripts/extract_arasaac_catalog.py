"""
Extractor del Catálogo Oficial LSE de ARASAAC.
Descarga el bundle JavaScript de ARASAAC, extrae el módulo lseData.js
y genera el catálogo unificado en data/arasaac_lse_catalog.json.
"""

import json
import os
import re
import subprocess
import unicodedata
import urllib.request


def normalize_key(text: str) -> str:
    """Normaliza una palabra eliminando acentos y eñes para búsqueda determinista."""
    clean = text.replace("ñ", "n").replace("Ñ", "N")
    nfkd = unicodedata.normalize("NFKD", clean)
    clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"^[^\w]+|[^\w]+$", "", clean).upper()


def extract_catalog():
    bundle_url = "https://arasaac.org/21.d4a5e1cf3fc161d646fe.chunk.js"
    print(f"Descargando bundle desde {bundle_url}...")
    req = urllib.request.Request(bundle_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as resp:
        content = resp.read().decode("utf-8", errors="ignore")

    marker = '"./app/containers/LSE/lseData.js":function(e,a,i){"use strict";var o='
    idx = content.find(marker)
    if idx == -1:
        raise ValueError("No se encontró el marcador de lseData.js en el bundle.")

    start = idx + len(marker)
    end = content.find(";a.a=o}", start)
    obj_str = content[start:end]

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    data_dir = os.path.join(project_root, "data")
    os.makedirs(data_dir, exist_ok=True)

    temp_js = os.path.join(data_dir, "_temp_lse.js")
    with open(temp_js, "w", encoding="utf-8") as f:
        f.write("const data = " + obj_str + ";\nprocess.stdout.write(JSON.stringify(data));\n")

    raw_json = subprocess.check_output(["node", temp_js], encoding="utf-8")
    if os.path.exists(temp_js):
        os.remove(temp_js)

    data = json.loads(raw_json)
    catalog = {}
    total_videos = 0
    total_images = 0

    for raw_word, definitions in data.items():
        norm_word = normalize_key(raw_word)
        meanings = []
        primary_video = None
        primary_image = None

        for d in definitions:
            desc = d.get("desc", "")
            id_palabra = d.get("idPalabra", "")
            items = d.get("items", [])

            video_id = None
            image_id = None
            for item in items:
                if item.get("tipo") == 11:
                    video_id = item.get("idImagen")
                    total_videos += 1
                elif item.get("tipo") == 12:
                    image_id = item.get("idImagen")
                    total_images += 1

            video_url = f"https://static.arasaac.org/lse-acepciones/{video_id}.mp4" if video_id else None
            image_url = f"https://static.arasaac.org/lse-images/{image_id}.jpg" if image_id else None

            if not primary_video and video_url:
                primary_video = video_url
            if not primary_image and image_url:
                primary_image = image_url

            meanings.append({
                "desc": desc,
                "idPalabra": id_palabra,
                "video_id": video_id,
                "image_id": image_id,
                "video_url": video_url,
                "image_url": image_url
            })

        catalog[norm_word] = {
            "word": raw_word,
            "normalized": norm_word,
            "meanings": meanings,
            "primary_video_url": primary_video,
            "primary_image_url": primary_image
        }

    output_path = os.path.join(data_dir, "arasaac_lse_catalog.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)

    print(f"Catálogo generado con éxito: {len(catalog)} palabras, {total_videos} vídeos, {total_images} imágenes.")


if __name__ == "__main__":
    extract_catalog()
