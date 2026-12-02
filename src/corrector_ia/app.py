"""Programa principal: une los atajos, el menú, la IA local y el portapapeles."""

from __future__ import annotations

import logging
import logging.handlers
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser

from corrector_ia import APP_ID, APP_NAME, __version__
from corrector_ia.config import ConfigError, config_dir, config_path, default_config, load_config, system_prompt
from corrector_ia.llm import LLMClient, LLMError
from corrector_ia.textutil import build_user_message, clean_output, preview, same_text, to_windows_newlines

log = logging.getLogger("corrector_ia")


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
        self.cfg, config_error = self._load_config()
        self.client = LLMClient(self.cfg)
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

    # --------------------------------------------------------------- flujo
    def on_trigger(self) -> None:
        if self.paused or self.busy:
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
        self.indicator.show(f"⏳ {action['label']}…")
        threading.Thread(target=self._run_action, args=(action, text, previous, hwnd), daemon=True).start()

    def _run_action(self, action, text, previous, hwnd) -> None:
        started = time.monotonic()
        try:
            raw = self.client.chat(system_prompt(action), build_user_message(text))
            result = clean_output(raw, text)
        except LLMError as e:
            self.call_soon(self._action_failed, str(e))
            return
        except Exception as e:  # noqa: BLE001
            log.exception("Error inesperado")
            self.call_soon(self._action_failed, f"Error inesperado: {e}")
            return
        log.info("Acción %s completada en %.1fs", action["id"], time.monotonic() - started)
        self.call_soon(self._action_done, action, text, result, previous, hwnd)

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

    def reload_config(self) -> None:
        try:
            self.cfg = load_config()
        except ConfigError as e:
            self.ui.show_error(self.root, str(e))
            return
        self.client = LLMClient(self.cfg)
        self._start_hooks()
        self.tray.refresh()
        self.tray.notify("Configuración recargada.")
        threading.Thread(target=self._check_backend, args=(False,), daemon=True).start()

    def test_connection(self) -> None:
        threading.Thread(target=self._check_backend, args=(True,), daemon=True).start()

    def quit(self) -> None:
        if self.hooks:
            self.hooks.stop()
        self.tray.stop()
        self.root.quit()

    # ------------------------------------------------ comprobación de la IA
    def _check_backend(self, verbose: bool) -> None:
        client = self.client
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
        self.tray.notify(f"Descargando el modelo {client.model}…")
        threading.Thread(target=self._pull, args=(client,), daemon=True).start()

    def _pull(self, client: LLMClient) -> None:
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
        self.call_soon(self.tray.notify, f"Modelo {client.model} listo. Ya puedes usar Ctrl + clic derecho.")
        try:
            client.warm_up()
        except LLMError:
            pass

    # ----------------------------------------------------------- arranque
    def run(self) -> None:
        self.tray.start()
        self._start_hooks()
        self.root.after(40, self._poll)
        for message in self._pending_errors:
            self.root.after(500, lambda m=message: self.ui.show_error(self.root, m))
        threading.Thread(target=self._check_backend, args=(False,), daemon=True).start()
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


def main() -> None:
    if os.name != "nt":
        print(f"{APP_NAME} solo funciona en Windows.")
        sys.exit(1)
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
