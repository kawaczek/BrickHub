# -*- coding: utf-8 -*-
"""BrickTerm - configuration. House style shared with BrickESP."""
import os

SELFTEST = os.environ.get("BRICKTERM_SELFTEST") == "1"
if SELFTEST:
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_NAME = "BrickTerm"
APP_VERSION = "0.3.0"
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HISTORY_PATH = os.environ.get("BRICKTERM_HISTORY") or os.path.join(
    APP_DIR, "history.json")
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
GRID = (54, 62, 78)
SPEC_BG = (7, 9, 17)

# BrickHub data on the device: catalog + installed registry.
BRICKHUB_DATA = os.environ.get("BRICKHUB_DATA") or \
    "/userdata/system/apps/.brickhub"
APPS_DIR = os.environ.get("BRICKHUB_APPS") or "/userdata/system/apps"
PORTS_DIR = os.environ.get("BRICKHUB_PORTS") or "/userdata/roms/ports"
# Entware binaries are hard-wired to /opt; /userdata is exFAT
# (no symlinks/permissions), so /opt is a loop-mounted ext4 image.
ENTWARE_DIR = os.environ.get("BRICKTERM_ENTWARE") or "/opt"
ENTWARE_IMAGE = os.environ.get("BRICKTERM_ENTWARE_IMAGE") or \
    "/userdata/entware.img"
ENTWARE_INSTALLER = "https://bin.entware.net/aarch64-k3.10" \
    "/installer/generic.sh"
# Catalog sources: GitHub first, LAN mirror on leszy second,
# cached copy offline (same order as BrickHub).
CATALOG_SOURCES = [
    ("GitHub", os.environ.get(
        "BRICKHUB_CATALOG_URL",
        "https://raw.githubusercontent.com/kawaczek/BrickHub"
        "/main/catalog.json")),
    ("LAN leszy", os.environ.get(
        "BRICKHUB_LAN_CATALOG_URL",
        "http://192.168.1.205:8899/catalog-lan.json")),
]

# SSH target: the home server, LAN only. Key must already exist
# on the device; BrickTerm never asks for or stores a password.
SSH_HOST = os.environ.get("BRICKTERM_SSH_HOST") or "192.168.1.205"
SSH_USER = os.environ.get("BRICKTERM_SSH_USER") or "kawak"

QUICK_COMMANDS = [
    ("uptime", "how long the Brick is running"),
    ("df -h /userdata", "free space on the card"),
    ("free -m", "RAM usage"),
    ("ip -br addr", "network interfaces and addresses"),
    ("iw dev wlan0 link", "built-in Wi-Fi link"),
    ("iw dev wlan2 link", "Alfa AWUS1900 link (wlan2)"),
    ("lsusb", "USB devices"),
    ("ls /userdata/roms/ports", "Ports launchers"),
    ("ps aux", "running processes"),
    ("date", "date and time"),
]
