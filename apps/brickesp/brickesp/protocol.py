# -*- coding: utf-8 -*-
"""BrickESP wire protocol: JSON lines over USB CDC (firmware 0.4.0).

Host -> board:  {"cmd": "...", ...}
Board -> host:  {"type": "...", ...}   (errors: {"type":"error",...})

Commands:
  ping / info            -> {"type":"info","fw":...,"csi":bool,
                             "ble":bool,"led":bool,"temp":bool,
                             "ota":bool,"espnow":bool}
  ble_scan_start/stop    -> stream {"type":"ble","mac","name",
                             "rssi","adv_type"}
  wifi_scan              -> {"type":"wifi_scan","networks":
                             [{"ssid","rssi","channel","auth"}]}
                             (the older csi_scan reply shape, and
                             streamed csi_network/wifi_network,
                             are accepted too)
  led {r,g,b,mode}       mode: off/on/blink/auto
  temp                   -> {"type":"temp","celsius":...}
  temp_stream {action}   action: start/stop; temp_stream_start /
                             temp_stream_stop are the fallback form
                             if the board rejects the first one
  ota_start {ssid,password,url}
                          -> {"type":"ota","pct":0..100} / error
  ota_info               -> {"type":"ota_info",...}
  espnow_start {channel} / espnow_send {text} / espnow_stop
                          -> receive {"type":"espnow","mac",
                             "text","rssi"}

This module is pure (no I/O) so it is unit-testable. The Wi-Fi
password only ever travels inside the ota_start line to the board:
it is never logged, and redact() exists so any diagnostic dump is
safe by construction.
"""
import json

from .config import CHAT_TEXT_MAX, LED_MODES


class ProtocolError(Exception):
    """A line that is not a valid BrickESP protocol message."""


COMMANDS = (
    "ping", "info",
    "ble_scan_start", "ble_scan_stop",
    "wifi_scan", "csi_scan",          # csi_scan = fallback name
    "led",
    "temp", "temp_stream", "temp_stream_start", "temp_stream_stop",
    "ota_start", "ota_info",
    "espnow_start", "espnow_send", "espnow_stop",
)

# Feature flags a firmware 0.4.0 board reports in info. A board
# whose info has none of these is an older firmware.
FEATURES = ("ble", "led", "temp", "ota", "espnow")


def mask_password(password):
    """Display form of a password: never the password itself."""
    return "****" if password else "(empty)"


def redact(msg):
    """Copy of a message dict with any password masked (for logs)."""
    if not isinstance(msg, dict):
        return msg
    out = dict(msg)
    if "password" in out:
        out["password"] = mask_password(out.get("password"))
    return out


def _check_channel(channel, allow_auto=False):
    lo = 0 if allow_auto else 1
    if not isinstance(channel, int) or isinstance(channel, bool) \
            or not lo <= channel <= 13:
        raise ProtocolError(
            "channel must be %d..13, got %r" % (lo, channel))


def encode_command(cmd, **fields):
    """Build one host->board line (without the trailing newline)."""
    if cmd not in COMMANDS:
        raise ProtocolError("unknown command: %r" % (cmd,))
    if cmd == "led":
        for key in ("r", "g", "b"):
            value = fields.get(key, 0)
            if not isinstance(value, int) or isinstance(value, bool) \
                    or not 0 <= value <= 255:
                raise ProtocolError(
                    "led %s must be 0..255, got %r" % (key, value))
            fields.setdefault(key, 0)
        mode = fields.get("mode", "on")
        if mode not in LED_MODES:
            raise ProtocolError("led mode must be one of %s, got %r"
                                % ("/".join(LED_MODES), mode))
        fields.setdefault("mode", "on")
    elif cmd == "temp_stream":
        if fields.get("action") not in ("start", "stop"):
            raise ProtocolError(
                "temp_stream action must be start/stop, got %r"
                % (fields.get("action"),))
    elif cmd == "ota_start":
        if not fields.get("ssid") or not isinstance(fields["ssid"], str):
            raise ProtocolError("ota_start needs a non-empty ssid")
        url = fields.get("url")
        if not url or not isinstance(url, str) \
                or not url.startswith(("http://", "https://")):
            raise ProtocolError("ota_start needs an http(s) url")
        fields.setdefault("password", "")
    elif cmd == "espnow_start":
        _check_channel(fields.get("channel", 1))
        fields.setdefault("channel", 1)
    elif cmd == "espnow_send":
        text = fields.get("text")
        if not text or not isinstance(text, str):
            raise ProtocolError("espnow_send needs non-empty text")
        if len(text) > CHAT_TEXT_MAX:
            raise ProtocolError(
                "espnow_send text over %d chars" % CHAT_TEXT_MAX)
    msg = {"cmd": cmd}
    msg.update(fields)
    return json.dumps(msg, separators=(",", ":"))


