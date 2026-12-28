# -*- coding: utf-8 -*-
"""BrickRF — configuration and constants: paths, bands, theme colors.
No logic, just data (same convention as BrickSDR)."""
import os

SELFTEST = os.environ.get("BRICKRF_SELFTEST") == "1"
if SELFTEST:
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

# app directory = parent of the brickrf/ package
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Captures live OUTSIDE the app directory on the device so Store
# updates (which replace the app dir) can never delete saved .sub
# files: /userdata/system/apps/.brickhub/data/brickrf/captures
# (APP_DIR = /userdata/system/apps/brickrf there). In a dev tree
# they stay in ./captures. BRICKRF_CAPTURES overrides both.
def _default_captures_dir():
    apps_dir = os.path.dirname(APP_DIR)
    if os.path.basename(apps_dir) == "apps":
        return os.path.join(apps_dir, ".brickhub", "data",
                            "brickrf", "captures")
    return os.path.join(APP_DIR, "captures")


CAPTURES_DIR = os.environ.get("BRICKRF_CAPTURES") or \
    _default_captures_dir()
OLD_CAPTURES_DIR = os.path.join(APP_DIR, "captures")

W, H = 1024, 768

# --- colors (dark theme shared with BrickSDR) ---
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

# --- CC1101 frequency analyzer bands: (label, center Hz, span Hz) ---
BANDS = [
    ("315 MHz", 315_000_000, 2_000_000),
    ("433.92 MHz", 433_920_000, 2_000_000),
    ("868.3 MHz", 868_300_000, 2_000_000),
]
SCAN_STEP_HZ = 25_000          # 81 points per 2 MHz sweep
CAPTURE_FREQ_HZ = 433_920_000  # default RAW capture frequency
NRF_SWEEPS = 30                # sweeps per nRF24 scan

# USB IDs the BrickRF board can enumerate as (native USB CDC).
# 303A:0002 = ESP32-S3 Arduino TinyUSB CDC (our firmware),
# 303A:1001 = Espressif USB Serial/JTAG, 2886:0059 = Seeed XIAO S3.
USB_IDS = [(0x303A, 0x0002), (0x303A, 0x1001), (0x2886, 0x0059)]


def fmt_freq(hz):
    return "%.3f MHz" % (hz / 1e6)

APP_NAME = "BrickCC1101"
APP_VERSION = "0.5.0"

# --- CC1101 RX presets (firmware names; see firmware cc1101.cpp) ---
# AM650/AM270: ASK/OOK, RX BW ~650/270 kHz (Flipper-style presets).
# FM476/FM238: 2-FSK, deviation ~47.6/23.8 kHz.
PRESETS = [
    ("AM650", "OOK, RX BW 650 kHz - most remotes"),
    ("AM270", "OOK, RX BW 270 kHz - cleaner, weaker signal"),
    ("FM476", "2-FSK, deviation 47.6 kHz"),
    ("FM238", "2-FSK, deviation 23.8 kHz"),
]
PRESET_NAMES = [p[0] for p in PRESETS]
DEFAULT_PRESET = "AM650"
# Flipper .sub preset strings for save/load compatibility
SUB_PRESET_NAMES = {
    "AM650": "FuriHalSubGhzPresetOok650Async",
    "AM270": "FuriHalSubGhzPresetOok270Async",
    "FM476": "FuriHalSubGhzPreset2FSKDev476Async",
    "FM238": "FuriHalSubGhzPreset2FSKDev238Async",
}
RECEIVER_FREQS = [315_000_000, 433_920_000, 868_350_000]
