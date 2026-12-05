"""
Extractor del Catálogo Oficial LSE de Fundación CNSE (DILSE).
Consulta el endpoint de autocompletado y catálogo léxico de DILSE mediante
rastreo sistemático por prefijos y semillas para generar data/dilse_lse_catalog.json.
"""

import argparse
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Set


def normalize_key(text: str) -> str:
    """Normaliza una palabra eliminando tildes y diacríticos para indexación determinista."""
    clean = text.replace("ñ", "n").replace("Ñ", "N")
    nfkd = unicodedata.normalize("NFKD", clean)
    clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"^[^\w]+|[^\w]+$", "", clean).upper()


def label_to_slug(label: str) -> str:
    """Extrae el slug canónico para las URLs de imagen y vídeo en bddilse/images/stories/."""
    # Eliminar desdoblamientos de género como ', da', ', tra', ', ca'
    base = re.sub(r",\s*.*$", "", label).strip().lower()
    # Sustituir acentos y espacios
    accents = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u",
        "Á": "a", "É": "e", "Í": "i", "Ó": "o", "Ú": "u",
    }
    for orig, repl in accents.items():
        base = base.replace(orig, repl)
    base = re.sub(r"\s+", "-", base)
    base = re.sub(r"[^\w\-]", "", base)
    return base


def derive_aliases(label: str, main_norm: str) -> List[str]:
    """Extrae variantes de género si el label incluye desdoble (ej. 'otro, tra' -> ['OTRA'])."""
    aliases = []
    # Casos como 'otro, tra' -> 'otra'
    match_tra = re.search(r"^(\w+)o,\s*(\w+)a$", label, re.I)
    if match_tra:
        prefix = match_tra.group(1)
        fem = normalize_key(f"{prefix}a")
        if fem != main_norm:
            aliases.append(fem)

    # Casos como 'físico, ca' -> 'física'
    match_ca = re.search(r"^(\w+)co,\s*ca$", label, re.I)
    if match_ca:
        prefix = match_ca.group(1)
        fem = normalize_key(f"{prefix}ca")
        if fem != main_norm:
            aliases.append(fem)

    # Casos como 'profesor, ra' -> 'profesora'
    match_ra = re.search(r"^(\w+),\s*ra$", label, re.I)
    if match_ra:
        stem = match_ra.group(1)
        fem = normalize_key(f"{stem}a")
        if fem != main_norm:
            aliases.append(fem)

    return aliases


def fetch_dilse_words_for_query(query: str, headers: Dict[str, str], timeout: float = 6.0) -> List[Dict[str, Any]]:
    """Consulta el endpoint JSON de autocompletado de DILSE para un término o prefijo."""
    url = f"https://fundacioncnse-dilse.org/php/buscador-autocompletar_nuevo.php?buscar={urllib.parse.quote(query)}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = resp.read().decode("utf-8", errors="ignore")
            if content.strip().startswith("["):
                return json.loads(content)
    except Exception:
        pass
    return []


