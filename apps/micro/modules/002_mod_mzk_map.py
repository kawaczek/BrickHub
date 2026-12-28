"""
BrickDeck Module: Gorzów Wielkopolski Live Transit Map & Fleet Radar
Renders a real-time vector map of Gorzów with Warta river, tram lines, and live GPS vehicles.
"""

import math
import time
import ssl
import json
import urllib.request
import threading
from typing import List, Dict, Optional, Tuple

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED
)
from core.canvas import get_font
from PIL import Image, ImageDraw

API_VEHICLES_URL = "https://komunikacja.um.gorzow.pl/vm/main?command=planner&action=v"

# Geographic reference boundaries for Gorzów Wielkopolski
GORZOW_LAT_MIN = 52.700
GORZOW_LAT_MAX = 52.775
GORZOW_LON_MIN = 52.700  # Will use correct lon below
GORZOW_LON_MIN = 15.150
GORZOW_LON_MAX = 15.305

# River Warta geographic coordinates (East to West)
WARTA_COORDS = [
    (15.310, 52.715),
    (15.285, 52.722),
    (15.260, 52.727),
    (15.237, 52.729),  # Center / Most Staromiejski
    (15.215, 52.731),
    (15.185, 52.734),
    (15.150, 52.737)
]

# Major Tram line vector paths
TRAM_CORRIDOR_1 = [
    (15.295, 52.760),  # Silwana
    (15.275, 52.750),  # Walczaka
    (15.255, 52.742),  # Biskupa Pluty
    (15.238, 52.733),  # Katedra / Sikorskiego
    (15.210, 52.734),  # Brama Koszary
    (15.180, 52.737),  # Kostrzyńska
    (15.160, 52.738)   # Wieprzyce
]

TRAM_CORRIDOR_2 = [
    (15.230, 52.765),  # Piaski
    (15.233, 52.750),  # Chrobrego Północ
    (15.238, 52.733),  # Katedra
    (15.210, 52.734),  # Wieprzyce junction
    (15.160, 52.738)
]

LANDMARKS = [
    ("Centrum / Katedra", 15.238, 52.733),
    ("Silwana (Pętla)", 15.295, 52.760),
    ("Wieprzyce (Pętla)", 15.160, 52.738),
    ("Piaski (Pętla)", 15.230, 52.765),
    ("Górczyn", 15.265, 52.752),
    ("Zamoście", 15.238, 52.720),
    ("Dworzec Główny", 15.228, 52.728)
]


