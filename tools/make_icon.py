"""Genera assets/icon.ico a partir del dibujo de src/corrector_ia/icon.py."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from corrector_ia.icon import save_ico  # noqa: E402

out = ROOT / "assets" / "icon.ico"
out.parent.mkdir(exist_ok=True)
save_ico(str(out))
print(f"Icono generado: {out}")
