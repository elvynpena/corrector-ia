"""Dibuja el icono de la aplicación (se usa en la bandeja y para generar el .ico)."""

from __future__ import annotations

from PIL import Image, ImageDraw

BLUE = (37, 99, 235, 255)
WHITE = (255, 255, 255, 255)


def make_icon_image(size: int = 64) -> Image.Image:
    scale = 4  # dibuja en grande y reduce para que quede suave
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s // 5, fill=BLUE)
    # Líneas de texto
    w = max(1, s // 14)
    for i, frac in enumerate((0.27, 0.43)):
        y = int(s * frac)
        d.line((s * 0.2, y, s * (0.8 if i == 0 else 0.62), y), fill=WHITE, width=w)
    # Marca de verificación
    d.line(
        [(s * 0.26, s * 0.66), (s * 0.42, s * 0.8), (s * 0.78, s * 0.52)],
        fill=WHITE, width=int(w * 1.6), joint="curve",
    )
    return img.resize((size, size), Image.LANCZOS)


def save_ico(path: str) -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    make_icon_image(256).save(path, format="ICO", sizes=[(n, n) for n in sizes])
