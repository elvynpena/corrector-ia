"""Funciones de Windows: portapapeles, teclas simuladas, foco de ventanas."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import pyperclip

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43
VK_V = 0x56
KEYEVENTF_KEYUP = 0x0002
ERROR_ALREADY_EXISTS = 183

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

_mutex = None


def set_dpi_aware() -> None:
    """Hace que las coordenadas del ratón coincidan con las de la pantalla real."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def acquire_single_instance(name: str) -> bool:
    """Devuelve False si ya hay otra copia del programa abierta."""
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


# Todas las teclas menos los botones del ratón y Ctrl (Ctrl lo usamos nosotros).
_WATCHED_KEYS = [vk for vk in range(0x08, 0xFF) if vk not in (VK_CONTROL, 0xA2, 0xA3)]


def wait_keys_released(timeout: float = 2.0) -> None:
    """Espera a que el usuario suelte las teclas del atajo (Shift, Espacio, Alt...).

    Si no, se mezclarían con el Ctrl+C / Ctrl+V que enviamos (por ejemplo,
    Ctrl+Shift+C abre las herramientas de desarrollo en el navegador).
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and any(is_key_down(k) for k in _WATCHED_KEYS):
        time.sleep(0.02)


def _ctrl_combo(vk: int) -> None:
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.01)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def get_foreground_window():
    return user32.GetForegroundWindow()


def get_clipboard() -> str | None:
    try:
        return pyperclip.paste()
    except pyperclip.PyperclipException:
        return None


def set_clipboard(text: str) -> None:
    for _ in range(5):  # otra aplicación puede tener el portapapeles abierto un instante
        try:
            pyperclip.copy(text)
            return
        except pyperclip.PyperclipException:
            time.sleep(0.05)
    pyperclip.copy(text)


def copy_selection(timeout: float = 1.0) -> tuple[str | None, str | None]:
    """Copia el texto seleccionado en la ventana activa.

    Devuelve (texto_seleccionado, contenido_anterior_del_portapapeles).
    texto_seleccionado es None si no había nada seleccionado.
    """
    wait_keys_released()
    previous = get_clipboard()
    seq = user32.GetClipboardSequenceNumber()
    _ctrl_combo(VK_C)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if user32.GetClipboardSequenceNumber() != seq:
            time.sleep(0.05)  # deja que la aplicación termine de escribir
            return get_clipboard(), previous
        time.sleep(0.02)
    return None, previous


def focus_window(hwnd) -> None:
    """Devuelve el foco a la ventana donde estaba el texto."""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    if user32.GetForegroundWindow() == hwnd:
        return
    current = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    attached = []
    for thread in {fg_thread, target_thread}:
        if thread and thread != current and user32.AttachThreadInput(current, thread, True):
            attached.append(thread)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        for thread in attached:
            user32.AttachThreadInput(current, thread, False)
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline and user32.GetForegroundWindow() != hwnd:
        time.sleep(0.02)


def paste_text(text: str, hwnd) -> None:
    """Pone el texto en el portapapeles y lo pega (Ctrl+V) en la ventana original."""
    set_clipboard(text)
    focus_window(hwnd)
    time.sleep(0.08)
    wait_keys_released()
    _ctrl_combo(VK_V)


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def total_ram_gb() -> float:
    status = _MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0.0
    return status.ullTotalPhys / (1024 ** 3)
