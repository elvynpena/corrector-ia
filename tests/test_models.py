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
        assert m.filename.endswith(".gguf")
        assert m.url.startswith(f"https://huggingface.co/{m.repo}/resolve/main/{m.filename}")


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
