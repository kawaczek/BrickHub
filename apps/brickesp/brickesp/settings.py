# -*- coding: utf-8 -*-
"""BrickESP settings: settings.json next to the app, chmod 600
(it holds the Wi-Fi password — never committed, never logged,
always displayed masked). Adapted from BrickCSI settings."""
import json
import os

from .config import (DEFAULT_SETTINGS, LED_MODES, LED_PRESETS,
                     SETTINGS_PATH)
from .protocol import mask_password


def sanitize(raw):
    """Merge a loaded dict over the defaults, clamping every field
    to its valid range. Unknown keys are dropped."""
    out = dict(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("ssid"), str):
        out["ssid"] = raw["ssid"][:64]
    if isinstance(raw.get("password"), str):
        out["password"] = raw["password"][:128]
    if isinstance(raw.get("ota_url"), str):
        out["ota_url"] = raw["ota_url"][:256]
    channel = raw.get("espnow_channel")
    if isinstance(channel, int) and not isinstance(channel, bool) \
            and 1 <= channel <= 13:
        out["espnow_channel"] = channel
    preset = raw.get("led_preset")
    if isinstance(preset, int) and not isinstance(preset, bool) \
            and 0 <= preset < len(LED_PRESETS):
        out["led_preset"] = preset
    if raw.get("led_mode") in LED_MODES:
        out["led_mode"] = raw["led_mode"]
    brightness = raw.get("led_brightness")
    if isinstance(brightness, (int, float)) \
            and not isinstance(brightness, bool):
        out["led_brightness"] = max(0, min(100, int(brightness)))
    if raw.get("scan_mode") in ("ble", "wifi"):
        out["scan_mode"] = raw["scan_mode"]
    return out


def load_settings(path=None):
    path = path or SETTINGS_PATH
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return sanitize(json.load(fh))
    except (OSError, ValueError):
        return dict(DEFAULT_SETTINGS)


def save_settings(settings, path=None):
    """Atomic write with 0600 permissions, also when the file
    already existed with looser permissions."""
    path = path or SETTINGS_PATH
    data = json.dumps(sanitize(settings), indent=2) + "\n"
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data.encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return path


def led_rgb(settings):
    """(r, g, b) to send: preset colour scaled by brightness.
    Mode is sent separately; mode "off" still carries the colour
    so the board can restore it when switched back on."""
    _label, r, g, b = LED_PRESETS[settings["led_preset"]]
    scale = settings["led_brightness"] / 100.0
    return (int(round(r * scale)), int(round(g * scale)),
            int(round(b * scale)))


def masked_view(settings):
    """Settings as shown on screen / in logs: password masked."""
    view = sanitize(settings)
    view["password"] = mask_password(view["password"])
    return view
