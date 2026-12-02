"""Detecta Ctrl + clic derecho y el atajo de teclado en todo Windows."""

from __future__ import annotations

import logging
from typing import Callable

from pynput import keyboard, mouse

from corrector_ia import winapi

log = logging.getLogger(__name__)

WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
LLMHF_INJECTED = 0x01 | 0x02

_MODIFIER_KEYS = {
    "ctrl": winapi.VK_CONTROL,
    "shift": winapi.VK_SHIFT,
}


class TriggerHooks:
    """Llama a on_trigger() cuando el usuario pide el menú.

    Con mouse_modifier="ctrl", un clic derecho normal sigue funcionando igual
    en todas las aplicaciones; solo Ctrl + clic derecho se intercepta (y la
    aplicación de debajo no recibe ese clic).
    """

    def __init__(self, on_trigger: Callable[[], None], mouse_modifier: str, hotkey: str):
        self.on_trigger = on_trigger
        self.mouse_modifier = mouse_modifier
        self.hotkey = hotkey.strip()
        self.enabled = True
        self._mouse_listener = None
        self._hotkey_listener = None
        self._swallowing = False

    def start(self) -> None:
        vk = _MODIFIER_KEYS.get(self.mouse_modifier)
        if vk is not None:
            self._vk = vk
            self._mouse_listener = mouse.Listener(win32_event_filter=self._mouse_filter)
            self._mouse_listener.start()
        if self.hotkey:
            try:
                self._hotkey_listener = keyboard.GlobalHotKeys({self.hotkey: self._on_hotkey})
                self._hotkey_listener.start()
            except ValueError as e:
                log.error("Atajo inválido %r: %s", self.hotkey, e)
                raise ValueError(f"El atajo de teclado '{self.hotkey}' no es válido.") from e

    def stop(self) -> None:
        for listener in (self._mouse_listener, self._hotkey_listener):
            if listener is not None:
                listener.stop()
        self._mouse_listener = self._hotkey_listener = None

    # Se ejecuta dentro del hook de Windows: tiene que ser muy rápido.
    def _mouse_filter(self, msg, data):
        if msg == WM_RBUTTONDOWN:
            if data.flags & LLMHF_INJECTED or not self.enabled:
                return True
            if winapi.is_key_down(self._vk):
                self._swallowing = True
                self._mouse_listener.suppress_event()
        elif msg == WM_RBUTTONUP and self._swallowing:
            self._swallowing = False
            self.on_trigger()
            self._mouse_listener.suppress_event()
        return True

    def _on_hotkey(self) -> None:
        if self.enabled:
            self.on_trigger()
