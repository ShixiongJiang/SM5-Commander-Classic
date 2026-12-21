"""Canonical paths shared by the launcher, game workers and offline tools."""
from pathlib import Path

SRC = Path(__file__).resolve().parent
MOD = SRC.parent
GAME = MOD.parent
ASSETS = MOD / "assets"
DOCS = MOD / "docs"
