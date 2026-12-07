"""Programa principal: une los atajos, el menú, la IA local y el portapapeles."""

from __future__ import annotations

import logging
import logging.handlers
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser

from corrector_ia import APP_ID, APP_NAME, __version__, models
from corrector_ia.config import (
    ConfigError, config_dir, config_path, default_config, load_config, system_prompt, update_config_file,
)
from corrector_ia.engine import EngineError, LocalEngine
from corrector_ia.llm import LLMClient, LLMError
from corrector_ia.textutil import build_user_message, clean_output, preview, same_text, to_windows_newlines

log = logging.getLogger("corrector_ia")


class NeedModel(Exception):
    """No hay ningún modelo descargado todavía."""


class App:
    def __init__(self):
        from corrector_ia import ui, winapi  # solo existen en Windows

        self.ui = ui
        self.winapi = winapi
        winapi.set_dpi_aware()

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)

        self._queue: queue.Queue = queue.Queue()
        self.paused = False
        self.busy = False  # hay un menú abierto o una petición en curso
        self.download: dict | None = None
        self.settings_window = None
        self.chat_window = None
        self.cfg, config_error = self._load_config()
        self.engine = LocalEngine(log_path=config_dir() / "motor.log")
        self.indicator = ui.Indicator(self.root)
        self.menu = ui.ActionMenu(self.root)

        from corrector_ia.tray import Tray
        self.tray = Tray(self)
        self.hooks = None
        self._pending_errors = [config_error] if config_error else []

    # ----------------------------------------------------------- utilidades
    def call_soon(self, fn, *args) -> None:
        """Ejecuta fn en el hilo de la interfaz (tkinter no es seguro entre hilos)."""
        self._queue.put((fn, args))

    def _poll(self) -> None:
        try:
            while True:
                fn, args = self._queue.get_nowait()
                try:
                    fn(*args)
                except Exception:  # noqa: BLE001
                    log.exception("Error en %s", getattr(fn, "__name__", fn))
        except queue.Empty:
            pass
        self.root.after(40, self._poll)

    def _load_config(self):
        try:
            return load_config(), None
        except ConfigError as e:
            log.error("Configuración inválida: %s", e)
            return default_config(), f"{e}\n\nSe usará la configuración por defecto hasta que lo corrijas."

    def _start_hooks(self) -> None:
        from corrector_ia.hooks import TriggerHooks

        if self.hooks:
            self.hooks.stop()
        self.hooks = TriggerHooks(
            on_trigger=lambda: self.call_soon(self.on_trigger),
            mouse_modifier=self.cfg["mouse_modifier"],
            hotkey=self.cfg["hotkey"],
        )
        self.hooks.enabled = not self.paused
        try:
            self.hooks.start()
        except ValueError as e:
            self.ui.show_error(self.root, str(e))

    def _uses_local_engine(self) -> bool:
        return self.cfg["provider"] == "local"

    def _has_local_model(self) -> bool:
        return models.resolve_model_file(self.cfg["model"]) is not None

    def make_client(self, on_loading=None, model: str | None = None, gpu: bool | None = None) -> LLMClient:
        """Cliente listo para usar. Con el motor integrado, lo arranca si hace falta.

        model/gpu permiten que el chat de prueba use otro modelo distinto al del menú.
        """
        if model is None and not self._uses_local_engine():
            return LLMClient(self.cfg)
        model_file = models.resolve_model_file(model or self.cfg["model"])
        if model_file is None:
            raise NeedModel()
        url = self.engine.ensure_running(
            model_file, gpu=self.cfg["gpu"] if gpu is None else gpu,
            context_size=self.cfg["context_size"], on_loading=on_loading,
            gpu_device=self.cfg.get("gpu_device", ""),
        )
        return LLMClient({**self.cfg, "provider": "openai", "base_url": f"{url}/v1", "model": "local", "api_key": "",
                          "disable_thinking": True})

    # --------------------------------------------------------------- flujo
    def on_trigger(self) -> None:
        if self.paused or self.busy:
            return
        if self._uses_local_engine() and not self._has_local_model():
            self.open_settings(welcome=True)
            return
        self.busy = True
        threading.Thread(target=self._capture_selection, daemon=True).start()

    def _capture_selection(self) -> None:
        hwnd = self.winapi.get_foreground_window()
        try:
            text, previous = self.winapi.copy_selection()
        except Exception:  # noqa: BLE001
            log.exception("No se pudo copiar la selección")
            text, previous = None, None
        if self.cfg.get("restore_clipboard") and previous is not None and text is not None:
            try:
                self.winapi.set_clipboard(previous)
            except Exception:  # noqa: BLE001
                log.exception("No se pudo restaurar el portapapeles")
        self.call_soon(self._show_menu, text, previous, hwnd)

    def _show_menu(self, text, previous, hwnd) -> None:
        if not text or not text.strip():
            self.busy = False
            self.tray.notify("No hay texto seleccionado. Selecciona un texto y vuelve a intentarlo.")
            return
        max_chars = int(self.cfg.get("max_chars", 12000))
        if len(text) > max_chars:
            self.busy = False
            self.ui.show_error(self.root, f"El texto seleccionado es muy largo ({len(text)} caracteres). "
                                          f"El máximo configurado es {max_chars}.")
            return

        chosen = []
        self.menu.popup(f"{APP_NAME}: “{preview(text, 32)}”", self.cfg["actions"], chosen.append)
        # En Windows tk_popup espera hasta que se cierra el menú; el comando
        # elegido llega justo después, así que esperamos un momento.
        self.root.after(150, lambda: self._after_menu(chosen, text, previous, hwnd))

    def _after_menu(self, chosen, text, previous, hwnd) -> None:
        if not chosen:
            self.busy = False
            return
        action = chosen[0]
        if self.cfg.get("review_before_replace", True) or action["mode"] == "window":
            self.busy = False
            self._open_review(action, text, previous, hwnd)
            return
        self.indicator.show(f"⏳ {action['label']}…")
        threading.Thread(target=self._run_action, args=(action, text, previous, hwnd), daemon=True).start()

    def _open_review(self, action, text, previous, hwnd) -> None:
        """Ventana donde aparece la respuesta mientras se escribe; luego se edita y se Reemplaza."""
        state = {"cancel": threading.Event()}

        def start(temperature: float | None = None) -> None:
            state["cancel"] = threading.Event()
            threading.Thread(target=self._stream_action,
                             args=(action, text, window, state["cancel"], temperature), daemon=True).start()

        window = self.ui.ResultWindow(
            self.root, action["label"], text,
            on_replace=lambda t: self._start_paste(t, previous, hwnd),
            on_copy=lambda t: self.winapi.set_clipboard(to_windows_newlines(t)),
            on_regenerate=lambda: start(temperature=0.7),
            on_close=lambda: state["cancel"].set(),
        )
        start()

    def _stream_action(self, action, text, window, cancel, temperature=None) -> None:
        call = self.call_soon
        try:
            client = self.make_client(on_loading=lambda: call(
                window.set_status, "⏳ Cargando el modelo de IA en memoria… (solo tarda la primera vez)"))
            if temperature is not None:
                client.temperature = temperature
            where = self.engine.short_label() if self._uses_local_engine() else ""
            call(window.set_status, f"✍ Escribiendo{' con ' + where if where else ''}…")
            messages = [{"role": "system", "content": system_prompt(action)},
                        {"role": "user", "content": build_user_message(text)}]
            result = client.stream_chat(
                messages, on_token=lambda t: call(window.append, t), cancel=cancel,
                on_thinking=lambda: call(window.set_status, "🧠 El modelo está pensando antes de responder…"))
            self.engine.touch()
        except NeedModel:
            call(window.close)
            call(self.open_settings, True)
            return
        except (LLMError, EngineError) as e:
            call(window.fail, str(e))
            return
        except Exception as e:  # noqa: BLE001
            log.exception("Error inesperado")
            call(window.fail, f"Error inesperado: {e}")
            return
        if result.cancelled:
            return
        final = clean_output(result.text, text)
        stats = result.stats.summary()
        if where:
            stats += f" · {where}"
        if action["mode"] == "replace" and same_text(final, text):
            stats = "No se encontraron cambios · " + stats
        log.info("Acción %s: %s", action["id"], stats)
        call(window.finish, final, stats)

    def _run_action(self, action, text, previous, hwnd) -> None:
        started = time.monotonic()
        try:
            client = self.make_client(
                on_loading=lambda: self.call_soon(self.indicator.show, "⏳ Cargando el modelo de IA…"))
            self.call_soon(self.indicator.show, f"⏳ {action['label']}…")
            raw = client.chat(system_prompt(action), build_user_message(text))
            self.engine.touch()
            result = clean_output(raw, text)
        except NeedModel:
            self.call_soon(self._action_needs_model)
            return
        except (LLMError, EngineError) as e:
            self.call_soon(self._action_failed, str(e))
            return
        except Exception as e:  # noqa: BLE001
            log.exception("Error inesperado")
            self.call_soon(self._action_failed, f"Error inesperado: {e}")
            return
        log.info("Acción %s completada en %.1fs", action["id"], time.monotonic() - started)
        self.call_soon(self._action_done, action, text, result, previous, hwnd)

    def _action_needs_model(self) -> None:
        self.indicator.hide()
        self.busy = False
        self.open_settings(welcome=True)

    def _action_failed(self, message: str) -> None:
        self.indicator.hide()
        self.busy = False
        self.ui.show_error(self.root, message)

    def _action_done(self, action, text, result, previous, hwnd) -> None:
        self.indicator.hide()
        if action["mode"] == "window":
            self.busy = False
            self.ui.ResultWindow(
                self.root, action["label"], result,
                on_paste=lambda t: self._start_paste(t, previous, hwnd),
                on_copy=lambda t: self.winapi.set_clipboard(to_windows_newlines(t)),
            )
            return
        if same_text(result, text):
            self.busy = False
            self.tray.notify("✔ No se encontraron cambios que hacer.")
            return
        self._start_paste(result, previous, hwnd)

    def _start_paste(self, result, previous, hwnd) -> None:
        self.busy = True
        threading.Thread(target=self._paste, args=(result, previous, hwnd), daemon=True).start()

    def _paste(self, result, previous, hwnd) -> None:
        try:
            self.winapi.paste_text(to_windows_newlines(result), hwnd)
            if self.cfg.get("restore_clipboard") and previous is not None:
                time.sleep(0.6)  # da tiempo a que la aplicación lea el portapapeles
                self.winapi.set_clipboard(previous)
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo pegar")
            self.call_soon(self.ui.show_error, self.root, f"No se pudo pegar el resultado: {e}")
        finally:
            self.busy = False

    # --------------------------------------------------- ajustes y modelos
    def open_settings(self, welcome: bool = False) -> None:
        from corrector_ia.settings_ui import SettingsWindow

        if self.settings_window is not None:
            try:
                self.settings_window.win.deiconify()
                self.settings_window.win.lift()
                self.settings_window.win.focus_force()
                return
            except tk.TclError:
                self.settings_window = None
        self.settings_window = SettingsWindow(self, welcome=welcome)

    def open_chat(self) -> None:
        from corrector_ia.chat_ui import ChatWindow

        if self.chat_window is not None:
            try:
                self.chat_window.win.deiconify()
                self.chat_window.win.lift()
                self.chat_window.win.focus_force()
                return
            except tk.TclError:
                self.chat_window = None
        self.chat_window = ChatWindow(self)

    def apply_settings(self, changes: dict) -> None:
        try:
            update_config_file(changes)
        except OSError as e:
            self.ui.show_error(self.root, f"No se pudo guardar la configuración: {e}")
            return
        self.reload_config(quiet=True)

    def use_model(self, model: str) -> None:
        self.apply_settings({"provider": "local", "model": model})
        self.tray.notify(f"Modelo en uso: {models.display_name(model)}")

    def delete_model(self, info: models.ModelInfo) -> None:
        if not self.ui.ask_yes_no(self.root, f"¿Borrar el modelo {info.name.split(' — ')[0]} "
                                             f"y liberar {info.size_gb:.1f} GB?"):
            return
        if self.cfg["model"] == info.id:
            self.engine.stop()
        models.delete(info)

    def start_download(self, info: models.ModelInfo) -> None:
        if self.download:
            return
        target_dir = models.models_dir()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            free_gb = shutil.disk_usage(target_dir).free / 1024 ** 3
        except OSError as e:
            self.ui.show_error(self.root, f"No se pudo preparar la carpeta de modelos: {e}")
            return
        if free_gb < info.size_gb + 0.5:
            self.ui.show_error(self.root, f"No hay espacio suficiente en el disco: hacen falta "
                                          f"{info.size_gb + 0.5:.1f} GB y quedan {free_gb:.1f} GB.")
            return
        state = {"info": info, "progress": (0, int(info.size_gb * 1024 ** 3)), "cancel": threading.Event()}
        self.download = state

        def progress(done: int, total: int) -> None:
            state["progress"] = (done, total)

        def run() -> None:
            try:
                models.download(info, progress=progress, cancel=state["cancel"])
                error = None
            except models.DownloadCancelled:
                error = "cancelled"
            except models.DownloadError as e:
                error = str(e)
            except Exception as e:  # noqa: BLE001
                log.exception("Error descargando el modelo")
                error = f"Error inesperado al descargar: {e}"
            self.call_soon(self._download_finished, info, error)

        threading.Thread(target=run, daemon=True).start()

    def cancel_download(self) -> None:
        if self.download:
            self.download["cancel"].set()

    def _download_finished(self, info: models.ModelInfo, error: str | None) -> None:
        self.download = None
        if error == "cancelled":
            self.tray.notify("Descarga cancelada. Si vuelves a pulsar Descargar, continúa donde se quedó.")
            return
        if error:
            self.ui.show_error(self.root, error)
            return
        if not (self._uses_local_engine() and self._has_local_model()):
            self.use_model(info.id)
        self.tray.notify(f"Modelo {info.name.split(' — ')[0]} descargado. Selecciona un texto y usa "
                         "Ctrl + clic derecho.")

    # ------------------------------------------------- comandos de la bandeja
    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if self.hooks:
            self.hooks.enabled = not self.paused
        self.tray.refresh()
        self.tray.notify("En pausa." if self.paused else "Activo de nuevo.")

    def open_config(self) -> None:
        path = config_path()
        if not path.exists():
            load_config()
        subprocess.Popen(["notepad.exe", str(path)])

    def reload_config(self, quiet: bool = False) -> None:
        try:
            self.cfg = load_config()
        except ConfigError as e:
            self.ui.show_error(self.root, str(e))
            return
        self._start_hooks()
        self.tray.refresh()
        if not quiet:
            self.tray.notify("Configuración recargada.")
        self._prepare_backend_async(verbose=False)

    def test_connection(self) -> None:
        self._prepare_backend_async(verbose=True)

    def quit(self) -> None:
        self.cancel_download()
        if self.hooks:
            self.hooks.stop()
        self.engine.stop()
        self.tray.stop()
        self.root.quit()

    # ------------------------------------------- preparación de la IA
    def _prepare_backend_async(self, verbose: bool) -> None:
        if self._uses_local_engine():
            if not self._has_local_model():
                if verbose:
                    self.open_settings(welcome=True)
                return
            threading.Thread(target=self._preload_engine, args=(verbose,), daemon=True).start()
        else:
            threading.Thread(target=self._check_external_backend, args=(verbose,), daemon=True).start()

    def _preload_engine(self, verbose: bool) -> None:
        try:
            self.make_client()
        except NeedModel:
            return
        except EngineError as e:
            self.call_soon(self.ui.show_error, self.root, str(e))
            return
        if verbose:
            where = "la tarjeta gráfica" if self.engine.uses_gpu() else "el procesador"
            self.call_soon(self.ui.show_info, self.root,
                           f"Todo listo.\nModelo: {models.display_name(self.cfg['model'])}\n"
                           f"El motor de IA está usando {where}.")

    def _check_external_backend(self, verbose: bool) -> None:
        client = LLMClient(self.cfg)
        try:
            has_model = client.has_model()
        except LLMError as e:
            self.call_soon(self._backend_unreachable, str(e))
            return
        if not has_model:
            self.call_soon(self._offer_pull, client)
            return
        try:
            client.warm_up()
        except LLMError as e:
            log.warning("No se pudo precargar el modelo: %s", e)
        if verbose:
            self.call_soon(self.ui.show_info, self.root,
                           f"Conexión correcta.\nModelo '{client.model}' listo en {client.base_url}.")

    def _backend_unreachable(self, message: str) -> None:
        if self.cfg["provider"] == "ollama" and "ollama.com" in message:
            if self.ui.ask_yes_no(self.root, message + "\n\n¿Abrir la página de descarga de Ollama?"):
                webbrowser.open("https://ollama.com/download")
        else:
            self.ui.show_error(self.root, message)

    def _offer_pull(self, client: LLMClient) -> None:
        if client.provider != "ollama":
            self.ui.show_error(self.root, f"El servidor no tiene el modelo '{client.model}'.")
            return
        if not self.ui.ask_yes_no(
            self.root,
            f"El modelo '{client.model}' aún no está descargado en Ollama.\n\n"
            "¿Descargarlo ahora? (puede ocupar varios GB y tardar unos minutos)",
        ):
            return
        threading.Thread(target=self._ollama_pull, args=(client,), daemon=True).start()

    def _ollama_pull(self, client: LLMClient) -> None:
        last = [0.0]

        def progress(msg: str) -> None:
            now = time.monotonic()
            if now - last[0] > 0.5:
                last[0] = now
                self.call_soon(self.indicator.show, msg)

        try:
            client.pull_model(progress)
        except LLMError as e:
            self.call_soon(self.indicator.hide)
            self.call_soon(self.ui.show_error, self.root, str(e))
            return
        self.call_soon(self.indicator.hide)
        self.call_soon(self.tray.notify, f"Modelo {client.model} listo.")

    def _idle_check(self) -> None:
        minutes = float(self.cfg.get("idle_unload_minutes", 30))
        threading.Thread(target=self.engine.stop_if_idle, args=(minutes,), daemon=True).start()
        self.root.after(60_000, self._idle_check)

    # ----------------------------------------------------------- arranque
    def run(self) -> None:
        self.tray.start()
        self._start_hooks()
        self.root.after(40, self._poll)
        self.root.after(60_000, self._idle_check)
        for message in self._pending_errors:
            self.root.after(500, lambda m=message: self.ui.show_error(self.root, m))

        if self._uses_local_engine() and not self._has_local_model():
            self.root.after(300, lambda: self.open_settings(welcome=True))
        else:
            self._prepare_backend_async(verbose=False)
            self.root.after(1500, lambda: self.tray.notify(
                "Listo. Selecciona un texto y usa Ctrl + clic derecho."))
        self.root.mainloop()


def _setup_logging() -> None:
    log_dir = config_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "corrector-ia.log", maxBytes=512_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    sys.excepthook = lambda *exc: log.critical("Error no controlado", exc_info=exc)


def selftest() -> int:
    """Comprobación rápida usada por la compilación: que todo se importe y el motor esté incluido."""
    from corrector_ia import autostart, chat_ui, hooks, settings_ui, tray, ui, winapi, winjob  # noqa: F401
    from corrector_ia.engine import default_engine_dir

    root = tk.Tk()
    root.withdraw()
    root.destroy()
    winapi.total_ram_gb()
    engine = LocalEngine()
    if not engine.available_builds(gpu=False):
        print(f"Motor no encontrado en {default_engine_dir()}")
        return 2
    return 0


def main() -> None:
    if os.name != "nt":
        print(f"{APP_NAME} solo funciona en Windows.")
        sys.exit(1)
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    _setup_logging()
    log.info("Iniciando %s %s", APP_NAME, __version__)

    from corrector_ia import winapi

    if not winapi.acquire_single_instance(f"{APP_ID}_SingleInstance_Mutex"):
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(APP_NAME, f"{APP_NAME} ya está abierto (mira el icono junto al reloj).")
        return
    App().run()
