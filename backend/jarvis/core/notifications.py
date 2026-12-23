"""Avisos persistentes para el usuario y, si lo activa o el aviso lo pide, notificaciones nativas de macOS."""

from __future__ import annotations

import subprocess

from .db import Database
from .events import EventBus
from .settings import SettingsStore
from .util import new_id, now_iso, plain


class Notifier:
    def __init__(self, db: Database, bus: EventBus, settings: SettingsStore):
        self._db = db
        self._bus = bus
        self._settings = settings

    def send(self, title: str, body: str = "", *, level: str = "info", link: str = "", desktop: bool = False) -> str:
        notification_id, title, body = new_id("ntf"), plain(title)[:160], plain(body)[:1000]
        row = {
            "id": notification_id,
            "title": title,
            "body": body,
            "level": level,
            "link": link,
            "read": 0,
            "created_at": now_iso(),
        }
        self._db.insert("notifications", row)
        self._bus.emit("notification.new", title, data=row, persist=False)
        self.banner(title, body, force=desktop)
        return notification_id

    def banner(self, title: str, body: str = "", *, force: bool = False) -> None:
        """Solo la notificación de macOS, si está activada: para lo que la interfaz ya enseña por su cuenta."""
        if not (force or self._settings.general.notify_desktop):
            return
        # El texto viaja como argumento, no dentro del script: no hay nada que escapar ni inyectar.
        subprocess.Popen(
            [
                "/usr/bin/osascript",
                "-e",
                "on run argv",
                "-e",
                'display notification (item 2 of argv) with title "JARVIS" subtitle (item 1 of argv)',
                "-e",
                "end run",
                title,
                plain(body)[:200],
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
