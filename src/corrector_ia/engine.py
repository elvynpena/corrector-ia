"""Motor de IA integrado: arranca llama-server (llama.cpp) en segundo plano.

El instalador incluye dos versiones del motor en la carpeta "engine":
  engine/vulkan  -> usa la tarjeta gráfica (NVIDIA, AMD o Intel) si la hay
  engine/cpu     -> solo procesador; sirve en cualquier computadora
Se prueba primero la de tarjeta gráfica y, si no arranca, la de procesador.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

EXE_NAME = "llama-server.exe" if os.name == "nt" else "llama-server"
GPU_BUILDS = ("vulkan", "cuda")


class EngineError(Exception):
    pass


@dataclass(frozen=True)
class GpuDevice:
    id: str          # como lo llama llama-server, p. ej. "Vulkan1"
    name: str        # p. ej. "NVIDIA GeForce RTX 3050 Laptop GPU"
    memory_mib: int  # memoria total que informa el controlador

    @property
    def integrated(self) -> bool:
        return is_integrated(self.name)


_DEVICE_RE = re.compile(r"^\s*([A-Za-z]+\d+)\s*:\s*(.+?)\s*(?:\((\d+)\s*MiB(?:,[^)]*)?\))?\s*$")
_INTEGRATED_RE = re.compile(
    r"Intel.*(UHD|Iris|HD Graphics)|Intel\(R\) Graphics|AMD Radeon\(TM\)( \d+M)? Graphics|Radeon Vega|"
    r"Microsoft Basic|llvmpipe",
    re.I,
)


def is_integrated(name: str) -> bool:
    """Tarjetas integradas en el procesador: mucho más lentas para IA que una dedicada."""
    return bool(_INTEGRATED_RE.search(name))


def parse_devices(text: str) -> list[GpuDevice]:
    """Lee la salida de `llama-server --list-devices`."""
    devices = []
    for line in text.splitlines():
        m = _DEVICE_RE.match(line)
        if not m or m.group(1).upper().startswith("CPU"):
            continue
        devices.append(GpuDevice(m.group(1), m.group(2).strip(), int(m.group(3) or 0)))
    return devices


def pick_device(devices: list[GpuDevice], preferred: str = "") -> GpuDevice | None:
    """Elige la tarjeta: la que pidió el usuario o, si no, la dedicada con más memoria."""
    if not devices:
        return None
    if preferred:
        for d in devices:
            if preferred in (d.id, d.name):
                return d
    dedicated = [d for d in devices if not d.integrated]
    return max(dedicated or devices, key=lambda d: d.memory_mib)


def default_engine_dir() -> Path:
    env = os.environ.get("CORRECTOR_ENGINE_DIR")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "engine"
    return Path(__file__).resolve().parents[2] / "engine"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LocalEngine:
    def __init__(self, engine_dir: Path | None = None, log_path: Path | None = None,
                 start_timeout: float = 240.0):
        self.engine_dir = Path(engine_dir) if engine_dir else default_engine_dir()
        self.log_path = log_path
        self.start_timeout = start_timeout
        self.proc: subprocess.Popen | None = None
        self.port: int | None = None
        self.active_build: str | None = None
        self.active_model: Path | None = None
        self.last_load_seconds: float | None = None
        self.device_name: str | None = None
        self.gpu_layers: str | None = None
        self._params: tuple | None = None
        self._failed_builds: set[str] = set()
        self._gpu_cache: dict[str, list[GpuDevice]] = {}
        self._lock = threading.RLock()
        self.last_used = time.monotonic()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # ---------------------------------------------------------------- estado
    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def is_installed(self) -> bool:
        return bool(self.available_builds(gpu=True))

    def uses_gpu(self) -> bool:
        return self.active_build in GPU_BUILDS

    def short_label(self) -> str:
        if not self.is_running():
            return ""
        return "tarjeta gráfica" if self.uses_gpu() else "procesador"

    def describe(self) -> str:
        """Texto para el usuario: dónde está corriendo el modelo."""
        if not self.is_running():
            return "Motor en reposo"
        if self.uses_gpu():
            where = f"tarjeta gráfica ({self.device_name})" if self.device_name else "tarjeta gráfica"
            if self.gpu_layers:
                where += f", {self.gpu_layers} capas en la GPU"
        else:
            where = "procesador (CPU)"
        load = f" · cargó en {self.last_load_seconds:.1f} s".replace(".", ",") if self.last_load_seconds else ""
        return f"Usando {where}{load}"

    def available_builds(self, gpu: bool) -> list[Path]:
        order = [*GPU_BUILDS, "cpu"] if gpu else ["cpu"]
        builds = []
        for name in order:
            exe = self.engine_dir / name / EXE_NAME
            if exe.is_file() and name not in self._failed_builds:
                builds.append(exe.parent)
        return builds

    def list_gpus(self, build_dir: Path | None = None) -> list[GpuDevice]:
        """Tarjetas gráficas que ve el motor (vacío si no hay o no se pudieron detectar)."""
        if build_dir is None:
            builds = [b for b in self.available_builds(gpu=True) if b.name in GPU_BUILDS]
            if not builds:
                return []
            build_dir = builds[0]
        key = str(build_dir)
        if key not in self._gpu_cache:
            devices: list[GpuDevice] = []
            try:
                out = subprocess.run(
                    [str(build_dir / EXE_NAME), "--list-devices"], cwd=str(build_dir),
                    capture_output=True, text=True, errors="replace", timeout=60,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                if out.returncode == 0:
                    devices = parse_devices(out.stdout + "\n" + out.stderr)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("No se pudieron listar las tarjetas gráficas: %s", e)
            log.info("Tarjetas gráficas (%s): %s", build_dir.name, devices)
            self._gpu_cache[key] = devices
        return self._gpu_cache[key]

    # ------------------------------------------------------------ arranque
    def ensure_running(self, model_file: Path, gpu: bool = True, context_size: int = 8192,
                       on_loading: Callable[[], None] | None = None, gpu_device: str = "") -> str:
        """Arranca el motor con ese modelo si no está ya listo. Devuelve la URL base.

        gpu_device: nombre o id de la tarjeta a usar; "" = la dedicada más potente.
        """
        params = (str(model_file), bool(gpu), int(context_size), gpu_device)
        with self._lock:
            self.last_used = time.monotonic()
            if self.is_running() and self._params == params:
                return self.base_url
            self._stop_locked()

            builds = self.available_builds(gpu)
            if not builds:
                if not any((self.engine_dir / n / EXE_NAME).is_file() for n in (*GPU_BUILDS, "cpu")):
                    raise EngineError(
                        f"No se encontró el motor de IA en {self.engine_dir}. Reinstala Corrector IA."
                    )
                raise EngineError("El motor de IA no pudo arrancar en este equipo. Revisa motor.log.")

            if on_loading:
                on_loading()
            errors = []
            for build in builds:
                try:
                    self._start(build, Path(model_file), int(context_size), gpu_device)
                    self._params = params
                    self.last_used = time.monotonic()
                    log.info("Motor listo (%s) en %s", build.name, self.base_url)
                    return self.base_url
                except EngineError as e:
                    log.warning("El motor %s no arrancó: %s", build.name, e)
                    errors.append(f"{build.name}: {e}")
                    if build.name != "cpu":
                        self._failed_builds.add(build.name)
            raise EngineError(
                "No se pudo cargar el modelo de IA.\n\n" + "\n".join(errors)
                + "\n\nSi el problema sigue, prueba un modelo más pequeño en Ajustes."
            )

    def _start(self, build_dir: Path, model_file: Path, context_size: int, gpu_device: str = "") -> None:
        if not model_file.is_file():
            raise EngineError(f"No existe el archivo del modelo: {model_file}")
        port = _free_port()
        gpu = build_dir.name in GPU_BUILDS
        args = [
            str(build_dir / EXE_NAME),
            "-m", str(model_file),
            "--host", "127.0.0.1",
            "--port", str(port),
            "-c", str(context_size),
            "-np", "1",
            "--jinja",
            "-ngl", "999" if gpu else "0",
        ]
        chosen = None
        if gpu:
            # Usar UNA sola tarjeta: si no, el motor puede repartir el modelo con la
            # integrada (p. ej. Intel Iris Xe), que es mucho más lenta.
            chosen = pick_device(self.list_gpus(build_dir), gpu_device)
            if chosen:
                args += ["--device", chosen.id]
        log.info("Arrancando motor: %s", " ".join(args))
        log_offset = self.log_path.stat().st_size if self.log_path and self.log_path.exists() else 0
        started = time.monotonic()

        log_file = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL  # noqa: SIM115
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(
                args, cwd=str(build_dir), stdin=subprocess.DEVNULL,
                stdout=log_file, stderr=subprocess.STDOUT, creationflags=flags,
            )
        except OSError as e:
            raise EngineError(f"no se pudo ejecutar ({e})") from e
        finally:
            if log_file is not subprocess.DEVNULL:
                log_file.close()

        if os.name == "nt":
            try:
                from corrector_ia import winjob
                winjob.kill_with_parent(proc)
            except Exception:  # noqa: BLE001 - si falla, igual lo cerramos al salir
                log.exception("No se pudo asociar el motor al proceso principal")

        self.proc, self.port, self.active_build = proc, port, build_dir.name
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            code = proc.poll()
            if code is not None:
                self.proc = None
                raise EngineError(f"se cerró al arrancar (código {code})")
            if self._healthy():
                self.active_model = model_file
                self.last_load_seconds = time.monotonic() - started
                self._read_device_info(log_offset)
                if chosen:
                    self.device_name = chosen.name
                return
            time.sleep(0.3)
        self._stop_locked()
        raise EngineError("tardó demasiado en cargar el modelo")

    def _read_device_info(self, offset: int) -> None:
        """Lee en el registro del motor qué tarjeta gráfica usa y cuántas capas cargó en ella."""
        self.device_name = self.gpu_layers = None
        if not self.log_path or not self.log_path.exists():
            return
        try:
            with open(self.log_path, "rb") as f:
                f.seek(offset)
                text = f.read(2_000_000).decode("utf-8", "replace")
        except OSError:
            return
        m = re.search(r"ggml_vulkan: \d+ = (.+?)(?: \(|\s*\|\s*|$)", text, re.M)
        if m:
            self.device_name = m.group(1).strip()
        m = re.search(r"offloaded (\d+)/(\d+) layers to GPU", text)
        if m:
            self.gpu_layers = f"{m.group(1)}/{m.group(2)}"

    def _healthy(self) -> bool:
        try:
            with self._opener.open(f"{self.base_url}/health", timeout=2) as resp:
                data = json.loads(resp.read() or b"{}")
                return resp.status == 200 and data.get("status", "ok") == "ok"
        except (urllib.error.URLError, OSError, ValueError):
            return False

    # -------------------------------------------------------------- parada
    def touch(self) -> None:
        self.last_used = time.monotonic()

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def stop_if_idle(self, idle_minutes: float) -> bool:
        if idle_minutes <= 0:
            return False
        if not self._lock.acquire(blocking=False):
            return False  # se está usando ahora mismo
        try:
            if self.is_running() and time.monotonic() - self.last_used > idle_minutes * 60:
                log.info("Motor inactivo %.0f min: se libera la memoria", idle_minutes)
                self._stop_locked()
                return True
            return False
        finally:
            self._lock.release()

    def _stop_locked(self) -> None:
        proc, self.proc, self._params = self.proc, None, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
