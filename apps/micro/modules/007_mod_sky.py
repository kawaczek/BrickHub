# -*- coding: utf-8 -*-
"""
BrickDeck Module: Planetarium i ISS.

Stars, Sun and Moon positions are computed locally
(approximate astronomy, good to a degree or so). The ISS
position is real, from wheretheiss.at; its azimuth/elevation
for the chosen city is computed from that position.

Audit 2026-12-24: the old module showed invented ISS passes
("today 21:14 UTC, mag -3.4") and a constant Moon distance,
used a sidereal-time formula with no epoch offset (stars in
the wrong place) and drew the Moon terminator mirrored.
Pass predictions need fresh TLE data, so none are shown.
"""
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

CITIES = [
    {"name": "Gorzów Wlkp.", "lat": 52.7333, "lon": 15.2333},
    {"name": "Warszawa", "lat": 52.2297, "lon": 21.0122},
    {"name": "Londyn", "lat": 51.5074, "lon": -0.1278},
    {"name": "Nowy Jork", "lat": 40.7128, "lon": -74.0060},
    {"name": "Tokio", "lat": 35.6762, "lon": 139.6503},
    {"name": "Sydney", "lat": -33.8688, "lon": 151.2093},
]

# Bright stars: RA hours, Dec degrees, magnitude (J2000 approx)
STARS = [
    ("Polaris", 2.530, 89.26, 1.98), ("Syriusz", 6.752, -16.72, -1.46),
    ("Wega", 18.616, 38.78, 0.03), ("Betelgeza", 5.919, 7.41, 0.50),
    ("Rigel", 5.242, -8.20, 0.13), ("Aldebaran", 4.599, 16.51, 0.86),
    ("Arktur", 14.261, 19.18, -0.05), ("Altair", 19.846, 8.87, 0.76),
    ("Deneb", 20.690, 45.28, 1.25), ("Kapella", 5.278, 45.99, 0.08),
    ("Antares", 16.490, -26.43, 1.06), ("Kłos", 13.420, -11.16, 0.97),
    ("Procjon", 7.655, 5.22, 0.34), ("Polluks", 7.755, 28.03, 1.14),
    ("Regulus", 10.139, 11.97, 1.35), ("Fomalhaut", 22.961, -29.62, 1.16),
]
CONSTELLATIONS = [
    [("Wega", "Altair"), ("Altair", "Deneb"), ("Deneb", "Wega")],
    [("Betelgeza", "Rigel")],
]


def gmst_deg(ts):
    """Greenwich mean sidereal time in degrees (IAU approx)."""
    jd = ts / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    gmst = (280.46061837 + 360.98564736629 * (jd - 2451545.0)
            + 0.000387933 * t * t - t * t * t / 38710000.0)
    return gmst % 360.0


def alt_az(ra_h, dec_deg, lat, lon, ts):
    """(altitude, azimuth) in degrees for RA/Dec at a place."""
    lst = (gmst_deg(ts) + lon) % 360.0
    ha = math.radians((lst - ra_h * 15.0) % 360.0)
    lat_r = math.radians(lat)
    dec_r = math.radians(dec_deg)
    sin_alt = (math.sin(dec_r) * math.sin(lat_r)
               + math.cos(dec_r) * math.cos(lat_r) * math.cos(ha))
    alt = math.asin(max(-1.0, min(1.0, sin_alt)))
    cos_az = ((math.sin(dec_r) - math.sin(lat_r) * sin_alt)
              / max(1e-9, math.cos(lat_r) * math.cos(alt)))
    az = math.degrees(math.acos(max(-1.0, min(1.0, cos_az))))
    if math.sin(ha) > 0:
        az = 360.0 - az
    return math.degrees(alt), az


