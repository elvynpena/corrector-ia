"""Icono en la bandeja del sistema (junto al reloj)."""

from __future__ import annotations

import logging

import pystray

from corrector_ia import APP_ID, APP_NAME, autostart, models
from corrector_ia.icon import make_icon_image

log = logging.getLogger(__name__)


class Tray:
    def __init__(self, app):
        self.app = app
        item = pystray.MenuItem
        menu = pystray.Menu(
            item("Ajustes y modelos…", lambda: app.call_soon(app.open_settings), default=True),
            item("Chat de prueba…", lambda: app.call_soon(app.open_chat)),
            item(lambda _i: self._model_text(), None, enabled=False),
            item(lambda _i: self._usage_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Pausar", lambda: app.call_soon(app.toggle_pause), checked=lambda _i: app.paused),
            item("Probar la IA", lambda: app.call_soon(app.test_connection)),
            item("Iniciar con Windows", self._toggle_autostart, checked=lambda _i: self._autostart_on()),
            pystray.Menu.SEPARATOR,
            item("Salir", lambda: app.call_soon(app.quit)),
        )
        self.icon = pystray.Icon(APP_ID, make_icon_image(64), APP_NAME, menu)

    def _model_text(self) -> str:
        cfg = self.app.cfg
        if cfg["provider"] != "local":
            return f"Modelo: {cfg['model']} ({cfg['provider']})"
        if models.resolve_model_file(cfg["model"]) is None:
            return "Modelo: ninguno (abre Ajustes)"
        return f"Modelo: {models.display_name(cfg['model'])}"

    @staticmethod
    def _autostart_on() -> bool:
        try:
            return autostart.is_enabled()
        except OSError:
            return False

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
            autostart.set_enabled(not self._autostart_on())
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
