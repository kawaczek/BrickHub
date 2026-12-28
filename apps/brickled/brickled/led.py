# -*- coding: utf-8 -*-
"""BrickLED — talking to the silkyrgb daemon the Knulli way.

The daemon (knulli-rgb) owns the LEDs and rewrites
/sys/class/led_anim/frame at 30 fps, so writing frames ourselves
would fight it. Instead we use its own config keys (led.* in
knulli.conf, persistent across restarts) and ask it to reload
over its local HTTP API. FN silence (fn-toggle.sh) stops the
daemon and sets led.enabled=0; we never restart it while the
FN state file exists — changes are saved and apply when FN
comes back.
"""
import json
import os
import subprocess
import urllib.request

from .config import DAEMON_URL, FN_STATE, PRESETS_FILE

KEYS = ["mode", "brightness", "brightness.adaptive", "color.palette",
        "color.primary", "color.secondary", "color.mod",
        "color.invert.secondary"]


def _run(cmd, timeout=5):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=timeout)
        return out.stdout.strip()
    except Exception:
        return ""


def fn_silence_active():
    return os.path.exists(FN_STATE)


def daemon_running():
    return bool(_run(["pgrep", "-f", "knulli-rgb"]))


def read_settings():
    """Current led.* values from knulli.conf (source of truth)."""
    vals = {}
    for key in KEYS + ["enabled"]:
        vals[key] = _run(["/usr/bin/knulli-settings-get", "led." + key])
    return vals


def apply_settings(vals):
    """Persist led.* keys and reload the daemon. Returns a message."""
    args = ["/usr/bin/knulli-settings-set"]
    for key, val in vals.items():
        args += ["led." + key, str(val)]
    _run(args)
    if fn_silence_active():
        return "Saved. FN silence is on: LEDs stay off until FN is back."
    if daemon_running():
        try:
            urllib.request.urlopen(DAEMON_URL + "/reload-config",
                                   timeout=2).read()
            return "Applied."
        except Exception:
            return "Saved, but the LED daemon did not answer."
    # daemon stopped but FN is off: start it the official way
    _run(["/usr/bin/knulli-settings-set", "led.enabled", "1"])
    _run(["/etc/init.d/S95silky-rgb", "start"], timeout=15)
    return "Applied, LED daemon restarted."


def frame_hex():
    try:
        with open("/sys/class/led_anim/frame_hex") as f:
            return f.read().strip()
    except Exception:
        return ""


def load_user_presets():
    try:
        with open(PRESETS_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_user_presets(presets):
    try:
        with open(PRESETS_FILE, "w") as f:
            json.dump(presets, f, indent=1)
        return True
    except Exception:
        return False
