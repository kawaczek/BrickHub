# -*- coding: utf-8 -*-
"""BrickHub — constants and paths. No logic, just data.

Paths default to the Trimui Brick / Knulli layout and can be
overridden by environment variables, which is how the store is
tested in a sandbox directory without touching real apps:
  BRICKHUB_APPS_DIR, BRICKHUB_PORTS_DIR, BRICKHUB_DATA_DIR,
  BRICKHUB_CATALOG_URL
"""
import os

VERSION = "1.5.5"
SELFTEST = os.environ.get("BRICKHUB_SELFTEST") == "1"
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
if SELFTEST:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPS_DIR = os.environ.get("BRICKHUB_APPS_DIR",
                          "/userdata/system/apps")
PORTS_DIR = os.environ.get("BRICKHUB_PORTS_DIR",
                           "/userdata/roms/ports")
DATA_DIR = os.environ.get(
    "BRICKHUB_DATA_DIR", os.path.join(APPS_DIR, ".brickhub"))
CATALOG_URL = os.environ.get(
    "BRICKHUB_CATALOG_URL",
    "https://raw.githubusercontent.com/kawaczek/BrickHub"
    "/main/catalog.json")
# Refresh tries GitHub first, then the home LAN mirror on leszy
# (same repo served over HTTP; package URLs in catalog-lan.json
# point at the LAN too). Until the GitHub repo exists the LAN
# mirror is what actually answers - before 1.1.0 refresh only
# tried GitHub, got 404 and looked dead.
LAN_CATALOG_URL = os.environ.get(
    "BRICKHUB_LAN_CATALOG_URL",
    "http://192.168.1.205:8899/catalog-lan.json")
CATALOG_SOURCES = [("GitHub", CATALOG_URL),
                   ("LAN leszy", LAN_CATALOG_URL)]
if os.environ.get("BRICKHUB_CATALOG_URL"):
    CATALOG_SOURCES = [("custom", CATALOG_URL)]
CATALOG_CACHE = os.path.join(DATA_DIR, "catalog.json")
REGISTRY_FILE = os.path.join(DATA_DIR, "installed.json")
FAVORITES_FILE = os.path.join(DATA_DIR, "favorites.json")
DOWNLOAD_DIR = os.path.join(DATA_DIR, "downloads")
KEPT_DATA_DIR = os.path.join(DATA_DIR, "kept-data")
# Only BrickHub itself gets a launcher in Ports (the Emulation-
# Station menu). Every other app's launcher lives here, out of
# the menu, and BrickHub runs it directly - 33 mini apps in
# Ports was a trash heap (2026-12-25).
LAUNCHERS_DIR = os.path.join(DATA_DIR, "launchers")
HUB_ID = "brickhub"
MANIFEST_NAME = "brickhub-manifest.json"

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
