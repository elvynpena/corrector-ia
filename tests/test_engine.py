"""Prueba la gestión del motor con un llama-server falso (no necesita modelos reales)."""

import os
import stat
import sys
import time

import pytest

from corrector_ia.engine import EXE_NAME, EngineError, GpuDevice, LocalEngine, parse_devices, pick_device
from corrector_ia.llm import LLMClient

pytestmark = pytest.mark.skipif(os.name == "nt", reason="el servidor falso es un script de Unix")

FAKE_SERVER = f"""#!{sys.executable}
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

args = sys.argv[1:]
if "--list-devices" in args:
    print("Available devices:")
    print("  Vulkan0: Intel(R) Iris(R) Xe Graphics (11800 MiB, 11000 MiB free)")
    print("  Vulkan1: NVIDIA GeForce RTX 3050 Laptop GPU (4096 MiB, 3900 MiB free)")
    sys.exit(0)
port = int(args[args.index("--port") + 1])
dev = args[args.index("--device") + 1] if "--device" in args else ""
ngl = args[args.index("-ngl") + 1] if "-ngl" in args else "auto"
model = args[args.index("-m") + 1]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        self._send({{"status": "ok"}})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = body["messages"][-1]["content"]
        reply = f"ngl={{ngl}} model={{model}} " + (f"dev={{dev}} " if dev else "") + text
        self._send({{"choices": [{{"message": {{"content": reply}}}}]}})

HTTPServer(("127.0.0.1", port), H).serve_forever()
"""

BROKEN_SERVER = "#!/bin/sh\necho 'vulkan: no device' >&2\nexit 3\n"


def _install(engine_dir, build, script):
    exe = engine_dir / build / EXE_NAME
    exe.parent.mkdir(parents=True)
    exe.write_text(script)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "m.gguf"
    path.write_bytes(b"GGUF")
    return path


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(var, raising=False)


def test_starts_and_answers(tmp_path, model):
    engine_dir = tmp_path / "engine"
    _install(engine_dir, "cpu", FAKE_SERVER)
    engine = LocalEngine(engine_dir, log_path=tmp_path / "motor.log", start_timeout=20)
    try:
        url = engine.ensure_running(model, gpu=True)
        assert engine.active_build == "cpu" and not engine.uses_gpu()
        client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local"})
        assert client.chat("s", "hola") == f"ngl=0 model={model} hola"
        # Misma configuración: reutiliza el proceso.
        proc = engine.proc
        assert engine.ensure_running(model, gpu=True) == url and engine.proc is proc
    finally:
        engine.stop()
    assert not engine.is_running()


def test_falls_back_to_cpu_when_gpu_build_fails(tmp_path, model):
    engine_dir = tmp_path / "engine"
    _install(engine_dir, "vulkan", BROKEN_SERVER)
    _install(engine_dir, "cpu", FAKE_SERVER)
    log_path = tmp_path / "motor.log"
    engine = LocalEngine(engine_dir, log_path=log_path, start_timeout=20)
    try:
        engine.ensure_running(model, gpu=True)
        assert engine.active_build == "cpu"
        assert "no device" in log_path.read_text()
        # La versión de GPU que falló no se vuelve a intentar con ese modelo...
        assert [b.name for b in engine.available_builds(gpu=True, model_file=model)] == ["cpu"]
        # ...pero sí con otro (p. ej. uno más pequeño que quepa en la tarjeta).
        assert [b.name for b in engine.available_builds(gpu=True, model_file=model.with_name("x.gguf"))] == [
            "vulkan", "cpu"]
        # ...pero se avisa claramente de que no se está usando la tarjeta, y por qué.
        assert "no device" in engine.gpu_problem
        assert "⚠" in engine.short_label() and "no funcionó" in engine.describe()
        assert "Motor vulkan: falló" in engine.diagnostics()
        # Sin pedir la tarjeta no hay nada que avisar.
        engine.ensure_running(model, gpu=False)
        assert engine.gpu_problem is None
        # Al volver a marcar la casilla se reintenta la tarjeta.
        engine.reset_gpu_failures()
        assert [b.name for b in engine.available_builds(gpu=True, model_file=model)] == ["vulkan", "cpu"]
    finally:
        engine.stop()


def test_uses_gpu_build_when_it_works(tmp_path, model):
    engine_dir = tmp_path / "engine"
    _install(engine_dir, "vulkan", FAKE_SERVER)
    _install(engine_dir, "cpu", FAKE_SERVER)
    engine = LocalEngine(engine_dir, start_timeout=20)
    try:
        url = engine.ensure_running(model, gpu=True)
        assert engine.uses_gpu()
        client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local"})
        assert client.chat("s", "x").startswith("ngl=auto")  # el motor decide cuántas capas caben
        # Si el usuario desactiva la GPU, se reinicia con la versión de procesador.
        engine.ensure_running(model, gpu=False)
        assert engine.active_build == "cpu"
    finally:
        engine.stop()


