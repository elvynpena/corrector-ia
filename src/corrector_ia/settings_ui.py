"""Ventana de Ajustes: elegir y descargar el modelo de IA y cambiar cómo se abre el menú."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, ttk

from corrector_ia import APP_NAME, autostart, models

MODIFIERS = {
    "Ctrl + clic derecho": "ctrl",
    "Shift + clic derecho": "shift",
    "Desactivado": "off",
}
HOTKEYS = {
    "Ctrl + Shift + Espacio": "<ctrl>+<shift>+<space>",
    "Ctrl + Alt + Espacio": "<ctrl>+<alt>+<space>",
    "Desactivado": "",
}


def _label_for(mapping: dict, value: str) -> str:
    for label, v in mapping.items():
        if v == value:
            return label
    return value


def _fmt_gb(n_bytes: int) -> str:
    return f"{n_bytes / 1024 ** 3:.1f} GB"


class SettingsWindow:
    def __init__(self, app, welcome: bool = False):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title(f"{APP_NAME} — Ajustes")
        height = min(780, self.win.winfo_screenheight() - 80)
        self.win.geometry(f"780x{height}")
        self.win.minsize(640, 560)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        try:
            self.ram_gb = app.winapi.total_ram_gb()
        except Exception:  # noqa: BLE001
            self.ram_gb = 0.0

        outer = ttk.Frame(self.win, padding=14)
        outer.pack(fill="both", expand=True)

        # Botones: se colocan primero para que nunca queden fuera de la ventana.
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", side="bottom", pady=(12, 0))
        ttk.Button(buttons, text="Configuración avanzada…", command=app.open_config).pack(side="left")
        ttk.Button(buttons, text="💬 Chat de prueba…", command=app.open_chat).pack(side="left", padx=6)
        ttk.Button(buttons, text="Cerrar", command=self.close).pack(side="right")
        ttk.Button(buttons, text="Guardar", command=self._save).pack(side="right", padx=6)

        if welcome:
            banner = tk.Label(
                outer, justify="left", anchor="w", bg="#dbeafe", fg="#1e3a8a", padx=12, pady=10,
                font=("Segoe UI", 10),
                text=("¡Bienvenido a Corrector IA!\n"
                      "Para empezar, descarga un modelo de IA (solo se hace una vez). "
                      "Si no sabes cuál, usa el Recomendado."),
            )
            banner.pack(fill="x", pady=(0, 12))

        # ---------------------------------------------------- Modelos
        box = ttk.LabelFrame(outer, text=" Modelo de IA ", padding=10)
        box.pack(fill="both", expand=True)
        # Lista desplazable: hay más modelos de los que caben a la vez.
        list_frame = ttk.Frame(box)
        list_frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(list_frame, height=250, highlightthickness=0, borderwidth=0)
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.rows_frame = ttk.Frame(self.canvas)
        self._rows_window = self.canvas.create_window((0, 0), window=self.rows_frame, anchor="nw")
        self.rows_frame.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._rows_window, width=e.width))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))
        self.vram_gb = 0.0

        self.progress_frame = ttk.Frame(box)
        self.progress = ttk.Progressbar(self.progress_frame, mode="determinate", maximum=1000)
        self.progress.pack(side="left", fill="x", expand=True)
        self.progress_label = ttk.Label(self.progress_frame, width=34)
        self.progress_label.pack(side="left", padx=8)
        ttk.Button(self.progress_frame, text="Cancelar", command=app.cancel_download).pack(side="left")

        bottom = self.models_bottom = ttk.Frame(box)
        bottom.pack(fill="x", pady=(8, 0))
        ttk.Button(bottom, text="Usar un archivo .gguf propio…", command=self._pick_file).pack(side="left")
        self.storage_label = ttk.Label(box, foreground="#6b7280", font=("Segoe UI", 8))
        self.storage_label.pack(anchor="w", pady=(4, 0))

        # ---------------------------------------------- Cómo se abre
        cfg = app.cfg
        box2 = ttk.LabelFrame(outer, text=" Cómo abrir el menú ", padding=10)
        box2.pack(fill="x", pady=(12, 0))
        ttk.Label(box2, text="Con el ratón:").grid(row=0, column=0, sticky="w")
        self.modifier = ttk.Combobox(box2, state="readonly", width=28, values=list(MODIFIERS))
        self.modifier.set(_label_for(MODIFIERS, cfg["mouse_modifier"]))
        self.modifier.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(box2, text="Con el teclado:").grid(row=1, column=0, sticky="w")
        hotkey_values = list(HOTKEYS)
        if cfg["hotkey"] not in HOTKEYS.values():
            hotkey_values.append(cfg["hotkey"])
        self.hotkey = ttk.Combobox(box2, state="readonly", width=28, values=hotkey_values)
        self.hotkey.set(_label_for(HOTKEYS, cfg["hotkey"]))
        self.hotkey.grid(row=1, column=1, sticky="w", padx=8, pady=3)

        # ------------------------------------------------- Opciones
        box3 = ttk.LabelFrame(outer, text=" Opciones ", padding=10)
        box3.pack(fill="x", pady=(12, 0))
        self.gpu = tk.BooleanVar(value=bool(cfg.get("gpu", True)))
        ttk.Checkbutton(box3, variable=self.gpu,
                        text="Usar la tarjeta gráfica si hay una (mucho más rápido)").pack(anchor="w")
        gpu_row = ttk.Frame(box3)
        gpu_row.pack(anchor="w", fill="x", pady=(4, 2), padx=(22, 0))
        ttk.Label(gpu_row, text="Tarjeta a usar:").pack(side="left")
        self.gpu_device = ttk.Combobox(gpu_row, state="readonly", width=46, values=["Buscando tarjetas…"])
        self.gpu_device.current(0)
        self.gpu_device.pack(side="left", padx=8)
        self._gpu_choices: list[tuple[str, str]] = []
        threading.Thread(target=self._detect_gpus, daemon=True).start()
        self.autostart = tk.BooleanVar(value=self._autostart_enabled())
        ttk.Checkbutton(box3, variable=self.autostart, text="Iniciar Corrector IA al encender Windows").pack(anchor="w")
        self.engine_label = ttk.Label(box3, foreground="#6b7280", wraplength=700, justify="left")
        self.engine_label.pack(anchor="w", pady=(6, 0))


        self._rows_state = None
        self._refresh()
        self.win.lift()
        self.win.focus_force()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _autostart_enabled() -> bool:
        try:
            return autostart.is_enabled()
        except OSError:
            return False

    def _on_wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")

    def _download(self, info: models.ModelInfo, fit: str) -> None:
        if fit == "no" and not self.app.ui.ask_yes_no(
            self.app.root,
            f"{info.name.split(' — ')[0]} NO cabe en tu equipo.\n\n"
            f"Necesita unos {info.need_gb:.0f} GB de memoria y pesa {info.size_gb:.0f} GB. "
            "Lo más probable es que no arranque o que vaya extremadamente lento.\n\n"
            "¿Descargarlo de todos modos?",
        ):
            return
        self.app.start_download(info)

    def _row_state(self):
        dl = self.app.download
        return (self.app.cfg["model"], self.app.cfg["provider"], self.vram_gb, self.gpu.get(),
                tuple(models.is_downloaded(m) for m in models.CATALOG),
                dl["info"].id if dl else None)

    def _build_rows(self) -> None:
        for child in self.rows_frame.winfo_children():
            child.destroy()
        cfg = self.app.cfg
        downloading = self.app.download["info"].id if self.app.download else None
        for i, info in enumerate(models.CATALOG):
            row = ttk.Frame(self.rows_frame, padding=(0, 5))
            row.grid(row=i, column=0, sticky="ew")
            self.rows_frame.columnconfigure(0, weight=1)
            row.columnconfigure(0, weight=1)

            ttk.Label(row, text=info.name, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
            size = f"{info.size_gb:.1f}".replace(".", ",")
            desc = f"{info.description}  ({size} GB)"
            ttk.Label(row, text=desc, foreground="#4b5563", wraplength=520).grid(row=1, column=0, sticky="w")
            fit = models.fit_level(info, self.ram_gb, self.vram_gb if self.gpu.get() else 0.0)
            available = self.ram_gb * 0.75 + (self.vram_gb if self.gpu.get() else 0.0)
            extra = []
            if self.ram_gb and fit == "no":
                extra.append((f"✖ No cabe en tu equipo: necesita unos {info.need_gb:.0f} GB de memoria y tienes "
                               f"unos {available:.0f} GB disponibles. No se recomienda descargarlo.", "#b91c1c"))
            elif self.ram_gb and fit == "justo":
                extra.append(("⚠ Justo para tu equipo: funcionará, pero puede ir lento.", "#b45309"))
            elif self.ram_gb:
                extra.append(("✓ Cabe bien en tu equipo.", "#15803d"))
            if self.gpu.get() and self.vram_gb and fit != "no":
                vram = f"{self.vram_gb:.0f}"
                if models.fits_in_gpu(info, self.vram_gb):
                    extra.append((f"⚡ Entra entero en tu tarjeta gráfica ({vram} GB): va rápido.", "#15803d"))
                else:
                    extra.append((f"🐢 No entra entero en tu tarjeta gráfica ({vram} GB): una parte va en el "
                                  "procesador y será más lento.", "#b45309"))
            if info.note:
                extra.append((info.note, "#6b7280"))
            for j, (text, color) in enumerate(extra, start=2):
                ttk.Label(row, text=text, foreground=color, wraplength=520).grid(row=j, column=0, sticky="w")

            actions = ttk.Frame(row)
            actions.grid(row=0, column=1, rowspan=2 + len(extra), sticky="e")
            active = cfg["provider"] == "local" and cfg["model"] == info.id
            if downloading == info.id:
                ttk.Label(actions, text="Descargando…").pack(side="right")
            elif not models.is_downloaded(info):
                state = "disabled" if downloading else "normal"
                ttk.Button(actions, text="Descargar", state=state,
                           command=lambda m=info, f=fit: self._download(m, f)).pack(side="right")
            elif active:
                ttk.Label(actions, text="✔ En uso", foreground="#15803d",
                          font=("Segoe UI", 10, "bold")).pack(side="right")
            else:
                ttk.Button(actions, text="Borrar", command=lambda m=info: self.app.delete_model(m)).pack(side="right")
                ttk.Button(actions, text="Usar", command=lambda m=info: self.app.use_model(m.id)).pack(
                    side="right", padx=4)

        custom = cfg["provider"] == "local" and models.get_info(cfg["model"]) is None
        if custom:
            ttk.Label(self.rows_frame, foreground="#15803d",
                      text=f"✔ En uso: archivo propio {models.display_name(cfg['model'])}").grid(
                row=len(models.CATALOG), column=0, sticky="w", pady=(4, 0))
        elif cfg["provider"] != "local":
            ttk.Label(self.rows_frame, foreground="#b45309",
                      text=f"Ahora se usa un servidor externo ({cfg['provider']}). Pulsa 'Usar' en un modelo "
                           "para volver al motor integrado.").grid(
                row=len(models.CATALOG), column=0, sticky="w", pady=(4, 0))

    def _refresh(self) -> None:
        if not self.win.winfo_exists():
            return
        state = self._row_state()
        if state != self._rows_state:
            self._rows_state = state
            self._build_rows()

        dl = self.app.download
        if dl:
            done, total = dl["progress"]
            self.progress_frame.pack(fill="x", pady=(8, 0), before=self.models_bottom)
            if total:
                self.progress["value"] = done * 1000 // total
                self.progress_label["text"] = f"{dl['info'].name.split(' — ')[0]}: {_fmt_gb(done)} de {_fmt_gb(total)}"
            else:
                self.progress_label["text"] = f"Descargando… {_fmt_gb(done)}"
        else:
            self.progress_frame.pack_forget()

        self.storage_label["text"] = f"Los modelos se guardan en {models.models_dir()}"
        engine = self.app.engine
        if engine.is_running():
            self.engine_label["text"] = f"Motor de IA activo. {engine.describe()}."
        else:
            self.engine_label["text"] = "Motor de IA en reposo (se activa al usarlo)."
        self.win.after(400, self._refresh)

    def _detect_gpus(self) -> None:
        try:
            devices = self.app.engine.list_gpus()
        except Exception:  # noqa: BLE001
            devices = []
        self.app.call_soon(self._fill_gpus, devices)

    def _fill_gpus(self, devices) -> None:
        if not self.win.winfo_exists():
            return
        from corrector_ia.engine import pick_device

        best = pick_device(devices)
        auto = f"Automática ({best.name})" if best else "Automática"
        if best and not best.integrated:
            self.vram_gb = best.memory_mib / 1024  # se usa para saber qué modelos caben
        self._gpu_choices = [(auto, "")]
        for d in devices:
            label = d.name + ("  — integrada, más lenta" if d.integrated else "")
            self._gpu_choices.append((label, d.name))
        self.gpu_device["values"] = [label for label, _ in self._gpu_choices]
        current = self.app.cfg.get("gpu_device", "")
        values = [v for _, v in self._gpu_choices]
        self.gpu_device.current(values.index(current) if current in values else 0)
        if not devices:
            self.gpu_device["values"] = ["No se detectaron tarjetas (se usará el procesador)"]
            self.gpu_device.current(0)

    def _pick_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.win, title="Elige un modelo .gguf",
            filetypes=[("Modelos GGUF", "*.gguf"), ("Todos los archivos", "*.*")],
        )
        if path:
            self.app.use_model(path)

    def _save(self) -> None:
        changes = {
            "mouse_modifier": MODIFIERS.get(self.modifier.get(), self.app.cfg["mouse_modifier"]),
            "hotkey": HOTKEYS.get(self.hotkey.get(), self.hotkey.get()),
            "gpu": bool(self.gpu.get()),
        }
        idx = self.gpu_device.current()
        if self._gpu_choices and 0 <= idx < len(self._gpu_choices):
            changes["gpu_device"] = self._gpu_choices[idx][1]
        try:
            if self.autostart.get() != self._autostart_enabled():
                autostart.set_enabled(self.autostart.get())
        except OSError as e:
            self.app.ui.show_error(self.app.root, f"No se pudo cambiar el inicio automático: {e}")
        self.app.apply_settings(changes)
        self.close()

    def close(self) -> None:
        self.app.settings_window = None
        self.win.destroy()
