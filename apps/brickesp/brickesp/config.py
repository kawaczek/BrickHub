# -*- coding: utf-8 -*-
"""BrickESP — configuration and constants. No logic, just data
(same convention as BrickCSI/BrickRF)."""
import os

SELFTEST = os.environ.get("BRICKESP_SELFTEST") == "1"
if SELFTEST:
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

APP_NAME = "BrickESP"
APP_VERSION = "0.1.0"
FIRMWARE_REQUIRED = "0.4.0"

# app directory = parent of the brickesp/ package; settings.json
# lives next to the app (chmod 600, it holds the Wi-Fi password).
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.environ.get("BRICKESP_SETTINGS") or \
    os.path.join(APP_DIR, "settings.json")

W, H = 1024, 768

# --- colors (dark theme shared with BrickCSI/BrickRF) ---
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

# USB IDs the ESP32-S3 board enumerates as (native USB CDC):
# 303a:1001 = Espressif USB Serial/JTAG, 303a:0002 = TinyUSB CDC.
USB_IDS = [(0x303A, 0x1001), (0x303A, 0x0002)]

# --- LED presets: (label, r, g, b) at full brightness ---
LED_PRESETS = [
    ("Red", 255, 0, 0),
    ("Green", 0, 255, 0),
    ("Blue", 0, 0, 255),
    ("White", 255, 255, 255),
    ("Orange", 255, 128, 0),
    ("Purple", 160, 0, 255),
    ("Cyan", 0, 220, 255),
    ("Pink", 255, 80, 160),
]
LED_MODES = ("off", "on", "blink", "auto")

DEFAULT_SETTINGS = {
    "ssid": "",
    "password": "",
    "ota_url": "",
    "espnow_channel": 1,     # 1..13
    "led_preset": 3,         # index into LED_PRESETS (White)
    "led_mode": "on",        # off/on/blink/auto
    "led_brightness": 80,    # percent 0..100, scales r/g/b
    "scan_mode": "ble",      # "ble" | "wifi"
}

TEMP_HISTORY_MAX = 240       # samples kept for the temp chart
CHAT_MAX = 100               # ESP-NOW messages kept on screen
CHAT_TEXT_MAX = 200          # ESP-NOW payload is small; keep margin
BLE_STALE_S = 30.0           # drop BLE devices unseen this long

# Honest message for a board whose info lacks the 0.4.0 fields.
NO_FW_MESSAGE = "Flash firmware %s" % FIRMWARE_REQUIRED