def parse_line(line):
    """Parse one board->host line into a dict.

    Raises ProtocolError on empty/garbage lines and on messages
    without a string "type" field.
    """
    if line is None:
        raise ProtocolError("empty line")
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    line = line.strip()
    if not line:
        raise ProtocolError("empty line")
    try:
        msg = json.loads(line)
    except ValueError as exc:
        raise ProtocolError("bad JSON: %s" % exc)
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError("message without type: %r" % (line[:80],))
    return msg


def is_error(msg):
    return isinstance(msg, dict) and msg.get("type") == "error"


def error_text(msg):
    return str(msg.get("error") or "unknown board error")


def _num(msg, key, default=0.0):
    value = msg.get(key, default)
    return float(value) if isinstance(value, (int, float)) \
        and not isinstance(value, bool) else default


# ------------------------------------------------------------------ info
def feature_support(info):
    """{feature: True/False} from an info message, or None before
    any info arrived. Missing field = not supported (old firmware)."""
    if not info:
        return None
    return dict((name, bool(info.get(name))) for name in FEATURES)


def firmware_current(info):
    """True/False once info is known (any 0.4.0 feature present),
    None before that."""
    support = feature_support(info)
    if support is None:
        return None
    return any(support.values())


def format_info(msg):
    """One unambiguous board-status line from an info message."""
    support = feature_support(msg) or {}
    have = [name for name in FEATURES if support.get(name)]
    caps = " ".join(have) if have else "no 0.4.0 features"
    return "%s | %s" % (msg.get("fw", "?"), caps)


# ------------------------------------------------------------------ scan
def parse_ble_device(msg):
    """Normalize {"type":"ble",...}, or None if it is not one.
    mac is upper-cased so deduplication is case-insensitive."""
    if not isinstance(msg, dict) \
            or msg.get("type") not in ("ble", "ble_device"):
        return None
    mac = str(msg.get("mac") or "").strip().upper()
    if not mac:
        return None
    return {
        "mac": mac,
        "name": str(msg.get("name") or "").strip(),
        "rssi": _num(msg, "rssi", -100.0),
        "adv_type": str(msg.get("adv_type") or ""),
    }


def parse_networks(msg):
    """Network list from a scan reply, [] for other messages.

    Accepts the 0.4.0 {"type":"wifi_scan","networks":[...]} and,
    tolerantly, the BrickCSI-era {"type":"csi_scan"/"scan",...}
    plus single streamed {"type":"csi_network"/"wifi_network"}.
    Sorted strongest first; hidden (empty-SSID) networks are kept
    only when they carry a channel, labeled "(hidden)"."""
    if not isinstance(msg, dict):
        return []
    raw = []
    if msg.get("type") in ("wifi_scan", "csi_scan", "scan",
                           "wifi_scan_done", "csi_scan_done"):
        raw = msg.get("networks") or []
    elif msg.get("type") in ("csi_network", "wifi_network"):
        raw = [msg]
    networks = []
    for net in raw:
        if not isinstance(net, dict):
            continue
        ssid = str(net.get("ssid") or "")
        channel = net.get("channel")
        channel = int(channel) if isinstance(channel, int) \
            and not isinstance(channel, bool) else 0
        if not ssid and not channel:
            continue
        networks.append({
            "ssid": ssid or "(hidden)",
            "rssi": _num(net, "rssi", -100.0),
            "channel": channel,
            "auth": str(net.get("auth") or ""),
        })
    networks.sort(key=lambda n: -n["rssi"])
    return networks


def is_scan_reply(msg):
    return isinstance(msg, dict) and msg.get("type") in (
        "wifi_scan", "csi_scan", "scan", "csi_network",
        "wifi_network", "wifi_scan_done", "csi_scan_done")


# ------------------------------------------------------------------ misc
def parse_temp(msg):
    """Celsius float from {"type":"temp","celsius":...}, else None.
    Tolerates "temp_c"/"value" field names."""
    if not isinstance(msg, dict) or msg.get("type") != "temp":
        return None
    for key in ("celsius", "temp_c", "value"):
        value = msg.get(key)
        if isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            return float(value)
    return None


def parse_ota_pct(msg):
    """0..100 progress from {"type":"ota","pct":...}, else None."""
    if not isinstance(msg, dict) or msg.get("type") != "ota":
        return None
    pct = msg.get("pct", msg.get("percent", msg.get("progress")))
    if not isinstance(pct, (int, float)) or isinstance(pct, bool):
        return None
    return max(0.0, min(100.0, float(pct)))


def parse_espnow(msg):
    """Normalize a received ESP-NOW message, or None."""
    if not isinstance(msg, dict) or msg.get("type") != "espnow":
        return None
    text = msg.get("text")
    if not isinstance(text, str) or not text:
        return None
    return {
        "mac": str(msg.get("mac") or "?").upper(),
        "text": text,
        "rssi": _num(msg, "rssi", 0.0),
        "mine": False,
    }
