# -*- coding: utf-8 -*-
"""rtl_433 integration: decode CC1101 OOK timings with rtl_433.

Path chosen: timings -> rtl_433 pulse-data file (.ook) -> `rtl_433 -r
file.ook -F json`. The .ook format is rtl_433's own pulse dump format
(header lines starting with ';', then "pulse gap" microsecond pairs),
so no synthetic IQ is needed and timing fidelity is exact. A .cu8
synthetic-IQ writer is kept as fallback for binaries that reject .ook.

Binary lookup: $BRICKRF_RTL433, app-local bin/rtl_433, BrickSDR's
copy on the Brick (/userdata/system/apps/rtlsdr/bin/rtl_433), PATH.
Decoding is display-only (sensors/remotes structure and values).
"""
import json
import os
import shutil
import subprocess


def _env_for(binary):
    """rtl_433 on the Brick needs BrickSDR's lib/ on LD_LIBRARY_PATH."""
    env = dict(os.environ)
    lib = os.path.join(os.path.dirname(os.path.dirname(binary)), "lib")
    if os.path.isdir(lib):
        env["LD_LIBRARY_PATH"] = lib + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    return env
import tempfile

from .config import APP_DIR

_CANDIDATES = [
    os.environ.get("BRICKRF_RTL433", ""),
    os.path.join(APP_DIR, "bin", "rtl_433"),
    "/userdata/system/apps/rtlsdr/bin/rtl_433",
    "/userdata/system/apps/BrickSDR/bin/rtl_433",
]


def find_rtl433():
    for path in _CANDIDATES:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return shutil.which("rtl_433")


def timings_to_ook(timings, freq_hz=433_920_000):
    """RAW signed timings -> rtl_433 pulse-data (.ook) text."""
    pairs = []
    i = 0
    # skip leading silence
    while i < len(timings) and timings[i] <= 0:
        i += 1
    while i < len(timings):
        pulse = timings[i] if timings[i] > 0 else 0
        gap = -timings[i + 1] if i + 1 < len(timings) and timings[i + 1] < 0 else 0
        if pulse > 0:
            pairs.append((int(pulse), int(gap)))
        i += 2 if gap else 1
    lines = [
        ";pulse data",
        ";version 1",
        ";timescale 1us",
        ";created by BrickCC1101 from CC1101 RAW timings",
        ";ook %d pulses" % len(pairs),
        ";freq1 %d Hz" % int(freq_hz),
        ";centerfrequency %d Hz" % int(freq_hz),
        ";pulse detection normal",
        ";sample rate 250000 Hz",
        ";sample count %d" % sum(p + g for p, g in pairs),
        ";duration %d us" % sum(p + g for p, g in pairs),
        ";gap limit 12000 us",
        ";gap count %d" % sum(1 for p, g in pairs if g > 12000),
        ";ook data",
    ]
    lines += ["%d %d" % pg for pg in pairs]
    return "\n".join(lines) + "\n"


def timings_to_cu8(timings, sample_rate=250_000):
    """RAW timings -> synthetic unsigned-8 IQ (.cu8), carrier on = I=255.
    Fallback path only; .ook is preferred (exact timings)."""
    out = bytearray()
    us_per_sample = 1_000_000.0 / sample_rate
    for t in timings:
        n = max(1, int(round(abs(t) / us_per_sample)))
        out.extend((b"\xff\x80" if t > 0 else b"\x80\x80") * n)
    return bytes(out)


def parse_rtl433_json(text):
    """rtl_433 -F json stdout -> list of event dicts (noise skipped)."""
    events = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict) and msg.get("model"):
            events.append(msg)
    return events


def decode_timings(timings, freq_hz=433_920_000, binary=None, timeout=20):
    """Run rtl_433 on captured timings. Returns (events, error_text).
    events: list of dicts with model + sensor values."""
    binary = binary or find_rtl433()
    if not binary:
        return [], "rtl_433 binary not found (BrickSDR copy expected)"
    if not timings:
        return [], "no timings to decode"
    ook = timings_to_ook(timings, freq_hz)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
                "w", suffix=".ook", delete=False) as f:
            f.write(ook)
            tmp = f.name
        proc = subprocess.run(
            [binary, "-r", tmp, "-F", "json", "-M", "level",
             "-f", str(int(freq_hz))],
            capture_output=True, text=True, timeout=timeout,
            env=_env_for(binary))
        events = parse_rtl433_json(proc.stdout)
        if events:
            return events, ""
        # fallback: synthetic IQ
        cu8 = tmp[:-4] + ".cu8"
        with open(cu8, "wb") as f:
            f.write(timings_to_cu8(timings))
        proc = subprocess.run(
            [binary, "-r", cu8, "-s", "250k", "-F", "json",
             "-M", "level", "-f", str(int(freq_hz))],
            capture_output=True, text=True, timeout=timeout,
            env=_env_for(binary))
        events = parse_rtl433_json(proc.stdout)
        err = "" if events else "rtl_433 decoded nothing from capture"
        return events, err
    except subprocess.TimeoutExpired:
        return [], "rtl_433 timed out"
    except OSError as exc:
        return [], "rtl_433 failed: %s" % exc
    finally:
        for path in (tmp, (tmp[:-4] + ".cu8") if tmp else None):
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass


_VALUE_FIELDS = (
    ("temperature_C", "%.1f C"), ("temperature_F", "%.1f F"),
    ("humidity", "hum %s%%"), ("pressure_kPa", "%.0f kPa"),
    ("rain_mm", "rain %.1f mm"), ("wind_avg_km_h", "wind %.1f km/h"),
    ("wind_dir_deg", "dir %s deg"), ("moisture", "moisture %s%%"),
    ("battery_ok", "battery %s"), ("state", "state %s"),
    ("command", "cmd %s"), ("code", "code %s"), ("data", "data %s"),
    ("channel", "ch %s"), ("id", "id %s"),
)


def format_event(ev):
    parts = [str(ev.get("model", "?"))]
    for key, fmt in _VALUE_FIELDS:
        if key in ev and ev[key] is not None:
            try:
                parts.append(fmt % ev[key])
            except (TypeError, ValueError):
                parts.append("%s %s" % (key, ev[key]))
    if ev.get("mic"):
        parts.append("mic %s" % ev["mic"])
    return "  ".join(parts)


def nexus_timings(sensor_id=0x42, channel=1, temperature_c=21.5,
                  humidity=45, battery_ok=1, repeats=3):
    """Synthetic Nexus weather-sensor RAW timings (offline test signal).
    36 bits PPM: pulse 500 us, gap 1000 us = 0, 2000 us = 1,
    sync gap 4000 us. Layout: id8 battery1 force1 channel2
    temp12 (signed, 0.1 C) const1111 humidity8."""
    temp_raw = int(round(temperature_c * 10)) & 0xFFF
    bits = (format(sensor_id & 0xFF, "08b")
            + str(battery_ok & 1) + "0"
            + format(channel & 0x3, "02b")
            + format(temp_raw, "012b") + "1111"
            + format(humidity & 0xFF, "08b"))
    timings = []
    for _ in range(repeats):
        timings += [500, -4000]
        for b in bits:
            timings += [500, -(2000 if b == "1" else 1000)]
    return timings
