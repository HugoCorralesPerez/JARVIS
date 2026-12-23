"""Herramientas incluidas de serie."""

from ..registry import ToolRegistry
from . import brain, data, execution, files, reminders, web


def register_all(registry: ToolRegistry) -> None:
    for module in (files, data, execution, web, brain, reminders):
        registry.add(*module.TOOLS)
