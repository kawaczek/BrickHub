"""
BrickDeck Module: Wi-Fi 2,4 GHz - prawdziwy skan `iw`.

Audyt 2026-12-24 (partia 3): poprzednia wersja pokazywała
5 wymyślonych sieci i wymyśloną zajętość kanałów, a [X]
tylko przesuwał słupki o stałą.

Stan cegły zweryfikowany 2026-12-24 przez SSH (odczyt):
wlan0 managed, połączona z AP kanał 1, `iw dev wlan0 scan`
działa jako root i zwraca prawdziwe BSS (SSID, freq,
signal - uwaga: sterownik pisze np. "-41.-70 dBm"),
karta tylko 2,4 GHz, kanały 1-14 (12-14 no-IR).
Wykres kanałów to SZACUNEK z siły i liczby AP (z nakładką
±4 kanały dla 20 MHz), nie pomiar zajętości eteru -
tak jest podpisany na ekranie.
"""

import os
import re
import shutil
import subprocess
import threading
import time
from typing import Dict, List, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_PHOSPHOR_GREEN, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_TEXT_MUTED,
)
from core.canvas import get_font


def freq_to_channel(freq: int) -> Optional[int]:
    if freq == 2484:
        return 14
    if 2412 <= freq <= 2472:
        return (freq - 2407) // 5
    if 5000 < freq < 5900:
        return (freq - 5000) // 5
    return None


def parse_iw_scan(text: str) -> List[Dict]:
    """Parse `iw dev <iface> scan` output into AP dicts."""
    aps = []
    cur = None
    for line in text.splitlines():
        m = re.match(r"BSS ([0-9a-fA-F:]{17})\(on \S+\)(.*)$", line)
        if m:
            cur = {"bssid": m.group(1).upper(), "ssid": "",
                   "freq": None, "ch": None, "rssi": None,
                   "sec": "OPEN", "associated":
                   "associated" in m.group(2),
                   "_privacy": False, "_rsn": False,
                   "_wpa": False, "_sae": False}
            aps.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("freq:"):
            cur["freq"] = int(s.split(":")[1])
        elif s.startswith("signal:"):
            # driver quirk on Brick: "-41.-70 dBm"
            m = re.search(r"signal:\s*(-?\d+)", s)
            if m:
                cur["rssi"] = int(m.group(1))
        elif s.startswith("SSID:"):
            cur["ssid"] = s[5:].strip()
        elif s.startswith("DS Parameter set: channel"):
            cur["ch"] = int(s.rsplit(" ", 1)[1])
        elif s.startswith("capability:") and "Privacy" in s:
            cur["_privacy"] = True
        elif s.startswith("RSN:"):
            cur["_rsn"] = True
        elif s.startswith("WPA:"):
            cur["_wpa"] = True
        elif "Authentication suites:" in s and "SAE" in s:
            cur["_sae"] = True
    for ap in aps:
        if ap["ch"] is None and ap["freq"]:
            ap["ch"] = freq_to_channel(ap["freq"])
        if ap["_sae"]:
            ap["sec"] = "WPA3-SAE"
        elif ap["_rsn"]:
            ap["sec"] = "WPA2"
        elif ap["_wpa"]:
            ap["sec"] = "WPA"
        elif ap["_privacy"]:
            ap["sec"] = "WEP?"
        else:
            ap["sec"] = "OPEN"
        for k in ("_privacy", "_rsn", "_wpa", "_sae"):
            ap.pop(k, None)
        if not ap["ssid"]:
            ap["ssid"] = "(ukryta sieć)"
    aps.sort(key=lambda a: -(a["rssi"] or -999))
    return aps


def channel_loads(aps: List[Dict], channels=range(1, 14)):
    """Estimated load 0..100 per channel from AP signal.

    Each AP contributes ((rssi+95)/55)^2 (dB-scaled, so
    weak APs stay visible) spread over +/-4 channels
    (20 MHz). Normalised to the busiest
    channel = 100. This is an estimate, not a measurement.
    """
    raw = {c: 0.0 for c in channels}
    for ap in aps:
        if ap["ch"] is None or ap["rssi"] is None:
            continue
        power = max(0.0, (ap["rssi"] + 95) / 55.0) ** 2
        for c in raw:
            d = abs(c - ap["ch"])
            if d <= 4:
                raw[c] += power * (1.0 - d / 5.0)
    peak = max(raw.values()) if raw else 0
    if peak <= 0:
        return [0.0] * len(raw)
    return [round(100.0 * raw[c] / peak, 1) for c in raw]


