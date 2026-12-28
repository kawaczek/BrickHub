# -*- coding: utf-8 -*-
"""BrickCSI wire protocol: JSON lines over USB CDC.

Host -> board:  {"cmd": "...", ...}
Board -> host:  {"type": "...", ...}   (errors: {"type":"error",...})

Firmware 0.3.0 commands:
  ping / info                     -> {"type":"info","csi":true,...}
  csi_scan                        -> {"type":"csi_scan","networks":
                                      [{"ssid","rssi","channel","auth"}]}
                                     (streamed csi_network +
                                      csi_scan_done also accepted)
  csi_start {ssid,password,channel,ping_ms}
                                  -> {"type":"csi_started",...} then
                                     {"type":"csi","t","rssi",
                                      "amp_mean","amp_var","motion",
                                      "amp":[...]?} samples
  csi_stop                        -> {"type":"csi_stopped"}

channel 0 = auto. This module is pure (no I/O) so it is
unit-testable. The Wi-Fi password only ever travels inside the
csi_start line to the board: it is never logged, and redact()
exists so any diagnostic dump is safe by construction.
"""
import json


class ProtocolError(Exception):
    """A line that is not a valid BrickCSI protocol message."""


COMMANDS = ("ping", "info", "csi_scan", "csi_start", "csi_stop")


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


def encode_command(cmd, **fields):
    """Build one host->board line (without the trailing newline)."""
    if cmd not in COMMANDS:
        raise ProtocolError("unknown command: %r" % (cmd,))
    if cmd == "csi_start":
        ssid = fields.get("ssid")
        if not ssid or not isinstance(ssid, str):
            raise ProtocolError("csi_start needs a non-empty ssid")
        channel = fields.get("channel", 0)
        if not isinstance(channel, int) or not 0 <= channel <= 13:
            raise ProtocolError(
                "channel must be 0 (auto) or 1..13, got %r" % (channel,))
        ping_ms = fields.get("ping_ms", 100)
        if not isinstance(ping_ms, int) or not 10 <= ping_ms <= 5000:
            raise ProtocolError(
                "ping_ms must be 10..5000, got %r" % (ping_ms,))
        fields.setdefault("password", "")
        fields.setdefault("channel", 0)
        fields.setdefault("ping_ms", 100)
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
    return msg.get("type") == "error"


def error_text(msg):
    return msg.get("error") or "unknown board error"


def csi_supported(info):
    """True/False once an info message is known, None before that."""
    if not info:
        return None
    return bool(info.get("csi"))


def format_info(msg):
    """One unambiguous board-status line from an info message."""
    if msg.get("csi"):
        csi = "CSI OK"
    else:
        csi = "CSI not in this firmware"
    return "%s | %s" % (msg.get("fw", "?"), csi)


def _num(msg, key, default=0.0):
    value = msg.get(key, default)
    return float(value) if isinstance(value, (int, float)) else default


def parse_csi_sample(msg):
    """Normalize a {"type":"csi",...} sample, or None if it is not
    one. motion is clamped to 0..1; amp (per-subcarrier amplitudes)
    is optional and kept only when it is a list of numbers."""
    if not isinstance(msg, dict) or msg.get("type") != "csi":
        return None
    sample = {
        "t": _num(msg, "t"),
        "rssi": _num(msg, "rssi", -100.0),
        "amp_mean": _num(msg, "amp_mean"),
        "amp_var": max(0.0, _num(msg, "amp_var")),
        "motion": max(0.0, min(1.0, _num(msg, "motion"))),
    }
    amp = msg.get("amp")
    if isinstance(amp, list) and amp and \
            all(isinstance(v, (int, float)) for v in amp):
        sample["amp"] = [float(v) for v in amp]
    return sample


def parse_networks(msg):
    """Network list from a scan reply, [] for other messages.
    Accepts {"type":"csi_scan"/"scan","networks":[...]} and a
    single streamed {"type":"csi_network","ssid":...}."""
    if not isinstance(msg, dict):
        return []
    raw = []
    if msg.get("type") in ("csi_scan", "scan", "csi_scan_done"):
        raw = msg.get("networks") or []
    elif msg.get("type") == "csi_network":
        raw = [msg]
    networks = []
    for net in raw:
        if not isinstance(net, dict) or not net.get("ssid"):
            continue
        channel = net.get("channel")
        networks.append({
            "ssid": str(net["ssid"]),
            "rssi": _num(net, "rssi", -100.0),
            "channel": int(channel) if isinstance(channel, int) else 0,
            "auth": str(net.get("auth") or ""),
        })
    networks.sort(key=lambda n: -n["rssi"])
    return networks
