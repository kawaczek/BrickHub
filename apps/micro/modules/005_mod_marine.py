# -*- coding: utf-8 -*-
"""
BrickDeck Module: Statki AIS — Zatoka Fińska i Botnicka.

Real AIS data from Digitraffic (Fintraffic, Finland), free
without a key: https://meri.digitraffic.fi/api/ais/v1/
(locations + vessels, gzip required by the API).

Audit 2026-12-24: this module used to be a simulation with
real ship names/MMSI in invented positions (Świnoujście,
Gdańsk, Dover...), fake weather and an "AIS" label. There
is no free keyless AIS feed for the Polish coast, so the
app now shows the real coverage area of Digitraffic and
says so plainly. No invented vessels, ever.
"""
import gzip
import json
import math
import threading
import time
import urllib.request

from core.module_base import BaseModule
from core.canvas import get_font
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_PHOSPHOR_GREEN, COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY)

API_BASE = "https://meri.digitraffic.fi/api/ais/v1"

# Zones inside the real Digitraffic coverage
# (verified live 2026-12-24: lon 17.1-32.5, lat 57.6-65.8).
ZONES = [
    {"name": "Zatoka Fińska / Helsinki", "center": (60.10, 24.90)},
    {"name": "Tallin / Zatoka Fińska", "center": (59.45, 24.75)},
    {"name": "Archipelag Turku", "center": (60.40, 22.20)},
    {"name": "Zatoka Botnicka / Vaasa", "center": (63.00, 21.60)},
]


def ship_type_label(code):
    """AIS ship type code -> (Polish label, colour)."""
    try:
        code = int(code)
    except Exception:
        return "nieznany", (160, 175, 195)
    if code == 30:
        return "rybacki", (220, 100, 255)
    if code in (31, 32, 52):
        return "holownik", (255, 190, 0)
    if code == 33:
        return "pogłębiarka", (255, 190, 0)
    if code == 35:
        return "wojskowy", (100, 160, 255)
    if code == 36:
        return "żaglowy", (240, 240, 255)
    if code == 37:
        return "rekreacyjny", (240, 240, 255)
    if 40 <= code <= 49:
        return "szybki", (0, 210, 255)
    if code == 50:
        return "pilotowy", (255, 215, 60)
    if code == 51:
        return "ratowniczy SAR", (255, 120, 60)
    if code == 53:
        return "portowy", (255, 190, 0)
    if code == 55:
        return "służby", (100, 160, 255)
    if 60 <= code <= 69:
        return "pasażerski", (0, 210, 255)
    if 70 <= code <= 79:
        return "towarowy", (50, 220, 100)
    if 80 <= code <= 89:
        return "zbiornikowiec", (255, 80, 80)
    if 90 <= code <= 99:
        return "inny", (160, 175, 195)
    return "nieznany", (160, 175, 195)


NAV_STATUS = {
    0: "w drodze (silnik)", 1: "na kotwicy",
    2: "bez napędu", 3: "ograniczona manewrowość",
    4: "ograniczone zanurzenie", 5: "przy nabrzeżu",
    6: "na mieliźnie", 7: "połów", 8: "w drodze (żagle)",
    15: "status nieznany",
}


def decode_eta(raw):
    """AIS ETA packed int -> 'DD.MM HH:MM' or None."""
    try:
        raw = int(raw)
    except Exception:
        return None
    month = (raw >> 16) & 0xF
    day = (raw >> 11) & 0x1F
    hour = (raw >> 6) & 0x1F
    minute = raw & 0x3F
    if not (1 <= month <= 12 and 1 <= day <= 31
            and hour <= 23 and minute <= 59):
        return None
    return "%02d.%02d %02d:%02d UTC" % (day, month, hour, minute)


