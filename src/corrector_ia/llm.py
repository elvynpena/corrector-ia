"""Cliente mínimo para un modelo local (Ollama o servidor compatible con OpenAI).

Solo usa la biblioteca estándar. Las peticiones ignoran cualquier proxy del
sistema porque el servidor es local.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from typing import Callable


class LLMError(Exception):
    pass


TIMEOUT_MESSAGE = (
    "El modelo tardó demasiado en responder. "
    "Prueba con un texto más corto o aumenta 'timeout_seconds' en la configuración."
)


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
            data = self._json("POST", "/chat/completions", {
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": self.temperature,
                "stream": False,
            })
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                content = None
        if not isinstance(content, str) or not content.strip():
            raise LLMError("El modelo devolvió una respuesta vacía.")
        return content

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
