"""
BrickDeck Module: Earthquakes (mod_seismo.py)

Real data only: USGS GeoJSON feed, magnitude 2.5+ past day
(earthquake.usgs.gov). No seeded example quakes, no fake drum
seismograph: the chart plots the real events (magnitude vs
time). The USGS "tsunami" flag means the event is in a region
evaluated for tsunami potential — it is NOT a PTWC alert, and
the screen says so. Distances are from Gorzów Wielkopolski.

Audit 2026-12-24: the old version seeded six invented quakes
(including a fake M6.8 Japan tsunami alert) and drew random
noise labelled as a seismograph station "GORZ / PL" with a
made-up PGV value.
"""

import math
import time
import json
import threading
import urllib.request

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_NEON_PINK, COLOR_BORDER, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED, COLOR_STATUS_ERR,
)
from core.canvas import get_font

FEED_URL = ("https://earthquake.usgs.gov/earthquakes/feed/"
            "v1.0/summary/2.5_day.geojson")
GORZOW_LAT, GORZOW_LON = 52.73, 15.23


def haversine_km(lat1, lon1, lat2, lon2):
    radius = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1))
         * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def parse_geojson(data):
    """USGS GeoJSON -> (quakes newest first, generated epoch)."""
    if isinstance(data, (bytes, bytearray)):
        data = data.decode("utf-8")
    if isinstance(data, str):
        data = json.loads(data)
    generated = data.get("metadata", {}).get("generated", 0) / 1000.0
    quakes = []
    for feat in data.get("features", []):
        prop = feat.get("properties", {}) or {}
        coords = (feat.get("geometry", {}) or {}).get(
            "coordinates") or []
        if len(coords) < 2 or prop.get("mag") is None:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        depth = float(coords[2]) if len(coords) > 2 \
            and coords[2] is not None else None
        quakes.append({
            "mag": float(prop["mag"]),
            "mag_type": prop.get("magType") or "",
            "place": str(prop.get("place") or "brak nazwy miejsca"),
            "lat": lat, "lon": lon, "depth_km": depth,
            "time": float(prop.get("time") or 0) / 1000.0,
            "tsunami_flag": int(prop.get("tsunami") or 0),
            "alert": prop.get("alert"),
            "felt": prop.get("felt"),
            "dist_km": haversine_km(GORZOW_LAT, GORZOW_LON,
                                    lat, lon),
        })
    quakes.sort(key=lambda q: -q["time"])
    return quakes, generated


