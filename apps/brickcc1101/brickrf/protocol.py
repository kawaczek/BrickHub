# -*- coding: utf-8 -*-
"""BrickRF wire protocol: JSON lines over USB CDC.

Host -> board:  {"cmd": "...", ...}
Board -> host:  {"type": "...", ...}   (errors: {"type":"error",...})

Commands: ping/info, cc_rssi, cc_scan, cc_capture start|stop,
cc_tx, nrf_scan, stop. See README.md for the full table.
This module is pure (no I/O) so it is unit-testable.
"""
import json


class ProtocolError(Exception):
    """A line that is not a valid BrickRF protocol message."""


COMMANDS = ("ping", "info", "cc_rssi", "cc_scan", "cc_capture",
            "cc_tx", "nrf_scan", "stop")

# RX presets understood by the firmware (optional "preset" field on
# cc_rssi / cc_scan / cc_capture / cc_tx; absent = keep current,
# firmware default AM650, so old hosts keep working).
PRESETS = ("AM650", "AM270", "FM476", "FM238")


def encode_command(cmd, **fields):
    """Build one host->board line (without the trailing newline)."""
    if cmd not in COMMANDS:
        raise ProtocolError("unknown command: %r" % (cmd,))
    preset = fields.get("preset")
    if preset is not None and preset not in PRESETS:
        raise ProtocolError("unknown preset: %r (want %s)"
                            % (preset, "/".join(PRESETS)))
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


def format_info(msg):
    """One unambiguous board-status line from an info message.

    CC1101 OK / NO RESPONSE with raw PARTNUM/VERSION hex, so the
    first power-up settles whether the module is alive:
    PARTNUM 0x00 + VERSION 0x14 (or 0x04/0x03) = healthy,
    0xFF/0xFF or 0x00/0x00 = no response on SPI.
    """
    def hx(msg, key, fallback_key):
        if msg.get(key):
            return msg[key]
        value = msg.get(fallback_key)
        return "0x%02X" % value if isinstance(value, int) else "0x??"

    if msg.get("cc1101"):
        cc = "CC1101 OK (PARTNUM %s VERSION %s)" % (
            hx(msg, "cc_partnum_hex", "cc_partnum"),
            hx(msg, "cc_version_hex", "cc_version"))
    else:
        cc = "CC1101 NO RESPONSE (PARTNUM %s VERSION %s)" % (
            hx(msg, "cc_partnum_hex", "cc_partnum"),
            hx(msg, "cc_version_hex", "cc_version"))
    preset = msg.get("preset")
    tail = " | preset %s" % preset if preset else ""
    return "%s | %s%s" % (msg.get("fw", "?"), cc, tail)