class MzkMapModule(BaseModule):
    name = "Mapa pojazdów MZK Gorzów"
    short_name = "MZK Mapa"
    icon = "◎"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.vehicles: List[Dict] = []
        self.selected_idx = 0
        self.filter_mode = 0  # 0: Wszystkie, 1: Tramwaje, 2: Autobusy
        self.filter_labels = ["Wszystkie", "Tramwaje", "Autobusy"]
        self.last_fetch_time = 0.0
        self.fetch_status = "Łączę z MZK…"
        self.fetch_ok = False
        self.fetch_failed = False
        self.selected_id = None
        self.pulse_phase = 0.0

        # Map Viewport Transform
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0

        # Background polling thread
        self.thread_running = False
        self.worker_thread: Optional[threading.Thread] = None

    def on_load(self):
        pass  # runner calls this on the tile screen: no network yet

    def on_activate(self):
        super().on_activate()
        if not self.thread_running:
            self.thread_running = True
            self.worker_thread = threading.Thread(
                target=self._poll_worker, daemon=True)
            self.worker_thread.start()

    def on_deactivate(self):
        super().on_deactivate()
        self.thread_running = False

    def get_hotkey_hints(self):
        filter_name = self.filter_labels[self.filter_mode]
        return [
            ("G/D", "Wóz"),
            ("L/P", "Mapa"),
            ("A", "Centruj"),
            ("B", filter_name),
            ("X/Y", "Zoom")
        ]

    def data_status(self):
        if self.fetch_ok and self.last_fetch_time:
            when = time.strftime(
                "%H:%M:%S", time.localtime(self.last_fetch_time))
            return ("Pojazdy MZK na żywo: pobrano %s, "
                    "odświeżanie co 5 s" % when, True)
        if self.last_fetch_time:
            when = time.strftime(
                "%H:%M:%S", time.localtime(self.last_fetch_time))
            return ("Brak połączenia z MZK, ostatni pobór %s"
                    % when, False)
        if self.fetch_failed:
            return ("Brak połączenia z MZK (Portal Pasażera). "
                    "Sprawdź Wi-Fi cegły.", False)
        return ("Łączę z MZK Gorzów (Portal Pasażera)…", True)

    def _poll_worker(self):
        """Poll Portal Pasazera vehicles every 5 s.

        Audit 2026-12-24: there is NO synthetic fleet any more.
        No connection means an honest empty map, not invented
        trams labelled as GPS.
        """
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        while self.thread_running:
            try:
                req = urllib.request.Request(
                    API_VEHICLES_URL,
                    headers={"User-Agent": "BrickDeck-MZK/1.0"})
                with urllib.request.urlopen(
                        req, context=ssl_ctx, timeout=4.5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if not isinstance(data, list):
                    raise ValueError("vehicles: not a list")
                vehicles = []
                for v in data:
                    try:
                        lat = float(v["lat"]); lon = float(v["lon"])
                    except Exception:
                        continue
                    if not (52.55 <= lat <= 52.90
                            and 14.95 <= lon <= 15.45):
                        continue  # outside Gorzow: bad fix
                    bearing = v.get("bearing")
                    try:
                        bearing = float(bearing)
                    except Exception:
                        bearing = None
                    # Live check 2026-12-24: the API sends
                    # bearing 0.0 for every vehicle, i.e. no
                    # heading data, not "all heading north".
                    if bearing == 0.0:
                        bearing = None
                    vehicles.append({
                        "id": str(v.get("id", "?")),
                        "lineLabel": str(v.get("lineLabel", "?")),
                        "type": (v.get("type") if v.get("type")
                                 in ("Tramwaj", "Autobus")
                                 else "Autobus"),
                        "lat": lat, "lon": lon,
                        "bearing": bearing,
                        "depid": v.get("depid"),
                    })
                # Stable order so the selection does not jump
                # between polls; keep the selected vehicle.
                vehicles.sort(key=lambda v: (
                    v["type"] != "Tramwaj",
                    (len(v["lineLabel"]), v["lineLabel"]),
                    v["id"]))
                self.vehicles = vehicles
                self.last_fetch_time = time.time()
                self.fetch_ok = True
                self.fetch_failed = False
                self.fetch_status = ("na żywo, %d wozów"
                                     % len(vehicles))
            except Exception:
                self.fetch_ok = False
                self.fetch_failed = True
                self.fetch_status = (
                    "brak połączenia, ostatni znany stan"
                    if self.vehicles else "brak połączenia z MZK")
            for _ in range(10):
                if not self.thread_running:
                    break
                time.sleep(0.5)

    def update(self, dt: float):
        self.pulse_phase = (self.pulse_phase + dt * 4.0) % (2 * math.pi)

    def _get_filtered_vehicles(self) -> List[Dict]:
        if self.filter_mode == 1:
            return [v for v in self.vehicles if v.get("type") == "Tramwaj"]
        elif self.filter_mode == 2:
            return [v for v in self.vehicles if v.get("type") == "Autobus"]
        return self.vehicles

    def _geo_to_map_px(self, lon: float, lat: float, map_x: int, map_y: int, map_w: int, map_h: int) -> Tuple[int, int]:
        """Convert GPS lat/lon to map screen pixel coordinates."""
        norm_x = (lon - GORZOW_LON_MIN) / (GORZOW_LON_MAX - GORZOW_LON_MIN)
        norm_y = (GORZOW_LAT_MAX - lat) / (GORZOW_LAT_MAX - GORZOW_LAT_MIN)

        cx = map_x + map_w // 2
        cy = map_y + map_h // 2

        px = map_x + int(norm_x * map_w)
        py = map_y + int(norm_y * map_h)

        # Apply zoom and pan around map center
        zx = int(cx + (px - cx + self.pan_x) * self.zoom)
        zy = int(cy + (py - cy + self.pan_y) * self.zoom)
        return zx, zy

    def render(self, canvas):
        # 1. Main Container Cards
        map_card_x = 32
        map_card_y = 66
        map_card_w = 644
        map_card_h = 634

        info_card_x = 690
        info_card_y = 66
        info_card_w = 302
        info_card_h = 634

        filtered_vehs = self._get_filtered_vehicles()
        if self.selected_id is not None:
            for i, v in enumerate(filtered_vehs):
                if v.get("id") == self.selected_id:
                    self.selected_idx = i
                    break
        if self.selected_idx >= len(filtered_vehs):
            self.selected_idx = max(0, len(filtered_vehs) - 1)
        if filtered_vehs:
            self.selected_id = filtered_vehs[
                self.selected_idx].get("id")

        trams_cnt = sum(1 for v in self.vehicles if v.get("type") == "Tramwaj")
        buses_cnt = sum(1 for v in self.vehicles if v.get("type") == "Autobus")

        # Map Card
        canvas.draw_card(
            map_card_x, map_card_y, map_card_w, map_card_h,
            title="POJAZDY MZK NA ŻYWO",
            subtitle=f"{self.fetch_status} | {self.zoom:.1f}x",
            border_color=self.accent_color
        )

        # Inner Map Canvas. Everything map-shaped is drawn on a
        # layer and cropped, so zoom/pan cannot paint over the
        # side panel (PIL has no clipping).
        mx = map_card_x + 12
        my = map_card_y + 48
        mw = map_card_w - 24
        mh = map_card_h - 60

        _layer = Image.new("RGBA", (canvas.width, canvas.height),
                           (0, 0, 0, 0))
        _real_draw = canvas.draw
        canvas.draw = ImageDraw.Draw(_layer)
        canvas.draw.rectangle([(mx, my), (mx + mw, my + mh)], fill=(12, 16, 22), outline=COLOR_BORDER, width=1)

        # Draw Grid Coordinates
        for gx in range(mx + 40, mx + mw, 60):
            canvas.draw.line([(gx, my), (gx, my + mh)], fill=(18, 26, 36), width=1)
        for gy in range(my + 40, my + mh, 60):
            canvas.draw.line([(mx, gy), (mx + mw, gy)], fill=(18, 26, 36), width=1)

        # Draw River Warta (Tactical Glowing Curve)
        warta_pts = [self._geo_to_map_px(lon, lat, mx, my, mw, mh) for lon, lat in WARTA_COORDS]
        for i in range(len(warta_pts) - 1):
            p1 = warta_pts[i]
            p2 = warta_pts[i + 1]
            canvas.draw.line([p1, p2], fill=(16, 80, 130), width=6)
            canvas.draw.line([p1, p2], fill=(30, 144, 255), width=2)

        # River label
        if len(warta_pts) > 3:
            rx, ry = warta_pts[3]
            rw_txt = "Rzeka Warta"
            rw_w = canvas.draw.textlength(rw_txt, font=get_font(10, bold=True))
            canvas.draw.text((min(max(rx - 30, mx + 4), mx + mw - rw_w - 4), ry + 24),
                             rw_txt, fill=(30, 144, 255), font=get_font(10, bold=True))

        # Draw Tram Tracks (Yellow/Amber dashed or solid)
        for corridor, c_col in [(TRAM_CORRIDOR_1, (200, 140, 20)), (TRAM_CORRIDOR_2, (180, 120, 20))]:
            t_pts = [self._geo_to_map_px(lon, lat, mx, my, mw, mh) for lon, lat in corridor]
            for i in range(len(t_pts) - 1):
                canvas.draw.line([t_pts[i], t_pts[i + 1]], fill=c_col, width=2)

        # Draw Landmarks
        font_land = get_font(10, bold=False)
        for name, lon, lat in LANDMARKS:
            lx, ly = self._geo_to_map_px(lon, lat, mx, my, mw, mh)
            if mx <= lx <= mx + mw and my <= ly <= my + mh:
                canvas.draw.ellipse([(lx - 3, ly - 3), (lx + 3, ly + 3)], fill=(100, 120, 150))
                name_w = canvas.draw.textlength(name, font=font_land)
                tx = lx + 8
                if tx + name_w > mx + mw - 4:
                    tx = lx - 8 - name_w
                tx = min(max(tx, mx + 4), mx + mw - name_w - 4)
                ty = min(max(ly - 8, my + 4), my + mh - 22)
                canvas.draw.text((tx, ty), name, fill=COLOR_TEXT_SECONDARY, font=font_land)

        # Draw Active Vehicles
        font_veh = get_font(11, bold=True)
        sel_veh = filtered_vehs[self.selected_idx] if filtered_vehs else None

        for idx, veh in enumerate(filtered_vehs):
            v_lat = veh.get("lat", 0.0)
            v_lon = veh.get("lon", 0.0)
            v_type = veh.get("type", "Autobus")
            v_line = str(veh.get("lineLabel", "?"))
            bearing = veh.get("bearing")

            vx, vy = self._geo_to_map_px(v_lon, v_lat, mx, my, mw, mh)

            # Skip if out of viewport bounds
            if not (mx - 20 <= vx <= mx + mw + 20 and my - 20 <= vy <= my + mh + 20):
                continue

            is_selected = (sel_veh and veh.get("id") == sel_veh.get("id"))
            is_tram = (v_type == "Tramwaj")

            marker_col = COLOR_FLIPPER_AMBER if is_tram else COLOR_CYBER_CYAN
            radius = 14 if is_selected else 11

            # Selected pulse animation
            if is_selected:
                pulse_r = radius + int(math.sin(self.pulse_phase) * 4) + 4
                canvas.draw.ellipse([(vx - pulse_r, vy - pulse_r), (vx + pulse_r, vy + pulse_r)],
                                    outline=COLOR_NEON_PINK, width=2)

            # Vehicle marker: pill sized to the line label
            # (a fixed circle hid 3-digit bus lines).
            pill_w = int(canvas.draw.textlength(
                v_line, font=font_veh)) + 12
            canvas.draw.rounded_rectangle(
                [(vx - pill_w // 2, vy - 11),
                 (vx + pill_w // 2, vy + 11)],
                radius=9, fill=marker_col,
                outline=COLOR_TEXT_PRIMARY, width=1)

            # Bearing Arrow (only when the API really sends one)
            if bearing:
                brad = math.radians(bearing - 90)
                ax = vx + int(math.cos(brad) * (radius + 6))
                ay = vy + int(math.sin(brad) * (radius + 6))
                canvas.draw.line([(vx, vy), (ax, ay)], fill=COLOR_TEXT_PRIMARY, width=2)

            # Line label inside/beside marker
            vl_w = canvas.draw.textlength(v_line, font=font_veh)
            canvas.draw.text((vx - vl_w / 2, vy - 8), v_line, fill=(10, 14, 20), font=font_veh)

        # Draw Compass Rose (N)
        canvas.draw.rectangle([(mx + mw - 62, my + 10), (mx + mw - 10, my + 44)], fill=(20, 26, 36), outline=COLOR_BORDER)
        n_w = canvas.draw.textlength("↑ N", font=get_font(12, bold=True))
        canvas.draw.text((mx + mw - 36 - n_w / 2, my + 18), "↑ N", fill=COLOR_CYBER_CYAN, font=get_font(12, bold=True))

        canvas.draw.text(
            (mx + 10, my + mh - 24),
            "Trasy tramwajowe i Warta: schemat",
            fill=COLOR_TEXT_MUTED, font=get_font(10))
        canvas.draw = _real_draw
        canvas.image.paste(
            _layer.crop((mx, my, mx + mw, my + mh)), (mx, my),
            _layer.crop((mx, my, mx + mw, my + mh)))
        if not filtered_vehs:
            msg = ("Brak połączenia z MZK. Sprawdź Wi-Fi cegły."
                   if self.fetch_failed and not self.vehicles
                   else "Łączę z MZK, pobieram pozycje pojazdów…"
                   if not self.fetch_ok
                   else "Brak pojazdów w tym filtrze.")
            canvas.text_box(mx + 24, my + 24, msg, get_font(14),
                            COLOR_TEXT_SECONDARY, mw - 48,
                            line_h=32, max_lines=3)

        # ----------------------------------------------------------------------
        # Right Panel: Fleet Stats & Selected Vehicle Inspector
        # ----------------------------------------------------------------------
        canvas.draw_card(
            info_card_x, info_card_y, info_card_w, info_card_h,
            title="WYBRANY POJAZD",
            border_color=COLOR_BORDER
        )

        ix = info_card_x + 16
        iy = info_card_y + 54

        # Selected Vehicle Card Box
        canvas.draw.rounded_rectangle([(ix, iy), (ix + info_card_w - 32, iy + 234)],
                                      radius=8, fill=(22, 28, 38), outline=COLOR_CYBER_CYAN, width=1)

        font_label = get_font(12, bold=False)
        font_val = get_font(13, bold=True)
        font_big = get_font(16, bold=True)

        if sel_veh:
            v_type = sel_veh.get("type", "Autobus")
            v_line = sel_veh.get("lineLabel", "?")
            v_id = sel_veh.get("id", "?")
            v_lat = sel_veh.get("lat", 0.0)
            v_lon = sel_veh.get("lon", 0.0)
            v_bearing = sel_veh.get("bearing")
            v_depid = sel_veh.get("depid", "N/A")

            woz_txt = f"Wóz #{v_id}"
            woz_w = canvas.draw.textlength(woz_txt, font=font_val)
            woz_x = ix + info_card_w - 44 - woz_w
            line_txt = canvas.fit_text(f"LINIA {v_line}", font_big,
                                       woz_x - ix - 20)
            canvas.draw.text((ix + 12, iy + 10), line_txt, fill=COLOR_FLIPPER_AMBER if v_type == "Tramwaj" else COLOR_CYBER_CYAN, font=font_big)
            canvas.draw.text((woz_x, iy + 16), woz_txt, fill=COLOR_TEXT_PRIMARY, font=font_val)

            canvas.draw.line([(ix + 12, iy + 46), (ix + info_card_w - 44, iy + 46)], fill=COLOR_BORDER, width=1)

            # Details table
            age = (time.time() - self.last_fetch_time
                   if self.last_fetch_time else None)
            items = [
                ("Typ:", v_type),
                ("Szer. geo.:", f"{v_lat:.5f}°"),
                ("Dł. geo.:", f"{v_lon:.5f}°"),
                ("Kurs:", ("brak danych" if v_bearing is None
                           else f"{v_bearing:.0f}°")),
                ("ID kursu:", str(v_depid) if v_depid else "brak"),
                ("Pozycja z:", ("przed chwilą" if age is not None
                                and age < 8 else
                                "sprzed %d s" % int(age)
                                if age is not None else "brak")),
            ]
            row_y = iy + 56
            for lbl, val in items:
                canvas.draw.text((ix + 12, row_y), lbl, fill=COLOR_TEXT_SECONDARY, font=font_label)
                canvas.draw.text((ix + 112, row_y),
                                 canvas.fit_text(str(val), font_val,
                                                 info_card_w - 44 - 112),
                                 fill=COLOR_TEXT_PRIMARY, font=font_val)
                row_y += 29
        else:
            canvas.text_box(
                ix + 16, iy + 40,
                "Brak pojazdów do wyświetlenia. "
                + ("Sprawdź Wi-Fi cegły." if self.fetch_failed
                   else "Czekam na dane z MZK…"),
                font_label, COLOR_TEXT_MUTED, info_card_w - 64,
                max_lines=4)

        # Vehicle List Header
        list_y = iy + 248
        canvas.draw.text((ix, list_y), f"POJAZDY ({len(filtered_vehs)})", fill=COLOR_CYBER_CYAN, font=get_font(13, bold=True))
        cnt_txt = f"T {trams_cnt} · A {buses_cnt}"
        cnt_w = canvas.draw.textlength(cnt_txt, font=font_label)
        canvas.draw.text((ix + info_card_w - 32 - cnt_w, list_y + 2), cnt_txt,
                         fill=COLOR_TEXT_SECONDARY, font=font_label)
        canvas.draw.line([(ix, list_y + 28), (ix + info_card_w - 32, list_y + 28)], fill=COLOR_BORDER, width=1)

        # Scrollable Vehicles List
        row_y = list_y + 38
        visible_rows = 7
        start_row = max(0, min(self.selected_idx - 3, len(filtered_vehs) - visible_rows))

        for idx in range(start_row, min(len(filtered_vehs), start_row + visible_rows)):
            veh = filtered_vehs[idx]
            is_active = (idx == self.selected_idx)
            v_type = veh.get("type", "Autobus")
            v_line = veh.get("lineLabel", "?")
            v_id = veh.get("id", "?")

            bg_col = (36, 46, 62) if is_active else (20, 24, 32)
            outline_col = COLOR_CYBER_CYAN if is_active else COLOR_BORDER

            canvas.draw.rounded_rectangle([(ix, row_y), (ix + info_card_w - 32, row_y + 30)],
                                          radius=5, fill=bg_col, outline=outline_col, width=1)

            t_mark = "T" if v_type == "Tramwaj" else "A"
            canvas.draw.text((ix + 8, row_y + 6),
                             canvas.fit_text(f"{t_mark} {v_line}", font_val, 82),
                             fill=COLOR_FLIPPER_AMBER if v_type == "Tramwaj" else COLOR_CYBER_CYAN, font=font_val)
            canvas.draw.text((ix + 100, row_y + 6),
                             canvas.fit_text(f"Wóz #{v_id}", font_label,
                                             info_card_w - 32 - 108),
                             fill=COLOR_TEXT_PRIMARY, font=font_label)

            row_y += 36

        if len(filtered_vehs) > visible_rows:
            hint = f"▲▼ D-Pad: {self.selected_idx + 1}/{len(filtered_vehs)}"
            canvas.draw.text((ix, row_y + 2),
                             canvas.fit_text(hint, font_label, info_card_w - 32),
                             fill=COLOR_TEXT_MUTED, font=font_label)

    def handle_input(self, event: str) -> bool:
        filtered_vehs = self._get_filtered_vehicles()
        if event == "UP":
            if self.selected_idx > 0:
                self.selected_idx -= 1
                self.selected_id = filtered_vehs[
                    self.selected_idx].get("id")
                return True
        elif event == "DOWN":
            if self.selected_idx < len(filtered_vehs) - 1:
                self.selected_idx += 1
                self.selected_id = filtered_vehs[
                    self.selected_idx].get("id")
                return True
        elif event == "LEFT":
            self.pan_x = min(420.0, self.pan_x + 40.0)
            return True
        elif event == "RIGHT":
            self.pan_x = max(-420.0, self.pan_x - 40.0)
            return True
        elif event == "BTN_A":
            # Center the map on the selected vehicle: with
            # zx = cx + (px - cx + pan) * zoom, pan = cx - px
            # puts the vehicle exactly in the middle.
            if 0 <= self.selected_idx < len(filtered_vehs):
                sel = filtered_vehs[self.selected_idx]
                mx, my, mw, mh = 44, 114, 620, 574
                norm_x = ((sel["lon"] - GORZOW_LON_MIN)
                          / (GORZOW_LON_MAX - GORZOW_LON_MIN))
                norm_y = ((GORZOW_LAT_MAX - sel["lat"])
                          / (GORZOW_LAT_MAX - GORZOW_LAT_MIN))
                px = mx + norm_x * mw
                py = my + norm_y * mh
                self.pan_x = max(-420.0, min(420.0,
                                             (mx + mw / 2) - px))
                self.pan_y = max(-420.0, min(420.0,
                                             (my + mh / 2) - py))
            return True
        elif event == "BTN_B":
            # Cycle filter
            self.filter_mode = (self.filter_mode + 1) % len(self.filter_labels)
            self.selected_idx = 0
            self.selected_id = None
            return True
        elif event == "BTN_X":
            # Zoom In
            self.zoom = min(3.0, self.zoom + 0.25)
            return True
        elif event == "BTN_Y":
            # Zoom Out
            self.zoom = max(0.6, self.zoom - 0.25)
            return True
        return False