class SeismoModule(BaseModule):
    name = "Earthquakes USGS"
    short_name = "Trzęsienia"
    icon = "M"
    accent_color = COLOR_NEON_PINK

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.mag_filter_idx = 0     # 0: M2.5+, 1: M4.5+, 2: M6.0+
        self.selected = 0
        self.quakes = []            # empty until USGS answers
        self.generated_at = 0.0
        self.fetched_at = 0.0
        self.error = ""
        self.fetching = False
        self._stop = False
        self._thread = None

    # ---------------------------------------------------------- data
    def on_load(self):
        self._start_polling()

    def on_activate(self):
        super().on_activate()
        self._start_polling()

    def on_deactivate(self):
        super().on_deactivate()
        self._stop = True

    def _start_polling(self):
        if self._thread and self._thread.is_alive():
            self._stop = False
            return
        self._stop = False
        self._thread = threading.Thread(target=self._poll,
                                        daemon=True)
        self._thread.start()

    def _poll(self):
        while not self._stop:
            self._fetch()
            for _ in range(240):        # ~120 s
                if self._stop:
                    return
                time.sleep(0.5)

    def _fetch(self):
        if self.fetching:
            return
        self.fetching = True
        try:
            req = urllib.request.Request(
                FEED_URL, headers={"User-Agent": "BrickDeck/2.0"})
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                quakes, generated = parse_geojson(resp.read())
            self.quakes = quakes
            self.generated_at = generated
            self.fetched_at = time.time()
            self.error = ""
            self.selected = max(0, min(self.selected,
                                       len(self._filtered()) - 1))
        except Exception:
            self.error = ("Brak połączenia z USGS. Sprawdź Wi-Fi "
                          "i naciśnij [A], aby ponowić.")
        finally:
            self.fetching = False

    # Kept for tests / external callers.
    def load_geojson_data(self, data):
        self.quakes, self.generated_at = parse_geojson(data)
        self.fetched_at = time.time()
        self.error = ""

    def data_status(self):
        if self.fetched_at:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.fetched_at))
            return ("USGS: %d trzęsień M2,5+ z ostatniej doby, "
                    "pobrane o %s." % (len(self.quakes), when),
                    not self.error)
        return ("USGS: jeszcze nie pobrano danych. "
                "Potrzebny internet.", False)

    def _filtered(self):
        thresh = [2.5, 4.5, 6.0][self.mag_filter_idx]
        return [q for q in self.quakes if q["mag"] >= thresh]

    # ---------------------------------------------------------- input
    def get_hotkey_hints(self):
        labels = ["Filtr M2,5+", "Filtr M4,5+", "Filtr M6,0+"]
        return [
            ("D-Pad G/D", "Wybór"),
            ("A", "Odśwież USGS"),
            ("X", labels[self.mag_filter_idx]),
        ]

    def update(self, dt):
        pass

    def handle_input(self, event):
        if event == "BTN_X":
            self.mag_filter_idx = (self.mag_filter_idx + 1) % 3
            self.selected = 0
            return True
        if event == "BTN_A":
            threading.Thread(target=self._fetch, daemon=True).start()
            return True
        if event == "UP":
            self.selected = max(0, self.selected - 1)
            return True
        if event == "DOWN":
            self.selected = min(max(0, len(self._filtered()) - 1),
                                self.selected + 1)
            return True
        return False

    # ---------------------------------------------------------- render
    def render(self, canvas):
        quakes = self._filtered()
        flagged = sum(1 for q in self.quakes if q["tsunami_flag"])
        if self.fetched_at:
            subtitle = ("%d zdarzeń M2,5+ / dobę  •  filtr: %d"
                        % (len(self.quakes), len(quakes)))
        else:
            subtitle = "łączę z USGS..."
        canvas.draw_card(x=24, y=60, w=976, h=652,
                         title="TRZĘSIENIA ZIEMI (USGS)",
                         subtitle=subtitle,
                         border_color=self.accent_color)
        f_title = get_font(12, bold=True)
        f_body = get_font(11)
        f_bold = get_font(11, bold=True)

        # Left: real magnitude-vs-time chart + selected details
        sx, sy, sw, sh = 40, 112, 436, 584
        canvas.draw.rounded_rectangle(
            [(sx, sy), (sx + sw, sy + sh)], radius=10,
            fill=(14, 18, 24), outline=COLOR_BORDER, width=1)
        canvas.draw.text((sx + 16, sy + 12),
                         "MAGNITUDA W CZASIE (24 H)",
                         fill=COLOR_PHOSPHOR_GREEN, font=f_title)
        canvas.draw.line([(sx + 16, sy + 40), (sx + sw - 16, sy + 40)],
                         fill=COLOR_BORDER, width=1)
        chart_x, chart_y = sx + 44, sy + 58
        chart_w, chart_h = sw - 64, 188
        canvas.draw.rectangle(
            [(chart_x, chart_y), (chart_x + chart_w,
                                  chart_y + chart_h)],
            fill=(10, 14, 18), outline=(30, 42, 54), width=1)
        now = time.time()
        for mag in (3, 4, 5, 6, 7):
            gy = chart_y + chart_h - int((mag - 2.0) / 6.0 * chart_h)
            if chart_y <= gy <= chart_y + chart_h:
                canvas.draw.line([(chart_x, gy),
                                  (chart_x + chart_w, gy)],
                                 fill=(18, 26, 36), width=1)
                canvas.draw.text((sx + 12, gy - 9), "M%d" % mag,
                                 fill=COLOR_TEXT_MUTED, font=f_body)
        for hours_ago in (24, 18, 12, 6, 0):
            gx = chart_x + int((24 - hours_ago) / 24.0 * chart_w)
            canvas.draw.line([(gx, chart_y), (gx, chart_y + chart_h)],
                             fill=(18, 26, 36), width=1)
            label = "teraz" if hours_ago == 0 else "-%dh" % hours_ago
            anchor = "ra" if hours_ago == 0 else "ma"
            canvas.draw.text((gx, chart_y + chart_h + 6), label,
                             fill=COLOR_TEXT_MUTED, font=f_body,
                             anchor=anchor)
        sel_q = quakes[self.selected] if quakes else None
        for q in self.quakes:
            age_h = (now - q["time"]) / 3600.0
            if age_h < 0 or age_h > 24:
                continue
            px = chart_x + int((24 - age_h) / 24.0 * chart_w)
            py = chart_y + chart_h - int(
                max(0.0, min(1.0, (q["mag"] - 2.0) / 6.0)) * chart_h)
            col = (COLOR_NEON_PINK if q["mag"] >= 6.5 else
                   COLOR_STATUS_ERR if q["mag"] >= 5.0 else
                   COLOR_FLIPPER_AMBER if q["mag"] >= 4.0
                   else COLOR_CYBER_CYAN)
            r = 7 if q is sel_q else 4
            canvas.draw.ellipse([(px - r, py - r), (px + r, py + r)],
                                fill=col,
                                outline=(255, 255, 255)
                                if q is sel_q else None, width=2)
        if not self.quakes:
            msg = self.error or "Pobieram dane z USGS..."
            canvas.text_box(sx + 16, chart_y + 70, msg, f_body,
                            COLOR_TEXT_SECONDARY, sw - 32,
                            line_h=22, max_lines=4)

        # Selected quake details (real fields only)
        dy = chart_y + chart_h + 42
        canvas.draw.text((sx + 16, dy), "WYBRANE ZDARZENIE",
                         fill=COLOR_FLIPPER_AMBER, font=f_title)
        dy += 30
        if sel_q:
            when = time.strftime("%d.%m %H:%M",
                                 time.localtime(sel_q["time"]))
            mins = int((now - sel_q["time"]) / 60)
            ago = ("%d min temu" % mins if mins < 120
                   else "%.1f godz. temu" % (mins / 60.0))
            rows = [
                "M%.1f %s — %s" % (sel_q["mag"], sel_q["mag_type"],
                                   sel_q["place"]),
                "Czas: %s (%s)" % (when, ago),
                "Głębokość: %s" % (
                    "%.0f km" % sel_q["depth_km"]
                    if sel_q["depth_km"] is not None else "brak"),
                "Odległość od Gorzowa: %.0f km" % sel_q["dist_km"],
                "Pozycja: %.2f°, %.2f°" % (sel_q["lat"],
                                           sel_q["lon"]),
            ]
            if sel_q["alert"]:
                rows.append("Poziom alertu USGS (PAGER): %s"
                            % sel_q["alert"])
            if sel_q["felt"]:
                rows.append("Zgłoszenia odczucia: %d"
                            % sel_q["felt"])
            for row in rows:
                dy = canvas.text_box(sx + 16, dy, row, f_body,
                                     COLOR_TEXT_PRIMARY, sw - 32,
                                     line_h=22, max_lines=2) + 4
        else:
            canvas.text_box(
                sx + 16, dy,
                "Brak zdarzeń dla tego filtra. [X] zmienia filtr, "
                "[A] pobiera ponownie z USGS.",
                f_body, COLOR_TEXT_SECONDARY, sw - 32,
                line_h=22, max_lines=3)
            dy += 76

        # Tsunami-flag honesty box, pinned to panel bottom
        box_h = 104
        box_y = sy + sh - 16 - box_h
        canvas.draw.rounded_rectangle(
            [(sx + 16, box_y), (sx + sw - 16, box_y + box_h)],
            radius=8, fill=(18, 24, 34), outline=COLOR_BORDER,
            width=1)
        canvas.draw.text((sx + 30, box_y + 12),
                         "FLAGA TSUNAMI USGS: %d zdarzeń" % flagged,
                         fill=COLOR_CYBER_CYAN, font=f_title)
        canvas.text_box(
            sx + 30, box_y + 42,
            "Flaga USGS oznacza region do oceny tsunami. "
            "To NIE jest alert PTWC ani ostrzeżenie dla Polski.",
            f_body, COLOR_TEXT_SECONDARY, sw - 60,
            line_h=22, max_lines=3)

        # Right: scrollable list, selection always visible
        qx, qy, qw, qh = 492, 112, 492, 584
        canvas.draw.rounded_rectangle(
            [(qx, qy), (qx + qw, qy + qh)], radius=10,
            fill=(16, 20, 28), outline=COLOR_BORDER, width=1)
        canvas.draw.text((qx + 16, qy + 12), "OSTATNIE TRZĘSIENIA",
                         fill=COLOR_FLIPPER_AMBER, font=f_title)
        filt = ["Filtr: M2,5+", "Filtr: M4,5+",
                "Filtr: M6,0+"][self.mag_filter_idx]
        canvas.draw.text((qx + qw - 16, qy + 12), filt,
                         fill=COLOR_TEXT_SECONDARY, font=f_bold,
                         anchor="ra")
        canvas.draw.line([(qx + 16, qy + 40), (qx + qw - 16, qy + 40)],
                         fill=COLOR_BORDER, width=1)
        if quakes:
            self.selected = max(0, min(len(quakes) - 1,
                                       self.selected))
            visible = 5
            start_i = max(0, min(self.selected - visible // 2,
                                 len(quakes) - visible))
            card_h, gap = 88, 8
            ly = qy + 54
            for idx in range(start_i,
                             min(len(quakes), start_i + visible)):
                q = quakes[idx]
                is_sel = idx == self.selected
                mag = q["mag"]
                mag_col = (COLOR_NEON_PINK if mag >= 6.5 else
                           COLOR_STATUS_ERR if mag >= 5.0 else
                           COLOR_FLIPPER_AMBER if mag >= 4.0
                           else COLOR_CYBER_CYAN)
                canvas.draw.rounded_rectangle(
                    [(qx + 16, ly), (qx + qw - 16, ly + card_h)],
                    radius=6,
                    fill=(26, 36, 50) if is_sel else (20, 26, 36),
                    outline=COLOR_CYBER_CYAN if is_sel
                    else COLOR_BORDER,
                    width=2 if is_sel else 1)
                canvas.draw.rounded_rectangle(
                    [(qx + 28, ly + 14), (qx + 108, ly + card_h - 14)],
                    radius=6, fill=(14, 18, 24), outline=mag_col,
                    width=2)
                canvas.draw.text((qx + 68, ly + card_h // 2),
                                 "M%.1f" % mag, fill=mag_col,
                                 font=get_font(15, bold=True),
                                 anchor="mm")
                tx = qx + 122
                tw = qw - 122 - 28
                canvas.draw.text(
                    (tx, ly + 10),
                    canvas.fit_text(q["place"],
                                    get_font(12, bold=True), tw),
                    fill=COLOR_TEXT_PRIMARY,
                    font=get_font(12, bold=True))
                depth = ("%.0f km" % q["depth_km"]
                         if q["depth_km"] is not None else "brak")
                canvas.draw.text(
                    (tx, ly + 36),
                    canvas.fit_text(
                        "Głębokość %s  •  od Gorzowa %.0f km"
                        % (depth, q["dist_km"]), f_body, tw),
                    fill=COLOR_TEXT_SECONDARY, font=f_body)
                mins = int((now - q["time"]) / 60)
                ago = ("%d min temu" % mins if mins < 120
                       else "%.1f godz. temu" % (mins / 60.0))
                canvas.draw.text(
                    (tx, ly + 60),
                    canvas.fit_text(
                        "%s  •  %.1f°, %.1f°"
                        % (ago, q["lat"], q["lon"]), f_body, tw),
                    fill=COLOR_TEXT_MUTED, font=f_body)
                ly += card_h + gap
            pos = "%d / %d" % (self.selected + 1, len(quakes))
            if start_i > 0:
                pos = "▲ " + pos
            if start_i + visible < len(quakes):
                pos += " ▼"
        else:
            msg = (self.error if self.error else
                   "Brak zdarzeń M%.1f+ w ostatniej dobie "
                   "według USGS. [X] zmienia filtr."
                   % [2.5, 4.5, 6.0][self.mag_filter_idx]
                   if self.fetched_at else
                   "Pobieram listę trzęsień z USGS...")
            canvas.text_box(qx + 16, qy + 64, msg, get_font(12),
                            COLOR_TEXT_SECONDARY, qw - 32,
                            line_h=24, max_lines=5)
            pos = "0 / 0"
        canvas.draw.text((qx + 16, qy + qh - 34),
                         "[D-Pad G/D] Wybór  •  [X] Filtr",
                         fill=COLOR_CYBER_CYAN, font=f_bold)
        canvas.draw.text((qx + qw - 16, qy + qh - 34), pos,
                         fill=COLOR_TEXT_SECONDARY, font=f_bold,
                         anchor="ra")
