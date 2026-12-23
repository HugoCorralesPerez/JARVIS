"""Que el Mac no se duerma mientras hay trabajo: sin esto, una misión lanzada antes de irte se quedaba a medias a los pocos minutos."""

from __future__ import annotations

import logging
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager

import psutil

from .settings import SettingsStore

log = logging.getLogger("jarvis.awake")

# Viene con macOS y no cambia ningún ajuste. La pantalla se apaga igual y con la tapa cerrada el Mac se duerme igual.
CAFFEINATE = "/usr/bin/caffeinate"
LOW = 20  # % de batería


def running_out() -> bool:
    """Con poca batería y sin enchufar es mejor que se duerma: el trabajo sigue al despertar, y el Mac no se apaga de golpe."""
    battery = psutil.sensors_battery()
    return battery is not None and battery.power_plugged is False and battery.percent < LOW


class Awake:
    def __init__(self, settings: SettingsStore, enabled: bool = True):
        self._settings = settings
        self._enabled = enabled
        self._holders: set[str] = set()
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def active(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def hold(self, who: str) -> None:
        self._holders.add(who)
        self._apply()

    def release(self, who: str) -> None:
        self._holders.discard(who)
        self._apply()

    @contextmanager
    def during(self, who: str) -> Iterator[None]:
        self.hold(who)
        try:
            yield
        finally:
            self.release(who)

    def close(self) -> None:
        self._holders.clear()
        self._apply()

    def _apply(self) -> None:
        if self._holders and self._enabled and self._settings.autonomy.keep_awake and not running_out():
            if self.active:
                return
            try:
                # Con «-w», si JARVIS muere de golpe, el Mac vuelve a poder dormirse.
                self._process = subprocess.Popen(
                    [CAFFEINATE, "-i", "-w", str(os.getpid())],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                self._enabled = False
                log.warning("No se puede evitar que el Mac se duerma: %s", error)
        elif self._process:
            self._process.terminate()
            self._process.wait()
            self._process = None
