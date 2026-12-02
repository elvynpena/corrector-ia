"""Limpieza del texto que entra y sale del modelo (sin dependencias de Windows)."""

from __future__ import annotations

import re

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_FENCE_RE = re.compile(r"^```[\w-]*\n(.*?)\n?```$", re.S)
_TAG_RE = re.compile(r"^<texto>\s*(.*?)\s*</texto>$", re.S | re.I)
_PREAMBLE_RE = re.compile(
    r"^\s*(aqu[ií]\s+(est[aá]|tienes)|este\s+es|here\s+is|here's|texto\s+corregido|"
    r"corrected\s+text|versi[oó]n\s+(corregida|mejorada))[^\n]{0,80}:\s*\n+",
    re.I,
)
_QUOTE_PAIRS = {'"': '"', "“": "”", "«": "»", "'": "'"}


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def to_windows_newlines(text: str) -> str:
    return normalize_newlines(text).replace("\n", "\r\n")


def build_user_message(text: str) -> str:
    return f"<texto>\n{normalize_newlines(text).strip()}\n</texto>"


def _split_outer_whitespace(text: str) -> tuple[str, str]:
    core = text.strip()
    if not core:
        return text, ""
    start = text.index(core[0])
    end = len(text.rstrip())
    return text[:start], text[end:]


def clean_output(result: str, original: str = "") -> str:
    """Quita lo que los modelos suelen añadir y conserva los espacios del original.

    - bloques <think>...</think> (modelos de razonamiento)
    - ```bloques de código``` que envuelven toda la respuesta
    - las etiquetas <texto></texto> si el modelo las repite
    - frases introductorias tipo "Aquí está el texto corregido:"
    - comillas que envuelven toda la respuesta (si el original no las tenía)
    """
    text = normalize_newlines(_THINK_RE.sub("", result)).strip()

    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    m = _TAG_RE.match(text)
    if m:
        text = m.group(1).strip()
    text = _PREAMBLE_RE.sub("", text, count=1).strip()

    orig_core = normalize_newlines(original).strip()
    if len(text) >= 2 and text[0] in _QUOTE_PAIRS and text[-1] == _QUOTE_PAIRS[text[0]]:
        if not orig_core.startswith(text[0]):
            text = text[1:-1].strip()

    if original:
        lead, trail = _split_outer_whitespace(normalize_newlines(original))
        text = f"{lead}{text}{trail}"
    return text


def preview(text: str, length: int = 40) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= length else one_line[: length - 1].rstrip() + "…"


def same_text(a: str, b: str) -> bool:
    return normalize_newlines(a).strip() == normalize_newlines(b).strip()
