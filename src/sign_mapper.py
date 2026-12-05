"""
Mapeador de Glosas LSE a Signos Visuales (Imágenes, Vídeos y Dactilología).
Integra el catálogo local, el catálogo oficial de ARASAAC (3.700+ términos)
y un gestor de caché inteligente offline-first.
"""

import glob
import json
import os
import re
import threading
import unicodedata
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


def normalize_token(text: str) -> str:
    """
    Normaliza una palabra eliminando tildes, signos de puntuación y convirtiendo a mayúsculas.
    Sustituye la eñe por 'N' para alinear con la convención de archivos del repositorio.
    """
    if not text:
        return ""
    clean = text.replace("ñ", "n").replace("Ñ", "N")
    nfkd = unicodedata.normalize("NFKD", clean)
    clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    clean = re.sub(r"^[^\w]+|[^\w]+$", "", clean)
    return clean.upper()


class SignMapper:
    """
    Gestiona el catálogo de signos en imagen/vídeo y alfabeto dactilológico.
    Proporciona resolución rápida de glosas con fallback a ARASAAC y caché automática.
    """

    def __init__(self, signs_dir: Optional[str] = None):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(base_dir)

        if signs_dir is None:
            signs_dir = os.path.join(base_dir, "signs")

        self.signs_dir = signs_dir
        self.cache_dir = os.path.join(base_dir, "signs_cache")
        self.cache_videos_dir = os.path.join(self.cache_dir, "videos")
        self.cache_images_dir = os.path.join(self.cache_dir, "images")

        os.makedirs(self.cache_videos_dir, exist_ok=True)
        os.makedirs(self.cache_images_dir, exist_ok=True)

        self.lexical_signs: Dict[str, Dict[str, Any]] = {}
        self.dilse_catalog: Dict[str, Any] = {}
        self.arasaac_catalog: Dict[str, Any] = {}
        self.dactylology: Dict[str, str] = {}
        self.aliases: Dict[str, str] = {}
        self.categories: set = set()

        self._build_local_index()
        self._load_dilse_catalog(project_root)
        self._load_arasaac_catalog(project_root)

    def _build_local_index(self):
        """Escanea recursivamente la carpeta local de signos e indexa los recursos."""
        if not os.path.isdir(self.signs_dir):
            return

        pattern = os.path.join(self.signs_dir, "*", "*.png")
        for filepath in glob.glob(pattern):
            # Validar que no sea un archivo corrupto ni una página de error 404 HTML
            try:
                if os.path.getsize(filepath) < 300:
                    continue
                with open(filepath, "rb") as fp:
                    header = fp.read(16)
                    if not (header.startswith(b"\x89PNG\r\n\x1a\n") or header.startswith(b"\xff\xd8\xff")):
                        continue
            except Exception:
                continue

            cat = os.path.basename(os.path.dirname(filepath))
            filename = os.path.basename(filepath)
            name_no_ext = filename.replace(".png", "")

            # Ruta relativa servida por FastAPI en /signs/...
            rel_web_url = f"/signs/{cat}/{filename}"

            # 1. Indexar dactilológico (alfabeto lse)
            if cat == "dactilologico_lse":
                letter_match = re.match(r"^([a-zA-Z])-sinlogo", filename)
                if letter_match:
                    letter = letter_match.group(1).upper()
                    self.dactylology[letter] = rel_web_url
                continue

            self.categories.add(cat)

            # 2. Extraer nombre base y variantes (_DIBUJO, secuencias numéricas (1), etc.)
            is_drawing = "_DIBUJO" in name_no_ext
            clean_name = name_no_ext.replace("_DIBUJO", "")

            seq_match = re.search(r"\s*\((\d+)\)", clean_name)
            seq_num = int(seq_match.group(1)) if seq_match else 0
            base_key = re.sub(r"\s*\(\d+\)", "", clean_name).strip().upper()

            if base_key not in self.lexical_signs:
                self.lexical_signs[base_key] = {
                    "word": base_key,
                    "category": cat,
                    "source": "local",
                    "photo": None,
                    "drawing": None,
                    "video": None,
                    "has_video": False,
                    "is_cached": True,
                    "photos": [],
                    "drawings": [],
                }

            if is_drawing:
                self.lexical_signs[base_key]["drawings"].append((seq_num, rel_web_url))
            else:
                self.lexical_signs[base_key]["photos"].append((seq_num, rel_web_url))

        # Ordenar listas de secuencias y fijar foto/dibujo principal (priorizando seq 0)
        for key, entry in self.lexical_signs.items():
            entry["photos"].sort(key=lambda x: x[0])
            entry["drawings"].sort(key=lambda x: x[0])

            entry["photos_urls"] = [url for _, url in entry["photos"]]
            entry["drawings_urls"] = [url for _, url in entry["drawings"]]

            entry["photo"] = entry["photos_urls"][0] if entry["photos_urls"] else None
            entry["drawing"] = entry["drawings_urls"][0] if entry["drawings_urls"] else None

            # Desdoble automático de géneros para compuestos tipo ABUELOABUELA -> ABUELO, ABUELA
            if len(key) % 2 == 0:
                half = len(key) // 2
                p1, p2 = key[:half], key[half:]
                if p1.endswith("O") and p2.endswith("A") and p1[:-1] == p2[:-1]:
                    self.aliases[p1] = key
                    self.aliases[p2] = key

        # Alias comunes
        common_aliases = {
            "MAMA": "MAMA",
            "MAMÁ": "MAMA",
            "PAPA": "PAPA",
            "PAPÁ": "PAPA",
            "HOLA": "HOLA",
            "SALUDOS": "SALUDO",
            "SALUDAR": "SALUDO",
            "GRACIAS": "GRACIAS",
            "AGRADECER": "GRACIAS",
            "SI": "SI",
            "SÍ": "SI",
            "NO": "NO",
            "ADIOS": "ADIOS",
            "ADIÓS": "ADIOS",
        }
        for alias, target in common_aliases.items():
            if target in self.lexical_signs:
                self.aliases[alias] = target

    def _load_dilse_catalog(self, project_root: str):
        """Carga el catálogo léxico oficial de Fundación CNSE (DILSE) si está disponible."""
        catalog_path = os.path.join(project_root, "data", "dilse_lse_catalog.json")
        if os.path.isfile(catalog_path):
            try:
                with open(catalog_path, "r", encoding="utf-8") as f:
                    self.dilse_catalog = json.load(f)
            except Exception as e:
                print(f"Aviso: no se pudo cargar el catálogo de DILSE ({e})")

    def _load_arasaac_catalog(self, project_root: str):
        """Carga el catálogo de 3.700+ términos de ARASAAC si está disponible."""
        catalog_path = os.path.join(project_root, "data", "arasaac_lse_catalog.json")
        if os.path.isfile(catalog_path):
            try:
                with open(catalog_path, "r", encoding="utf-8") as f:
                    self.arasaac_catalog = json.load(f)
            except Exception as e:
                print(f"Aviso: no se pudo cargar el catálogo de ARASAAC ({e})")

    def _get_or_cache_media(self, norm_key: str, remote_url: Optional[str], media_type: str = "videos") -> Tuple[Optional[str], bool]:
        """
        Devuelve la URL web local si el archivo ya está en caché.
        Si no está, descarga síncronamente las imágenes (<400KB) para garantizar entrega
        inmediata sin enlaces rotos en el navegador, o lanza descarga en segundo plano para vídeos.
        """
        if not remote_url:
            return None, False

        clean_key = norm_key.strip().lower()

        # Determinar extensión preferida según la URL remota
        if remote_url.endswith(".mov"):
            ext = ".mov"
        elif remote_url.endswith(".mp4") or media_type == "videos":
            ext = ".mp4"
        elif remote_url.endswith(".png"):
            ext = ".png"
        else:
            ext = ".jpg"

        filename = f"{clean_key}{ext}"
        local_path = os.path.join(self.cache_dir, media_type, filename)
        web_url = f"/signs-cache/{media_type}/{filename}"

        # 1. Comprobar si existe en minúsculas, mayúsculas o con extensiones alternativas
        candidate_exts = [ext, ".png", ".jpg", ".jpeg"] if media_type == "images" else [ext, ".mp4", ".mov"]
        for trial_key in [clean_key, norm_key.strip()]:
            for trial_ext in candidate_exts:
                test_file = f"{trial_key}{trial_ext}"
                test_path = os.path.join(self.cache_dir, media_type, test_file)
                if os.path.exists(test_path) and os.path.getsize(test_path) > 0:
                    return f"/signs-cache/{media_type}/{test_file}", True

        # 2. Si es imagen y no existe en disco: descargar de inmediato síncronamente con timeout corto
        if media_type == "images":
            try:
                req = urllib.request.Request(
                    remote_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                )
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    data = resp.read()
                    if data and len(data) > 300:
                        temp_path = local_path + ".tmp"
                        with open(temp_path, "wb") as f:
                            f.write(data)
                        os.replace(temp_path, local_path)
                        return web_url, True
            except Exception:
                pass
            # Si falló la descarga de la imagen, no devolvemos una URL remota rota
            return None, False

        # 3. Para vídeos pesados: iniciar descarga en segundo plano y devolver URL remota
        self._async_download(remote_url, local_path)
        return remote_url, False

    def _async_download(self, remote_url: str, dest_path: str):
        """Descarga un archivo en un hilo daemon secundario de forma atómica con User-Agent."""
        def _task():
            temp_path = dest_path + ".tmp"
            try:
                req = urllib.request.Request(
                    remote_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = resp.read()
                    if data:
                        with open(temp_path, "wb") as f:
                            f.write(data)
                        os.replace(temp_path, dest_path)
            except Exception:
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass

        thread = threading.Thread(target=_task, daemon=True)
        thread.start()

    @staticmethod
    def _generate_lemmas(word: str) -> List[str]:
        """
        Genera variantes morfológicas y lemas para desambiguar plurales,
        género y participios comunes en español hacia signos canónicos.
        """
        candidates = [word]

        # 1. Plurales a singular
        if word.endswith("IONES"):
            candidates.append(word[:-2])  # CONDICIONES -> CONDICION
        if word.endswith("CES") and len(word) > 4:
            candidates.append(word[:-3] + "Z")  # VECES -> VEZ
        elif word.endswith("ES") and len(word) > 4:
            candidates.append(word[:-2])  # SENSORES -> SENSOR
        elif word.endswith("S") and len(word) > 3 and not word.endswith(("SS", "IS")):
            candidates.append(word[:-1])  # SISTEMAS -> SISTEMA, CASAS -> CASA

        # 3. Participios a infinitivos (por si no fueron capturados por verb_candidates)
        if word.endswith("ADO") or word.endswith("ADA"):
            candidates.append(word[:-3] + "AR")  # ESPERADO -> ESPERAR
        elif word.endswith("IDO") or word.endswith("IDA"):
            candidates.append(word[:-3] + "ER")
            candidates.append(word[:-3] + "IR")  # PERMITIDO -> PERMITIR

        # 4. Femenino a masculino
        if word.endswith("A") and len(word) > 3:
            candidates.append(word[:-1] + "O")  # OTRA -> OTRO, FISICA -> FISICO

        return list(dict.fromkeys(candidates))

    def _query_dilse_on_demand(self, word: str) -> Optional[Dict[str, Any]]:
        """
        Consulta rápida al buscador autocompletar de DILSE si la palabra no estaba
        en el catálogo estático. Si existe, la registra en memoria para futuras consultas.
        """
        clean_word = word.lower().strip()
        if not clean_word or len(clean_word) < 2:
            return None

        url = f"https://fundacioncnse-dilse.org/php/buscador-autocompletar_nuevo.php?buscar={urllib.parse.quote(clean_word)}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        )
        try:
            with urllib.request.urlopen(req, timeout=1.8) as resp:
                content = resp.read().decode("utf-8", errors="ignore")
                if content.strip().startswith("["):
                    items = json.loads(content)
                    if items:
                        lbl = items[0].get("label", "").strip()
                        base = re.sub(r",\s*.*$", "", lbl).strip().lower()
                        for orig, repl in {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u"}.items():
                            base = base.replace(orig, repl)
                        slug = re.sub(r"[^\w\-]", "", re.sub(r"\s+", "-", base))
                        norm_key = normalize_token(slug)
                        entry = {
                            "word": norm_key,
                            "label": lbl,
                            "slug": slug,
                            "category": "DILSE LSE",
                            "source": "dilse",
                            "photo": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png",
                            "video": f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov",
                            "aliases": [],
                        }
                        self.dilse_catalog[word] = entry
                        self.dilse_catalog[norm_key] = entry
                        return entry
        except Exception:
            pass
        return None

    def _resolve_sign(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Resuelve una palabra buscando en jerarquía multinivel:
        1. Catálogo local (imágenes propias + vídeos vinculados de DILSE o ARASAAC)
        2. Catálogo DILSE LSE (Fundación CNSE) con miles de términos
        3. Catálogo ARASAAC LSE (3.700+ términos adicionales)
        4. Consulta dinámica bajo demanda a DILSE
        """
        clean = normalize_token(token)
        if not clean:
            return None

        candidates = self._generate_lemmas(clean)

        for candidate in candidates:
            # --- NIVEL 1: Catálogo ARASAAC LSE (Local Offline, 4.483 términos con vídeos HD e imágenes oficiales) ---
            if candidate in self.arasaac_catalog:
                ar_entry = self.arasaac_catalog[candidate]
                primary_video = ar_entry.get("primary_video_url") or ar_entry.get("video")
                primary_image = ar_entry.get("primary_image_url") or ar_entry.get("photo")

                # Si es un recurso local servido en /lse-data/
                if primary_image and primary_image.startswith("/lse-data"):
                    image_url = primary_image
                    video_url = primary_video
                    is_video_cached = bool(video_url)
                else:
                    video_url, is_video_cached = self._get_or_cache_media(candidate, primary_video, "videos")
                    image_url, _ = self._get_or_cache_media(candidate, primary_image, "images")

                desc = ar_entry.get("desc", "")
                if not desc and ar_entry.get("meanings"):
                    desc = ar_entry["meanings"][0].get("desc", "")

                # Enriquecimiento híbrido: si el catálogo local dispone de dibujo esquemático para esta palabra, vincularlo
                local_drawing = None
                local_drawings_urls = []
                if candidate in self.lexical_signs:
                    local_drawing = self.lexical_signs[candidate].get("drawing")
                    local_drawings_urls = self.lexical_signs[candidate].get("drawings_urls", [])

                return {
                    "word": ar_entry.get("normalized", candidate).upper(),
                    "matched_key": candidate.upper(),
                    "category": "ARASAAC LSE",
                    "source": "arasaac",
                    "photo": image_url,
                    "drawing": local_drawing,
                    "video": video_url,
                    "has_video": bool(video_url),
                    "is_cached": is_video_cached,
                    "photos_urls": [image_url] if image_url else [],
                    "drawings_urls": local_drawings_urls,
                    "desc": desc,
                }

            # --- NIVEL 2: Catálogo Local Propio (src/signs) ---
            local_entry = None
            if candidate in self.lexical_signs:
                local_entry = dict(self.lexical_signs[candidate])
            elif candidate in self.aliases and self.aliases[candidate] in self.lexical_signs:
                local_entry = dict(self.lexical_signs[self.aliases[candidate]])
            elif candidate.replace(" ", "_") in self.lexical_signs:
                local_entry = dict(self.lexical_signs[candidate.replace(" ", "_")])

            if local_entry:
                base_word = local_entry.get("word", candidate)
                cached_dilse = os.path.join(self.cache_dir, "videos", f"{base_word}_dilse.mov")
                cached_arasaac = os.path.join(self.cache_dir, "videos", f"{base_word}.mp4")

                if os.path.exists(cached_dilse):
                    local_entry["video"] = f"/signs-cache/videos/{base_word}_dilse.mov"
                    local_entry["has_video"] = True
                    local_entry["video_source"] = "dilse"
                    local_entry["is_cached"] = True
                elif os.path.exists(cached_arasaac):
                    local_entry["video"] = f"/signs-cache/videos/{base_word}.mp4"
                    local_entry["has_video"] = True
                    local_entry["video_source"] = "arasaac"
                    local_entry["is_cached"] = True
                else:
                    dilse_remote = f"https://fundacioncnse-dilse.org/bddilse/images/stories/{base_word.lower()}.mov"
                    dilse_url, is_c = self._get_or_cache_media(f"{base_word}_dilse", dilse_remote, "videos")
                    local_entry["video"] = dilse_url
                    local_entry["has_video"] = True
                    local_entry["video_source"] = "dilse"
                    local_entry["is_cached"] = is_c

                return local_entry

            # --- NIVEL 3: Catálogo DILSE LSE (Fundación CNSE) ---
            dilse_entry = None
            if candidate in self.dilse_catalog:
                dilse_entry = self.dilse_catalog[candidate]
            elif candidate.lower() in self.dilse_catalog:
                dilse_entry = self.dilse_catalog[candidate.lower()]

            if dilse_entry:
                canonical = dilse_entry.get("canonical_word", candidate)
                slug = dilse_entry.get("slug", canonical.lower())
                label = dilse_entry.get("label", candidate)

                photo_remote = dilse_entry.get("photo") or f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.png"
                video_remote = dilse_entry.get("video") or f"https://fundacioncnse-dilse.org/bddilse/images/stories/{slug}.mov"

                img_url, _ = self._get_or_cache_media(slug, photo_remote, "images")
                vid_url, is_v_cached = self._get_or_cache_media(f"{slug}_dilse", video_remote, "videos")

                return {
                    "word": candidate,
                    "matched_key": candidate,
                    "category": "DILSE LSE",
                    "source": "dilse",
                    "photo": img_url,
                    "drawing": None,
                    "video": vid_url,
                    "has_video": True,
                    "is_cached": is_v_cached,
                    "photos_urls": [img_url] if img_url else [],
                    "drawings_urls": [],
                    "desc": f"Signo oficial DILSE (Fundación CNSE): {label}",
                }

        # --- NIVEL 4: Consulta On-Demand a DILSE ---
        on_demand = self._query_dilse_on_demand(clean)
        if on_demand:
            slug = on_demand.get("slug", clean.lower())
            label = on_demand.get("label", clean)
            photo_remote = on_demand.get("photo")
            video_remote = on_demand.get("video")

            img_url, _ = self._get_or_cache_media(slug, photo_remote, "images")
            vid_url, is_v_cached = self._get_or_cache_media(f"{slug}_dilse", video_remote, "videos")

            return {
                "word": clean,
                "matched_key": clean,
                "category": "DILSE LSE",
                "source": "dilse",
                "photo": img_url,
                "drawing": None,
                "video": vid_url,
                "has_video": True,
                "is_cached": is_v_cached,
                "photos_urls": [img_url] if img_url else [],
                "drawings_urls": [],
                "desc": f"Signo oficial DILSE (Fundación CNSE): {label}",
            }

        return None

    def map_gloss(self, gloss_text: str) -> List[Dict[str, Any]]:
        """
        Recibe una cadena de glosas (ej: 'HOLA AMIGO CASA IR D-A-V-I-D')
        y devuelve una lista estructurada con los recursos gráficos de cada signo o letra.
        """
        if not gloss_text or not gloss_text.strip():
            return []

        raw_tokens = [t.strip() for t in gloss_text.split() if t.strip()]
        result: List[Dict[str, Any]] = []

        i = 0
        n = len(raw_tokens)

        while i < n:
            token = raw_tokens[i]

            # 1. ¿Es un término dactilológico explícito? (ej. D-A-V-I-D)
            if "-" in token and len(token) > 2:
                letters = [c.upper() for c in token.split("-") if c.isalnum()]
                letter_items = []
                for char in letters:
                    norm_char = normalize_token(char)
                    img_url = self.dactylology.get(norm_char, self.dactylology.get("N" if norm_char == "Ñ" else "A"))
                    letter_items.append({
                        "letter": char,
                        "image": img_url
                    })
                result.append({
                    "token": token,
                    "type": "dactylology",
                    "is_spelled": True,
                    "letters": letter_items
                })
                i += 1
                continue

            # 2. Búsqueda voraz (Greedy) de términos compuestos (hasta 3 palabras)
            matched_entry = None
            matched_span = 1

            for span in range(min(3, n - i), 0, -1):
                phrase_candidate = "_".join(raw_tokens[i:i + span])
                entry = self._resolve_sign(phrase_candidate)
                if entry:
                    matched_entry = entry
                    matched_span = span
                    break

            if matched_entry:
                result.append({
                    "token": " ".join(raw_tokens[i:i + matched_span]),
                    "type": "sign",
                    "matched_key": matched_entry.get("matched_key", matched_entry["word"]),
                    "category": matched_entry["category"],
                    "source": matched_entry.get("source", "local"),
                    "photo": matched_entry["photo"],
                    "drawing": matched_entry["drawing"],
                    "video": matched_entry.get("video"),
                    "has_video": matched_entry.get("has_video", False),
                    "is_cached": matched_entry.get("is_cached", True),
                    "photos": matched_entry.get("photos_urls", []),
                    "drawings": matched_entry.get("drawings_urls", []),
                    "desc": matched_entry.get("desc", ""),
                })
                i += matched_span
                continue

            # 3. Fallback: Dactilología si no se encuentra en local ni en ARASAAC
            clean_word = normalize_token(token)
            letter_items = []
            for char in clean_word:
                if char.isalnum():
                    img_url = self.dactylology.get(char, None)
                    letter_items.append({
                        "letter": char,
                        "image": img_url
                    })

            result.append({
                "token": token,
                "type": "dactylology",
                "is_fallback": True,
                "letters": letter_items
            })
            i += 1

        return result

    def get_stats(self) -> Dict[str, Any]:
        """Devuelve estadísticas consolidadas del catálogo."""
        cached_videos_count = len(os.listdir(self.cache_videos_dir)) if os.path.exists(self.cache_videos_dir) else 0
        cached_images_count = len(os.listdir(self.cache_images_dir)) if os.path.exists(self.cache_images_dir) else 0

        return {
            "total_local_signs": len(self.lexical_signs),
            "total_dilse_signs": len(self.dilse_catalog),
            "total_arasaac_signs": len(self.arasaac_catalog),
            "total_lexical_signs": len(self.lexical_signs) + len(self.dilse_catalog) + len(self.arasaac_catalog),
            "total_categories": len(self.categories),
            "total_dactylology_letters": len(self.dactylology),
            "cached_videos": cached_videos_count,
            "cached_images": cached_images_count,
            "categories": sorted(list(self.categories)),
        }
