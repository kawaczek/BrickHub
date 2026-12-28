"""
BrickDeck Module: Desk Clock, Screensaver, Weather & MZK Gorzow Live Transit
Pulls REAL live GPS-tracked departures from MZK Gorzow Wielkopolski API:
https://komunikacja.um.gorzow.pl/vm/main?command=fs&action=departures&stop={id}
Also features Open-Meteo live weather for Gorzow and 3 animated background styles.
"""

import os
import ssl
import time
import json
import random
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
import urllib.request
from typing import List, Dict, Optional
from PIL import Image, ImageDraw, ImageFont

from core.module_base import BaseModule
from core.canvas import get_font
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED,
    COLOR_STATUS_OK, COLOR_STATUS_WARN, COLOR_NEON_PINK
)

ANIMATION_STYLES = ["starfield", "matrix", "synthwave"]

# Łukasz's stops first (ids verified live 2026-12-24, Portal
# Pasażera basicdata/mstops). Platform code in "code".
FAVORITE_STOPS = [
    {"name": "Przemysłowa Liceum", "id": "000000001088", "code": "866", "note": "dom"},
    {"name": "Przemysłowa Liceum", "id": "000000001299", "code": "0713", "note": "dom, z centrum"},
    {"name": "Katedra", "id": "000000000181", "code": "191", "note": "centrum, do domu"},
    {"name": "Katedra", "id": "000000000095", "code": "8", "note": "centrum, tramwaj"},
    {"name": "TPV", "id": "000000000059", "code": "502", "note": "praca, do miasta"},
    {"name": "TPV", "id": "000000000316", "code": "503", "note": "praca"},
    {"name": "Woskowa", "id": "000000000217", "code": "561", "note": "przy domu"},
    {"name": "AWF", "id": "000000000005", "code": "12", "note": "przesiadka"},
]

# Shift courses the departure board hides (verified route
# TPV -> Katedra -> home). stop code -> (line, HH:MM, dest)
SHIFT_COURSES = {
    "502": [("103", "14:13", "Strażacka (kurs zmianowy)"),
            ("100", "14:15", "Siedlice (kurs zmianowy)"),
            ("103", "22:14", "Strażacka (kurs zmianowy)"),
            ("100", "22:15", "Siedlice (kurs zmianowy)")],
    "191": [("103", "14:38", "Strażacka (kurs zmianowy)"),
            ("100", "14:44", "Siedlice (kurs zmianowy)")],
    "0713": [("100", "14:47", "Siedlice (kurs zmianowy)")],
    "561": [("103", "14:42", "Strażacka (kurs zmianowy)")],
}

KB_ROWS = ["1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"]


def mins_until(hhmm, now):
    """Minutes from now until a HH:MM departure, or None if past.

    The Portal Pasażera board returns only future departures,
    wrapping past midnight: at 15:57 the list for a stop ends
    with next-day 03:32, 04:17, 06:22... A naive subtraction
    makes 04:17 look 700 minutes in the past and sorting puts
    it first (the 2026-12-24 bug). So: a time more than 3 h
    behind the clock is tomorrow's course; a time up to 3 h
    behind is a genuinely past (stale) course and is dropped.
    One minute of grace keeps a just-due bus on the board.
    """
    try:
        h, m = int(hhmm[:2]), int(hhmm[3:5])
    except Exception:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    delta = (h * 60 + m) - (now.hour * 60 + now.minute)
    if delta < -180:
        delta += 1440  # after midnight, tomorrow
    if delta < -1:
        return None  # already gone
    return max(delta, 0)


def warsaw_now():
    """Current time in Gorzow, whatever the device timezone.

    Board clock times are Europe/Warsaw; mixing them with
    relative "X min" entries breaks sorting when the Brick
    clock is set to another zone (found in audit renders on
    a UTC VM). zoneinfo first, EU DST rule as fallback.
    """
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Warsaw")).replace(
            tzinfo=None)
    except Exception:
        utc = datetime.now(timezone.utc).replace(tzinfo=None)

        def last_sunday(year, month):
            d = datetime(year, month, 28)
            while d.weekday() != 6:
                d += timedelta(days=1)
            return d
        dst_start = last_sunday(utc.year, 3).replace(hour=1)
        dst_end = last_sunday(utc.year, 10).replace(hour=1)
        offset = 2 if dst_start <= utc < dst_end else 1
        return utc + timedelta(hours=offset)


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.replace("ł", "l").strip()


