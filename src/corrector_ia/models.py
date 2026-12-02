"""Catálogo de modelos de IA y su descarga (archivos .gguf desde Hugging Face)."""

from __future__ import annotations

import os
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from corrector_ia import APP_ID


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str
    description: str
    repo: str
    filename: str
    size_gb: float
    min_ram_gb: int

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/main/{self.filename}?download=true"


CATALOG: list[ModelInfo] = [
    ModelInfo(
        id="gemma3-4b",
        name="Gemma 3 4B — Recomendado",
        description="Buen español y rápido. Funciona en la mayoría de computadoras.",
        repo="bartowski/google_gemma-3-4b-it-GGUF",
        filename="google_gemma-3-4b-it-Q4_K_M.gguf",
        size_gb=2.5,
        min_ram_gb=8,
    ),
    ModelInfo(
        id="llama3.2-3b",
        name="Llama 3.2 3B — Ligero",
        description="El más liviano. Para equipos con poca memoria; calidad algo menor.",
        repo="bartowski/Llama-3.2-3B-Instruct-GGUF",
        filename="Llama-3.2-3B-Instruct-Q4_K_M.gguf",
        size_gb=2.0,
        min_ram_gb=6,
    ),
    ModelInfo(
        id="qwen2.5-7b",
        name="Qwen 2.5 7B — Mejor calidad",
        description="Correcciones más finas. Recomendable con 16 GB de RAM o tarjeta gráfica.",
        repo="bartowski/Qwen2.5-7B-Instruct-GGUF",
        filename="Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        size_gb=4.7,
        min_ram_gb=16,
    ),
    ModelInfo(
        id="gemma3-12b",
        name="Gemma 3 12B — Máxima calidad",
        description="El mejor resultado, pero necesita una tarjeta gráfica potente o es lento.",
        repo="bartowski/google_gemma-3-12b-it-GGUF",
        filename="google_gemma-3-12b-it-Q4_K_M.gguf",
        size_gb=7.3,
        min_ram_gb=16,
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


def model_path(info: ModelInfo, directory: Path | None = None) -> Path:
    return (directory or models_dir()) / info.filename


def is_downloaded(info: ModelInfo, directory: Path | None = None) -> bool:
    return model_path(info, directory).is_file()


def resolve_model_file(model: str, directory: Path | None = None) -> Path | None:
    """Convierte el valor de 'model' de la configuración en la ruta de un .gguf existente.

    Acepta el id de un modelo del catálogo o la ruta completa a un archivo .gguf propio.
    """
    info = get_info(model)
    if info is not None:
        path = model_path(info, directory)
    else:
        path = Path(os.path.expandvars(model)).expanduser()
    return path if path.is_file() else None


def display_name(model: str) -> str:
    info = get_info(model)
    return info.name.split(" — ")[0] if info else Path(model).name


def delete(info: ModelInfo, directory: Path | None = None) -> None:
    for path in (model_path(info, directory), _part_path(model_path(info, directory))):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _part_path(path: Path) -> Path:
    return path.with_name(path.name + ".part")


def download(
    info: ModelInfo,
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    directory: Path | None = None,
    url: str | None = None,
    chunk_size: int = 1 << 20,
) -> Path:
    """Descarga el modelo (reanuda si se interrumpió). progress(recibidos, total)."""
    target = model_path(info, directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = _part_path(target)
    have = part.stat().st_size if part.exists() else 0

    headers = {"User-Agent": "CorrectorIA"}
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url or info.url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have:  # ya estaba completo
            part.replace(target)
            return target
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
                    if progress:
                        progress(done, total)
        except OSError as e:
            raise DownloadError(f"Error guardando el modelo (¿disco lleno?): {e}") from e

    if total and done < total:
        raise DownloadError("La descarga se cortó. Vuelve a pulsar Descargar para continuarla.")
    part.replace(target)
    return target