def test_idle_unload(tmp_path, model):
    engine_dir = tmp_path / "engine"
    _install(engine_dir, "cpu", FAKE_SERVER)
    engine = LocalEngine(engine_dir, start_timeout=20)
    try:
        engine.ensure_running(model)
        assert not engine.stop_if_idle(30)
        engine.last_used = time.monotonic() - 31 * 60
        assert engine.stop_if_idle(30)
        assert not engine.is_running()
    finally:
        engine.stop()


def test_errors(tmp_path, model):
    with pytest.raises(EngineError, match="No se encontró el motor"):
        LocalEngine(tmp_path / "nada").ensure_running(model)

    engine_dir = tmp_path / "engine"
    _install(engine_dir, "cpu", BROKEN_SERVER)
    with pytest.raises(EngineError, match="código 3"):
        LocalEngine(engine_dir, start_timeout=10).ensure_running(model)


LIST_OUTPUT = """
load_backend: loaded Vulkan backend from ggml-vulkan.dll
Available devices:
  Vulkan0: Intel(R) Iris(R) Xe Graphics (11800 MiB, 11000 MiB free)
  Vulkan1: NVIDIA GeForce RTX 3050 Laptop GPU (4096 MiB, 3900 MiB free)
"""


def test_parse_and_pick_prefers_dedicated_gpu():
    devices = parse_devices(LIST_OUTPUT)
    assert [d.id for d in devices] == ["Vulkan0", "Vulkan1"]
    assert devices[0].integrated and not devices[1].integrated
    # Aunque la Intel "tenga" más memoria (compartida), se elige la NVIDIA.
    assert pick_device(devices).id == "Vulkan1"
    assert pick_device(devices, "Intel(R) Iris(R) Xe Graphics").id == "Vulkan0"
    assert pick_device(devices, "Vulkan0").id == "Vulkan0"
    assert pick_device(devices, "tarjeta que ya no existe").id == "Vulkan1"
    assert pick_device([]) is None


def test_only_integrated_gpu_is_still_used():
    only_intel = [GpuDevice("Vulkan0", "Intel(R) UHD Graphics 620", 8000)]
    assert pick_device(only_intel).id == "Vulkan0"


def test_engine_pins_dedicated_gpu(tmp_path, model):
    engine_dir = tmp_path / "engine"
    _install(engine_dir, "vulkan", FAKE_SERVER)
    _install(engine_dir, "cpu", FAKE_SERVER)
    engine = LocalEngine(engine_dir, start_timeout=20)
    try:
        url = engine.ensure_running(model, gpu=True)
        client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local"})
        assert "dev=Vulkan1 " in client.chat("s", "x")
        assert engine.device_name == "NVIDIA GeForce RTX 3050 Laptop GPU"
        assert "NVIDIA GeForce RTX 3050" in engine.describe()
        # El usuario elige la integrada en Ajustes: se reinicia con esa.
        url = engine.ensure_running(model, gpu=True, gpu_device="Intel(R) Iris(R) Xe Graphics")
        client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local"})
        assert "dev=Vulkan0 " in client.chat("s", "x")
    finally:
        engine.stop()


def test_retries_without_choosing_device(tmp_path, model):
    """Si el motor rechaza la tarjeta elegida, se prueba otra vez dejando que elija él."""
    engine_dir = tmp_path / "engine"
    picky = FAKE_SERVER.replace('port = int(', 'if "--device" in args:\n    print("error: invalid device", file=sys.stderr)\n'
                                '    sys.exit(1)\nport = int(', 1)
    _install(engine_dir, "vulkan", picky)
    _install(engine_dir, "cpu", FAKE_SERVER)
    engine = LocalEngine(engine_dir, log_path=tmp_path / "motor.log", start_timeout=20)
    try:
        url = engine.ensure_running(model, gpu=True)
        assert engine.active_build == "vulkan" and engine.gpu_problem is None
        client = LLMClient({"provider": "openai", "base_url": url + "/v1", "model": "local"})
        assert "dev=" not in client.chat("s", "x")
        assert "Vulkan1 = NVIDIA GeForce RTX 3050 Laptop GPU" in engine.diagnostics()
    finally:
        engine.stop()


def test_gpu_problem_explains_partial_or_integrated():
    engine = LocalEngine(start_timeout=1)
    engine.active_build = "vulkan"
    engine.gpu_layers = "10/29"
    assert "10/29" in engine._gpu_problem(True, [])
    engine.gpu_layers = "29/29"
    engine.device_name = "Intel(R) Iris(R) Xe Graphics"
    assert "integrada" in engine._gpu_problem(True, [])
    engine.device_name = "NVIDIA GeForce RTX 3050 Laptop GPU"
    assert engine._gpu_problem(True, []) is None
    assert engine._gpu_problem(False, ["x"]) is None
