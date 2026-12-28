"""
BrickDeck Module: NOAA Space Weather & Aurora (mod_space.py)

Real data only, from NOAA SWPC (services.swpc.noaa.gov):
- solar wind speed + magnetic field Bt/Bz (summary endpoints)
- estimated planetary Kp, 1-minute (planetary_k_index_1m)
- NOAA R/S/G scales (noaa-scales)
- GOES X-ray flux 0.1-0.8 nm -> flare class (xrays-6-hour)
- sunspot regions on the visible disk (solar_regions)
- OVATION aurora model probability over Poland
  (ovation_aurora_latest, refreshed at most every 15 min)

Anything not fetched yet / failed shows "brak danych" — no
invented defaults. The Sun disk and aurora oval are labelled
schematics; the numbers next to them are the real data.
Audit 2026-12-24: the old parsers read fields that no longer
exist (WindSpeed / Kp as list-of-lists), so every value on
screen was a frozen hard-coded default.
"""

import math
import time
import json
import threading
import urllib.request

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_TEXT_MUTED, COLOR_STATUS_OK, COLOR_STATUS_ERR,
)
from core.canvas import get_font

BASE = "https://services.swpc.noaa.gov"
URL_SPEED = BASE + "/products/summary/solar-wind-speed.json"
URL_MAG = BASE + "/products/summary/solar-wind-mag-field.json"
URL_KP = BASE + "/json/planetary_k_index_1m.json"
URL_SCALES = BASE + "/products/noaa-scales.json"
URL_XRAY = BASE + "/json/goes/primary/xrays-6-hour.json"
URL_REGIONS = BASE + "/json/solar_regions.json"
URL_OVATION = BASE + "/json/ovation_aurora_latest.json"

GORZOW_LAT, GORZOW_LON = 52.73, 15.23


def xray_class(flux):
    """GOES 0.1-0.8 nm flux (W/m2) -> class letter + mantissa."""
    if flux is None or flux <= 0:
        return None
    for letter, base in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6),
                         ("B", 1e-7), ("A", 1e-8)):
        if flux >= base:
            return "%s%.1f" % (letter, flux / base)
    return "A%.1f" % (flux / 1e-8)


def parse_speed(data):
    row = data[0] if isinstance(data, list) and data else data
    return float(row["proton_speed"]), row.get("time_tag", "")


def parse_mag(data):
    row = data[0] if isinstance(data, list) and data else data
    return float(row["bt"]), float(row["bz_gsm"]), \
        row.get("time_tag", "")


def parse_kp(data):
    """Last estimated Kp from the 1-minute series.

    At each 3-hour boundary NOAA resets estimated_kp to 0.0
    for a few minutes (new interval, no estimate yet) — that
    placeholder must not be shown as "Kp 0, spokojnie" right
    after a Kp 4.7 interval, so trailing zeros are skipped.
    """
    for row in reversed(data):
        val = row.get("estimated_kp")
        if val:
            return float(val), row.get("time_tag", "")
    if data:
        return 0.0, data[-1].get("time_tag", "")
    raise ValueError("brak estimated_kp")


def parse_scales(data):
    cur = data["0"]
    out = {}
    for key in ("R", "S", "G"):
        scale = cur.get(key, {}).get("Scale")
        out[key] = int(scale) if scale is not None else None
    return out, "%s %s UTC" % (cur.get("DateStamp", ""),
                                cur.get("TimeStamp", ""))


def parse_xray(data):
    rows = [r for r in data if r.get("energy") == "0.1-0.8nm"
            and r.get("flux")]
    if not rows:
        raise ValueError("brak strumienia 0.1-0.8nm")
    last = rows[-1]
    return float(last["flux"]), last.get("time_tag", "")


def parse_regions(data):
    """Sunspot regions from the newest observed_date, visible disk."""
    if not data:
        return [], ""
    newest = max(r.get("observed_date", "") for r in data)
    regions = []
    for r in data:
        if r.get("observed_date") != newest:
            continue
        lon = r.get("longitude")
        lat = r.get("latitude")
        if lon is None or lat is None or abs(lon) > 90:
            continue
        if r.get("status") == "d":      # decayed / gone
            continue
        regions.append({
            "id": r.get("region"), "lat": float(lat),
            "lon": float(lon), "area": r.get("area"),
            "spot_class": r.get("spot_class"),
            "mag_class": r.get("mag_class"),
            "location": r.get("location", ""),
        })
    regions.sort(key=lambda r: -(r["area"] or 0))
    return regions, newest


