import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from corrector_ia import models

DATA = bytes(range(256)) * 4096  # 1 MiB


class RangeHandler(BaseHTTPRequestHandler):
    support_range = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        if rng and self.support_range:
            start = int(rng.split("=")[1].rstrip("-"))
            if start >= len(DATA):
                self.send_response(416)
                self.end_headers()
                return
            body = DATA[start:]
            self.send_response(206)
        else:
            body = DATA
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def url():
    httpd = HTTPServer(("127.0.0.1", 0), RangeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/model.gguf"
    httpd.shutdown()


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)


INFO = models.ModelInfo("test", "Test", "", "repo", "test.gguf", 0.001, 1)


def test_catalog_is_consistent():
    ids = [m.id for m in models.CATALOG]
    assert len(ids) == len(set(ids))
    assert models.DEFAULT_MODEL_ID == ids[0]
    for m in models.CATALOG:
        assert m.filename.endswith(".gguf") or (not m.filename and m.quants)
        if m.filename:
            assert m.url.startswith(f"https://huggingface.co/{m.repo}/resolve/main/{m.filename}")
        assert m.need_gb >= m.size_gb or m.id == "qwen4-35b"


def test_download_reports_progress(tmp_path, url):
    seen = []
    path = models.download(INFO, progress=lambda d, t: seen.append((d, t)), directory=tmp_path, url=url,
                           chunk_size=256 * 1024)
    assert path.read_bytes() == DATA
    assert seen[-1] == (len(DATA), len(DATA))
    assert models.is_downloaded(INFO, tmp_path)
    assert models.resolve_model_file("test.gguf") is None  # ruta relativa inexistente
    assert models.resolve_model_file(str(path)) == path


def test_download_resumes_partial_file(tmp_path, url):
    (tmp_path / "test.gguf.part").write_bytes(DATA[:300_000])
    path = models.download(INFO, directory=tmp_path, url=url)
    assert path.read_bytes() == DATA


def test_download_restarts_when_server_ignores_range(tmp_path, url, monkeypatch):
    monkeypatch.setattr(RangeHandler, "support_range", False)
    (tmp_path / "test.gguf.part").write_bytes(b"basura")
    path = models.download(INFO, directory=tmp_path, url=url)
    assert path.read_bytes() == DATA


def test_cancel_keeps_partial_file(tmp_path, url):
    cancel = threading.Event()

    def progress(done, total):
        if done >= 256 * 1024:
            cancel.set()

    with pytest.raises(models.DownloadCancelled):
        models.download(INFO, progress=progress, cancel=cancel, directory=tmp_path, url=url, chunk_size=256 * 1024)
    assert not models.is_downloaded(INFO, tmp_path)
    assert (tmp_path / "test.gguf.part").stat().st_size > 0
    models.delete(INFO, tmp_path)
    assert not (tmp_path / "test.gguf.part").exists()


def test_connection_error(tmp_path):
    with pytest.raises(models.DownloadError, match="conexión"):
        models.download(INFO, directory=tmp_path, url="http://127.0.0.1:9/x.gguf")


TREE = [
    {"type": "directory", "path": "Qwen4-35B-A3B-Q8_0"},
    {"type": "file", "path": "README.md", "size": 10},
    {"type": "file", "path": "mmproj-Q4_K_M.gguf", "size": 5},
    {"type": "file", "path": "Qwen4-35B-A3B-IQ4_XS.gguf", "size": 30},
    {"type": "file", "path": "Qwen4-35B-A3B-UD-Q4_K_M.gguf", "size": 31},
    {"type": "file", "path": "Qwen4-35B-A3B-Q4_K_M.gguf", "lfs": {"size": 36}},
    {"type": "file", "path": "Qwen4-35B-A3B-Q8_0/Qwen4-35B-A3B-Q8_0-00002-of-00002.gguf", "size": 20},
    {"type": "file", "path": "Qwen4-35B-A3B-Q8_0/Qwen4-35B-A3B-Q8_0-00001-of-00002.gguf", "size": 40},
]


