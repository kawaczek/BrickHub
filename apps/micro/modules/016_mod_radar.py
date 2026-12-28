"""
BrickDeck Module: Radar BLE - tylko prawdziwe skanowanie.

Audyt 2026-12-24 (partia 3): poprzednia wersja zawsze
pokazywała 5 wymyślonych urządzeń (Flipper, Pwngotchi,
Mi Band...), a [X] tylko odtwarzał tę samą listę.

Stan cegły zweryfikowany 2026-12-24 przez SSH (odczyt):
Bluetooth jest soft-blocked (rfkill), brak /dev/hci*,
`btmgmt info` = 0 adapterów, `bluetoothctl show` wisi
(brak bluetoothd). Czyli na dziś skan BLE jest fizycznie
niemożliwy, dopóki Łukasz nie włączy Bluetooth w Knulli.
Moduł mówi to wprost i pokazuje pusty radar, a gdy adapter
się pojawi - skanuje naprawdę przez `btmgmt find`
(fallback: `bluetoothctl scan`), z timeoutami, w wątku.

Kąt na radarze jest UMOWNY (hash MAC): BLE nie daje
kierunku. Promień wynika z RSSI i jest tylko względny.
"""

import hashlib
import math
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Dict, List, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_BORDER, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED, COLOR_FLIPPER_AMBER,
)
from core.canvas import get_font


def adapter_state(sys_bluetooth="/sys/class/bluetooth",
                  rfkill_text=None) -> Dict:
    """{'present': bool, 'blocked': bool, 'detail': str}"""
    present = False
    try:
        present = any(n.startswith("hci")
                      for n in os.listdir(sys_bluetooth))
    except OSError:
        present = False
    blocked = False
    if rfkill_text is None:
        try:
            rfkill_text = subprocess.run(
                ["rfkill", "list", "bluetooth"],
                capture_output=True, text=True,
                timeout=3).stdout
        except Exception:
            rfkill_text = ""
    if "Soft blocked: yes" in rfkill_text:
        blocked = True
    if present and not blocked:
        detail = "Adapter Bluetooth jest włączony."
    elif blocked:
        detail = ("Bluetooth jest wyłączony (rfkill: "
                  "soft-blocked), brak adaptera hci.")
    else:
        detail = "System nie widzi adaptera Bluetooth (hci)."
    return {"present": present, "blocked": blocked,
            "detail": detail}


def parse_btmgmt_find(text: str) -> List[Dict]:
    """Parse `btmgmt find` output blocks.

    Sample block:
        hci0 dev_found: 80:E1:26:A1:3B:42 type LE Public
            rssi -48 flags 0x0000
            eir_len 12
            name Flipper
    """
    devs = {}
    cur = None
    for line in text.splitlines():
        m = re.search(r"dev_found:\s+([0-9A-Fa-f:]{17})", line)
        if m:
            cur = m.group(1).upper()
            devs.setdefault(cur, {"mac": cur, "name": "",
                                  "rssi": None})
            continue
        if cur:
            m = re.search(r"rssi\s+(-?\d+)", line)
            if m:
                devs[cur]["rssi"] = int(m.group(1))
            m = re.search(r"^\s*name\s+(.+)$", line)
            if m:
                devs[cur]["name"] = m.group(1).strip()
    return list(devs.values())