def sun_ra_dec(ts):
    """Low-precision Sun RA (hours) / Dec (deg), NOAA approx."""
    jd = ts / 86400.0 + 2440587.5
    n = jd - 2451545.0
    mean_lon = (280.460 + 0.9856474 * n) % 360.0
    anomaly = math.radians((357.528 + 0.9856003 * n) % 360.0)
    ecl_lon = math.radians(
        mean_lon + 1.915 * math.sin(anomaly)
        + 0.020 * math.sin(2 * anomaly))
    obliq = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(obliq) * math.sin(ecl_lon),
                    math.cos(ecl_lon))
    dec = math.asin(math.sin(obliq) * math.sin(ecl_lon))
    return (math.degrees(ra) / 15.0) % 24.0, math.degrees(dec)


def moon_ra_dec(ts):
    """Low-precision Moon RA (hours) / Dec (deg), ~1 deg."""
    jd = ts / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    mean_lon = (218.316 + 481267.8813 * t) % 360.0
    anomaly = math.radians((134.963 + 477198.8676 * t) % 360.0)
    arg_lat = math.radians((93.272 + 483202.0175 * t) % 360.0)
    ecl_lon = math.radians(mean_lon + 6.289 * math.sin(anomaly))
    ecl_lat = math.radians(5.128 * math.sin(arg_lat))
    obliq = math.radians(23.439)
    ra = math.atan2(
        math.sin(ecl_lon) * math.cos(obliq)
        - math.tan(ecl_lat) * math.sin(obliq),
        math.cos(ecl_lon))
    dec = math.asin(
        math.sin(ecl_lat) * math.cos(obliq)
        + math.cos(ecl_lat) * math.sin(obliq) * math.sin(ecl_lon))
    return (math.degrees(ra) / 15.0) % 24.0, math.degrees(dec)


def compass(az):
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[int((az + 11.25) / 22.5) % 16]


