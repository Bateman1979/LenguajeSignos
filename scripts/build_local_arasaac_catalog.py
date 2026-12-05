"""
Generador del Catálogo Consolidado Local LSE de ARASAAC.
Procesa data/lse.json y la carpeta data/LSE-data/ (LSE_images y LSE_acepciones)
para generar un catálogo local 100% offline en data/arasaac_lse_catalog.json.
"""

import json
import os
import re
import unicodedata


def normalize_key(text: str) -> str:
    """Normaliza una palabra eliminando diacríticos y caracteres no alfanuméricos."""
    clean = text.replace("ñ", "n").replace("Ñ", "N")
    nfkd = unicodedata.normalize("NFKD", clean)
    clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"^[^\w]+|[^\w]+$", "", clean).upper()


def build_catalog():
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    data_dir = os.path.join(project_root, "data")
    lse_json_path = os.path.join(data_dir, "lse.json")
    lse_data_dir = os.path.join(data_dir, "LSE-data")
    img_dir = os.path.join(lse_data_dir, "LSE_images")
    acep_dir = os.path.join(lse_data_dir, "LSE_acepciones")

    if not os.path.exists(lse_json_path):
        raise FileNotFoundError(f"No se encontró {lse_json_path}")
    if not os.path.exists(lse_data_dir):
        raise FileNotFoundError(f"No se encontró {lse_data_dir}")

    print("Cargando lse.json...")
    with open(lse_json_path, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    print("Indexando archivos locales de imágenes...")
    img_map = {}
    for f in os.listdir(img_dir):
        name, ext = os.path.splitext(f)
        if name.isdigit() and ext.lower() in (".png", ".jpg", ".jpeg"):
            img_map[int(name)] = f

    print("Indexando archivos locales de vídeos de acepciones...")
    acep_map = {}
    for f in os.listdir(acep_dir):
        name, ext = os.path.splitext(f)
        if name.isdigit() and ext.lower() == ".mp4":
            acep_map[int(name)] = f

    print(f"Archivos encontrados: {len(img_map)} imágenes, {len(acep_map)} vídeos.")

    catalog = {}
    total_with_local_video = 0
    total_with_local_image = 0

    for raw_word, definitions in raw_data.items():
        norm_key = normalize_key(raw_word)
        underscore_key = norm_key.replace(" ", "_")

        meanings = []
        primary_video = None
        primary_image = None
        primary_desc = None

        for d in definitions:
            desc = d.get("desc", "")
            id_palabra = d.get("idPalabra", "")
            items = d.get("items", [])

            vid_id = None
            img_id = None
            for it in items:
                t = it.get("tipo")
                if t == 11:
                    vid_id = it.get("idImagen")
                elif t == 12:
                    img_id = it.get("idImagen")

            vid_url = f"/lse-data/LSE_acepciones/{acep_map[vid_id]}" if vid_id and vid_id in acep_map else None
            img_url = f"/lse-data/LSE_images/{img_map[img_id]}" if img_id and img_id in img_map else None

            if not primary_video and vid_url:
                primary_video = vid_url
            if not primary_image and img_url:
                primary_image = img_url
            if not primary_desc and desc:
                primary_desc = desc

            meanings.append({
                "desc": desc,
                "idPalabra": id_palabra,
                "video_id": vid_id,
                "image_id": img_id,
                "video_url": vid_url,
                "image_url": img_url,
                "is_local": True
            })

        entry = {
            "word": raw_word,
            "normalized": norm_key,
            "desc": primary_desc or "",
            "meanings": meanings,
            "primary_video_url": primary_video,
            "primary_image_url": primary_image,
            "photo": primary_image,
            "video": primary_video,
            "has_video": bool(primary_video),
            "is_cached": True
        }

        if primary_video:
            total_with_local_video += 1
        if primary_image:
            total_with_local_image += 1

        catalog[norm_key] = entry
        if underscore_key != norm_key:
            catalog[underscore_key] = entry

    out_file = os.path.join(data_dir, "arasaac_lse_catalog.json")
    print(f"Guardando catálogo unificado en {out_file}...")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)

    print(f"Catálogo generado con éxito:")
    print(f" - Palabras originales en lse.json: {len(raw_data)}")
    print(f" - Total entradas indexadas (incluyendo variantes compuestas): {len(catalog)}")
    print(f" - Con vídeo local (.mp4): {total_with_local_video} ({total_with_local_video/len(raw_data)*100:.1f}%)")
    print(f" - Con imagen local (.png/.jpg): {total_with_local_image} ({total_with_local_image/len(raw_data)*100:.1f}%)")


if __name__ == "__main__":
    build_catalog()