def parse_bluetoothctl(text: str) -> List[Dict]:
    """Parse `bluetoothctl devices` / scan output lines."""
    devs = {}
    for line in text.splitlines():
        m = re.search(r"Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line)
        if m:
            mac = m.group(1).upper()
            name = m.group(2).strip()
            if name == mac.replace(":", "-"):
                name = ""
            devs[mac] = {"mac": mac, "name": name, "rssi": None}
        m = re.search(
            r"Device\s+([0-9A-Fa-f:]{17}).*RSSI:\s*(-?\d+)", line)
        if m and m.group(1).upper() in devs:
            devs[m.group(1).upper()]["rssi"] = int(m.group(2))
    return list(devs.values())


def rssi_to_dist(rssi: Optional[int]) -> float:
    """Relative radius 0.15..0.95 from RSSI (not metres)."""
    if rssi is None:
        return 0.8
    return max(0.15, min(0.95, (-30 - rssi) / 70.0))


def mac_angle(mac: str) -> int:
    """Deterministic but arbitrary radar angle from MAC."""
    return int(hashlib.md5(mac.encode()).hexdigest()[:4], 16) % 360


class RadarModule(BaseModule):
    name = "Radar BLE"
    short_name = "BLE Radar"
    icon = "📡"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.sweep_angle = 0.0
        self.selected_idx = 0
        self.devices: List[Dict] = []
        self.state = {"present": False, "blocked": False,
                      "detail": "Sprawdzam Bluetooth…"}
        self.scanning = False
        self.status = "Nie skanowano jeszcze."
        self.last_scan_at = None

    def data_status(self):
        if self.state["present"] and not self.state["blocked"]:
            return ("Bluetooth włączony, urządzeń z ostatniego "
                    "skanu: %d" % len(self.devices), True)
        return (self.state["detail"]
                + " Włącz Bluetooth w ustawieniach Knulli.",
                False)

    def get_hotkey_hints(self):
        return [("D-Pad G/D", "Wybierz urządzenie"),
                ("X", "Skanuj / sprawdź BT"),
                ("A", "Sortuj: sygnał/nazwa")]

    def on_load(self):
        self.state = adapter_state()

    def on_activate(self):
        super().on_activate()
        self.state = adapter_state()
        if self.state["present"] and not self.state["blocked"] \
                and not self.devices:
            self._start_scan()

    def _start_scan(self):
        if self.scanning:
            return
        self.state = adapter_state()
        if not self.state["present"] or self.state["blocked"]:
            self.devices = []
            self.status = self.state["detail"]
            return
        self.scanning = True
        self.status = "Skanuję BLE (ok. 8 s)…"
        threading.Thread(target=self._scan_worker,
                         daemon=True).start()

    def _scan_worker(self):
        devs, how = [], ""
        if shutil.which("btmgmt"):
            try:
                out = subprocess.run(
                    ["btmgmt", "find", "-l"],
                    capture_output=True, text=True,
                    timeout=12).stdout
                devs, how = parse_btmgmt_find(out), "btmgmt find"
            except Exception:
                devs = []
        if not devs and shutil.which("bluetoothctl"):
            try:
                subprocess.run(
                    ["bluetoothctl", "--timeout", "8", "scan", "on"],
                    capture_output=True, text=True, timeout=12)
                out = subprocess.run(
                    ["bluetoothctl", "devices"],
                    capture_output=True, text=True,
                    timeout=5).stdout
                devs, how = parse_bluetoothctl(out), "bluetoothctl"
            except Exception:
                devs = []
        for d in devs:
            d["angle"] = mac_angle(d["mac"])
            d["dist"] = rssi_to_dist(d["rssi"])
            if not d["name"]:
                d["name"] = "(bez nazwy)"
        devs.sort(key=lambda d: -(d["rssi"] or -999))
        self.devices = devs
        self.selected_idx = 0
        self.scanning = False
        self.last_scan_at = time.strftime("%H:%M:%S")
        self.status = ("Skan %s (%s): %d urządzeń."
                       % (self.last_scan_at, how, len(devs))
                       if how else
                       "Skan nie powiódł się (brak btmgmt/"
                       "bluetoothctl albo błąd adaptera).")

    def update(self, dt):
        self.sweep_angle = (self.sweep_angle + dt * 100) % 360

    def render(self, canvas):
        canvas.draw_card(
            32, 66, 960, 634, title="RADAR BLE",
            subtitle="Cele: %d  |  %s" % (
                len(self.devices),
                "skanuję…" if self.scanning else
                ("ostatni skan " + self.last_scan_at
                 if self.last_scan_at else "nie skanowano")),
            border_color=self.accent_color)
        cx, cy, r = 272, 402, 208
        blips = [{"angle": d["angle"], "dist": d["dist"],
                  "label": d["name"][:11],
                  "rssi": d["rssi"] or -99}
                 for d in self.devices]
        canvas.draw_radar(cx=cx, cy=cy, radius=r,
                          sweep_angle=self.sweep_angle, blips=blips)
        if 0 <= self.selected_idx < len(self.devices):
            sel = self.devices[self.selected_idx]
            rad = math.radians(sel["angle"])
            bx = cx + int(sel["dist"] * r * math.cos(rad))
            by = cy + int(sel["dist"] * r * math.sin(rad))
            canvas.draw.ellipse([(bx - 14, by - 14),
                                 (bx + 14, by + 14)],
                                outline=COLOR_CYBER_CYAN, width=2)
        caption = "Promień z RSSI, kąt umowny (BLE bez kierunku)"
        canvas.draw.text(
            (max(48, cx - canvas.draw.textlength(
                caption, font=get_font(11)) / 2), 632),
            caption, fill=COLOR_TEXT_SECONDARY, font=get_font(11))

        lx, ly, lw = 570, 120, 400
        canvas.draw.rounded_rectangle(
            [(lx, ly), (lx + lw, ly + 550)], radius=10,
            fill=(20, 24, 32), outline=COLOR_BORDER, width=1)
        canvas.draw.text((lx + 16, ly + 14),
                         "URZĄDZENIA BLE W POBLIŻU",
                         fill=COLOR_CYBER_CYAN,
                         font=get_font(12, bold=True))
        canvas.draw.line([(lx + 12, ly + 44),
                          (lx + lw - 12, ly + 44)],
                         fill=COLOR_BORDER, width=1)
        if not self.devices:
            y = ly + 64
            if not self.state["present"] or self.state["blocked"]:
                lines = [
                    "Bluetooth na cegle jest WYŁĄCZONY.",
                    "",
                    self.state["detail"],
                    "",
                    "Żeby radar działał, włącz Bluetooth",
                    "w ustawieniach Knulli, wróć tu",
                    "i wciśnij [X].",
                    "",
                    "Bez adaptera nie ma czego skanować -",
                    "lista celowo jest pusta.",
                ]
                col = COLOR_FLIPPER_AMBER
            elif self.scanning:
                lines = ["Skanuję otoczenie BLE…",
                         "To trwa kilka sekund."]
                col = COLOR_TEXT_PRIMARY
            else:
                lines = ["Skan zakończony: nic nie wykryto.",
                         "", self.status, "",
                         "[X] skanuj jeszcze raz."]
                col = COLOR_TEXT_PRIMARY
            for line in lines:
                canvas.draw.text(
                    (lx + 16, y),
                    canvas.fit_text(line, get_font(12), lw - 32),
                    fill=col, font=get_font(12))
                y += 30
            return
        pos = "%d/%d ▲▼" % (self.selected_idx + 1,
                            len(self.devices))
        canvas.draw.text(
            (lx + lw - 16
             - canvas.draw.textlength(pos, font=get_font(11)),
             ly + 16), pos, fill=COLOR_TEXT_SECONDARY,
            font=get_font(11))
        visible = 5
        start = max(0, min(self.selected_idx - visible // 2,
                           max(0, len(self.devices) - visible)))
        iy = ly + 56
        for idx in range(start, min(len(self.devices),
                                    start + visible)):
            dev = self.devices[idx]
            sel = idx == self.selected_idx
            canvas.draw.rounded_rectangle(
                [(lx + 10, iy), (lx + lw - 10, iy + 88)], radius=8,
                fill=(32, 44, 60) if sel else (24, 28, 38),
                outline=COLOR_CYBER_CYAN if sel else None,
                width=2 if sel else 1)
            canvas.draw.text(
                (lx + 20, iy + 10),
                canvas.fit_text(dev["name"],
                                get_font(13, bold=True), lw - 48),
                fill=COLOR_TEXT_PRIMARY, font=get_font(13, bold=True))
            canvas.draw.text((lx + 20, iy + 40),
                             "MAC: %s" % dev["mac"],
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(11))
            sig = ("%d dBm" % dev["rssi"]
                   if dev["rssi"] is not None else "RSSI: brak")
            canvas.draw.text((lx + 20, iy + 64),
                             "Sygnał: %s" % sig,
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(11))
            if dev["rssi"] is not None:
                pct = max(0, min(100, (dev["rssi"] + 100) * 2))
                canvas.draw_gauge(x=lx + 210, y=iy + 66, w=150,
                                  h=12, value=pct, max_val=100,
                                  color=COLOR_CYBER_CYAN)
            iy += 98
        canvas.draw.text(
            (lx + 16, ly + 550 - 28),
            canvas.fit_text(self.status, get_font(11), lw - 32),
            fill=COLOR_TEXT_MUTED, font=get_font(11))

    def handle_input(self, event):
        if event == "UP" and self.devices:
            self.selected_idx = (self.selected_idx - 1) \
                % len(self.devices)
            return True
        if event == "DOWN" and self.devices:
            self.selected_idx = (self.selected_idx + 1) \
                % len(self.devices)
            return True
        if event == "BTN_X":
            self._start_scan()
            return True
        if event == "BTN_A" and self.devices:
            by_name = self.devices == sorted(
                self.devices, key=lambda d: d["name"].lower())
            self.devices.sort(
                key=(lambda d: -(d["rssi"] or -999)) if by_name
                else (lambda d: d["name"].lower()))
            self.selected_idx = 0
            return True
        return False
