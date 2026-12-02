import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from corrector_ia.llm import LLMClient, LLMError


class FakeServer:
    """Servidor HTTP local que imita a Ollama / OpenAI para las pruebas."""

    def __init__(self, routes):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                outer.requests.append((self.command, self.path, body))
                status, payload = routes.get((self.command, self.path), (404, {"error": "no route"}))
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _handle

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def server():
    servers = []

    def make(routes):
        s = FakeServer(routes)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


def test_ollama_chat(server):
    s = server({("POST", "/api/chat"): (200, {"message": {"role": "assistant", "content": "Hola."}})})
    client = LLMClient({"base_url": s.url, "model": "gemma3:4b"})
    assert client.chat("sys", "<texto>hola</texto>") == "Hola."
    _, _, body = s.requests[0]
    assert body["model"] == "gemma3:4b"
    assert body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "sys"}


def test_openai_compatible_chat(server):
    s = server({("POST", "/v1/chat/completions"): (200, {"choices": [{"message": {"content": "Hi."}}]})})
    client = LLMClient({"provider": "openai", "base_url": s.url + "/v1", "model": "local", "api_key": "k"})
    assert client.chat("sys", "user") == "Hi."


def test_model_missing_message(server):
    s = server({("POST", "/api/chat"): (404, {"error": "model 'gemma3:4b' not found"})})
    client = LLMClient({"base_url": s.url, "model": "gemma3:4b"})
    with pytest.raises(LLMError, match="ollama pull gemma3:4b"):
        client.chat("sys", "user")


def test_connection_refused_message():
    client = LLMClient({"base_url": "http://127.0.0.1:9", "model": "x", "timeout_seconds": 2})
    with pytest.raises(LLMError, match="ollama.com/download"):
        client.chat("sys", "user")


def test_empty_answer_is_an_error(server):
    s = server({("POST", "/api/chat"): (200, {"message": {"content": "  "}})})
    with pytest.raises(LLMError, match="vacía"):
        LLMClient({"base_url": s.url, "model": "x"}).chat("s", "u")


def test_has_model_accepts_latest_tag(server):
    s = server({("GET", "/api/tags"): (200, {"models": [{"name": "llama3.1:latest"}, {"name": "gemma3:4b"}]})})
    assert LLMClient({"base_url": s.url, "model": "llama3.1"}).has_model()
    assert LLMClient({"base_url": s.url, "model": "gemma3:4b"}).has_model()
    assert not LLMClient({"base_url": s.url, "model": "qwen2.5:7b"}).has_model()


def test_pull_reports_progress(server):
    lines = b"\n".join([
        json.dumps({"status": "pulling manifest"}).encode(),
        json.dumps({"status": "downloading", "total": 200, "completed": 100}).encode(),
        json.dumps({"status": "success"}).encode(),
    ])
    s = server({("POST", "/api/pull"): (200, lines)})
    seen = []
    LLMClient({"base_url": s.url, "model": "gemma3:4b"}).pull_model(seen.append)
    assert "Descargando gemma3:4b: 50%" in seen


def test_pull_error(server):
    s = server({("POST", "/api/pull"): (200, json.dumps({"error": "file does not exist"}).encode())})
    with pytest.raises(LLMError, match="file does not exist"):
        LLMClient({"base_url": s.url, "model": "nope"}).pull_model()
