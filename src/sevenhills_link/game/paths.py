"""Folders for what Link keeps of the game's settings, under its own data folder.

backups\\   every settings backup (store.py), never deleted by Link
safety\\    raw copies of a channel's files from just before Link wrote to it, kept 30 days
exports\\   bindings sheets (export.py)
"""

from __future__ import annotations

from pathlib import Path

from ..paths import data_dir


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p