def run_extractor(letters: str = None, seed_words: List[str] = None, max_depth: int = 3, delay_sec: float = 0.15, output_file: str = None):
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if not output_file:
        output_file = os.path.join(project_root, "data", "dilse_lse_catalog.json")

    os.makedirs(os.path.dirname(output_file), exist_ok=True)

    catalog: Dict[str, Any] = {}
    if os.path.exists(output_file):
        try:
            with open(output_file, "r", encoding="utf-8") as f:
                catalog = json.load(f)
            print(f"Catálogo existente cargado con {len(catalog)} términos.")
        except Exception as e:
            print(f"Aviso al cargar catálogo existente: {e}")

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    alphabet = list("abcdefghijklmnñopqrstuvwxyz")

    # 1. Procesar palabras semilla si se proporcionan (ej: palabras de prueba prioritarias)
    if seed_words:
        print(f"\nExtrayendo {len(seed_words)} términos semilla prioritarios...")
        for w in seed_words:
            w_clean = w.strip()
            if not w_clean:
                continue
            items = fetch_dilse_words_for_query(w_clean, headers)
            for item in items:
                lbl = item.get("label", "").strip()
                if not lbl:
                    continue
                slug = label_to_slug(lbl)
                norm_key = normalize_key(slug)
                if not norm_key:
                    continue

                aliases = derive_aliases(lbl, norm_key)
                catalog[norm_key] = {
                    "word": norm_key,
                    "label": lbl,
                    "slug": slug,
                    "category": "DILSE LSE",
                    "source": "dilse",
                    "photo": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png",
                    "video": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov",
                    "aliases": aliases,
                }
                for alias in aliases:
                    if alias not in catalog:
                        catalog[alias] = {
                            "word": alias,
                            "canonical_word": norm_key,
                            "label": lbl,
                            "slug": slug,
                            "category": "DILSE LSE",
                            "source": "dilse",
                            "photo": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png",
                            "video": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov",
                            "aliases": [],
                        }
            time.sleep(delay_sec)

    # 2. Rastreo por prefijos del alfabeto
    target_letters = list(letters) if letters else alphabet
    print(f"\nIniciando rastreo por prefijos para letras: {' '.join(target_letters)}")
    print(f"Profundidad máxima: {max_depth} caracteres. Pausa entre peticiones: {delay_sec}s\n")

    total_queries = 0

    for letter in target_letters:
        queue = [letter]
        letter_found = 0

        while queue:
            prefix = queue.pop(0)
            total_queries += 1
            items = fetch_dilse_words_for_query(prefix, headers)

            for item in items:
                lbl = item.get("label", "").strip()
                if not lbl:
                    continue
                slug = label_to_slug(lbl)
                norm_key = normalize_key(slug)
                if not norm_key:
                    continue

                if norm_key not in catalog:
                    letter_found += 1

                aliases = derive_aliases(lbl, norm_key)
                catalog[norm_key] = {
                    "word": norm_key,
                    "label": lbl,
                    "slug": slug,
                    "category": "DILSE LSE",
                    "source": "dilse",
                    "photo": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png",
                    "video": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov",
                    "aliases": aliases,
                }
                for alias in aliases:
                    if alias not in catalog:
                        catalog[alias] = {
                            "word": alias,
                            "canonical_word": norm_key,
                            "label": lbl,
                            "slug": slug,
                            "category": "DILSE LSE",
                            "source": "dilse",
                            "photo": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png",
                            "video": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov",
                            "aliases": [],
                        }

            # Si devuelve el tope (10), expandimos un nivel más si no superamos max_depth
            if len(items) == 10 and len(prefix) < max_depth:
                for next_char in alphabet:
                    queue.append(prefix + next_char)

            time.sleep(delay_sec)

        print(f"Letra '{letter}' finalizada: +{letter_found} nuevos términos (total acumulado: {len(catalog)})")

        # Guardado incremental tras cada letra
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(catalog, f, ensure_ascii=False, indent=2)

    print(f"\n==================================================")
    print(f"Extracción DILSE completada con éxito.")
    print(f"Consultas HTTP realizadas: {total_queries}")
    print(f"Total palabras únicas en catálogo: {len(catalog)}")
    print(f"Catálogo guardado en: {output_file}")
    print(f"==================================================")


def main():
    parser = argparse.ArgumentParser(description="Extractor de catálogo oficial LSE desde Fundación CNSE (DILSE)")
    parser.add_argument("--letters", type=str, default=None, help="Letras a rastrear (ej: 'fo' para F y O, o vacío para todo)")
    parser.add_argument("--seeds", type=str, default=None, help="Lista de palabras semilla separadas por comas")
    parser.add_argument("--max-depth", type=int, default=3, help="Profundidad máxima de prefijos (por defecto: 3)")
    parser.add_argument("--delay", type=float, default=0.15, help="Pausa entre peticiones en segundos (por defecto: 0.15)")
    parser.add_argument("--output", type=str, default=None, help="Archivo JSON de destino")
    args = parser.parse_args()

    seeds = None
    if args.seeds:
        seeds = [w.strip() for w in args.seeds.split(",") if w.strip()]

    run_extractor(
        letters=args.letters,
        seed_words=seeds,
        max_depth=args.max_depth,
        delay_sec=args.delay,
        output_file=args.output,
    )


if __name__ == "__main__":
    main()
