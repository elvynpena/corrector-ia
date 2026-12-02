"""Ventanas pequeñas hechas con tkinter (viene incluido con Python)."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from corrector_ia import APP_NAME

FONT = ("Segoe UI", 10)


class Indicator:
    """Etiqueta flotante junto al cursor ("Corrigiendo…")."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.win: tk.Toplevel | None = None
        self.label: tk.Label | None = None

    def show(self, text: str) -> None:
        if self.win is None:
            self.win = tk.Toplevel(self.root)
            self.win.overrideredirect(True)
            self.win.attributes("-topmost", True)
            self.label = tk.Label(
                self.win, text=text, font=FONT, bg="#1f2937", fg="white", padx=12, pady=6
            )
            self.label.pack()
        else:
            self.label.config(text=text)
        x, y = self.root.winfo_pointerxy()
        self.win.geometry(f"+{x + 18}+{y + 18}")
        self.win.deiconify()
        self.win.lift()

    def hide(self) -> None:
        if self.win is not None:
            self.win.destroy()
            self.win = self.label = None


class ActionMenu:
    """Menú emergente con las acciones, mostrado donde está el ratón."""

    def __init__(self, root: tk.Tk):
        self.root = root
        # Ventana invisible que recibe el foco: sin ella, en Windows el menú
        # no se cierra al hacer clic fuera.
        self.anchor = tk.Toplevel(root)
        self.anchor.overrideredirect(True)
        self.anchor.attributes("-alpha", 0.0)
        self.anchor.withdraw()

    def popup(self, title: str, actions: list[dict], on_choice: Callable[[dict], None]) -> None:
        x, y = self.root.winfo_pointerxy()
        menu = tk.Menu(self.anchor, tearoff=0, font=FONT)
        menu.add_command(label=title, state="disabled")
        menu.add_separator()
        for action in actions:
            menu.add_command(label=action["label"], command=lambda a=action: on_choice(a))
        menu.add_separator()
        menu.add_command(label="Cancelar")

        self.anchor.geometry(f"1x1+{x}+{y}")
        self.anchor.deiconify()
        self.anchor.lift()
        self.anchor.focus_force()
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()
            self.anchor.withdraw()