def find_wifi_iface(sys_net="/sys/class/net") -> Optional[str]:
    try:
        for name in sorted(os.listdir(sys_net)):
            if os.path.isdir(os.path.join(sys_net, name,
                                          "wireless")):
                return name
    except OSError:
        pass
    return None


class WifiModule(BaseModule):
    name = "Wi-Fi 2,4 GHz"
    short_name = "Wi-Fi"
    icon = "📶"
    accent_color = COLOR_PHOSPHOR_GREEN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.selected_idx = 0
        self.channels = list(range(1, 14))
        self.loads = [0.0] * 13
        self.access_points: List[Dict] = []
        self.iface = None
        self.scanning = False
        self.status = "Nie skanowano jeszcze."
        self.last_scan_at = None

    def data_status(self):
        if self.access_points:
            return ("Skan iw %s: %d sieci, ostatni %s."
                    % (self.iface, len(self.access_points),
                       self.last_scan_at), True)
        return ("Karta Wi-Fi: %s. %s"
                % (self.iface or "nie wykryto", self.status),
                bool(self.iface))

    def get_hotkey_hints(self):
        return [("D-Pad G/D", "Wybierz sieć"),
                ("X", "Skanuj ponownie")]

    def on_load(self):
        self.iface = find_wifi_iface()

    def on_activate(self):
        super().on_activate()
        self.iface = find_wifi_iface()
        if not self.access_points:
            self._start_scan()

    def _start_scan(self):
        if self.scanning:
            return
        self.iface = find_wifi_iface()
        if not self.iface or not shutil.which("iw"):
            self.status = ("Brak karty Wi-Fi albo narzędzia iw - "
                           "nie ma czym skanować.")
            return
        self.scanning = True
        self.status = "Skanuję %s (kilka sekund)…" % self.iface
        threading.Thread(target=self._scan_worker,
                         daemon=True).start()

    def _scan_worker(self):
        aps, err = [], ""
        try:
            r = subprocess.run(
                ["iw", "dev", self.iface, "scan"],
                capture_output=True, text=True, timeout=25)
            aps = parse_iw_scan(r.stdout)
            if not aps:
                err = (r.stderr or "").strip().splitlines()
                err = err[0] if err else "pusty wynik iw"
                # cached results need no privileges
                r2 = subprocess.run(
                    ["iw", "dev", self.iface, "scan", "dump"],
                    capture_output=True, text=True, timeout=10)
                aps = parse_iw_scan(r2.stdout)
                if aps:
                    err = "wynik z pamięci podręcznej iw (%s)" % err
        except Exception as e:
            err = str(e)
        self.access_points = aps
        self.loads = channel_loads(aps, self.channels)
        self.selected_idx = 0
        self.scanning = False
        self.last_scan_at = time.strftime("%H:%M:%S")
        if aps:
            self.status = ("Skan %s: %d sieci%s."
                           % (self.last_scan_at, len(aps),
                              ("; " + err) if err else ""))
        else:
            self.status = ("Skan nie powiódł się: %s. "
                           "Czy Wi-Fi jest włączone?" % err)

    def render(self, canvas):
        canvas.draw_card(
            32, 66, 960, 634, title="WI-FI 2,4 GHz",
            subtitle="Sieci: %d  |  %s" % (
                len(self.access_points),
                "skanuję…" if self.scanning else self.status),
            border_color=self.accent_color)
        canvas.draw.text(
            (60, 112),
            "OBCIĄŻENIE KANAŁÓW 1-13 (szacunek z siły AP):",
            fill=COLOR_PHOSPHOR_GREEN, font=get_font(12, bold=True))
        active = -1
        if 0 <= self.selected_idx < len(self.access_points):
            ch = self.access_points[self.selected_idx]["ch"]
            if ch in self.channels:
                active = self.channels.index(ch)
        canvas.draw_bar_chart(
            x=60, y=142, w=904, h=138,
            labels=["Ch%d" % c for c in self.channels],
            values=self.loads, max_val=100.0,
            active_idx=active, bar_color=COLOR_PHOSPHOR_GREEN)

        ty = 330
        canvas.draw.rounded_rectangle(
            [(60, ty), (964, ty + 350)], radius=8,
            fill=(18, 22, 30), outline=COLOR_BORDER, width=1)
        font_th = get_font(11, bold=True)
        font_td = get_font(12)
        for x, lbl in [(80, "SSID / NAZWA SIECI"),
                       (396, "BSSID (MAC)"), (584, "KANAŁ"),
                       (664, "SZYFROWANIE"), (806, "SYGNAŁ")]:
            canvas.draw.text((x, ty + 12), lbl,
                             fill=COLOR_TEXT_SECONDARY, font=font_th)
        canvas.draw.line([(60, ty + 40), (964, ty + 40)],
                         fill=COLOR_BORDER, width=1)
        if not self.access_points:
            msg = ("Skanuję otoczenie Wi-Fi…"
                   if self.scanning else
                   self.status + "  [X] spróbuj ponownie.")
            canvas.text_box(80, ty + 64, msg, font_td,
                            COLOR_FLIPPER_AMBER, 860,
                            line_h=28, max_lines=4)
            return
        visible = 5
        start = max(0, min(self.selected_idx - visible // 2,
                           max(0, len(self.access_points) - visible)))
        ry = ty + 50
        for idx in range(start, min(len(self.access_points),
                                    start + visible)):
            ap = self.access_points[idx]
            sel = idx == self.selected_idx
            canvas.draw.rounded_rectangle(
                [(66, ry), (958, ry + 52)], radius=6,
                fill=(30, 42, 54) if sel else (22, 26, 36),
                outline=COLOR_PHOSPHOR_GREEN if sel else None,
                width=2 if sel else 1)
            ssid = ("★ " if ap["associated"] else "") + ap["ssid"]
            canvas.draw.text(
                (80, ry + 15),
                canvas.fit_text(ssid, font_td, 300),
                fill=COLOR_PHOSPHOR_GREEN if sel
                else COLOR_TEXT_PRIMARY, font=font_td)
            canvas.draw.text((396, ry + 15), ap["bssid"],
                             fill=COLOR_TEXT_SECONDARY, font=font_td)
            canvas.draw.text(
                (584, ry + 15),
                "Ch %s" % (ap["ch"] if ap["ch"] else "?"),
                fill=COLOR_FLIPPER_AMBER, font=font_td)
            canvas.draw.text((664, ry + 15), ap["sec"],
                             fill=COLOR_TEXT_PRIMARY, font=font_td)
            rssi = ap["rssi"]
            canvas.draw.text(
                (806, ry + 15),
                "%d dBm" % rssi if rssi is not None else "—",
                fill=COLOR_TEXT_SECONDARY, font=font_td)
            if rssi is not None:
                pct = max(0, min(100, (rssi + 100) * 2))
                canvas.draw_gauge(x=892, y=ry + 20, w=56, h=12,
                                  value=pct, max_val=100,
                                  color=COLOR_PHOSPHOR_GREEN)
            ry += 58
        foot = "★ = sieć, z którą połączona jest cegła   •   " \
               + self.status
        canvas.draw.text(
            (80, ty + 350 - 28),
            canvas.fit_text(foot, get_font(11), 860),
            fill=COLOR_TEXT_MUTED, font=get_font(11))

    def handle_input(self, event):
        if event == "UP" and self.access_points:
            self.selected_idx = (self.selected_idx - 1) \
                % len(self.access_points)
            return True
        if event == "DOWN" and self.access_points:
            self.selected_idx = (self.selected_idx + 1) \
                % len(self.access_points)
            return True
        if event == "BTN_X":
            self._start_scan()
            return True
        return False