class SkyPlanetariumModule(BaseModule):
    name = "Planetarium i ISS"
    short_name = "Niebo i ISS"
    icon = "★"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.city_idx = 0
        self.azimuth_offset = 0.0
        self.show_lines = True
        self.show_labels = True
        self.iss = None          # real position dict or None
        self.iss_ok = False
        self.iss_failed = False
        self.iss_last_ok = 0.0
        self._iss_busy = False
        self._iss_fetch_at = 0.0
        self.moon_ratio = 0.0    # 0 new, 0.5 full
        self.moon_illum = 0.0
        self.moon_age = 0.0
        self.moon_name = ""
        self._moon_phase()

    @property
    def cur_lat(self):
        return CITIES[self.city_idx]["lat"]

    @property
    def cur_lon(self):
        return CITIES[self.city_idx]["lon"]

    def _moon_phase(self):
        # Reference new moon 2024-01-11 11:57 UTC.
        synodic = 29.530588853 * 86400.0
        diff = (time.time() - 1704974220) % synodic
        self.moon_age = diff / 86400.0
        self.moon_ratio = self.moon_age / 29.530588853
        self.moon_illum = (
            (1.0 - math.cos(self.moon_ratio * 2 * math.pi))
            / 2.0 * 100.0)
        r = self.moon_ratio
        if r < 0.03 or r > 0.97:
            self.moon_name = "Nów"
        elif r < 0.22:
            self.moon_name = "Młody Księżyc"
        elif r < 0.28:
            self.moon_name = "Pierwsza kwadra"
        elif r < 0.47:
            self.moon_name = "Księżyc przybywający"
        elif r < 0.53:
            self.moon_name = "Pełnia"
        elif r < 0.72:
            self.moon_name = "Księżyc ubywający"
        elif r < 0.78:
            self.moon_name = "Ostatnia kwadra"
        else:
            self.moon_name = "Stary Księżyc"

    # -------------------------------------------------- ISS
    def on_load(self):
        pass

    def on_activate(self):
        super().on_activate()
        self._spawn_iss()

    def _spawn_iss(self):
        if self._iss_busy:
            return
        self._iss_busy = True
        self._iss_fetch_at = time.time()
        threading.Thread(target=self._fetch_iss,
                         daemon=True).start()

    def _fetch_iss(self):
        try:
            req = urllib.request.Request(
                "https://api.wheretheiss.at/v1/satellites/25544",
                headers={"User-Agent": "BrickDeck-Sky/2.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.iss = {
                "lat": float(data["latitude"]),
                "lon": float(data["longitude"]),
                "alt_km": float(data["altitude"]),
                "vel_kmh": float(data["velocity"]),
                "visibility": data.get("visibility"),
            }
            self.iss_ok = True
            self.iss_failed = False
            self.iss_last_ok = time.time()
        except Exception:
            self.iss_ok = False
            self.iss_failed = True
        finally:
            self._iss_busy = False

    def data_status(self):
        if self.iss_ok and self.iss_last_ok:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.iss_last_ok))
            return ("Niebo liczone w aplikacji; pozycja ISS "
                    "z wheretheiss.at, pobrano %s" % when, True)
        if self.iss_failed:
            return ("Niebo liczone w aplikacji (offline); "
                    "brak połączenia po pozycję ISS", False)
        return ("Niebo liczone w aplikacji; łączę po pozycję "
                "ISS…", True)

    def _iss_alt_az(self):
        """ISS altitude/azimuth/distance for the chosen city."""
        if not self.iss:
            return None
        lat1, lon1 = math.radians(self.cur_lat), math.radians(
            self.cur_lon)
        lat2, lon2 = math.radians(self.iss["lat"]), math.radians(
            self.iss["lon"])
        dl = lon2 - lon1
        # central angle
        cos_c = (math.sin(lat1) * math.sin(lat2)
                 + math.cos(lat1) * math.cos(lat2) * math.cos(dl))
        c = math.acos(max(-1.0, min(1.0, cos_c)))
        re = 6371.0
        alt = self.iss["alt_km"]
        elev = math.degrees(math.atan2(
            math.cos(c) - re / (re + alt), math.sin(c))) \
            if c > 1e-9 else 90.0
        y = math.sin(dl) * math.cos(lat2)
        x = (math.cos(lat1) * math.sin(lat2)
             - math.sin(lat1) * math.cos(lat2) * math.cos(dl))
        az = (math.degrees(math.atan2(y, x)) + 360) % 360
        dist = math.sqrt(re ** 2 + (re + alt) ** 2
                         - 2 * re * (re + alt) * math.cos(c))
        return elev, az, dist

    # -------------------------------------------------- view
    def get_hotkey_hints(self):
        return [
            ("Lewo/Prawo", "Obrót nieba"),
            ("X", "Linie: %s" % ("WŁ" if self.show_lines
                                  else "WYŁ")),
            ("Y", "Etykiety: %s" % ("WŁ" if self.show_labels
                                     else "WYŁ")),
            ("B", "Miasto: %s" % CITIES[self.city_idx]["name"]),
        ]

    def update(self, dt):
        if time.time() - self._iss_fetch_at > 20:
            self._spawn_iss()

    def _project(self, alt, az, cx, cy, dome_r):
        r = dome_r * (1.0 - alt / 90.0)
        ang = math.radians(az - self.azimuth_offset - 90)
        return (int(cx + r * math.cos(ang)),
                int(cy + r * math.sin(ang)))

    def render(self, canvas):
        self._moon_phase()
        ts = time.time()
        city = CITIES[self.city_idx]
        canvas.draw_card(
            x=32, y=66, w=960, h=634,
            title="PLANETARIUM [%s]" % city["name"].upper(),
            subtitle="%.2f°, %.2f° | %s" % (
                self.cur_lat, self.cur_lon,
                time.strftime("%H:%M:%S")),
            border_color=self.accent_color)
        sx, sy, sw, sh = 50, 120, 560, 555
        d = canvas.draw
        d.rectangle([(sx, sy), (sx + sw, sy + sh)],
                    fill=(8, 12, 18), outline=COLOR_BORDER, width=1)
        cx, cy, dome_r = sx + sw // 2, sy + sh // 2, 250
        d.ellipse([(cx - dome_r, cy - dome_r),
                   (cx + dome_r, cy + dome_r)],
                  outline=(24, 40, 60), fill=(10, 14, 22), width=2)
        for frac, lbl in ((2 / 3, "30°"), (1 / 3, "60°")):
            r = int(dome_r * frac)
            d.ellipse([(cx - r, cy - r), (cx + r, cy + r)],
                      outline=(18, 28, 40), width=1)
            d.text((cx + 4, cy - r + 2), lbl,
                   fill=COLOR_TEXT_MUTED, font=get_font(10))
        d.line([(cx - 8, cy), (cx + 8, cy)], fill=(40, 60, 80))
        d.line([(cx, cy - 8), (cx, cy + 8)], fill=(40, 60, 80))
        d.text((cx + 10, cy - 8), "zenit", fill=COLOR_TEXT_MUTED,
               font=get_font(10))
        for label, deg in (("N", 0), ("E", 90), ("S", 180),
                           ("W", 270)):
            ang = math.radians(deg - self.azimuth_offset - 90)
            dx = int(cx + (dome_r + 14) * math.cos(ang))
            dy = int(cy + (dome_r + 14) * math.sin(ang))
            d.text((dx, dy), label,
                   fill=COLOR_CYBER_CYAN if label == "N"
                   else COLOR_TEXT_MUTED,
                   font=get_font(12, bold=True), anchor="mm")

        star_coords = {}
        visible = []
        for name, ra, dec, mag in STARS:
            alt, az = alt_az(ra, dec, self.cur_lat, self.cur_lon,
                             ts)
            if alt <= 0:
                continue
            px, py = self._project(alt, az, cx, cy, dome_r)
            star_coords[name] = (px, py)
            visible.append((name, alt, az))
            size = max(2, int(4.5 - mag))
            d.ellipse([(px - size, py - size),
                       (px + size, py + size)],
                      fill=(240, 245, 255))
            if self.show_labels:
                nw = d.textlength(name, font=get_font(10))
                d.text((min(px + 6, sx + sw - nw - 4),
                        min(max(py - 8, sy + 4), sy + sh - 22)),
                       name, fill=(170, 195, 225),
                       font=get_font(10))
        if self.show_lines:
            for constellation in CONSTELLATIONS:
                for s1, s2 in constellation:
                    if s1 in star_coords and s2 in star_coords:
                        d.line([star_coords[s1], star_coords[s2]],
                               fill=(40, 70, 110), width=1)
        # Sun and Moon markers (computed, approximate)
        sun_alt, sun_az = alt_az(*sun_ra_dec(ts), self.cur_lat,
                                 self.cur_lon, ts)
        if sun_alt > -5:
            px, py = self._project(max(0, sun_alt), sun_az,
                                   cx, cy, dome_r)
            d.ellipse([(px - 9, py - 9), (px + 9, py + 9)],
                      fill=(255, 210, 60), outline=(255, 255, 255))
            d.text((px + 12, py - 8), "Słońce",
                   fill=(255, 220, 120), font=get_font(10, bold=True))
        moon_alt, moon_az = alt_az(*moon_ra_dec(ts), self.cur_lat,
                                   self.cur_lon, ts)
        if moon_alt > 0:
            px, py = self._project(moon_alt, moon_az,
                                   cx, cy, dome_r)
            d.ellipse([(px - 8, py - 8), (px + 8, py + 8)],
                      fill=(235, 240, 248), outline=(160, 175, 200))
            d.text((px + 11, py - 8), "Księżyc",
                   fill=(220, 230, 245), font=get_font(10, bold=True))
        iss_pos = self._iss_alt_az()
        if iss_pos and iss_pos[0] > 0:
            px, py = self._project(iss_pos[0], iss_pos[1],
                                   cx, cy, dome_r)
            d.ellipse([(px - 5, py - 5), (px + 5, py + 5)],
                      fill=COLOR_FLIPPER_AMBER,
                      outline=(255, 255, 255))
            d.text((px + 9, py - 8), "ISS",
                   fill=COLOR_FLIPPER_AMBER,
                   font=get_font(10, bold=True))

        # right panel
        rx, ry, rw, rh = 630, 120, 340, 555
        d.rounded_rectangle([(rx, ry), (rx + rw, ry + rh)],
                            radius=10, fill=(16, 22, 32),
                            outline=COLOR_BORDER, width=1)
        f_title = get_font(13, bold=True)
        f_body = get_font(12)
        d.text((rx + 16, ry + 16), "KSIĘŻYC",
               fill=COLOR_FLIPPER_AMBER, font=f_title)
        d.line([(rx + 16, ry + 38), (rx + rw - 16, ry + 38)],
               fill=COLOR_BORDER, width=1)
        self._draw_moon(canvas, rx + 72, ry + 112, 50)
        to_full = (14.765 - self.moon_age) % 29.531
        moon_lines = [
            (self.moon_name, COLOR_TEXT_PRIMARY,
             get_font(12, bold=True)),
            ("Oświetlenie: %.1f%%" % self.moon_illum,
             COLOR_CYBER_CYAN, f_body),
            ("Wiek: %.1f dni" % self.moon_age,
             COLOR_TEXT_SECONDARY, f_body),
            ("Pełnia teraz" if self.moon_illum > 97
             else "Do pełni: ok. %.1f dni" % to_full,
             COLOR_TEXT_SECONDARY, f_body),
            ("Wysokość: %+.0f° (%s)" % (moon_alt,
                                        compass(moon_az)),
             COLOR_TEXT_SECONDARY, f_body),
            ("Słońce: %+.0f° (%s)" % (sun_alt, compass(sun_az)),
             COLOR_TEXT_SECONDARY, f_body),
        ]
        myy = ry + 52
        for txt, col, fnt in moon_lines:
            d.text((rx + 136, myy),
                   canvas.fit_text(txt, fnt, rw - 152),
                   fill=col, font=fnt)
            myy += 25

        d.line([(rx + 16, ry + 214), (rx + rw - 16, ry + 214)],
               fill=COLOR_BORDER, width=1)
        d.text((rx + 16, ry + 226), "STACJA ISS (na żywo)",
               fill=COLOR_CYBER_CYAN, font=f_title)
        iy = ry + 258
        if not self.iss:
            canvas.text_box(
                rx + 16, iy,
                "Brak połączenia po pozycję ISS "
                "(wheretheiss.at). Sprawdź Wi-Fi cegły."
                if self.iss_failed else
                "Łączę z wheretheiss.at po pozycję ISS…",
                f_body, COLOR_TEXT_SECONDARY, rw - 32,
                line_h=30, max_lines=3)
            iy += 96
        else:
            elev, az, dist = iss_pos
            vis = {"daylight": "w świetle Słońca",
                   "eclipsed": "w cieniu Ziemi"}.get(
                       self.iss.get("visibility"), "brak danych")
            if elev > 0:
                head = ("NAD HORYZONTEM: %.0f° (%s)"
                        % (elev, compass(az)))
                head_col = COLOR_PHOSPHOR_GREEN
            else:
                head = "Pod horyzontem (%.0f°)" % elev
                head_col = COLOR_TEXT_SECONDARY
            iss_lines = [
                (head, head_col, get_font(12, bold=True)),
                ("Odległość: %.0f km" % dist,
                 COLOR_TEXT_PRIMARY, f_body),
                ("Pozycja: %.2f°, %.2f°"
                 % (self.iss["lat"], self.iss["lon"]),
                 COLOR_TEXT_SECONDARY, f_body),
                ("Pułap %.0f km, %s km/h"
                 % (self.iss["alt_km"],
                    format(int(self.iss["vel_kmh"]), ",")
                    .replace(",", " ")),
                 COLOR_TEXT_SECONDARY, f_body),
                ("Oświetlenie: %s" % vis,
                 COLOR_TEXT_SECONDARY, f_body),
                ("Dane z %s (wheretheiss.at)"
                 % time.strftime(
                     "%H:%M:%S",
                     time.localtime(self.iss_last_ok)),
                 COLOR_TEXT_MUTED, get_font(11)),
            ]
            for txt, col, fnt in iss_lines:
                d.text((rx + 16, iy),
                       canvas.fit_text(txt, fnt, rw - 32),
                       fill=col, font=fnt)
                iy += 26
        canvas.text_box(
            rx + 16, iy + 4,
            "Bez prognoz przelotów (wymaga TLE).",
            get_font(11), COLOR_TEXT_MUTED, rw - 32,
            line_h=24, max_lines=2)

        vy = ry + 492
        d.line([(rx + 16, vy - 10), (rx + rw - 16, vy - 10)],
               fill=COLOR_BORDER, width=1)
        d.text((rx + 16, vy),
               "Jasne gwiazdy nad horyzontem: %d" % len(visible),
               fill=COLOR_TEXT_PRIMARY, font=get_font(11, bold=True))
        top = sorted(visible, key=lambda v: -v[1])[:3]
        txt = ", ".join("%s %.0f°" % (n, a) for n, a, _z in top)
        canvas.text_box(rx + 16, vy + 26,
                        txt or "brak (dzień albo zachmurzenie "
                               "nie jest tu modelowane)",
                        get_font(11), COLOR_TEXT_SECONDARY,
                        rw - 32, line_h=26, max_lines=2)

    def _draw_moon(self, canvas, cx, cy, r):
        """Moon disc with correct terminator side.

        Northern hemisphere: waxing Moon is lit from the
        right, waning from the left. phase angle from the
        synodic ratio; terminator is a half-ellipse.
        """
        d = canvas.draw
        d.ellipse([(cx - r, cy - r), (cx + r, cy + r)],
                  fill=(28, 32, 40), outline=(60, 70, 85), width=1)
        ratio = self.moon_ratio
        # cos of phase angle: +1 new, -1 full
        k = math.cos(ratio * 2 * math.pi)
        waxing = ratio < 0.5
        lit = (235, 240, 248)
        for dy in range(-r, r + 1):
            dx_max = int(math.sqrt(max(0, r * r - dy * dy)))
            tx = int(k * dx_max)
            if waxing:
                # lit: right limb to terminator
                x0, x1 = cx + tx, cx + dx_max
            else:
                x0, x1 = cx - dx_max, cx - tx
            if x1 > x0:
                d.line([(x0, cy + dy), (x1, cy + dy)], fill=lit)
        for cr_x, cr_y, cr_r in ((cx - 14, cy - 10, 7),
                                 (cx + 10, cy + 16, 5),
                                 (cx - 4, cy + 20, 4)):
            d.ellipse([(cr_x - cr_r, cr_y - cr_r),
                       (cr_x + cr_r, cr_y + cr_r)],
                      outline=(150, 160, 175), width=1)

    def handle_input(self, event):
        if event == "BTN_X":
            self.show_lines = not self.show_lines
            return True
        if event == "BTN_Y":
            self.show_labels = not self.show_labels
            return True
        if event == "BTN_B":
            self.city_idx = (self.city_idx + 1) % len(CITIES)
            return True
        if event == "LEFT":
            self.azimuth_offset = (self.azimuth_offset - 15) % 360
            return True
        if event == "RIGHT":
            self.azimuth_offset = (self.azimuth_offset + 15) % 360
            return True
        return False
