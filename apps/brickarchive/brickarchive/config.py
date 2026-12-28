# -*- coding: utf-8 -*-
"""BrickArchive - constants. Common Brick style (BrickHub)."""
import os

VERSION = "2.2.0"
SELFTEST = os.environ.get("BRICKARCHIVE_SELFTEST") == "1"
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if SELFTEST:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1024, 768

BG = (18, 20, 27)
PANEL = (31, 35, 46)
PANEL_SEL = (0, 84, 150)
BORDER = (60, 68, 84)
TEXT = (235, 240, 248)
MUTED = (150, 160, 175)
ACCENT = (64, 170, 255)
GREEN = (63, 200, 90)
ORANGE = (255, 150, 40)
RED = (248, 81, 73)
