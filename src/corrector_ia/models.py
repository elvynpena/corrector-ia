"""Catálogo de modelos de IA y su descarga (archivos .gguf desde Hugging Face).

Algunos modelos del catálogo indican el nombre exacto del archivo; otros solo el
tipo de compresión (p. ej. "Q4_K_M") y el archivo se busca en Hugging Face al
descargarlo, porque los repositorios a veces cambian los nombres o parten el
modelo en varios archivos.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from corrector_ia import APP_ID

HF = "https://huggingface.co"


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str
    description: str
    repo: str
    filename: str           # nombre exacto, o "" para buscarlo con `quants`
    size_gb: float          # tamaño aproximado de la descarga
    need_gb: float          # memoria aproximada que necesita (RAM + memoria de la tarjeta)
    quants: tuple[str, ...] = field(default=())  # compresiones aceptadas, en orden de preferencia
    note: str = ""          # aviso extra para mostrar en Ajustes

    @property
    def url(self) -> str:
        return file_url(self.repo, self.filename)


def file_url(repo: str, path: str) -> str:
    return f"{HF}/{repo}/resolve/main/{urllib.parse.quote(path)}?download=true"


CATALOG: list[ModelInfo] = [
    ModelInfo(
        id="gemma3-4b",
        name="Gemma 3 4B — Recomendado",
        description="Buen español y rápido. Funciona en la mayoría de computadoras.",
        repo="bartowski/google_gemma-3-4b-it-GGUF",
        filename="google_gemma-3-4b-it-Q4_K_M.gguf",
        size_gb=2.5, need_gb=5,
    ),
    ModelInfo(
        id="llama3.2-3b",
        name="Llama 3.2 3B — Ligero",
        description="El más liviano. Para equipos con poca memoria; calidad algo menor.",
        repo="bartowski/Llama-3.2-3B-Instruct-GGUF",
        filename="Llama-3.2-3B-Instruct-Q4_K_M.gguf",
        size_gb=2.0, need_gb=4,
    ),
    ModelInfo(
        id="gemma4-e4b",
        name="Gemma 4 E4B — Nuevo",
        description="La versión pequeña de Gemma 4 (2026). Rápido y con muy buen español.",
        repo="unsloth/gemma-4-E4B-it-qat-GGUF",
        filename="", quants=("Q4_K_M", "UD-Q4_K_XL", "Q4_0"),
        size_gb=4.5, need_gb=7,
    ),
    ModelInfo(
        id="qwen2.5-7b",
        name="Qwen 2.5 7B — Mejor calidad",
        description="Correcciones más finas. Recomendable con 16 GB de RAM o tarjeta gráfica.",
        repo="bartowski/Qwen2.5-7B-Instruct-GGUF",
        filename="Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        size_gb=4.7, need_gb=7,
    ),
    ModelInfo(
        id="qwen3-8b",
        name="Qwen 3 8B",
        description="Sucesor de Qwen 2.5, más listo. Muy bueno con tarjeta gráfica.",
        repo="bartowski/Qwen_Qwen3-8B-GGUF",
        filename="", quants=("Q4_K_M",),
        size_gb=5.0, need_gb=7,
    ),
    ModelInfo(
        id="qwen3.5-9b",
        name="Qwen 3.5 9B",
        description="Qwen de 2026, tamaño medio. Gran calidad si tienes tarjeta gráfica.",
        repo="unsloth/Qwen3.5-9B-GGUF",
        filename="", quants=("Q4_K_M", "UD-Q4_K_XL"),
        size_gb=6.0, need_gb=9,
    ),
    ModelInfo(
        id="gemma3-12b",
        name="Gemma 3 12B — Máxima calidad",
        description="El mejor resultado, pero necesita una tarjeta gráfica potente o es lento.",
        repo="bartowski/google_gemma-3-12b-it-GGUF",
        filename="google_gemma-3-12b-it-Q4_K_M.gguf",
        size_gb=7.3, need_gb=10,
    ),
    ModelInfo(
        id="gemma4-12b",
        name="Gemma 4 12B",
        description="Gemma de 2026, tamaño grande. Excelente calidad; necesita buena tarjeta gráfica.",
        repo="unsloth/gemma-4-12B-it-qat-GGUF",
        filename="", quants=("Q4_K_M", "UD-Q4_K_XL", "Q4_0"),
        size_gb=7.5, need_gb=11,
    ),
    ModelInfo(
        id="qwen4-35b",
        name="Qwen 4 35B-A3B — Experto",
        description="El Qwen más nuevo. Muy potente pero enorme: para equipos con 32 GB de RAM o más.",
        repo="bartowski/Qwen4-35B-A3B-GGUF",
        filename="", quants=("Q4_K_M",),
        size_gb=36.0, need_gb=32,
        note="Piensa antes de responder: puede tardar más en empezar.",
    ),
]

DEFAULT_MODEL_ID = CATALOG[0].id


class DownloadCancelled(Exception):
    pass


class DownloadError(Exception):
    pass


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / APP_ID


def models_dir() -> Path:
    return data_dir() / "models"


def get_info(model_id: str) -> ModelInfo | None:
    return next((m for m in CATALOG if m.id == model_id), None)


# --------------------------------------------------------------- archivos
def _manifest_path(info: ModelInfo, directory: Path | None = None) -> Path:
    return (directory or models_dir()) / f"{info.id}.manifest.json"


def _manifest_files(info: ModelInfo, directory: Path | None = None) -> list[str]:
    try:
        data = json.loads(_manifest_path(info, directory).read_text(encoding="utf-8"))
        files = data.get("files")
        return [f for f in files if isinstance(f, str)] if isinstance(files, list) else []
    except (OSError, ValueError):
        return []


def model_path(info: ModelInfo, directory: Path | None = None) -> Path:
    """Archivo que se le pasa al motor (el primero, si el modelo viene partido)."""
    directory = directory or models_dir()
    if info.filename:
        return directory / info.filename
    files = _manifest_files(info, directory)
    return directory / (files[0] if files else f"{info.id}.gguf")


def is_downloaded(info: ModelInfo, directory: Path | None = None) -> bool:
    directory = directory or models_dir()
    if info.filename:
        return (directory / info.filename).is_file()
    files = _manifest_files(info, directory)
    return bool(files) and all((directory / f).is_file() for f in files)


def resolve_model_file(model: str, directory: Path | None = None) -> Path | None:
    """Convierte el valor de 'model' de la configuración en la ruta de un .gguf existente.

    Acepta el id de un modelo del catálogo o la ruta completa a un archivo .gguf propio.
    """
    info = get_info(model)
    if info is not None:
        return model_path(info, directory) if is_downloaded(info, directory) else None
    path = Path(os.path.expandvars(model)).expanduser()
    return path if path.is_file() else None


def display_name(model: str) -> str:
    info = get_info(model)
    return info.name.split(" — ")[0] if info else Path(model).name


def delete(info: ModelInfo, directory: Path | None = None) -> None:
    directory = directory or models_dir()
    names = [info.filename] if info.filename else _manifest_files(info, directory)
    paths = [directory / n for n in names]
    paths += [p.with_name(p.name + ".part") for p in paths]
    paths.append(_manifest_path(info, directory))
    for path in paths:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


# ----------------------------------------------- buscar en Hugging Face
_SPLIT_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


def choose_files(entries: list[dict], quants: tuple[str, ...]) -> list[tuple[str, int]]:
    """De la lista de archivos de un repositorio, elige los del modelo con la compresión pedida.

    Devuelve [(ruta_en_el_repo, tamaño)], varios si el modelo viene partido.
    """
    ggufs = [
        (e["path"], int(e.get("size") or (e.get("lfs") or {}).get("size") or 0))
        for e in entries
        if e.get("type") == "file" and str(e.get("path", "")).lower().endswith(".gguf")
        and "mmproj" not in str(e.get("path", "")).lower()
    ]
    for quant in quants:
        pattern = re.compile(rf"(^|[-_.]){re.escape(quant)}([-_.]|$)", re.I)
        matches = [(p, s) for p, s in ggufs if pattern.search(Path(p).name[:-5] + ".")]
        if not matches:
            continue
        singles = [(p, s) for p, s in matches if not _SPLIT_RE.search(p)]
        if singles:
            return [min(singles, key=lambda ps: len(ps[0]))]
        parts = sorted(matches, key=lambda ps: ps[0])
        first = _SPLIT_RE.search(parts[0][0])
        total = int(first.group(2)) if first else len(parts)
        prefix = _SPLIT_RE.sub("", parts[0][0])
        group = [(p, s) for p, s in parts if _SPLIT_RE.sub("", p) == prefix]
        if len(group) == total:
            return group
    return []


def resolve_files(info: ModelInfo, api_base: str = HF, timeout: float = 30) -> list[tuple[str, str, int]]:
    """Devuelve [(nombre_local, url, tamaño)] de los archivos a descargar."""
    if info.filename:
        return [(info.filename, info.url, 0)]
    api = f"{api_base}/api/models/{info.repo}/tree/main?recursive=true"
    req = urllib.request.Request(api, headers={"User-Agent": "CorrectorIA"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            entries = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise DownloadError(
                f"El modelo {info.name.split(' — ')[0]} ya no está disponible en Hugging Face "
                f"({info.repo}). Prueba otro modelo."
            ) from e
        raise DownloadError(f"Hugging Face respondió con error {e.code}.") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise DownloadError("No se pudo conectar con Hugging Face. Revisa tu conexión a Internet.") from e
    chosen = choose_files(entries if isinstance(entries, list) else [], info.quants)
    if not chosen:
        raise DownloadError(
            f"No se encontró el archivo del modelo {info.name.split(' — ')[0]} en {info.repo}. Prueba otro modelo."
        )
    return [(Path(p).name, f"{api_base}/{info.repo}/resolve/main/{urllib.parse.quote(p)}?download=true", s)
            for p, s in chosen]


# -------------------------------------------------------------- descarga
def download(
    info: ModelInfo,
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    directory: Path | None = None,
    url: str | None = None,
    chunk_size: int = 1 << 20,
    api_base: str = HF,
) -> Path:
    """Descarga el modelo (reanuda si se interrumpió). progress(recibidos, total)."""
    directory = directory or models_dir()
    directory.mkdir(parents=True, exist_ok=True)
    if url:
        files = [(info.filename or f"{info.id}.gguf", url, 0)]
    else:
        files = resolve_files(info, api_base)

    grand_total = sum(size for _, _, size in files)
    offset = 0
    for name, link, size in files:
        def file_progress(done: int, total: int, _offset: int = offset) -> None:
            if progress:
                progress(_offset + done, grand_total or total)

        _download_file(link, directory / name, file_progress, cancel, chunk_size)
        offset += size or (directory / name).stat().st_size

    if not info.filename:
        _manifest_path(info, directory).write_text(
            json.dumps({"repo": info.repo, "files": [n for n, _, _ in files]}), encoding="utf-8")
    return directory / files[0][0]


def _download_file(url: str, target: Path, progress, cancel, chunk_size: int) -> None:
    if target.is_file():
        return
    part = target.with_name(target.name + ".part")
    have = part.stat().st_size if part.exists() else 0

    headers = {"User-Agent": "CorrectorIA"}
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have:  # ya estaba completo
            part.replace(target)
            return
        raise DownloadError(f"El servidor de descarga respondió con error {e.code}.") from e
    except (urllib.error.URLError, OSError) as e:
        raise DownloadError(
            "No se pudo conectar para descargar el modelo. Revisa tu conexión a Internet."
        ) from e

    with resp:
        if have and resp.status != 206:  # el servidor no admite reanudar: empezar de cero
            have = 0
        length = resp.headers.get("Content-Length")
        total = have + int(length) if length else 0
        done = have
        try:
            with open(part, "ab" if have else "wb") as f:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise DownloadCancelled()
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    progress(done, total)
        except OSError as e:
            raise DownloadError(f"Error guardando el modelo (¿disco lleno?): {e}") from e

    if total and done < total:
        raise DownloadError("La descarga se cortó. Vuelve a pulsar Descargar para continuarla.")
    part.replace(target)


# -------------------------------------------------------------- memoria
def fit_level(info: ModelInfo, ram_gb: float, vram_gb: float = 0.0) -> str:
    """'ok', 'justo' o 'no' según si el modelo cabe en la memoria del equipo.

    Se cuenta ~75 % de la RAM (Windows y los programas abiertos usan el resto)
    más la memoria de la tarjeta gráfica dedicada.
    """
    if not ram_gb:
        return "ok"
    available = ram_gb * 0.75 + vram_gb
    if available >= info.need_gb * 1.15:
        return "ok"
    if available >= info.need_gb * 0.85:
        return "justo"
    return "no"


def fits_in_gpu(info: ModelInfo, vram_gb: float) -> bool:
    """True si el modelo entra entero en la tarjeta gráfica (lo más rápido).

    Además del archivo hace falta ~1,2 GB para la memoria de la conversación y el motor.
    """
    return vram_gb > 0 and info.size_gb + 1.2 <= vram_gb
