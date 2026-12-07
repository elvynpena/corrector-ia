"""Cliente mínimo para un modelo local (Ollama o servidor compatible con OpenAI).

Solo usa la biblioteca estándar. Las peticiones ignoran cualquier proxy del
sistema porque el servidor es local.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable


class LLMError(Exception):
    pass


TIMEOUT_MESSAGE = (
    "El modelo tardó demasiado en responder. "
    "Prueba con un texto más corto o aumenta 'timeout_seconds' en la configuración."
)


@dataclass
class ChatStats:
    """Medidas de velocidad de una respuesta."""

    total_seconds: float
    first_token_seconds: float | None
    tokens: int
    tokens_per_second: float | None
    prompt_tokens: int | None = None
    prompt_per_second: float | None = None

    def summary(self) -> str:
        parts = []
        if self.first_token_seconds is not None:
            parts.append(f"1ª palabra en {_num(self.first_token_seconds)} s")
        parts.append(f"{self.tokens} tokens en {_num(self.total_seconds)} s")
        if self.tokens_per_second:
            parts.append(f"{_num(self.tokens_per_second)} tokens/s")
        if self.prompt_tokens and self.prompt_per_second:
            parts.append(f"lectura {self.prompt_tokens} tokens a {_num(self.prompt_per_second, 0)} tokens/s")
        return " · ".join(parts)


def _num(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


@dataclass
class ChatResult:
    text: str
    stats: ChatStats
    cancelled: bool = False


class LLMClient:
    def __init__(self, cfg: dict):
        self.provider = cfg.get("provider", "ollama")
        default_url = "http://localhost:11434" if self.provider == "ollama" else ""
        self.base_url = str(cfg.get("base_url") or default_url).rstrip("/")
        self.model = cfg["model"]
        self.api_key = cfg.get("api_key") or ""
        self.temperature = float(cfg.get("temperature", 0.2))
        self.timeout = float(cfg.get("timeout_seconds", 180))
        self.keep_alive = cfg.get("keep_alive", "30m")
        # Pide a los modelos que "piensan" (Qwen 3/3.5/4…) que respondan directamente.
        self.disable_thinking = bool(cfg.get("disable_thinking", False))
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # ------------------------------------------------------------------ HTTP
    def _request(self, method: str, path: str, payload: dict | None = None, timeout: float | None = None):
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            return self._opener.open(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise LLMError(self._http_error_message(e.code, body)) from e
        except (urllib.error.URLError, ConnectionError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise LLMError(TIMEOUT_MESSAGE) from e
            raise LLMError(self._connection_message()) from e
        except (socket.timeout, TimeoutError) as e:
            raise LLMError(TIMEOUT_MESSAGE) from e

    def _json(self, method: str, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        with self._request(method, path, payload, timeout) as resp:
            try:
                return json.loads(resp.read().decode("utf-8"))
            except (socket.timeout, TimeoutError) as e:
                raise LLMError(TIMEOUT_MESSAGE) from e
            except json.JSONDecodeError as e:
                raise LLMError(f"Respuesta inválida del servidor local: {e}") from e

    def _connection_message(self) -> str:
        if self.provider == "ollama":
            return (
                f"No se pudo conectar con Ollama en {self.base_url}.\n\n"
                "Comprueba que Ollama está instalado y abierto (icono de la llama junto al reloj). "
                "Puedes descargarlo en https://ollama.com/download"
            )
        return f"No se pudo conectar con el servidor local en {self.base_url}. ¿Está encendido?"

    def _http_error_message(self, code: int, body: str) -> str:
        detail = body
        try:
            parsed = json.loads(body)
            err = parsed.get("error", body)
            detail = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        except (json.JSONDecodeError, AttributeError):
            pass
        if code == 404 and self.provider == "ollama" and "not found" in detail.lower():
            return (
                f"El modelo '{self.model}' no está descargado.\n\n"
                f"Ábrelo desde el menú del icono o ejecuta en una terminal:\n    ollama pull {self.model}"
            )
        return f"El servidor local respondió con un error ({code}):\n{detail.strip()[:500]}"

    # --------------------------------------------------------------- Público
    def chat(self, system: str, user: str) -> str:
        if self.provider == "ollama":
            data = self._json("POST", "/api/chat", {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "stream": False,
                "keep_alive": self.keep_alive,
                "options": {"temperature": self.temperature},
            })
            content = (data.get("message") or {}).get("content")
        else:
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": self.temperature,
                "stream": False,
            }
            if self.disable_thinking:
                payload["chat_template_kwargs"] = {"enable_thinking": False}
            data = self._json("POST", "/chat/completions", payload)
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                content = None
        if not isinstance(content, str) or not content.strip():
            raise LLMError("El modelo devolvió una respuesta vacía.")
        return content

    def stream_chat(self, messages: list[dict], on_token: Callable[[str], None] | None = None,
                    cancel: threading.Event | None = None,
                    on_thinking: Callable[[], None] | None = None) -> ChatResult:
        """Pide una respuesta recibiéndola palabra por palabra (on_token) y mide la velocidad."""
        started = time.monotonic()
        first: float | None = None
        parts: list[str] = []
        server_stats: dict = {}
        cancelled = False

        if self.provider == "ollama":
            path = "/api/chat"
            payload = {"model": self.model, "messages": messages, "stream": True,
                       "keep_alive": self.keep_alive, "options": {"temperature": self.temperature}}
        else:
            path = "/chat/completions"
            payload = {"model": self.model, "messages": messages, "temperature": self.temperature,
                       "stream": True, "stream_options": {"include_usage": True}}
            if self.disable_thinking:
                payload["chat_template_kwargs"] = {"enable_thinking": False}

        try:
            with self._request("POST", path, payload) as resp:
                for raw in resp:
                    if cancel is not None and cancel.is_set():
                        cancelled = True
                        break
                    piece = self._parse_stream_line(raw.decode("utf-8", "replace").strip(), server_stats)
                    if server_stats.pop("thinking", False) and on_thinking and first is None:
                        on_thinking()
                        on_thinking = None
                    if piece is None:
                        if server_stats.get("done"):
                            break
                        continue
                    if first is None:
                        first = time.monotonic() - started
                    parts.append(piece)
                    if on_token:
                        on_token(piece)
        except (socket.timeout, TimeoutError) as e:
            raise LLMError(TIMEOUT_MESSAGE) from e

        total = time.monotonic() - started
        text = "".join(parts)
        if not cancelled and not text.strip():
            raise LLMError("El modelo devolvió una respuesta vacía.")
        return ChatResult(text, self._build_stats(server_stats, total, first, len(parts)), cancelled)

    @staticmethod
    def _parse_stream_line(line: str, stats: dict) -> str | None:
        """Devuelve el trozo de texto de una línea del stream (o None) y guarda las medidas."""
        if not line:
            return None
        if line.startswith("data:"):  # formato OpenAI / llama-server (SSE)
            data = line[5:].strip()
            if data == "[DONE]":
                stats["done"] = True
                return None
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                return None
            if "error" in obj:
                err = obj["error"]
                raise LLMError(f"Error del modelo: {err.get('message', err) if isinstance(err, dict) else err}")
            if isinstance(obj.get("timings"), dict):
                stats["timings"] = obj["timings"]
            if isinstance(obj.get("usage"), dict):
                stats["usage"] = obj["usage"]
            try:
                delta = obj["choices"][0]["delta"]
                if delta.get("reasoning_content"):
                    stats["thinking"] = True
                return delta.get("content") or None
            except (KeyError, IndexError, TypeError, AttributeError):
                return None
        try:  # formato Ollama (una línea JSON por trozo)
            obj = json.loads(line)
        except json.JSONDecodeError:
            return None
        if "error" in obj:
            raise LLMError(f"Error del modelo: {obj['error']}")
        if obj.get("done"):
            stats["done"] = True
            stats["ollama"] = obj
        message = obj.get("message") or {}
        if message.get("thinking"):
            stats["thinking"] = True
        return message.get("content") or None

    @staticmethod
    def _build_stats(server: dict, total: float, first: float | None, chunks: int) -> ChatStats:
        timings, usage, ollama = server.get("timings"), server.get("usage"), server.get("ollama")
        if timings:
            return ChatStats(total, first, int(timings.get("predicted_n") or chunks),
                             timings.get("predicted_per_second"),
                             timings.get("prompt_n"), timings.get("prompt_per_second"))
        if ollama and ollama.get("eval_count"):
            n, ns = ollama["eval_count"], ollama.get("eval_duration") or 0
            pn, pns = ollama.get("prompt_eval_count"), ollama.get("prompt_eval_duration") or 0
            return ChatStats(total, first, n, n / (ns / 1e9) if ns else None,
                             pn, pn / (pns / 1e9) if pn and pns else None)
        tokens = int((usage or {}).get("completion_tokens") or chunks)
        gen_time = total - (first or 0)
        return ChatStats(total, first, tokens, tokens / gen_time if gen_time > 0 and tokens > 1 else None,
                         (usage or {}).get("prompt_tokens"))

    def list_models(self) -> list[str]:
        if self.provider == "ollama":
            data = self._json("GET", "/api/tags", timeout=10)
            return [m.get("name", "") for m in data.get("models", [])]
        data = self._json("GET", "/models", timeout=10)
        return [m.get("id", "") for m in data.get("data", [])]

    def has_model(self) -> bool:
        names = self.list_models()
        if self.provider != "ollama":
            return not names or self.model in names
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        return wanted in names or self.model in names

    def pull_model(self, progress: Callable[[str], None] | None = None) -> None:
        """Descarga el modelo con Ollama, informando el progreso como texto."""
        if self.provider != "ollama":
            raise LLMError("La descarga automática solo está disponible con Ollama.")
        with self._request("POST", "/api/pull", {"model": self.model, "stream": True}, timeout=3600) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "error" in event:
                    raise LLMError(f"No se pudo descargar el modelo: {event['error']}")
                if progress:
                    total, done = event.get("total"), event.get("completed")
                    if total and done is not None:
                        progress(f"Descargando {self.model}: {done * 100 // total}%")
                    else:
                        progress(f"Descargando {self.model}: {event.get('status', '')}")

    def warm_up(self) -> None:
        """Carga el modelo en memoria para que la primera corrección sea rápida."""
        if self.provider == "ollama":
            self._json("POST", "/api/generate", {"model": self.model, "keep_alive": self.keep_alive})