def parse_ovation(data):
    """Aurora probability (%) over Gorzów and Poland (OVATION)."""
    coords = data.get("coordinates", [])
    prob = {}
    for lon, lat, p in coords:
        prob[(int(lon) % 360, int(lat))] = p
    gorzow = prob.get((int(round(GORZOW_LON)) % 360,
                       int(round(GORZOW_LAT))))
    poland = [p for (lon, lat), p in prob.items()
              if 14 <= lon <= 24 and 49 <= lat <= 55]
    # Southernmost latitude near our longitude with >=10% chance
    south_edge = None
    for lat in range(40, 75):
        if any(prob.get((lon, lat), 0) >= 10
               for lon in range(10, 21)):
            south_edge = lat
            break
    return {
        "gorzow": gorzow,
        "poland_max": max(poland) if poland else None,
        "south_edge_lat": south_edge,
        "forecast_time": data.get("Forecast Time", ""),
    }


class SpaceWeatherModule(BaseModule):
    name = "NOAA Space Weather & Aurora"
    short_name = "Kosmos NOAA"
    icon = "☀"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.view_pole = "NORTH"
        self.show_sunspots = True
        # None = no real data yet; never invent a value.
        self.wind_speed = None
        self.mag_bt = None
        self.mag_bz = None
        self.kp = None
        self.scales = {"R": None, "S": None, "G": None}
        self.xray_flux = None
        self.regions = []
        self.regions_date = ""
        self.ovation = None
        self.ovation_at = 0.0
        self.fetched_at = 0.0
        self.data_time = ""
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
            self._fetch_all()
            for _ in range(120):        # ~60 s, responsive to stop
                if self._stop:
                    return
                time.sleep(0.5)

    def _get_json(self, url, timeout=8.0):
        req = urllib.request.Request(
            url, headers={"User-Agent": "BrickDeck/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _fetch_all(self):
        if self.fetching:
            return
        self.fetching = True
        errors = []
        jobs = [
            (URL_SPEED, parse_speed,
             lambda v: setattr(self, "wind_speed", v[0])),
            (URL_MAG, parse_mag,
             lambda v: (setattr(self, "mag_bt", v[0]),
                        setattr(self, "mag_bz", v[1]))),
            (URL_KP, parse_kp,
             lambda v: (setattr(self, "kp", v[0]),
                        setattr(self, "data_time", v[1]))),
            (URL_SCALES, parse_scales,
             lambda v: setattr(self, "scales", v[0])),
            (URL_XRAY, parse_xray,
             lambda v: setattr(self, "xray_flux", v[0])),
            (URL_REGIONS, parse_regions,
             lambda v: (setattr(self, "regions", v[0]),
                        setattr(self, "regions_date", v[1]))),
        ]
        ok = 0
        for url, parser, apply in jobs:
            try:
                apply(parser(self._get_json(url)))
                ok += 1
            except Exception as e:
                errors.append(url.rsplit("/", 1)[-1])
        # OVATION is ~0.9 MB: at most every 15 minutes.
        if time.time() - self.ovation_at > 900:
            try:
                self.ovation = parse_ovation(
                    self._get_json(URL_OVATION, timeout=20.0))
                self.ovation_at = time.time()
            except Exception:
                errors.append("ovation")
        self.fetching = False
        if ok:
            self.fetched_at = time.time()
            self.error = ("Część źródeł niedostępna: "
                          + ", ".join(errors)) if errors else ""
        else:
            self.error = ("Brak połączenia z NOAA SWPC. "
                          "Sprawdź Wi-Fi i naciśnij [A].")

    def data_status(self):
        if self.fetched_at:
            when = time.strftime("%H:%M:%S",
                                 time.localtime(self.fetched_at))
            return ("NOAA SWPC pobrane o %s (Kp, wiatr, Bz, "
                    "rentgen, plamy, zorza OVATION)." % when,
                    not self.error)
        return ("NOAA SWPC: jeszcze nie pobrano danych. "
                "Potrzebny internet.", False)

    # ---------------------------------------------------------- input
    def get_hotkey_hints(self):
        return [
            ("X", "Biegun płd." if self.view_pole == "NORTH"
             else "Biegun płn."),
            ("Y", "Plamy wł/wył"),
            ("A", "Odśwież NOAA"),
        ]

    def update(self, dt):
        pass

    def handle_input(self, event):
        if event == "BTN_X":
            self.view_pole = ("SOUTH" if self.view_pole == "NORTH"
                              else "NORTH")
            return True
        if event == "BTN_Y":
            self.show_sunspots = not self.show_sunspots
            return True
        if event == "BTN_A":
            threading.Thread(target=self._fetch_all,
                             daemon=True).start()
            return True
        return False

    # ---------------------------------------------------------- render
    def _fmt(self, value, fmt):
        return fmt % value if value is not None else "brak danych"

    def render(self, canvas):
        kp_txt = self._fmt(self.kp, "Kp %.1f")
        wind_txt = self._fmt(self.wind_speed, "wiatr %.0f km/s")
        xray_txt = xray_class(self.xray_flux) or "brak danych"
        canvas.draw_card(
            x=24, y=60, w=976, h=652,
            title="NOAA: POGODA KOSMICZNA",
            subtitle="%s  •  %s  •  X-ray %s" % (kp_txt, wind_txt,
                                                 xray_txt),
            border_color=self.accent_color)
        f_title = get_font(12, bold=True)
        f_body = get_font(11)
        f_bold = get_font(11, bold=True)

        def panel(x, y, w, h, title, color):
            canvas.draw.rounded_rectangle(
                [(x, y), (x + w, y + h)], radius=10,
                fill=(18, 22, 30), outline=COLOR_BORDER, width=1)
            canvas.draw.text((x + 14, y + 12),
                             canvas.fit_text(title, f_title, w - 28),
                             fill=color, font=f_title)
            canvas.draw.line([(x + 14, y + 40), (x + w - 14, y + 40)],
                             fill=COLOR_BORDER, width=1)

        # 1. Sun disk schematic with real region positions
        sx, sy, sw, sh = 40, 112, 304, 308
        panel(sx, sy, sw, sh, "TARCZA SŁOŃCA (SCHEMAT)",
              COLOR_FLIPPER_AMBER)
        cx, cy, r = sx + sw // 2, sy + 158, 74
        for gr in range(r + 14, r, -2):
            canvas.draw.ellipse([(cx - gr, cy - gr), (cx + gr, cy + gr)],
                                outline=(255, 140, 20), width=1)
        canvas.draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)],
                            fill=(255, 180, 20),
                            outline=(255, 210, 60), width=2)
        if self.show_sunspots:
            for reg in self.regions:
                # heliographic lon/lat -> disk (orthographic)
                px = int(cx + r * math.sin(math.radians(reg["lon"]))
                         * math.cos(math.radians(reg["lat"])))
                py = int(cy - r * math.sin(math.radians(reg["lat"])))
                sz = 4 + min(8, int((reg["area"] or 0) / 60))
                canvas.draw.ellipse([(px - sz, py - sz // 2),
                                     (px + sz, py + sz // 2)],
                                    fill=(120, 60, 10))
                canvas.draw.ellipse([(px - sz // 2, py - sz // 4),
                                     (px + sz // 2, py + sz // 4)],
                                    fill=(20, 10, 5))
            if self.regions:
                spots = "Regiony: " + ", ".join(
                    str(reg["id"]) for reg in self.regions[:3])
            elif self.fetched_at:
                spots = "Brak aktywnych regionów na tarczy"
            else:
                spots = "Plamy: brak danych z NOAA"
        else:
            spots = "Plamy słoneczne: ukryte [Y]"
        canvas.draw.text((sx + 14, sy + sh - 58),
                         canvas.fit_text(spots, f_bold, sw - 28),
                         fill=(255, 220, 160), font=f_bold)
        canvas.draw.text(
            (sx + 14, sy + sh - 32),
            canvas.fit_text("NOAA solar_regions %s"
                            % (self.regions_date or ""),
                            f_body, sw - 28),
            fill=COLOR_TEXT_SECONDARY, font=f_body)

        # 2. Aurora: OVATION probability + Kp schematic oval
        ax, ay, aw, ah = 360, 112, 304, 308
        pole_name = ("ZORZA: BIEGUN PÓŁNOCNY"
                     if self.view_pole == "NORTH"
                     else "ZORZA: BIEGUN POŁUDNIOWY")
        panel(ax, ay, aw, ah, pole_name, COLOR_PHOSPHOR_GREEN)
        pcx, pcy, pr = ax + aw // 2, ay + 150, 66
        canvas.draw.ellipse([(pcx - pr, pcy - pr), (pcx + pr, pcy + pr)],
                            fill=(12, 18, 26), outline=(32, 48, 68),
                            width=1)
        for frac in (2 / 3, 1 / 3):
            rr = int(pr * frac)
            canvas.draw.ellipse([(pcx - rr, pcy - rr),
                                 (pcx + rr, pcy + rr)],
                                outline=(20, 32, 48), width=1)
        if self.kp is not None:
            oval_r = int(pr * 0.45 + (self.kp / 9.0) * (pr * 0.45))
            canvas.draw.ellipse(
                [(pcx - oval_r, pcy - oval_r),
                 (pcx + oval_r, pcy + oval_r)],
                outline=COLOR_PHOSPHOR_GREEN,
                width=max(3, int(self.kp * 1.5)))
        canvas.draw.ellipse([(pcx - 2, pcy - 2), (pcx + 2, pcy + 2)],
                            fill=COLOR_CYBER_CYAN)
        if self.view_pole == "NORTH" and self.ovation:
            ov = self.ovation
            msg = ("OVATION: Gorzów %s%%, Polska max %s%%"
                   % (ov["gorzow"] if ov["gorzow"] is not None else "?",
                      ov["poland_max"]
                      if ov["poland_max"] is not None else "?"))
            if ov["south_edge_lat"]:
                msg += "; zorza ≥10%% od ok. %d°N" \
                       % ov["south_edge_lat"]
            col = (COLOR_STATUS_ERR
                   if (ov["poland_max"] or 0) >= 20
                   else COLOR_PHOSPHOR_GREEN)
        elif self.kp is not None:
            msg = ("Szacunek z Kp %.1f: %s" % (self.kp,
                   "zorza możliwa także w Polsce" if self.kp >= 6
                   else "zorza głównie w Skandynawii"
                   if self.kp >= 4 else "niska aktywność zorzowa"))
            col = COLOR_TEXT_SECONDARY
        else:
            msg = "Zorza: brak danych z NOAA"
            col = COLOR_TEXT_MUTED
        canvas.text_box(ax + 14, ay + ah - 84, msg, f_bold, col,
                        aw - 28, line_h=22, max_lines=3)
        canvas.draw.text((ax + 14, ay + 48),
                         "owal = schemat wg Kp",
                         fill=COLOR_TEXT_MUTED, font=f_body)

        # 3. Kp + NOAA scales (real R/S/G)
        kx, ky, kw, kh = 680, 112, 304, 308
        panel(kx, ky, kw, kh, "INDEKS Kp (SZACOWANY)",
              COLOR_CYBER_CYAN)
        if self.kp is not None:
            kp_col = (COLOR_PHOSPHOR_GREEN if self.kp < 5
                      else COLOR_STATUS_ERR)
            canvas.draw.text((kx + 14, ky + 48), "Kp %.1f" % self.kp,
                             fill=kp_col, font=get_font(32, bold=True))
            canvas.draw_gauge(kx + 14, ky + 124, kw - 28, 16,
                              value=self.kp, max_val=9.0,
                              label="Skala planetarna Kp (0-9)",
                              color=kp_col)
        else:
            canvas.text_box(kx + 14, ky + 56,
                            "Brak danych Kp. Potrzebny internet; "
                            "[A] ponawia pobieranie.",
                            f_body, COLOR_TEXT_SECONDARY, kw - 28,
                            line_h=22, max_lines=3)
        g = self.scales.get("G")
        r_scale = self.scales.get("R")
        rows = [
            ("Burza geomagnetyczna:",
             "brak danych" if g is None else
             ("G%d" % g if g else "brak (G0)"),
             COLOR_FLIPPER_AMBER),
            ("Zakłócenia radiowe:",
             "brak danych" if r_scale is None else
             ("R%d" % r_scale if r_scale else "brak (R0)"),
             COLOR_CYBER_CYAN),
        ]
        ry = ky + 168
        for label, value, col in rows:
            canvas.draw.text((kx + 14, ry),
                             canvas.fit_text(label, f_bold, kw - 28),
                             fill=COLOR_TEXT_PRIMARY, font=f_bold)
            canvas.draw.text((kx + 14, ry + 24),
                             canvas.fit_text(value,
                                             get_font(13, bold=True),
                                             kw - 28),
                             fill=col, font=get_font(13, bold=True))
            ry += 62
        canvas.draw.text((kx + 14, ky + kh - 32),
                         canvas.fit_text("Źródło: NOAA SWPC",
                                         f_body, kw - 28),
                         fill=COLOR_TEXT_MUTED, font=f_body)

        # 4. Bottom: solar wind instruments + plain meaning
        bx, by, bw, bh = 40, 432, 944, 264
        canvas.draw.rounded_rectangle(
            [(bx, by), (bx + bw, by + bh)], radius=10,
            fill=(16, 22, 32), outline=COLOR_BORDER, width=1)
        canvas.draw.text((bx + 16, by + 12),
                         "WIATR SŁONECZNY PRZY ZIEMI (NOAA)",
                         fill=COLOR_CYBER_CYAN, font=f_title)
        canvas.draw.line([(bx + 16, by + 40), (bx + bw - 16, by + 40)],
                         fill=COLOR_BORDER, width=1)
        gw = (bw - 64) // 3
        bz_val = (max(0.0, min(30.0, self.mag_bz + 15.0))
                  if self.mag_bz is not None else 0.0)
        gauges = [
            ("Prędkość: " + self._fmt(self.wind_speed, "%.0f km/s"),
             self.wind_speed or 0.0, 800.0, COLOR_CYBER_CYAN,
             "Typowo 350-450 km/s; szybki wiatr powyżej 600."),
            ("Bt: " + self._fmt(self.mag_bt, "%.0f nT"),
             self.mag_bt or 0.0, 30.0, COLOR_FLIPPER_AMBER,
             "Całkowita siła pola niesionego przez wiatr."),
            ("Bz: " + self._fmt(self.mag_bz, "%+.0f nT"),
             bz_val, 30.0,
             COLOR_STATUS_ERR if (self.mag_bz or 0) < -3
             else COLOR_PHOSPHOR_GREEN,
             "Ujemne Bz (południowe) sprzyja zorzy."),
        ]
        for i, (label, val, vmax, col, note) in enumerate(gauges):
            gx = bx + 16 + i * (gw + 16)
            canvas.draw_gauge(gx, by + 78, gw, 16, value=val,
                              max_val=vmax, label=label, color=col)
            canvas.text_box(gx, by + 104, note, f_body,
                            COLOR_TEXT_MUTED, gw, line_h=21,
                            max_lines=2)
        canvas.draw.line([(bx + 16, by + 152), (bx + bw - 16, by + 152)],
                         fill=COLOR_BORDER, width=1)
        canvas.draw.text((bx + 16, by + 162), "CO TO ZNACZY:",
                         fill=COLOR_TEXT_PRIMARY, font=f_title)
        if self.error:
            meaning = self.error
            mcol = COLOR_STATUS_ERR
        elif self.kp is None:
            meaning = ("Łączę z NOAA SWPC... Jeśli nie masz "
                       "internetu, tu pojawi się komunikat.")
            mcol = COLOR_TEXT_SECONDARY
        elif self.kp >= 7:
            meaning = ("Silna burza geomagnetyczna: zorza możliwa "
                       "w Polsce, zakłócenia GPS i radia HF.")
            mcol = COLOR_STATUS_ERR
        elif self.kp >= 5:
            meaning = ("Burza geomagnetyczna: zorza możliwa na "
                       "północy Polski przy ciemnym niebie.")
            mcol = COLOR_FLIPPER_AMBER
        elif self.kp >= 4:
            meaning = ("Podwyższona aktywność: zorza raczej "
                       "w Skandynawii, w Polsce mało prawdopodobna.")
            mcol = COLOR_TEXT_SECONDARY
        else:
            meaning = ("Spokojnie: zorza tylko daleko na północy, "
                       "brak istotnych zakłóceń.")
            mcol = COLOR_STATUS_OK
        canvas.text_box(bx + 16, by + 192, meaning, get_font(12),
                        mcol, bw - 32, line_h=24, max_lines=2)
        status = self.data_status()[0]
        canvas.draw.text((bx + 16, by + bh - 30),
                         canvas.fit_text(status, f_body, bw - 32),
                         fill=COLOR_TEXT_MUTED, font=f_body)
