"""Prueba real en Windows: descarga un modelo, arranca el motor incluido y corrige una frase.

Uso (después de build.ps1):
    python tools/e2e_windows.py [id_del_modelo]
Usa CORRECTOR_ENGINE_DIR (por defecto dist/CorrectorIA/engine) y CORRECTOR_MODELS_DIR.
"""

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("CORRECTOR_ENGINE_DIR", str(ROOT / "dist" / "CorrectorIA" / "engine"))

from corrector_ia import models  # noqa: E402
from corrector_ia.config import DEFAULT_ACTIONS, system_prompt  # noqa: E402
from corrector_ia.engine import LocalEngine  # noqa: E402
from corrector_ia.llm import LLMClient  # noqa: E402
from corrector_ia.textutil import build_user_message, clean_output  # noqa: E402

model_id = sys.argv[1] if len(sys.argv) > 1 else "llama3.2-3b"
info = models.get_info(model_id)
models_dir = Path(os.environ.get("CORRECTOR_MODELS_DIR", ROOT / "build" / "models"))

last = [0.0]


def progress(done, total):
    if time.monotonic() - last[0] > 5:
        last[0] = time.monotonic()
        print(f"  descargado {done / 1024 ** 3:.2f} / {total / 1024 ** 3:.2f} GB", flush=True)


print(f"Modelo: {info.name}")
path = models.model_path(info, models_dir)
if not path.is_file():
    path = models.download(info, progress=progress, directory=models_dir)

engine = LocalEngine(log_path=ROOT / "build" / "motor.log")
try:
    started = time.monotonic()
    url = engine.ensure_running(path, gpu=False, context_size=4096)
    print(f"Motor ({engine.active_build}) listo en {time.monotonic() - started:.1f}s")
    client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local", "timeout_seconds": 600})
    corregir = next(a for a in DEFAULT_ACTIONS if a["id"] == "corregir")
    original = "ola, como estas? yo estoy vien y mañana boy a la ofisina temprano"
    started = time.monotonic()
    result = clean_output(client.chat(system_prompt(corregir), build_user_message(original)), original)
    print(f"Original:  {original}")
    print(f"Corregido: {result}   ({time.monotonic() - started:.1f}s)")
    assert result.strip(), "respuesta vacía"
    assert result.strip() != original, "el modelo no corrigió nada"
finally:
    engine.stop()
    log = ROOT / "build" / "motor.log"
    if log.exists():
        print("---- últimas líneas de motor.log ----")
        print("\n".join(log.read_text(errors="replace").splitlines()[-15:]))