WEATHER_CODES = {
    0: ("Słonecznie", "☀"), 1: ("Przeważnie słonecznie", "☀"),
    2: ("Częściowe zachmurzenie", "☁"), 3: ("Pochmurno", "☁"),
    45: ("Mgła", "☁"), 48: ("Mgła osadzająca szron", "☁"),
    51: ("Lekka mżawka", "☂"), 53: ("Mżawka", "☂"),
    55: ("Gęsta mżawka", "☂"), 56: ("Marznąca mżawka", "☂"),
    57: ("Gęsta marznąca mżawka", "☂"),
    61: ("Lekki deszcz", "☂"), 63: ("Umiarkowany deszcz", "☂"),
    65: ("Ulewny deszcz", "☂"), 66: ("Marznący deszcz", "☂"),
    67: ("Silny marznący deszcz", "☂"),
    71: ("Lekki śnieg", "❄"), 73: ("Śnieg", "❄"),
    75: ("Śnieżyca", "❄"), 77: ("Ziarna śniegu", "❄"),
    80: ("Przelotny deszcz", "☂"), 81: ("Ulewa", "☂"),
    82: ("Gwałtowna ulewa", "⚡"), 85: ("Przelotny śnieg", "❄"),
    86: ("Silny przelotny śnieg", "❄"),
    95: ("Burza", "⚡"), 96: ("Burza z gradem", "⚡"),
    99: ("Silna burza z gradem", "⚡"),
}


