# -*- coding: utf-8 -*-
"""Pure scan/temp state for BrickESP: BLE deduplication, the
Wi-Fi channel chart data, and temperature history statistics.
No I/O, no pygame — unit-testable."""
import time
from collections import deque

from .config import BLE_STALE_S, TEMP_HISTORY_MAX


class BleTable:
    """BLE devices deduplicated by MAC (case-insensitive).

    A repeat advertisement updates RSSI/adv_type and the seen
    count; a name is kept once learned (many advertisers send the
    name only in the scan response, so a later nameless advert
    must not erase it). Sorted strongest RSSI first."""

    def __init__(self, stale_s=BLE_STALE_S):
        self._devices = {}
        self.stale_s = stale_s

    def clear(self):
        self._devices.clear()

    def __len__(self):
        return len(self._devices)

    def feed(self, device, now=None):
        """device: protocol.parse_ble_device() dict. Returns the
        stored entry."""
        now = time.time() if now is None else now
        mac = device["mac"].upper()
        entry = self._devices.get(mac)
        if entry is None:
            entry = {"mac": mac, "name": "", "rssi": device["rssi"],
                     "adv_type": "", "seen": 0, "first": now}
            self._devices[mac] = entry
        if device.get("name"):
            entry["name"] = device["name"]
        if device.get("adv_type"):
            entry["adv_type"] = device["adv_type"]
        entry["rssi"] = device["rssi"]
        entry["seen"] += 1
        entry["last"] = now
        return entry

    def prune(self, now=None):
        """Drop devices not seen for stale_s. Returns count dropped."""
        now = time.time() if now is None else now
        dead = [mac for mac, e in self._devices.items()
                if now - e["last"] > self.stale_s]
        for mac in dead:
            del self._devices[mac]
        return len(dead)

    def sorted(self):
        """Entries strongest-first; ties broken by MAC for a
        stable order between redraws."""
        return sorted(self._devices.values(),
                      key=lambda e: (-e["rssi"], e["mac"]))


def channel_chart(networks):
    """Per-channel data for the 1-13 Wi-Fi chart.

    Returns a list of 13 dicts (channel 1..13):
      count     networks exactly on this channel
      strongest best RSSI on this channel (None if empty)
      load      overlap-weighted congestion: a network also
                spills into neighbouring channels (2.4 GHz
                channels overlap within +-4), weighted by how
                strong it is, so the chart shows where the
                air is actually busy, not just AP counts.
    Networks with no/out-of-range channel are ignored."""
    chart = [{"channel": ch, "count": 0, "strongest": None,
              "load": 0.0} for ch in range(1, 14)]
    for net in networks:
        ch = net.get("channel") or 0
        if not 1 <= ch <= 13:
            continue
        rssi = float(net.get("rssi", -100.0))
        cell = chart[ch - 1]
        cell["count"] += 1
        if cell["strongest"] is None or rssi > cell["strongest"]:
            cell["strongest"] = rssi
        # strength 0..1: -30 dBm = 1, -90 dBm = 0
        strength = max(0.0, min(1.0, (rssi + 90.0) / 60.0))
        for other in chart:
            dist = abs(other["channel"] - ch)
            if dist <= 4:
                other["load"] += strength * (1.0 - dist / 5.0)
    return chart


def quietest_channel(networks):
    """Least congested of the non-overlapping 1/6/11, or None
    when there is nothing to judge from."""
    if not networks:
        return None
    chart = channel_chart(networks)
    return min((1, 6, 11), key=lambda ch: chart[ch - 1]["load"])


class TempHistory:
    """Bounded temperature history with min/max/average."""

    def __init__(self, maxlen=TEMP_HISTORY_MAX):
        self.values = deque(maxlen=maxlen)

    def clear(self):
        self.values.clear()

    def feed(self, celsius):
        self.values.append(float(celsius))
        return self.values[-1]

    @property
    def last(self):
        return self.values[-1] if self.values else None

    def stats(self):
        if not self.values:
            return None
        vals = list(self.values)
        return {"min": min(vals), "max": max(vals),
                "avg": sum(vals) / len(vals), "n": len(vals)}
