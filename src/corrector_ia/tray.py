"""Icono en la bandeja del sistema (junto al reloj)."""

from __future__ import annotations

import logging

import pystray

from corrector_ia import APP_ID, APP_NAME, autostart
from corrector_ia.icon import make_icon_image

log = logging.getLogger(__name__)


class Tray:
    def __init__(self, app):
        self.app = app
        item = pystray.MenuItem
        menu = pystray.Menu(
            item(lambda _i: f"Modelo: {app.cfg['model']}", None, enabled=False),
            item(lambda _i: self._usage_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Pausar", lambda: app.call_soon(app.toggle_pause), checked=lambda _i: app.paused),
            item("Probar conexión con la IA", lambda: app.call_soon(app.test_connection)),
            item("Abrir configuración", lambda: app.call_soon(app.open_config)),
            item("Recargar configuración", lambda: app.call_soon(app.reload_config)),
            item("Iniciar con Windows", self._toggle_autostart, checked=lambda _i: autostart.is_enabled()),
            pystray.Menu.SEPARATOR,
            item("Salir", lambda: app.call_soon(app.quit)),
        )
        self.icon = pystray.Icon(APP_ID, make_icon_image(64), APP_NAME, menu)

    def _usage_text(self) -> str:
        parts = []
        modifier = self.app.cfg.get("mouse_modifier")
        if modifier in ("ctrl", "shift"):
            parts.append(f"{modifier.capitalize()} + clic derecho")
        if self.app.cfg.get("hotkey"):
            parts.append(self.app.cfg["hotkey"].replace("<", "").replace(">", "").title())
        return "Uso: " + (" o ".join(parts) if parts else "desactivado")

    def _toggle_autostart(self) -> None:
        try:
            autostart.set_enabled(not autostart.is_enabled())
            self.refresh()
        except OSError as e:
            log.exception("No se pudo cambiar el inicio automático")
            self.notify(f"No se pudo cambiar el inicio automático: {e}")

    def start(self) -> None:
        self.icon.run_detached()

    def refresh(self) -> None:
        try:
            self.icon.update_menu()
        except Exception:  # noqa: BLE001 - no es crítico
            pass

    def notify(self, message: str) -> None:
        try:
            self.icon.notify(message, APP_NAME)
        except Exception:  # noqa: BLE001 - algunas versiones de Windows no muestran globos
            log.info("Notificación: %s", message)

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:  # noqa: BLE001
            pass
