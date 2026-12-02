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
    """Muestra el resultado (por ejemplo, un email) para revisarlo antes de usarlo."""

    def __init__(self, root: tk.Tk, title: str, text: str,
                 on_paste: Callable[[str], None], on_copy: Callable[[str], None]):
        self.win = tk.Toplevel(root)
        self.win.title(f"{APP_NAME} — {title}")
        self.win.geometry("680x460")
        self.win.minsize(420, 260)
        self.win.attributes("-topmost", True)

        frame = ttk.Frame(self.win, padding=10)
        frame.pack(fill="both", expand=True)

        hint = ttk.Label(frame, text="Puedes editar el texto antes de usarlo.", font=("Segoe UI", 9))
        hint.pack(anchor="w", pady=(0, 6))

        text_frame = ttk.Frame(frame)
        text_frame.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(text_frame)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(text_frame, wrap="word", font=("Segoe UI", 11), undo=True,
                            yscrollcommand=scroll.set, padx=8, pady=8)
        self.text.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.text.yview)
        self.text.insert("1.0", text)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Cerrar", command=self.win.destroy).pack(side="right")
        ttk.Button(buttons, text="Copiar", command=lambda: self._done(on_copy)).pack(side="right", padx=6)
        ttk.Button(buttons, text="Pegar en lugar de la selección",
                   command=lambda: self._done(on_paste)).pack(side="right")

        self.win.bind("<Escape>", lambda _e: self.win.destroy())
        self.win.update_idletasks()
        self._place_near_pointer(root)
        self.win.lift()
        self.win.focus_force()
        self.text.focus_set()
        self.win.after(300, lambda: self.win.attributes("-topmost", False))

    def _place_near_pointer(self, root: tk.Tk) -> None:
        x, y = root.winfo_pointerxy()
        w, h = self.win.winfo_width(), self.win.winfo_height()
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        x = max(0, min(x - w // 2, sw - w))
        y = max(0, min(y + 20, sh - h - 60))
        self.win.geometry(f"+{x}+{y}")

    def _done(self, callback: Callable[[str], None]) -> None:
        content = self.text.get("1.0", "end-1c")
        self.win.destroy()
        callback(content)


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