class MarineModule(BaseModule):
    name = "Statki AIS — Zatoka Fińska"
    short_name = "Statki AIS"
    icon = "⚓"
    accent_color = (0, 190, 255)

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.zone_idx = 0
        self.range_levels = [10, 25, 50, 100, 200]
        self.range_idx = 2  # 50 NM
        self.sweep_angle = 0.0
        self.selected_idx = 0
        self.selected_mmsi = None
        self.view_mode = 0  # 0 card, 1 list
        self.vessels = []   # all located vessels (real AIS)
        self._meta = {}     # mmsi -> vessel metadata
        self.fetch_ok = False
        self.fetch_failed = False
        self.last_ok = 0.0
        self._meta_at = 0.0
        self._busy = False
        self.thread_running = False
        self.status_msg = "Łączę z Digitraffic AIS…"

    # -------------------------------------------------- data
    def on_load(self):
        pass

    def on_activate(self):
        super().on_activate()
        if not self.thread_running:
            self.thread_running = True
            threading.Thread(target=self._worker,
                             daemon=True).start()

    def on_deactivate(self):
        super().on_deactivate()
        self.thread_running = False

    def data_status(self):
        if self.fetch_ok and self.last_ok:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.last_ok))
            return ("Statki AIS na żywo (Digitraffic, Finlandia): "
                    "pobrano %s, %d jednostek w zasięgu sieci"
                    % (when, len(self.vessels)), True)
        if self.last_ok:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.last_ok))
            return ("Brak połączenia z Digitraffic, ostatni "
                    "pobór %s" % when, False)
        if self.fetch_failed:
            return ("Brak połączenia z Digitraffic AIS. "
                    "Sprawdź Wi-Fi cegły.", False)
        return ("Łączę z Digitraffic AIS…", True)

    def _get_json(self, path):
        req = urllib.request.Request(
            API_BASE + path,
            headers={"User-Agent": "BrickDeck-Marine/2.0",
                     "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
        return json.loads(data.decode("utf-8"))

    def _worker(self):
        while self.thread_running:
            self._fetch()
            for _ in range(60):  # 30 s
                if not self.thread_running:
                    break
                time.sleep(0.5)

    def _spawn_fetch(self):
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        if self._busy:
            return
        self._busy = True
        try:
            if time.time() - self._meta_at > 300 or not self._meta:
                meta = self._get_json("/vessels")
                self._meta = {v["mmsi"]: v for v in meta
                              if isinstance(v, dict)
                              and v.get("mmsi")}
                self._meta_at = time.time()
            loc = self._get_json("/locations")
            vessels = []
            for feat in loc.get("features") or []:
                try:
                    lon, lat = feat["geometry"]["coordinates"]
                    props = feat.get("properties") or {}
                    mmsi = feat.get("mmsi") or props.get("mmsi")
                    meta = self._meta.get(mmsi) or {}
                    heading = props.get("heading")
                    vessels.append({
                        "mmsi": mmsi,
                        "name": str(meta.get("name") or "").strip()
                                or "MMSI %s" % mmsi,
                        "call": str(meta.get("callSign")
                                    or "").strip() or None,
                        "imo": meta.get("imo") or None,
                        "type_code": meta.get("shipType"),
                        "dest": str(meta.get("destination")
                                    or "").strip() or None,
                        "eta": decode_eta(meta.get("eta")),
                        "draught": (meta["draught"] / 10.0
                                    if meta.get("draught")
                                    else None),
                        "length": ((meta.get("referencePointA") or 0)
                                   + (meta.get("referencePointB")
                                      or 0)) or None,
                        "width": ((meta.get("referencePointC") or 0)
                                  + (meta.get("referencePointD")
                                     or 0)) or None,
                        "lat": float(lat), "lon": float(lon),
                        "sog": props.get("sog"),
                        "cog": props.get("cog"),
                        "heading": (heading if heading is not None
                                    and heading < 360 else None),
                        "nav": NAV_STATUS.get(
                            props.get("navStat"),
                            "status nieznany"),
                        "ts_ms": props.get("timestampExternal"),
                    })
                except Exception:
                    continue
            self.vessels = vessels
            self.fetch_ok = True
            self.fetch_failed = False
            self.last_ok = time.time()
            self.status_msg = ("AIS Digitraffic: %d jednostek"
                               % len(vessels))
        except Exception:
            self.fetch_ok = False
            self.fetch_failed = True
            self.status_msg = ("Brak połączenia z Digitraffic"
                               + (" (ostatnie dane)"
                                  if self.vessels else ""))
        finally:
            self._busy = False

    # -------------------------------------------------- view
    def _in_range(self):
        """Vessels in radar range of the zone centre, nearest
        first, with x/y in NM relative to the centre."""
        zone = ZONES[self.zone_idx]
        clat, clon = zone["center"]
        rng = self.range_levels[self.range_idx]
        out = []
        for v in self.vessels:
            dx = (v["lon"] - clon) * 60.0 * math.cos(
                math.radians(clat))
            dy = (clat - v["lat"]) * 60.0  # screen y down
            dist = math.hypot(dx, dy)
            if dist <= rng:
                out.append(dict(v, x_nm=dx, y_nm=dy, dist_nm=dist,
                                bearing=(math.degrees(
                                    math.atan2(dx, -dy)) + 360)
                                % 360))
        out.sort(key=lambda v: v["dist_nm"])
        return out

    def get_hotkey_hints(self):
        return [
            ("L1/R1", "Akwen"),
            ("Góra/Dół", "Statek"),
            ("Lewo/Prawo", "Zasięg %d NM"
             % self.range_levels[self.range_idx]),
            ("X", "Lista" if self.view_mode == 0 else "Karta"),
            ("Y", "Odśwież"),
        ]

    def update(self, dt):
        self.sweep_angle = (self.sweep_angle + 70.0 * dt) % 360.0

    def render(self, canvas):
        zone = ZONES[self.zone_idx]
        rng = self.range_levels[self.range_idx]
        ships = self._in_range()
        if self.selected_mmsi is not None:
            for i, v in enumerate(ships):
                if v["mmsi"] == self.selected_mmsi:
                    self.selected_idx = i
                    break
        self.selected_idx = max(
            0, min(self.selected_idx, max(0, len(ships) - 1)))
        if ships:
            self.selected_mmsi = ships[self.selected_idx]["mmsi"]

        canvas.draw_card(
            x=25, y=66, w=974, h=638,
            title="STATKI AIS NA ŻYWO",
            subtitle="%s | %d NM | %d jedn. | Digitraffic"
                     % (zone["name"], rng, len(ships)),
            border_color=self.accent_color)

        rx, ry, rw, rh = 40, 116, 570, 570
        cx, cy = rx + rw // 2, ry + rh // 2
        radar_r = 238
        d = canvas.draw
        d.rounded_rectangle([(rx, ry), (rx + rw, ry + rh)],
                            radius=10, fill=(8, 14, 22),
                            outline=COLOR_BORDER, width=1)
        d.ellipse([(cx - radar_r, cy - radar_r),
                   (cx + radar_r, cy + radar_r)],
                  fill=(10, 18, 28), outline=(25, 45, 65), width=2)
        for step in (0.25, 0.50, 0.75, 1.0):
            step_r = int(radar_r * step)
            d.ellipse([(cx - step_r, cy - step_r),
                       (cx + step_r, cy + step_r)],
                      outline=(22, 38, 55), width=1)
            ring_txt = "%.0f NM" % (rng * step)
            ring_w = d.textlength(ring_txt, font=get_font(10))
            d.text((cx - 8 - ring_w, cy - step_r + 3), ring_txt,
                   fill=(0, 140, 180), font=get_font(10))
        for deg in range(0, 360, 30):
            rad = math.radians(deg - 90)
            d.line([(cx, cy),
                    (cx + int(radar_r * math.cos(rad)),
                     cy + int(radar_r * math.sin(rad)))],
                   fill=(18, 30, 44), width=1)
            if deg in (0, 90, 180, 270):
                lbl = {0: "N", 90: "E", 180: "S", 270: "W"}[deg]
                tx = cx + int((radar_r + 16) * math.cos(rad))
                ty = cy + int((radar_r + 16) * math.sin(rad))
                d.text((tx, ty), lbl, fill=COLOR_CYBER_CYAN,
                       font=get_font(11, bold=True), anchor="mm")
        # sweep
        sw = math.radians(self.sweep_angle - 90)
        d.line([(cx, cy),
                (cx + int(radar_r * math.cos(sw)),
                 cy + int(radar_r * math.sin(sw)))],
               fill=(0, 220, 255), width=2)
        d.ellipse([(cx - 4, cy - 4), (cx + 4, cy + 4)],
                  fill=COLOR_FLIPPER_AMBER)
        centre_lbl = zone["name"].split("/")[0].strip()
        d.text((cx, cy + 18), centre_lbl,
               fill=COLOR_FLIPPER_AMBER,
               font=get_font(10, bold=True), anchor="mm")

        placed = []
        order = sorted(range(len(ships)),
                       key=lambda i: i != self.selected_idx)
        for idx in order:
            v = ships[idx]
            vx = cx + int(v["x_nm"] / rng * radar_r)
            vy = cy + int(v["y_nm"] / rng * radar_r)
            if math.hypot(vx - cx, vy - cy) > radar_r:
                continue
            _lbl, col = ship_type_label(v["type_code"])
            is_sel = idx == self.selected_idx
            course = v["cog"] if v["cog"] is not None else (
                v["heading"] or 0)
            crs = math.radians(course - 90)
            ch = 11 if is_sel else 8
            tip = (vx + int(ch * math.cos(crs)),
                   vy + int(ch * math.sin(crs)))
            p1 = (vx + int(6 * math.cos(crs + 2.44)),
                  vy + int(6 * math.sin(crs + 2.44)))
            p2 = (vx + int(6 * math.cos(crs - 2.44)),
                  vy + int(6 * math.sin(crs - 2.44)))
            d.polygon([tip, p1, (vx, vy), p2], fill=col,
                      outline=(255, 255, 255) if is_sel else None)
            if is_sel:
                d.ellipse([(vx - 15, vy - 15), (vx + 15, vy + 15)],
                          outline=COLOR_CYBER_CYAN, width=2)
            name = v["name"].split()[0][:12] if v["name"] else "?"
            f_lbl = get_font(10, bold=is_sel)
            lbl_w = int(d.textlength(name, font=f_lbl)) + 8
            lx = min(vx + 12, rx + rw - lbl_w - 4)
            ly = min(max(vy - 10, ry + 4), ry + rh - 28)
            rect = (lx, ly, lx + lbl_w, ly + 22)
            if is_sel or not any(
                    rect[0] < r[2] and rect[2] > r[0]
                    and rect[1] < r[3] and rect[3] > r[1]
                    for r in placed):
                placed.append(rect)
                d.rounded_rectangle(
                    [(lx, ly), (lx + lbl_w, ly + 22)], radius=4,
                    fill=(10, 16, 26))
                d.text((lx + 4, ly + 3), name,
                       fill=COLOR_TEXT_PRIMARY if is_sel
                       else (150, 185, 215), font=f_lbl)

        if not ships:
            msg = ("Brak połączenia z Digitraffic AIS. "
                   "Sprawdź Wi-Fi cegły."
                   if self.fetch_failed and not self.vessels
                   else "Łączę z Digitraffic, pobieram statki…"
                   if not self.fetch_ok
                   else "Brak statków w zasięgu %d NM od środka "
                        "akwenu." % rng)
            canvas.text_box(rx + 20, ry + 20, msg, get_font(13),
                            COLOR_TEXT_SECONDARY, rw - 40,
                            line_h=30, max_lines=3)
        d.text((rx + 16, ry + rh - 25),
               canvas.fit_text(
                   "%s | zasięg %d NM" % (self.status_msg, rng),
                   get_font(10, bold=True), rw - 32),
               fill=COLOR_CYBER_CYAN, font=get_font(10, bold=True))

        ix, iy, iw, ih = 625, 116, 358, 570
        d.rounded_rectangle([(ix, iy), (ix + iw, iy + ih)],
                            radius=10, fill=(14, 18, 26),
                            outline=COLOR_BORDER, width=1)
        for i, tab in enumerate(("KARTA STATKU", "LISTA (%d)"
                                 % len(ships))):
            tx0 = ix + 12 + i * 172
            sel = self.view_mode == i
            d.rounded_rectangle(
                [(tx0, iy + 10), (tx0 + 162, iy + 36)], radius=5,
                fill=(25, 38, 50) if sel else (18, 22, 30),
                outline=COLOR_CYBER_CYAN if sel else COLOR_BORDER)
            d.text((tx0 + 10, iy + 15),
                   canvas.fit_text(tab, get_font(11, bold=sel), 144),
                   fill=COLOR_TEXT_PRIMARY if sel
                   else COLOR_TEXT_MUTED, font=get_font(11, bold=sel))
        d.line([(ix + 12, iy + 44), (ix + iw - 12, iy + 44)],
               fill=COLOR_BORDER, width=1)
        if self.view_mode == 0:
            self._render_card(canvas, ships, ix, iy + 48, iw)
        else:
            self._render_list(canvas, ships, ix, iy + 48, iw, ih - 48)

    def _render_card(self, canvas, ships, x, y, w):
        d = canvas.draw
        if not ships:
            canvas.text_box(
                x + 16, y + 16,
                "Brak statków do pokazania. Źródło: Digitraffic "
                "(Finlandia) — polskie wybrzeże nie ma darmowego "
                "żywego AIS bez klucza, więc go nie udaję.",
                get_font(12), COLOR_TEXT_SECONDARY, w - 32,
                line_h=30, max_lines=6)
            return
        v = ships[self.selected_idx]
        type_lbl, col = ship_type_label(v["type_code"])
        d.text((x + 16, y + 8),
               canvas.fit_text(v["name"], get_font(14, bold=True),
                               w - 32),
               fill=COLOR_TEXT_PRIMARY, font=get_font(14, bold=True))
        sub = "%s · MMSI %s" % (type_lbl, v["mmsi"])
        if v["call"]:
            sub += " · %s" % v["call"]
        d.text((x + 16, y + 38),
               canvas.fit_text(sub, get_font(11), w - 32),
               fill=col, font=get_font(11, bold=True))
        d.line([(x + 16, y + 62), (x + w - 16, y + 62)],
               fill=COLOR_BORDER, width=1)
        age = None
        if v["ts_ms"]:
            age = max(0, int(time.time() - v["ts_ms"] / 1000.0))
        rows = [
            ("Prędkość:", "brak danych" if v["sog"] is None
             else "%.1f kn (%.1f km/h)"
             % (v["sog"], v["sog"] * 1.852)),
            ("Kurs COG:", "brak danych" if v["cog"] is None
             else "%.0f°" % v["cog"]),
            ("Status:", v["nav"]),
            ("Od środka akwenu:",
             "%.1f NM / %.0f km, namiar %03.0f°"
             % (v["dist_nm"], v["dist_nm"] * 1.852, v["bearing"])),
            ("Pozycja:", "%.4f°, %.4f°" % (v["lat"], v["lon"])),
            ("Cel wg AIS:", v["dest"] or "brak danych"),
            ("ETA wg AIS:", v["eta"] or "brak danych"),
            ("Wymiary:", "%s × %s m" % (v["length"], v["width"])
             if v["length"] and v["width"] else "brak danych"),
            ("Zanurzenie:", "%.1f m" % v["draught"]
             if v["draught"] else "brak danych"),
            ("IMO:", str(v["imo"]) if v["imo"] else "brak danych"),
            ("Pozycja sprzed:",
             "%d s" % age if age is not None else "brak danych"),
        ]
        ry = y + 72
        for lbl, val in rows:
            d.text((x + 16, ry), lbl, fill=COLOR_TEXT_SECONDARY,
                   font=get_font(11))
            d.text((x + 16, ry + 18),
                   canvas.fit_text(val, get_font(12, bold=True),
                                   w - 32),
                   fill=COLOR_TEXT_PRIMARY,
                   font=get_font(12, bold=True))
            ry += 38
            if ry > y + 490:
                break

    def _render_list(self, canvas, ships, x, y, w, h):
        d = canvas.draw
        d.text((x + 16, y + 10), "STATEK (najbliższe pierwsze)",
               fill=COLOR_TEXT_MUTED, font=get_font(10, bold=True))
        d.line([(x + 14, y + 32), (x + w - 14, y + 32)],
               fill=COLOR_BORDER, width=1)
        visible = 12
        total = len(ships)
        start = max(0, min(self.selected_idx - 5,
                           max(0, total - visible)))
        row_y = y + 42
        for idx in range(start, min(total, start + visible)):
            v = ships[idx]
            is_sel = idx == self.selected_idx
            _lbl, col = ship_type_label(v["type_code"])
            if is_sel:
                d.rounded_rectangle(
                    [(x + 10, row_y - 3), (x + w - 10, row_y + 29)],
                    radius=4, fill=(28, 42, 56),
                    outline=COLOR_CYBER_CYAN, width=1)
            d.ellipse([(x + 16, row_y + 8), (x + 26, row_y + 18)],
                      fill=col)
            d.text((x + 34, row_y + 4),
                   canvas.fit_text(v["name"], get_font(11, bold=is_sel),
                                   190),
                   fill=COLOR_TEXT_PRIMARY if is_sel
                   else COLOR_TEXT_SECONDARY,
                   font=get_font(11, bold=is_sel))
            dist = "%.0f NM" % v["dist_nm"]
            dw = d.textlength(dist, font=get_font(11))
            d.text((x + w - 16 - dw, row_y + 4), dist,
                   fill=COLOR_FLIPPER_AMBER, font=get_font(11))
            row_y += 36
        if total > visible:
            d.text((x + 16, y + h - 26),
                   "▲▼ %d/%d" % (self.selected_idx + 1, total),
                   fill=COLOR_TEXT_MUTED, font=get_font(10))

    def handle_input(self, event):
        ships = self._in_range()
        if event == "BTN_L1":
            self.zone_idx = (self.zone_idx - 1) % len(ZONES)
            self.selected_idx = 0
            self.selected_mmsi = None
            return True
        if event == "BTN_R1":
            self.zone_idx = (self.zone_idx + 1) % len(ZONES)
            self.selected_idx = 0
            self.selected_mmsi = None
            return True
        if event == "UP":
            if ships:
                self.selected_idx = (self.selected_idx - 1) % len(ships)
                self.selected_mmsi = ships[self.selected_idx]["mmsi"]
            return True
        if event == "DOWN":
            if ships:
                self.selected_idx = (self.selected_idx + 1) % len(ships)
                self.selected_mmsi = ships[self.selected_idx]["mmsi"]
            return True
        if event == "LEFT":
            self.range_idx = max(0, self.range_idx - 1)
            return True
        if event == "RIGHT":
            self.range_idx = min(len(self.range_levels) - 1,
                                 self.range_idx + 1)
            return True
        if event == "BTN_X":
            self.view_mode = 1 - self.view_mode
            return True
        if event == "BTN_A":
            self.view_mode = 0
            return True
        if event == "BTN_Y":
            self._spawn_fetch()
            return True
        return False
