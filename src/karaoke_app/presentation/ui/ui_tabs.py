"""Build the application tabs.

This module provides a single import point for app.py.
Each tab is implemented in its own module.
"""

from __future__ import annotations

from .ui_tabs_generate import GenerateTabController as GenerateTabController
from .ui_tabs_generate import build_generate_tab as build_generate_tab
from .ui_tabs_player import PlayerTabController as PlayerTabController
from .ui_tabs_player import build_player_tab as build_player_tab
from .ui_tabs_settings import SettingsTabController as SettingsTabController
from .ui_tabs_settings import build_settings_tab as build_settings_tab
from .ui_tabs_youtube import YouTubeTab
from .ui_tabs_video import VideoTab

__all__ = [
    "VideoTab",
    "YouTubeTab",
    "GenerateTabController",
    "PlayerTabController",
    "SettingsTabController",
    "build_generate_tab",
    "build_player_tab",
    "build_settings_tab",
]