class ResultWindow:
    """Muestra lo que va escribiendo la IA; se puede editar y luego Reemplazar la selección."""

    def __init__(self, root: tk.Tk, title: str, original: str,
                 on_replace: Callable[[str], None], on_copy: Callable[[str], None],
                 on_regenerate: Callable[[], None] | None = None,
                 on_close: Callable[[], None] | None = None):
        self.root = root
        self.on_close = on_close
        self.on_regenerate = on_regenerate
        self.done = False
        self.closed = False
        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} — {title}")
        self.win.geometry("720x540")
        self.win.minsize(460, 360)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        frame = ttk.Frame(self.win, padding=10)
        frame.pack(fill="both", expand=True)

        # Lo de abajo se coloca primero para que nunca quede fuera de la ventana.
        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        style = ttk.Style(self.win)
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        self.replace_btn = ttk.Button(buttons, text="Reemplazar", style="Accent.TButton",
                                      command=lambda: self._finish(on_replace))
        self.replace_btn.pack(side="right")
        self.copy_btn = ttk.Button(buttons, text="Copiar", command=lambda: self._finish(on_copy))
        self.copy_btn.pack(side="right", padx=6)
        ttk.Button(buttons, text="Cancelar", command=self.close).pack(side="right")
        if on_regenerate:
            self.regen_btn = ttk.Button(buttons, text="↻ Volver a generar", command=self._regenerate)
            self.regen_btn.pack(side="left")
        self.status = ttk.Label(frame, text="⏳ Preparando…", foreground="#6b7280", wraplength=680, justify="left")
        self.status.pack(side="bottom", anchor="w", pady=(6, 0))

        ttk.Label(frame, text="Texto original:", foreground="#6b7280").pack(anchor="w")
        orig = tk.Text(frame, wrap="word", height=4, width=1, font=("Segoe UI", 10), padx=8, pady=6,
                       background="#f3f4f6", relief="flat")
        orig.insert("1.0", original.strip())
        orig.config(state="disabled")
        orig.pack(fill="x", pady=(2, 8))

        ttk.Label(frame, text="Resultado (puedes editarlo antes de reemplazar):").pack(anchor="w")
        text_frame = ttk.Frame(frame)
        text_frame.pack(fill="both", expand=True, pady=(2, 0))
        scroll = ttk.Scrollbar(text_frame)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(text_frame, wrap="word", font=("Segoe UI", 11), undo=True, height=6, width=1,
                            yscrollcommand=scroll.set, padx=8, pady=8)
        self.text.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.text.yview)

        self._set_busy(True)

        self.win.bind("<Escape>", lambda _e: self.close())
        def ctrl_enter(_e):
            if self.done:
                self._finish(on_replace)
            return "break"  # que no inserte un salto de línea
        self.text.bind("<Control-Return>", ctrl_enter)
        self.win.bind("<Control-Return>", ctrl_enter)
        self.win.update_idletasks()
        _place_near_pointer(root, self.win)
        self.win.lift()
        self.win.focus_force()
        self.win.after(400, lambda: self.closed or self.win.attributes("-topmost", False))

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.replace_btn.config(state=state)
        self.copy_btn.config(state=state)
        if self.on_regenerate:
            self.regen_btn.config(state=state)

    # Llamadas desde la aplicación mientras llega la respuesta -------------
    def set_status(self, message: str) -> None:
        if not self.closed:
            self.status.config(text=message)

    def append(self, piece: str) -> None:
        if not self.closed:
            self.text.insert("end", piece)
            self.text.see("end")

    def finish(self, final_text: str, stats: str) -> None:
        if self.closed:
            return
        self.done = True
        self.text.delete("1.0", "end")
        self.text.insert("1.0", final_text)
        self.text.edit_reset()
        self.status.config(text=f"✔ Listo · {stats}    (Ctrl+Enter = Reemplazar)")
        self._set_busy(False)
        self.replace_btn.focus_set()

    def fail(self, message: str) -> None:
        if self.closed:
            return
        self.status.config(text="✖ Error")
        self.text.insert("end", f"\n\n[Error] {message}")
        if self.on_regenerate:
            self.regen_btn.config(state="normal")

    # ------------------------------------------------------------------
    def _regenerate(self) -> None:
        self.done = False
        self.text.delete("1.0", "end")
        self._set_busy(True)
        self.set_status("⏳ Generando de nuevo…")
        self.on_regenerate()

    def _finish(self, callback: Callable[[str], None]) -> None:
        if not self.done:
            return
        content = self.text.get("1.0", "end-1c")
        self.close(cancelled=False)
        callback(content)

    def close(self, cancelled: bool = True) -> None:
        if self.closed:
            return
        self.closed = True
        if cancelled and self.on_close:
            self.on_close()
        self.win.destroy()


def _place_near_pointer(root: tk.Tk, win: tk.Toplevel) -> None:
    x, y = root.winfo_pointerxy()
    w, h = win.winfo_width(), win.winfo_height()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    x = max(0, min(x - w // 2, sw - w))
    y = max(0, min(y + 20, sh - h - 60))
    win.geometry(f"+{x}+{y}")


def _topmost_parent(root: tk.Tk) -> tk.Toplevel:
    parent = tk.Toplevel(root)
    parent.withdraw()
    parent.attributes("-topmost", True)
    return parent


def show_error(root: tk.Tk, message: str) -> None:
    parent = _topmost_parent(root)
    try:
        messagebox.showerror(APP_NAME, message, parent=parent)
    finally:
        parent.destroy()


def show_info(root: tk.Tk, message: str) -> None:
    parent = _topmost_parent(root)
    try:
        messagebox.showinfo(APP_NAME, message, parent=parent)
    finally:
        parent.destroy()


def ask_yes_no(root: tk.Tk, message: str) -> bool:
    parent = _topmost_parent(root)
    try:
        return messagebox.askyesno(APP_NAME, message, parent=parent)
    finally:
        parent.destroy()