class ClockModule(BaseModule):
    name = "Zegar, pogoda i MZK"
    short_name = "Zegar i MZK"
    icon = "◷"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.config_path = os.path.join(os.path.dirname(__file__), "..", "transit_config.json")
        self.config = self._load_config()

        self.anim_idx = ANIMATION_STYLES.index(self.config.get("animation_style", "starfield"))
        self.active_stop_idx = self.config.get("active_stop_idx", 0)

        # Weather state: None until Open-Meteo really answers.
        # (Audit 2026-12-24: invented 2.0 C / wind / smog values
        # were shown as if live before the first fetch.)
        self.weather_temp = None
        self.weather_code = None
        self.weather_wind = None
        self.weather_status_str = ""
        self.weather_time_str = ""
        self.last_weather_fetch = 0
        self._weather_busy = False
        self._transit_busy = False
        self.transit_failed = False

        # Live Transit (MZK Gorzow) State
        self.live_departures: List[Dict] = []
        self.last_transit_fetch = 0
        self.transit_status_str = "Laczenie z MZK Gorzow..."
        self.transit_ok = False
        self.transit_last_ok = 0
        self.weather_ok = False
        # Stop picker state
        self.picker = False
        self.picker_query = ""
        self.picker_zone = "list"   # list | kb
        self.picker_sel = 0
        self.kb_row = 0
        self.kb_col = 0
        self.all_stops = self._load_stops_cache()
        saved = self.config.get("active_stop")
        if saved and saved.get("id"):
            self.current_stop = saved
        else:
            stops = self.config.get("stops", [])
            self.current_stop = (stops[self.active_stop_idx % len(stops)]
                                 if stops else FAVORITE_STOPS[2])

        # Live air quality (Gorzow, Portal Pasazera aqsd):
        # None until fetched, never invented.
        self.smog_info = None
        self.smog_pm25 = None
        self.smog_pm10 = None
        self.smog_time_str = ""
        self.smog_ok = False

        # Background Animation Data
        self._init_starfield()
        self._init_matrix()

    def _load_config(self) -> dict:
        default_cfg = {
            "city": "Gorzow Wielkopolski",
            "coordinates": {"lat": 52.7333, "lon": 15.2333},
            "active_stop_idx": 0,
            "animation_style": "starfield",
            "stops": [
                {"name": "Katedra", "id": "000000000095", "code": "8"},
                {"name": "AWF", "id": "000000000005", "code": "12"},
                {"name": "Jagielly", "id": "000000000076", "code": "161"},
                {"name": "Dworzec Glowny", "id": "000000001264", "code": "118"},
                {"name": "Rondo Santockie", "id": "000000000023", "code": "421"},
                {"name": "Wieprzyce PKP", "id": "000000000127", "code": "545"}
            ]
        }
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    default_cfg.update(data)
            except Exception:
                pass
        return default_cfg

    def _init_starfield(self):
        """150 stars with 3D projection coordinates (x, y, z)."""
        self.stars = []
        for _ in range(150):
            self.stars.append([
                random.uniform(-500, 500),
                random.uniform(-350, 350),
                random.uniform(10, 800),
                random.uniform(8, 22)  # Speed
            ])

    def _init_matrix(self):
        """Matrix rain columns."""
        self.matrix_cols = 64
        self.matrix_drops = [random.randint(-40, 0) for _ in range(self.matrix_cols)]

    def on_activate(self):
        super().on_activate()
        self._spawn_weather()
        self._spawn_transit()

    def _spawn_weather(self):
        if self._weather_busy:
            return
        self._weather_busy = True
        self.last_weather_fetch = time.time()
        threading.Thread(target=self._fetch_weather_async,
                         daemon=True).start()

    def _spawn_transit(self):
        if self._transit_busy:
            return
        self._transit_busy = True
        self.last_transit_fetch = time.time()
        threading.Thread(target=self._fetch_mzk_live_async,
                         daemon=True).start()

    def _get_ssl_ctx(self):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _fetch_weather_async(self):
        try:
            coords = self.config.get(
                "coordinates", {"lat": 52.7333, "lon": 15.2333})
            lat = coords.get("lat", 52.7333)
            lon = coords.get("lon", 15.2333)
            url = ("https://api.open-meteo.com/v1/forecast?"
                   "latitude=%s&longitude=%s&current=temperature_2m,"
                   "weather_code,wind_speed_10m"
                   "&timezone=Europe%%2FWarsaw" % (lat, lon))
            req = urllib.request.Request(
                url, headers={"User-Agent": "BrickDeck/1.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cur = data["current"]
            # KeyError on a malformed reply -> honest failure,
            # no invented defaults.
            self.weather_temp = float(cur["temperature_2m"])
            self.weather_code = int(cur["weather_code"])
            self.weather_wind = float(cur["wind_speed_10m"])
            self.weather_status_str = WEATHER_CODES.get(
                self.weather_code,
                ("Kod pogody %d" % self.weather_code, "☁"))[0]
            raw_t = str(cur.get("time", ""))
            self.weather_time_str = (raw_t.split("T")[1][:5]
                                     if "T" in raw_t else "")
            self.weather_ok = True
        except Exception:
            self.weather_ok = False
        finally:
            self._weather_busy = False

    def _fetch_mzk_live_async(self):
        """Live departures, Portal Pasazera MZK Gorzow."""
        stop_id = self.current_stop.get("id", "000000000181")
        try:
            url = ("https://komunikacja.um.gorzow.pl/vm/main"
                   "?command=fs&action=departures&stop=" + stop_id)
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (TrimUI Brick)"})
            with urllib.request.urlopen(
                    req, context=self._get_ssl_ctx(),
                    timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if not isinstance(data, list):
                raise ValueError("departures: not a list")
            # The user may have picked another stop meanwhile;
            # a late answer for the old stop must not overwrite.
            if self.current_stop.get("id") != stop_id:
                return
            self.live_departures = [{
                "line": str(item.get("line", "")),
                "dest": str(item.get("destination", "")).strip(),
                "time": str(item.get("time", "")).strip(),
                "info": item.get("depInfo") or "",
            } for item in data if isinstance(item, dict)]
            self.transit_status_str = (
                "GPS LIVE: %d odjazdow" % len(self.live_departures))
            self.transit_ok = True
            self.transit_failed = False
            self.transit_last_ok = time.time()
        except Exception:
            if self.current_stop.get("id") == stop_id:
                self.transit_ok = False
                self.transit_failed = True
                self.transit_status_str = "Brak połączenia z MZK"
        finally:
            self._transit_busy = False
        self._fetch_air_quality()

    def _fetch_air_quality(self):
        """Median PM over the city sensors (aqsd), with its time."""
        try:
            url_aq = ("https://komunikacja.um.gorzow.pl/vm/main"
                      "?command=planner&action=aqsd")
            req_aq = urllib.request.Request(
                url_aq,
                headers={"User-Agent": "Mozilla/5.0 (TrimUI Brick)"})
            with urllib.request.urlopen(
                    req_aq, context=self._get_ssl_ctx(),
                    timeout=3.0) as r_aq:
                aq_data = json.loads(r_aq.read().decode("utf-8"))
            rows = [r for r in aq_data if isinstance(r, dict)
                    and r.get("pm2_5") is not None]
            if not rows:
                raise ValueError("aqsd: empty")

            def median(vals):
                vals = sorted(vals)
                n = len(vals)
                return (vals[n // 2] if n % 2
                        else (vals[n // 2 - 1] + vals[n // 2]) / 2.0)
            self.smog_pm25 = median(
                [float(r["pm2_5"]) for r in rows])
            pm10 = [float(r["pm10"]) for r in rows
                    if r.get("pm10") is not None]
            self.smog_pm10 = median(pm10) if pm10 else None
            # Worst info label present wins the headline.
            order = ["Bardzo dobry", "Dobry", "Umiarkowany",
                     "Dostateczny", "Zły", "Bardzo zły"]
            infos = [str(r.get("info", "")) for r in rows]
            known = [i for i in infos if i in order]
            self.smog_info = (max(known, key=order.index)
                              if known else (infos[0] or "?"))
            self.smog_time_str = str(rows[0].get("time", ""))[-5:]
            self.smog_ok = True
        except Exception:
            self.smog_ok = False

    def get_hotkey_hints(self):
        if self.picker:
            return [("D-Pad", "Wybór"), ("A", "Zatwierdź"),
                    ("X", "Szukaj"), ("Y", "Kasuj znak"),
                    ("B", "Wróć")]
        return [
            ("X", "Przystanek"),
            ("Y", "Animacja tła"),
            ("A", "Odśwież teraz")
        ]

    def data_status(self):
        if self.transit_ok and self.transit_last_ok:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.transit_last_ok))
            return ("MZK na żywo: pobrano %s, odświeżanie co 15 s"
                    % when, True)
        if self.transit_last_ok:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.transit_last_ok))
            return ("Brak połączenia z MZK, ostatni pobór %s; "
                    "kursy zmianowe TPV z rozkładu" % when, False)
        if self.transit_failed:
            return ("Brak połączenia z MZK (Portal Pasażera). "
                    "Sprawdź Wi-Fi cegły.", False)
        return ("Łączę z MZK Gorzów (Portal Pasażera)…", True)

    def update(self, dt: float):
        # 1. Update background animation
        anim = ANIMATION_STYLES[self.anim_idx]
        if anim == "starfield":
            for s in self.stars:
                s[2] -= s[3]
                if s[2] <= 5:
                    s[0] = random.uniform(-500, 500)
                    s[1] = random.uniform(-350, 350)
                    s[2] = 800
        elif anim == "matrix":
            for i in range(self.matrix_cols):
                self.matrix_drops[i] += 1
                if self.matrix_drops[i] > 40:
                    self.matrix_drops[i] = random.randint(-15, 0)

        # 2. Weather refresh check (every 15 min)
        now = time.time()
        if now - self.last_weather_fetch > 900:
            self._spawn_weather()
        # MZK departures refresh every 15 seconds
        if now - self.last_transit_fetch > 15:
            self._spawn_transit()

    def _render_background_animation(self, canvas):
        """Render chosen animated background effect."""
        anim = ANIMATION_STYLES[self.anim_idx]
        draw = canvas.draw

        if anim == "starfield":
            cx, cy = 512, 384
            for s in self.stars:
                k = 320.0 / max(s[2], 1.0)
                px = int(cx + s[0] * k)
                py = int(cy + s[1] * k)
                if 0 <= px < 1024 and 52 <= py < 716:
                    brightness = int(max(40, min(255, (1.0 - s[2] / 800.0) * 255)))
                    size = 2 if s[2] < 350 else 1
                    draw.rectangle([(px, py), (px + size, py + size)], fill=(brightness, brightness, brightness))

        elif anim == "matrix":
            chars = "0123456789ABCDEFabcdef<>=+*#"
            font_m = get_font(12, bold=False)
            for col in range(self.matrix_cols):
                x = col * 16
                head_y = self.matrix_drops[col] * 16
                for trail in range(12):
                    y = head_y - (trail * 16)
                    if 52 <= y < 716:
                        ch = chars[(col + trail + int(time.time())) % len(chars)]
                        if trail == 0:
                            draw.text((x, y), ch, fill=(240, 255, 240), font=font_m)
                        else:
                            alpha = int(max(20, (1.0 - trail / 12.0) * 180))
                            draw.text((x, y), ch, fill=(0, alpha, 40), font=font_m)

        elif anim == "synthwave":
            hy = 520
            draw.line([(0, hy), (1024, hy)], fill=COLOR_NEON_PINK, width=2)
            cx = 512
            for x in range(0, 1025, 64):
                draw.line([(x, 716), (cx + (x - cx) // 4, hy)], fill=(60, 20, 80), width=1)
            t_offset = int((time.time() * 40) % 30)
            for y_line in range(hy + 10, 716, 25):
                draw.line([(0, y_line + t_offset), (1024, y_line + t_offset)], fill=(80, 20, 100), width=1)

    def render(self, canvas):
        if self.picker:
            self._render_picker(canvas)
            return
        # 1. Background animation
        self._render_background_animation(canvas)

        draw = canvas.draw

        # 2. Top-Left Card: GIANT CLOCK & DATE (x=36, y=68, w=530, h=250)
        canvas.draw.rounded_rectangle(
            [(36, 68), (566, 318)],
            radius=12, fill=(18, 22, 30, 235), outline=COLOR_CYBER_CYAN, width=2
        )

        cur_time_str = warsaw_now().strftime("%H:%M:%S")
        # Polish always: the i18n default locale is English and
        # this board is for Lukasz in Gorzow.
        days = ["Poniedziałek", "Wtorek", "Środa", "Czwartek",
                "Piątek", "Sobota", "Niedziela"]
        months = ["stycznia", "lutego", "marca", "kwietnia", "maja",
                  "czerwca", "lipca", "sierpnia", "września",
                  "października", "listopada", "grudnia"]
        now_dt = warsaw_now().timetuple()
        day_str = days[now_dt.tm_wday]
        date_str = f"{day_str}, {now_dt.tm_mday} {months[now_dt.tm_mon - 1]} {now_dt.tm_year}"

        # Big Digital Clock Font (54pt)
        font_clock = get_font(54, bold=True)
        font_date = get_font(15, bold=False)
        draw.text((60, 95), cur_time_str, fill=COLOR_CYBER_CYAN, font=font_clock)
        draw.text((64, 185), canvas.fit_text(date_str, font_date, 478), fill=COLOR_TEXT_PRIMARY, font=font_date)

        # Mode hint under clock
        anim_name = ANIMATION_STYLES[self.anim_idx].upper()
        canvas.draw_badge(64, 250, f"Animacja tła: {anim_name} [Y]", bg_color=(28, 36, 48), text_color=COLOR_CYBER_CYAN)

        # 3. Top-Right Card: WEATHER WIDGET (x=584, y=68, w=404, h=250)
        canvas.draw.rounded_rectangle(
            [(584, 68), (988, 318)],
            radius=12, fill=(18, 22, 30, 235), outline=COLOR_FLIPPER_AMBER, width=2
        )

        font_w_title = get_font(12, bold=True)
        draw.text((604, 86), "POGODA: GORZÓW (Open-Meteo)",
                  fill=COLOR_FLIPPER_AMBER, font=font_w_title)
        draw.line([(584, 114), (988, 114)], fill=COLOR_BORDER, width=1)
        font_det = get_font(13, bold=False)
        if self.weather_temp is None:
            msg = ("Brak danych pogodowych. Sprawdź Wi-Fi cegły, "
                   "[A] ponawia pobranie."
                   if not self.weather_ok
                   and self.last_weather_fetch
                   and not self._weather_busy
                   else "Pobieram pogodę z Open-Meteo…")
            canvas.text_box(604, 140, msg, get_font(15),
                            COLOR_TEXT_SECONDARY, 364,
                            line_h=34, max_lines=3)
        else:
            font_temp = get_font(40, bold=True)
            icon_str = WEATHER_CODES.get(
                self.weather_code, ("", "☁"))[1]
            draw.text((604, 130),
                      "%s %+.1f °C" % (icon_str, self.weather_temp),
                      fill=COLOR_TEXT_PRIMARY, font=font_temp)
            stale = "" if self.weather_ok else " (ostatnie znane)"
            lines = [
                ("Warunki: %s%s" % (self.weather_status_str, stale),
                 COLOR_TEXT_PRIMARY),
                ("Wiatr: %.1f km/h" % self.weather_wind,
                 COLOR_TEXT_SECONDARY),
            ]
            wy = 196
            for wtxt, wcol in lines:
                draw.text((604, wy),
                          canvas.fit_text(wtxt, font_det, 364),
                          fill=wcol, font=font_det)
                wy += 28
        if self.smog_info is not None:
            smog_txt = ("Powietrze: %s (PM2.5 %.1f, %s)"
                        % (self.smog_info, self.smog_pm25,
                           self.smog_time_str))
            draw.text((604, 252),
                      canvas.fit_text(smog_txt, font_det, 364),
                      fill=COLOR_PHOSPHOR_GREEN, font=font_det)
        else:
            draw.text((604, 252), "Jakość powietrza: brak danych",
                      fill=COLOR_TEXT_MUTED, font=font_det)
        draw.text((604, 280), "[A] Odśwież pogodę i odjazdy",
                  fill=COLOR_TEXT_MUTED, font=font_det)

        # 4. Bottom Half: REAL MZK GORZOW TRANSIT DISPLAY (x=36, y=334, w=952, h=360)
        canvas.draw.rounded_rectangle(
            [(36, 334), (988, 694)],
            radius=12, fill=(14, 18, 24, 240), outline=COLOR_FLIPPER_AMBER, width=2
        )

        cur_stop = self.current_stop
        stop_name = cur_stop.get("name", "Katedra")
        alt_code = cur_stop.get("code", "")

        # Pulsing Red/Amber Live Indicator dot
        pulse = (int(time.time() * 2) % 2 == 0)
        dot_color = (255, 42, 109) if pulse else (80, 20, 40)
        draw.ellipse([(60, 356), (72, 368)], fill=dot_color)

        font_sip_title = get_font(16, bold=True)
        title_full = f"MZK GORZÓW WLKP. NA ŻYWO: [{stop_name.upper()} ({alt_code})]"
        draw.text((82, 352), canvas.fit_text(title_full, font_sip_title, 748), fill=COLOR_FLIPPER_AMBER, font=font_sip_title)

        canvas.draw_badge(850, 350, "Zmień [X]", bg_color=(36, 44, 58), text_color=COLOR_FLIPPER_AMBER)
        draw.line([(36, 384), (988, 384)], fill=COLOR_BORDER, width=1)

        # Table Column Headers
        font_th = get_font(12, bold=True)
        draw.text((60, 396), "LINIA", fill=COLOR_TEXT_SECONDARY, font=font_th)
        draw.text((180, 396), "KIERUNEK / PĘTLA DOCELOWA", fill=COLOR_TEXT_SECONDARY, font=font_th)
        draw.text((850, 396), "ODJAZD", fill=COLOR_TEXT_SECONDARY, font=font_th)
        draw.line([(36, 418), (988, 418)], fill=COLOR_BORDER, width=1)

        # Render departures
        font_line = get_font(18, bold=True)
        font_dest = get_font(16, bold=False)
        font_min = get_font(17, bold=True)

        # data-source line: where from, how fresh
        src_text, src_ok = self.data_status()
        draw.ellipse([(60, 424), (74, 438)],
                     fill=(63, 200, 90) if src_ok else (255, 150, 40))
        draw.text((86, 420), canvas.fit_text(src_text, get_font(12), 880),
                  fill=COLOR_TEXT_SECONDARY, font=get_font(12))
        row_y = 452
        display_deps = self._merged_departures()[:4]

        if not display_deps:
            if self.transit_ok:
                msg = ("Portal Pasażera nie pokazuje teraz "
                       "żadnych odjazdów z tego przystanku.")
            elif self.transit_failed:
                msg = ("Brak połączenia z MZK. Sprawdź Wi-Fi "
                       "cegły; [A] ponawia pobranie. Kursy "
                       "zmianowe TPV pokażę z rozkładu, jeśli "
                       "dotyczą tego przystanku.")
            else:
                msg = ("Łączę z MZK Gorzów, pobieram odjazdy "
                       "z GPS pojazdów…")
            canvas.text_box(60, 470, msg, font_dest,
                            COLOR_TEXT_SECONDARY, 900,
                            line_h=34, max_lines=3)
        else:
            for dep in display_deps:
                line_str = dep.get("line", "")
                dest_str = dep.get("dest", "")
                time_str = dep.get("time", "")

                # Line Badge
                canvas.draw.rounded_rectangle(
                    [(60, row_y), (140, row_y + 36)],
                    radius=6, fill=(48, 36, 12), outline=COLOR_FLIPPER_AMBER, width=2
                )
                line_txt = canvas.fit_text(line_str, font_line, 72)
                lw = draw.textlength(line_txt, font=font_line)
                draw.text((60 + (80 - lw) / 2, row_y + 5), line_txt,
                          fill=COLOR_FLIPPER_AMBER, font=font_line)

                # Destination
                draw.text((180, row_y + 8), canvas.fit_text(dest_str, font_dest, 500), fill=COLOR_TEXT_PRIMARY, font=font_dest)

                # Time: always say how long and, for clock
                # times, whether it is today or tomorrow --
                # a bare "04:17" caused the 2026-12-24 mix-up.
                mins = dep.get("mins", 0)
                if ">>>" in time_str or mins == 0:
                    blink_bg = (255, 42, 109) if pulse else (80, 20, 40)
                    canvas.draw_badge(700, row_y + 4, ">>> ZA CHWILĘ <<<", bg_color=blink_bg, text_color=(255, 255, 255))
                else:
                    if ":" in time_str:
                        now_hm = warsaw_now()
                        tomorrow = (mins > 180 and
                                    time_str[:5] <
                                    now_hm.strftime("%H:%M"))
                        if tomorrow:
                            label = "jutro %s" % time_str
                        elif mins <= 90:
                            label = "za %d min (%s)" % (mins, time_str)
                        else:
                            label = time_str
                    else:
                        label = time_str
                    time_txt = canvas.fit_text(label, font_min, 262)
                    tw = draw.textlength(time_txt, font=font_min)
                    draw.text((960 - tw, row_y + 8), time_txt,
                              fill=COLOR_FLIPPER_AMBER, font=font_min)

                draw.line([(60, row_y + 44), (960, row_y + 44)], fill=(28, 32, 42), width=1)
                row_y += 54


    # ------------------------------------------------ stop picker
    def _stops_cache_path(self):
        return os.path.join(os.path.dirname(__file__), "..",
                            "stops_cache.json")

    def _load_stops_cache(self):
        try:
            with open(self._stops_cache_path(), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
        return []

    def _fetch_all_stops_async(self):
        url = ("https://komunikacja.um.gorzow.pl/vm/main"
               "?command=basicdata&action=mstops")
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (TrimUI Brick)"})
            with urllib.request.urlopen(
                    req, context=self._get_ssl_ctx(), timeout=8.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            stops = [{"name": d.get("name", ""), "id": d.get("id", ""),
                      "code": str(d.get("alt_id", ""))}
                     for d in data if d.get("name") and d.get("id")]
            if stops:
                self.all_stops = stops
                try:
                    with open(self._stops_cache_path(), "w",
                              encoding="utf-8") as f:
                        json.dump(stops, f, ensure_ascii=False)
                except Exception:
                    pass
        except Exception:
            pass  # favorites still work offline

    def _picker_results(self):
        q = _norm(self.picker_query)
        if not q:
            return list(FAVORITE_STOPS), True
        pool = self.all_stops or list(FAVORITE_STOPS)
        hits = [st for st in pool if q in _norm(st["name"])]
        hits.sort(key=lambda st: (not _norm(st["name"]).startswith(q),
                                  len(st["name"]), st["name"],
                                  st["code"]))
        return hits[:60], False

    def _choose_stop(self, stop):
        self.current_stop = {"name": stop["name"], "id": stop["id"],
                             "code": str(stop.get("code", ""))}
        self.config["active_stop"] = self.current_stop
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=4)
        except Exception:
            pass
        self.picker = False
        self.live_departures = []
        self.transit_ok = False
        self.transit_failed = False
        self.transit_last_ok = 0
        self._spawn_transit()

    def _shift_departures(self):
        """Shift courses the board hides, as departure rows.

        Future only, like the live board: a shift course that
        already left is not shown again.
        """
        code = str(self.current_stop.get("code", ""))
        now = warsaw_now()
        rows = []
        for line, hhmm, dest in SHIFT_COURSES.get(code, []):
            mins = mins_until(hhmm, now)
            # Same-day shift courses up to 12 h ahead (evening
            # planning); tomorrow's are not shown yet.
            tomorrow = (mins is not None and mins > 180
                        and hhmm < now.strftime("%H:%M"))
            if mins is not None and mins <= 720 and not tomorrow:
                rows.append({"line": line, "dest": dest,
                             "time": hhmm, "mins": mins,
                             "shift": True})
        return rows

    def _merged_departures(self):
        now = warsaw_now()
        rows = []
        for dep in self.live_departures:
            t = str(dep.get("time", "")).strip()
            if t.endswith("min"):
                try:
                    mins = int(t.split()[0])
                except Exception:
                    continue
                if mins < 0:
                    continue
            elif ":" in t:
                mins = mins_until(t, now)
                if mins is None:
                    continue  # past course, drop it
            elif ">>>" in t:
                mins = 0
            else:
                continue  # unparseable board entry
            rows.append(dict(dep, mins=mins))
        for row in self._shift_departures():
            if not any(r["line"] == row["line"]
                       and abs(r["mins"] - row["mins"]) <= 2
                       for r in rows):
                rows.append(row)
        rows.sort(key=lambda r: r["mins"])
        return rows

    def _render_picker(self, canvas):
        draw = canvas.draw
        draw.rounded_rectangle([(36, 68), (988, 694)], radius=12,
                               fill=(14, 18, 24, 245),
                               outline=COLOR_FLIPPER_AMBER, width=2)
        title = get_font(17, bold=True)
        draw.text((60, 86), "WYBIERZ PRZYSTANEK MZK",
                  fill=COLOR_FLIPPER_AMBER, font=title)
        cur = self.current_stop
        draw.text((60, 124),
                  canvas.fit_text("Teraz: %s (peron %s)  •  X szuka, "
                                  "B wraca" % (cur.get("name", ""),
                                               cur.get("code", "")),
                                  get_font(13), 900),
                  fill=COLOR_TEXT_SECONDARY, font=get_font(13))
        # search box
        draw.rounded_rectangle([(60, 158), (964, 210)], radius=8,
                               fill=(24, 30, 42),
                               outline=COLOR_CYBER_CYAN
                               if self.picker_zone == "kb"
                               else COLOR_BORDER, width=2)
        q = self.picker_query or "wpisz nazwę, np. Katedra…"
        draw.text((80, 170), canvas.fit_text(q, get_font(16, bold=True), 860),
                  fill=COLOR_TEXT_PRIMARY if self.picker_query
                  else COLOR_TEXT_MUTED, font=get_font(16, bold=True))
        results, favorites = self._picker_results()
        self.picker_sel = max(0, min(self.picker_sel,
                                     max(0, len(results) - 1)))
        label = ("ULUBIONE PRZYSTANKI" if favorites else
                 "WYNIKI: %d" % len(results))
        if not favorites and not self.all_stops:
            label += "  (brak listy z sieci, szukam w ulubionych)"
        draw.text((60, 226), label, fill=COLOR_CYBER_CYAN,
                  font=get_font(13, bold=True))
        # results list, window follows selection
        visible = 6
        start = max(0, min(self.picker_sel - visible + 1,
                           max(0, len(results) - visible)))
        if self.picker_sel < start:
            start = self.picker_sel
        y = 262
        for i in range(start, min(len(results), start + visible)):
            st = results[i]
            sel = i == self.picker_sel and self.picker_zone == "list"
            if sel:
                draw.rounded_rectangle([(52, y - 4), (972, y + 44)],
                                       radius=8, fill=(0, 84, 150))
            star = "★ " if favorites else ""
            note = ("  •  " + st["note"]) if st.get("note") else ""
            draw.text((72, y), canvas.fit_text(
                "%s%s%s" % (star, st["name"], note),
                get_font(15, bold=sel), 700),
                fill=COLOR_TEXT_PRIMARY, font=get_font(15, bold=sel))
            code = "peron %s" % st.get("code", "")
            cw = draw.textlength(code, font=get_font(13))
            draw.text((952 - cw, y + 3), code,
                      fill=COLOR_TEXT_SECONDARY, font=get_font(13))
            y += 52
        if not results:
            canvas.text_box(72, 280,
                            "Nie ma przystanku o tej nazwie. "
                            "Kasuj znaki Y albo szukaj krócej.",
                            get_font(14), COLOR_TEXT_SECONDARY, 880,
                            line_h=34, max_lines=2)
        if len(results) > visible:
            draw.text((60, y + 2),
                      "▲▼ %d/%d" % (self.picker_sel + 1, len(results)),
                      fill=COLOR_TEXT_SECONDARY, font=get_font(12))
        # on-screen keyboard
        if self.picker_zone == "kb":
            key_w, gap = 82, 6
            top = 694 - 4 * 46 - 8
            draw.rounded_rectangle([(44, top - 8), (980, 694)],
                                   radius=10, fill=(16, 20, 28),
                                   outline=COLOR_CYBER_CYAN, width=2)
            for r, row in enumerate(KB_ROWS):
                x = 60
                for c, ch in enumerate(row):
                    sel = r == self.kb_row and c == self.kb_col
                    yy = top + r * 46
                    draw.rounded_rectangle(
                        [(x, yy), (x + key_w, yy + 40)], radius=6,
                        fill=(0, 84, 150) if sel else (28, 34, 46),
                        outline=COLOR_BORDER, width=1)
                    tw = draw.textlength(ch, font=get_font(15, bold=True))
                    draw.text((x + (key_w - tw) / 2, yy + 7), ch,
                              fill=COLOR_TEXT_PRIMARY,
                              font=get_font(15, bold=True))
                    x += key_w + gap
        else:
            draw.text((60, 640),
                      "X: szukaj po nazwie   A: wybierz   B: wróć",
                      fill=COLOR_TEXT_SECONDARY, font=get_font(13))

    def handle_input(self, event: str) -> bool:
        if self.picker:
            return self._picker_input(event)
        if event == "BTN_X":
            self.picker = True
            self.picker_zone = "list"
            self.picker_sel = 0
            if not self.all_stops:
                threading.Thread(target=self._fetch_all_stops_async,
                                 daemon=True).start()
            return True
        elif event == "BTN_Y":
            self.anim_idx = (self.anim_idx + 1) % len(ANIMATION_STYLES)
            self.config["animation_style"] = ANIMATION_STYLES[self.anim_idx]
            return True
        elif event == "BTN_A":
            self._spawn_weather()
            self._spawn_transit()
            return True
        return False

    def _picker_input(self, event):
        results, _fav = self._picker_results()
        if event == "BTN_B":
            if self.picker_zone == "kb":
                self.picker_zone = "list"
            else:
                self.picker = False
            return True
        if event == "BTN_X":
            self.picker_zone = "kb" if self.picker_zone == "list" else "list"
            return True
        if event == "BTN_Y":
            self.picker_query = self.picker_query[:-1]
            self.picker_sel = 0
            return True
        if self.picker_zone == "kb":
            row = KB_ROWS[self.kb_row]
            if event == "LEFT":
                self.kb_col = (self.kb_col - 1) % len(row)
            elif event == "RIGHT":
                self.kb_col = (self.kb_col + 1) % len(row)
            elif event == "UP":
                self.kb_row = (self.kb_row - 1) % len(KB_ROWS)
                self.kb_col = min(self.kb_col,
                                  len(KB_ROWS[self.kb_row]) - 1)
            elif event == "DOWN":
                self.kb_row = (self.kb_row + 1) % len(KB_ROWS)
                self.kb_col = min(self.kb_col,
                                  len(KB_ROWS[self.kb_row]) - 1)
            elif event == "BTN_A":
                self.picker_query += KB_ROWS[self.kb_row][self.kb_col]
                self.picker_sel = 0
            return True
        # list zone
        if event == "UP":
            self.picker_sel = max(0, self.picker_sel - 1)
        elif event == "DOWN":
            self.picker_sel = min(max(0, len(results) - 1),
                                  self.picker_sel + 1)
        elif event == "BTN_A" and results:
            self._choose_stop(results[self.picker_sel])
        return True
