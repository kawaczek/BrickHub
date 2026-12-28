# -*- coding: utf-8 -*-
"""BrickCSI settings: settings.json next to the app, chmod 600
(it holds the Wi-Fi password — never committed, never logged,
always displayed masked)."""
import json
import os

from .config import (DEFAULT_SETTINGS, PING_MS_CHOICES, SETTINGS_PATH,
                     THRESHOLD_MAX, THRESHOLD_MIN)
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
    channel = raw.get("channel")
    if isinstance(channel, int) and 0 <= channel <= 13:
        out["channel"] = channel
    ping_ms = raw.get("ping_ms")
    if isinstance(ping_ms, int) and 10 <= ping_ms <= 5000:
        out["ping_ms"] = ping_ms
    threshold = raw.get("threshold")
    if isinstance(threshold, (int, float)):
        out["threshold"] = max(THRESHOLD_MIN,
                               min(THRESHOLD_MAX, float(threshold)))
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


def channel_label(channel):
    return "Auto" if not channel else "Channel %d" % channel


def next_ping_ms(current, step):
    """Step through the ping interval choices (wrapping)."""
    choices = PING_MS_CHOICES
    if current in choices:
        return choices[(choices.index(current) + step) % len(choices)]
    nearest = min(choices, key=lambda c: abs(c - current))
    return choices[(choices.index(nearest) + step) % len(choices)]


def masked_view(settings):
    """Settings as shown on screen / in logs: password masked."""
    view = sanitize(settings)
    view["password"] = mask_password(view["password"])
    return view
