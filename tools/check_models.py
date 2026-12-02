"""Comprueba que todos los modelos del catálogo se pueden descargar (lo usa la CI)."""

import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from corrector_ia.models import CATALOG  # noqa: E402

failed = False
for info in CATALOG:
    req = urllib.request.Request(info.url, method="HEAD", headers={"User-Agent": "CorrectorIA"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            size = int(resp.headers.get("Content-Length") or 0) / 1024 ** 3
        diff = abs(size - info.size_gb)
        flag = "" if diff < 0.3 else f"  <-- el catálogo dice {info.size_gb} GB"
        print(f"OK   {info.id:12} {size:.2f} GB  {info.url}{flag}")
    except urllib.error.HTTPError as e:
        failed = True
        print(f"FAIL {info.id:12} HTTP {e.code}  {info.url}")
    except OSError as e:
        failed = True
        print(f"FAIL {info.id:12} {e}  {info.url}")
sys.exit(1 if failed else 0)
