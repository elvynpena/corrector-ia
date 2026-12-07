"""Chat de prueba: hablar con los modelos descargados y ver su velocidad real."""

from __future__ import annotations

import platform
import threading
import time
import tkinter as tk
from tkinter import ttk

from corrector_ia import APP_NAME, __version__, models
from corrector_ia.engine import EngineError
from corrector_ia.llm import LLMError

EXTERNAL = "__external__"
SYSTEM_PROMPT = "Eres un asistente útil y claro. Responde siempre en el mismo idioma que el usuario."
MAX_HISTORY = 20  # mensajes que se envían al modelo (para no pasarse de su memoria)


class ChatWindow:
    def __init__(self, app):
        self.app = app
        self.messages: list[dict] = []
        self.generating = False
        self.cancel: threading.Event | None = None
        self._current_reply: list[str] = []
        self._warned_problem: str | None = None

        self.win = tk.Toplevel(app.root)
        self.win.title(f"{APP_NAME} — Chat de prueba")
        self.win.geometry("860x680")
        self.win.minsize(560, 420)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        outer = ttk.Frame(self.win, padding=10)
        outer.pack(fill="both", expand=True)

        # --------------------------------------------------- barra superior
        top = ttk.Frame(outer)
        top.pack(fill="x")
        ttk.Label(top, text="Modelo:").pack(side="left")
        self.model_box = ttk.Combobox(top, state="readonly", width=34)
        self.model_box.pack(side="left", padx=(4, 10))
        self.model_box.bind("<<ComboboxSelected>>", lambda _e: self._on_model_change())
        self.gpu = tk.BooleanVar(value=bool(app.cfg.get("gpu", True)))
        ttk.Checkbutton(top, text="Tarjeta gráfica", variable=self.gpu,
                        command=self._on_gpu_toggle).pack(side="left")
        ttk.Button(top, text="Nueva conversación", command=self.clear).pack(side="right")
        self.use_btn = ttk.Button(top, text="Usar en el menú", command=self._use_for_menu)
        self.use_btn.pack(side="right", padx=6)

        status = ttk.Frame(outer)
        status.pack(fill="x", pady=(6, 4))
        ttk.Button(status, text="Copiar diagnóstico", command=self._copy_diagnostics).pack(side="right")
        self.engine_label = ttk.Label(status, foreground="#6b7280", wraplength=640, justify="left")
        self.engine_label.pack(side="left", anchor="w")

        # Lo de abajo se coloca primero para que nunca quede fuera de la ventana.
        ttk.Label(
            outer, foreground="#6b7280", font=("Segoe UI", 9), wraplength=820, justify="left",
            text=("Enter = enviar · Shift+Enter = nueva línea.   Referencia: más de 20 tokens/s se siente rápido; "
                  "menos de 8 tokens/s se siente lento. (1 token ≈ ¾ de palabra)"),
        ).pack(side="bottom", anchor="w", pady=(6, 0))
        bottom = ttk.Frame(outer)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        self.send_btn = ttk.Button(bottom, text="Enviar", width=10, command=self.send)
        self.send_btn.pack(side="right", padx=(8, 0), fill="y")
        self.input = tk.Text(bottom, height=3, width=1, wrap="word", font=("Segoe UI", 11), padx=8, pady=6)
        self.input.pack(side="left", fill="x", expand=True)
        self.input.bind("<Return>", self._on_enter)

        # -------------------------------------------------- conversación
        conv = ttk.Frame(outer)
        conv.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(conv)
        scroll.pack(side="right", fill="y")
        self.log = tk.Text(conv, wrap="word", font=("Segoe UI", 11), padx=10, pady=10, height=10, width=1,
                           yscrollcommand=scroll.set, state="disabled", cursor="arrow")
        self.log.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.log.yview)
        self.log.tag_configure("who_user", foreground="#1d4ed8", font=("Segoe UI", 10, "bold"), spacing1=10)
        self.log.tag_configure("who_ai", foreground="#15803d", font=("Segoe UI", 10, "bold"), spacing1=10)
        self.log.tag_configure("stats", foreground="#6b7280", font=("Segoe UI", 9), spacing3=6)
        self.log.tag_configure("note", foreground="#6b7280", font=("Segoe UI", 9, "italic"), spacing1=8)
        self.log.tag_configure("error", foreground="#b91c1c")
        self.log.tag_configure("warn", foreground="#b45309")

        self._fill_models()
        self._note("Escribe algo para probar el modelo. Cada respuesta muestra su velocidad.")
        self._refresh_engine_label()
        self.win.lift()
        self.win.focus_force()
        self.input.focus_set()
        self._on_model_change(announce=False)

    # ------------------------------------------------------------ modelos
    def _fill_models(self) -> None:
        cfg = self.app.cfg
        self.options: list[tuple[str, str]] = []
        for info in models.CATALOG:
            if models.is_downloaded(info):
                self.options.append((info.name.split(" — ")[0], info.id))
        if cfg["provider"] == "local" and models.get_info(cfg["model"]) is None \
                and models.resolve_model_file(cfg["model"]):
            self.options.append((f"Archivo: {models.display_name(cfg['model'])}", cfg["model"]))
        if cfg["provider"] != "local":
            self.options.append((f"{cfg['model']} ({cfg['provider']})", EXTERNAL))

        self.model_box["values"] = [label for label, _ in self.options]
        if not self.options:
            self.model_box.set("(no hay modelos descargados)")
            self.send_btn.config(state="disabled")
            self.use_btn.config(state="disabled")
            self._note("Todavía no hay ningún modelo descargado. Descarga uno en Ajustes y vuelve a abrir el chat.")
            return
        current = cfg["model"] if cfg["provider"] == "local" else EXTERNAL
        values = [v for _, v in self.options]
        self.model_box.current(values.index(current) if current in values else 0)

    def _selected(self) -> tuple[str, str] | None:
        idx = self.model_box.current()
        return self.options[idx] if 0 <= idx < len(self.options) else None

    def _on_model_change(self, announce: bool = True) -> None:
        sel = self._selected()
        if not sel:
            return
        label, value = sel
        is_menu_model = (value == EXTERNAL) or (self.app.cfg["provider"] == "local" and self.app.cfg["model"] == value)
        self.use_btn.config(state="disabled" if is_menu_model else "normal")
        if announce:
            self._note(f"— Ahora hablas con {label} ({'tarjeta gráfica' if self.gpu.get() else 'procesador'}) —")
        if value != EXTERNAL:
            threading.Thread(target=self._preload, args=(value, self.gpu.get()), daemon=True).start()

    def _on_gpu_toggle(self) -> None:
        if self.gpu.get():
            # Volver a intentar la tarjeta aunque haya fallado antes.
            self.app.engine.reset_gpu_failures()
            self._warned_problem = None
        self._on_model_change()

    def _check_gpu(self, gpu: bool) -> None:
        """Si se pidió la tarjeta gráfica y no se está usando bien, decirlo claramente."""
        problem = self.app.engine.gpu_problem if gpu else None
        if problem and problem != self._warned_problem and self.app.engine.uses_gpu():
            # Va en la tarjeta, pero no del todo: no es un error, solo una explicación.
            self._write(f"ℹ Usando la tarjeta gráfica, pero {problem}.\n"
                        "Para más velocidad usa un modelo marcado con ⚡ en Ajustes.\n", "warn")
        elif problem and problem != self._warned_problem:
            self._error(f"⚠ No se está usando bien la tarjeta gráfica: {problem}.\n"
                        "Por eso puede ir igual de lento con la casilla marcada o sin marcar. "
                        "Pulsa «Copiar diagnóstico» y envíaselo a quien te ayuda con el programa.")
        self._warned_problem = problem

    def _copy_diagnostics(self) -> None:
        def work():
            try:
                ram = self.app.winapi.total_ram_gb()
            except Exception:  # noqa: BLE001
                ram = 0
            head = [f"Corrector IA {__version__} · {platform.platform()} · RAM {ram:.1f} GB",
                    f"Tarjeta gráfica marcada: {'sí' if self.gpu.get() else 'no'} · "
                    f"Tarjeta elegida en Ajustes: {self.app.cfg.get('gpu_device') or 'automática'}"]
            try:
                body = self.app.engine.diagnostics()
            except Exception as e:  # noqa: BLE001
                body = f"(no se pudo leer el estado del motor: {e})"
            self.app.call_soon(self._put_clipboard, "\n".join(head) + "\n" + body)
        threading.Thread(target=work, daemon=True).start()

    def _put_clipboard(self, text: str) -> None:
        if not self.win.winfo_exists():
            return
        self.win.clipboard_clear()
        self.win.clipboard_append(text)
        self._note("Diagnóstico copiado. Pégalo (Ctrl+V) en el mensaje para quien te ayuda.")

    def _preload(self, value: str, gpu: bool) -> None:
        self.app.call_soon(self._set_engine_label, "⏳ Cargando el modelo en memoria…")
        started = time.monotonic()
        try:
            self.app.make_client(model=value, gpu=gpu)
        except EngineError as e:
            self.app.call_soon(self._error, str(e))
        except Exception as e:  # noqa: BLE001
            self.app.call_soon(self._error, f"No se pudo cargar el modelo: {e}")
        else:
            took = time.monotonic() - started
            if took > 1:
                self.app.call_soon(self._note, f"Modelo cargado en {took:.1f} s.".replace(".", ",", 1))
            self.app.call_soon(self._check_gpu, gpu)
        self.app.call_soon(self._refresh_engine_label)

    def _use_for_menu(self) -> None:
        sel = self._selected()
        if sel and sel[1] != EXTERNAL:
            self.app.use_model(sel[1])
            self.use_btn.config(state="disabled")
            self._note(f"{sel[0]} es ahora el modelo del menú del clic derecho.")

    # ---------------------------------------------------------- chatear
    def _on_enter(self, event):
        if event.state & 0x0001:  # Shift: nueva línea
            return None
        self.send()
        return "break"

    def send(self) -> None:
        if self.generating:
            self.stop()
            return
        sel = self._selected()
        text = self.input.get("1.0", "end-1c").strip()
        if not sel or not text:
            return
        self.input.delete("1.0", "end")
        self.messages.append({"role": "user", "content": text})
        self._write("\nTú\n", "who_user")
        self._write(text + "\n")
        self._write("\nIA\n", "who_ai")

        self.generating = True
        self.cancel = threading.Event()
        self._current_reply = []
        self.send_btn.config(text="Detener")
        history = [{"role": "system", "content": SYSTEM_PROMPT}] + self.messages[-MAX_HISTORY:]
        threading.Thread(target=self._generate, args=(sel[1], self.gpu.get(), history, self.cancel),
                         daemon=True).start()

    def _generate(self, value: str, gpu: bool, history: list[dict], cancel: threading.Event) -> None:
        call = self.app.call_soon
        try:
            client = self.app.make_client(
                model=None if value == EXTERNAL else value, gpu=gpu,
                on_loading=lambda: call(self._set_engine_label, "⏳ Cargando el modelo en memoria…"))
            call(self._refresh_engine_label)
            if value != EXTERNAL:
                call(self._check_gpu, gpu)
            result = client.stream_chat(
                history, on_token=lambda t: call(self._append_token, t), cancel=cancel,
                on_thinking=lambda: call(self._set_engine_label, "🧠 El modelo está pensando antes de responder…"))
            self.app.engine.touch()
        except (LLMError, EngineError) as e:
            call(self._finish, None, None, str(e))
            return
        except Exception as e:  # noqa: BLE001
            call(self._finish, None, None, f"Error inesperado: {e}")
            return
        where = self.app.engine.short_label() if value != EXTERNAL else ""
        stats = result.stats.summary() + (f" · {where}" if where else "")
        if result.cancelled:
            stats = "(detenido) " + stats
        call(self._finish, result.text, stats, None)

    def _append_token(self, piece: str) -> None:
        self._current_reply.append(piece)
        self._write(piece)

    def _finish(self, text: str | None, stats: str | None, error: str | None) -> None:
        self.generating = False
        self.send_btn.config(text="Enviar")
        if error:
            self._write(f"{error}\n", "error")
            if self.messages and self.messages[-1]["role"] == "user":
                self.messages.pop()
        else:
            self.messages.append({"role": "assistant", "content": text or "".join(self._current_reply)})
            self._write("\n")
            self._write(f"⏱ {stats}\n", "stats")
        self._refresh_engine_label()

    def stop(self) -> None:
        if self.cancel:
            self.cancel.set()

    def clear(self) -> None:
        self.stop()
        self.messages = []
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")
        self._note("Nueva conversación.")

    # ---------------------------------------------------------- utilidades
    def _write(self, text: str, tag: str | None = None) -> None:
        if not self.win.winfo_exists():
            return
        self.log.config(state="normal")
        self.log.insert("end", text, tag or ())
        self.log.config(state="disabled")
        self.log.see("end")

    def _note(self, text: str) -> None:
        self._write(f"{text}\n", "note")

    def _error(self, text: str) -> None:
        self._write(f"{text}\n", "error")

    def _set_engine_label(self, text: str) -> None:
        if self.win.winfo_exists():
            self.engine_label.config(text=text)

    def _refresh_engine_label(self) -> None:
        sel = self._selected()
        if sel and sel[1] == EXTERNAL:
            self._set_engine_label(f"Servidor externo: {self.app.cfg['provider']}")
        else:
            self._set_engine_label(self.app.engine.describe())

    def close(self) -> None:
        self.stop()
        self.app.chat_window = None
        self.win.destroy()