def test_choose_files_picks_quant_and_skips_extras():
    assert models.choose_files(TREE, ("Q4_K_M",)) == [("Qwen4-35B-A3B-Q4_K_M.gguf", 36)]
    assert models.choose_files(TREE, ("Q5_K_M", "IQ4_XS")) == [("Qwen4-35B-A3B-IQ4_XS.gguf", 30)]
    assert models.choose_files(TREE, ("Q8_0",)) == [
        ("Qwen4-35B-A3B-Q8_0/Qwen4-35B-A3B-Q8_0-00001-of-00002.gguf", 40),
        ("Qwen4-35B-A3B-Q8_0/Qwen4-35B-A3B-Q8_0-00002-of-00002.gguf", 20),
    ]
    assert models.choose_files(TREE, ("Q2_K",)) == []
    # Modelo partido incompleto: no sirve.
    assert models.choose_files(TREE[:-1], ("Q8_0",)) == []


class HubHandler(BaseHTTPRequestHandler):
    tree = []
    files = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        import json as _json
        from urllib.parse import unquote, urlparse
        path = urlparse(self.path).path
        if path.startswith("/api/models/"):
            if "missing" in path:
                self.send_response(404)
                self.end_headers()
                return
            body = _json.dumps(self.tree).encode()
        else:
            name = unquote(path.split("/resolve/main/", 1)[1])
            body = self.files[name]
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def hub(monkeypatch):
    httpd = HTTPServer(("127.0.0.1", 0), HubHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_download_split_model_via_api(tmp_path, hub, monkeypatch):
    part1, part2 = b"A" * 300_000, b"B" * 200_000
    monkeypatch.setattr(HubHandler, "files", {
        "big/M-Q4_K_M-00001-of-00002.gguf": part1, "big/M-Q4_K_M-00002-of-00002.gguf": part2})
    monkeypatch.setattr(HubHandler, "tree", [
        {"type": "file", "path": "big/M-Q4_K_M-00001-of-00002.gguf", "size": len(part1)},
        {"type": "file", "path": "big/M-Q4_K_M-00002-of-00002.gguf", "size": len(part2)},
    ])
    info = models.ModelInfo("big", "Big", "", "org/big-GGUF", "", 1, 1, quants=("Q4_K_M",))
    assert not models.is_downloaded(info, tmp_path)
    seen = []
    path = models.download(info, progress=lambda d, t: seen.append((d, t)), directory=tmp_path,
                           api_base=hub, chunk_size=100_000)
    assert path == tmp_path / "M-Q4_K_M-00001-of-00002.gguf"
    assert models.is_downloaded(info, tmp_path)
    assert models.model_path(info, tmp_path) == path
    assert (tmp_path / "M-Q4_K_M-00002-of-00002.gguf").read_bytes() == part2
    assert seen[-1] == (500_000, 500_000)
    assert all(t == 500_000 for _, t in seen)
    models.delete(info, tmp_path)
    assert not any(tmp_path.iterdir())


def test_missing_repo_message(tmp_path, hub):
    info = models.ModelInfo("x", "Modelo X — algo", "", "org/missing", "", 1, 1, quants=("Q4_K_M",))
    with pytest.raises(models.DownloadError, match="ya no está disponible"):
        models.download(info, directory=tmp_path, api_base=hub)


def test_fit_level():
    qwen4 = models.get_info("qwen4-35b")
    gemma = models.get_info("gemma3-4b")
    # Equipo del usuario: ~24 GB de RAM + NVIDIA de 6 GB.
    assert models.fit_level(qwen4, 23.7, 6) == "no"
    assert models.fit_level(gemma, 23.7, 6) == "ok"
    assert models.fit_level(gemma, 6, 0) == "justo"
    assert models.fit_level(models.get_info("gemma4-12b"), 8, 0) == "no"
    assert models.fit_level(qwen4, 0) == "ok"  # RAM desconocida: no avisar


def test_fits_in_gpu():
    vram = 5994 / 1024  # RTX 3060 Laptop (6 GB)
    assert models.fits_in_gpu(models.get_info("gemma3-4b"), vram)
    assert models.fits_in_gpu(models.get_info("gemma4-e4b"), vram)
    assert not models.fits_in_gpu(models.get_info("gemma3-12b"), vram)
    assert not models.fits_in_gpu(models.get_info("gemma3-4b"), 0)
