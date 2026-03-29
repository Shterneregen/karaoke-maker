"""Фасад для сборки вкладок UI.

Файл оставлен как единая точка импорта для `app.py`,
а конкретная реализация вкладок вынесена в отдельные модули.
"""

from __future__ import annotations

from .ui_tabs_generate import GenerateTabController as GenerateTabController
from .ui_tabs_generate import build_generate_tab as build_generate_tab
from .ui_tabs_player import PlayerTabController as PlayerTabController
from .ui_tabs_player import build_player_tab as build_player_tab
from .ui_tabs_settings import SettingsTabController as SettingsTabController
from .ui_tabs_settings import build_settings_tab as build_settings_tab

__all__ = [
    "GenerateTabController",
    "PlayerTabController",
    "SettingsTabController",
    "build_generate_tab",
    "build_player_tab",
    "build_settings_tab",
]
