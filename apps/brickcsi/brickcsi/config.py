# -*- coding: utf-8 -*-
"""BrickCSI — configuration and constants. No logic, just data
(same convention as BrickRF/BrickSDR)."""
import os

SELFTEST = os.environ.get("BRICKCSI_SELFTEST") == "1"
if SELFTEST:
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_NAME = "BrickCSI"
APP_VERSION = "0.1.0"
FIRMWARE_REQUIRED = "0.3.0"

# app directory = parent of the brickcsi/ package; settings.json
# lives next to the app (chmod 600, it holds the Wi-Fi password).
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.environ.get("BRICKCSI_SETTINGS") or \
    os.path.join(APP_DIR, "settings.json")

W, H = 1024, 768

# --- colors (dark theme shared with BrickRF/BrickSDR) ---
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
PEAK = (255, 210, 63)
SPEC_BG = (7, 9, 17)
TRACE = (130, 225, 255)
VAR_TRACE = (255, 170, 60)

# USB IDs the board can enumerate as (native USB CDC), same as
# BrickRF: 303A:0002 = ESP32-S3 TinyUSB CDC, 303A:1001 = Espressif
# USB Serial/JTAG, 2886:0059 = Seeed XIAO ESP32-S3.
USB_IDS = [(0x303A, 0x0002), (0x303A, 0x1001), (0x2886, 0x0059)]

# --- CSI defaults / ranges ---
DEFAULT_SETTINGS = {
    "ssid": "",
    "password": "",
    "channel": 0,        # 0 = auto, 1..13 fixed
    "ping_ms": 100,      # CSI ping interval asked of the firmware
    "threshold": 0.35,   # motion 0..1 at/above which = PRESENT
}
CHANNELS = list(range(0, 14))          # 0 = auto
PING_MS_CHOICES = [20, 50, 100, 200, 500, 1000]
THRESHOLD_MIN, THRESHOLD_MAX, THRESHOLD_STEP = 0.05, 0.95, 0.05

HISTORY_MAX = 240          # samples kept for the live chart
NO_CSI_MESSAGE = "Flash firmware %s to enable CSI" % FIRMWARE_REQUIRED
