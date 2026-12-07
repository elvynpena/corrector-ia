"""Comprueba que todos los modelos del catálogo se pueden descargar (lo usa la CI).

Para los modelos sin nombre de archivo fijo, busca el archivo en Hugging Face igual
que hace el programa al descargar.
"""

import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from corrector_ia.models import CATALOG, DownloadError, resolve_files  # noqa: E402

failed = False
for info in CATALOG:
    try:
        files = resolve_files(info)
    except DownloadError as e:
        failed = True
        print(f"FAIL {info.id:12} {e}")
        continue
    total = 0.0
    for name, url, _size in files:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "CorrectorIA"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                total += int(resp.headers.get("Content-Length") or 0) / 1024 ** 3
        except (urllib.error.HTTPError, OSError) as e:
            failed = True
            print(f"FAIL {info.id:12} {name}: {e}")
    diff = abs(total - info.size_gb)
    flag = "" if diff < max(0.5, info.size_gb * 0.15) else f"  <-- el catálogo dice {info.size_gb} GB"
    print(f"OK   {info.id:12} {total:.2f} GB  {info.repo}: {', '.join(n for n, _, _ in files)}{flag}")
sys.exit(1 if failed else 0)
