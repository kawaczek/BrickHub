"""
BrickDeck Module: Radar samolotow ADS-B i ISS
Real data only: aircraft from adsb.lol (OpenSky fallback),
ISS position from wheretheiss.at, map tiles Esri
(World Street Map / World Imagery) or a schematic globe.
Route origin/destination is not in ADS-B and is not shown.
"""

import os
import io
import math
import time
import ssl
import json
import urllib.request
import urllib.parse
import threading
from typing import List, Dict, Tuple, Optional
from PIL import Image, ImageDraw

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_ELECTRIC_BLUE, COLOR_PANEL_BG, COLOR_BORDER, COLOR_BORDER_LIGHT,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED
)
from core.canvas import get_font

try:
    from core.i18n import t
except ImportError:
    def t(k, d=None, **kwargs):
        val = d if d is not None else k
        if kwargs and isinstance(val, str):
            return val.format(**kwargs)
        return val

# API Endpoints
WHERETHEISS_URL = "https://api.wheretheiss.at/v1/satellites/25544"
OPENSKY_BASE_URL = "https://opensky-network.org/api/states/all"
NOMINATIM_BASE_URL = "https://nominatim.openstreetmap.org/search"

# Cache Directory for High-Resolution Map Tiles
MAP_CACHE_DIR = "/tmp/brick_maps_cache"

# Preset Global Locations
PRESET_CITIES = [
    ("Gorzów Wielkopolski (Baza)", 52.7333, 15.2333, "Polska"),
    ("Warszawa (EPWA Chopin)", 52.2297, 21.0122, "Polska"),
    ("Warszawa (EPMO Modlin)", 52.4511, 20.6518, "Polska"),
    ("Poznań (EPPO Ławica)", 52.4064, 16.9252, "Polska"),
    ("Gdańsk (EPGD Rębiechowo)", 54.3520, 18.6466, "Polska"),
    ("Kraków (EPKK Balice)", 50.0647, 19.9450, "Polska"),
    ("Katowice (EPKT Pyrzowice)", 50.4743, 19.0800, "Polska"),
    ("Wrocław (EPWR Strachowice)", 51.1079, 17.0385, "Polska"),
    ("Szczecin (EPSC Goleniów)", 53.4285, 14.5528, "Polska"),
    ("Berlin (EDDB Brandenburg)", 52.5200, 13.4050, "Niemcy"),
    ("Frankfurt (EDDF Main)", 50.0379, 8.5622, "Niemcy"),
    ("Londyn (EGLL Heathrow)", 51.5074, -0.1278, "Wlk. Brytania"),
    ("Paryż (LFPG Charles de Gaulle)", 48.8566, 2.3522, "Francja"),
    ("Nowy Jork (KJFK)", 40.7128, -74.0060, "USA"),
    ("Tokio (RJTT Haneda)", 35.6762, 139.6503, "Japonia"),
    ("Dubaj (OMDB)", 25.2532, 55.3657, "ZEA"),
    ("Przylądek Canaveral (NASA)", 28.3922, -80.6077, "USA (KSC)")
]

# Strategic Global Hubs for 3D Globe Projection
GLOBAL_WAYPOINTS = [
    ("Warszawa", 52.23, 21.01, "EPWA"),
    ("Berlin", 52.52, 13.40, "EDDB"),
    ("Londyn", 51.51, -0.13, "EGLL"),
    ("Paryż", 48.86, 2.35, "LFPG"),
    ("Nowy Jork", 40.71, -74.01, "KJFK"),
    ("Tokio", 35.68, 139.65, "RJTT"),
    ("Dubaj", 25.20, 55.27, "OMDB"),
    ("Sydney", -33.87, 151.21, "YSSY"),
    ("Kair", 30.04, 31.24, "HECA"),
    ("Singapur", 1.35, 103.82, "WSSS"),
    ("Reykjavik", 64.15, -21.94, "BIRK"),
    ("Rio de Janeiro", -22.91, -43.17, "SBGL")
]

# Detailed Tactical Vector Continents for 3D Globe Projection
CONTINENTS_GEO = [
    [(10, 54), (14, 54), (18, 55), (22, 56), (25, 59), (30, 60), (32, 65), (28, 68), (24, 66),
     (22, 60), (18, 59), (12, 56), (10, 54)],
    [(5, 58), (10, 58), (11, 59), (18, 60), (22, 65), (28, 71), (25, 71), (15, 68), (5, 62), (5, 58)],
    [(-5, 50), (1.5, 51), (1.8, 53), (-1.5, 55), (-3, 58), (-5, 58), (-5, 54), (-3, 53), (-5, 50)],
    [(-10, 51.5), (-6, 52), (-6, 54.5), (-10, 54), (-10, 51.5)],
    [(2, 51), (8, 49), (7, 43), (3, 42), (3, 37), (-5, 36), (-9, 37), (-9, 43), (-1, 44), (-2, 47), (-4, 48), (0, 49), (2, 51)],
    [(9, 44), (12, 44), (16, 41), (18, 40), (15, 38), (15, 40), (12, 42), (9, 44)],
    [(13, 45), (20, 45), (28, 42), (29, 41), (26, 38), (23, 38), (20, 39), (18, 41), (14, 45)],
    [(30, 46), (36, 45), (41, 42), (35, 41), (28, 41)],
    [(-5, 36), (10, 37), (25, 32), (32, 31), (34, 27), (43, 12), (51, 10), (42, -2), (40, -15),
     (33, -28), (28, -34), (18, -34), (12, -18), (10, 2), (2, 6), (-15, 11), (-17, 15), (-17, 21), (-12, 28), (-5, 36)],
    [(44, -12), (50, -15), (47, -25), (44, -25), (44, -12)],
    [(35, 30), (45, 30), (55, 25), (60, 22), (55, 15), (45, 12), (38, 22), (35, 30)],
    [(68, 24), (73, 20), (77, 8), (80, 13), (85, 20), (88, 22), (78, 24), (68, 24)],
    [(90, 22), (98, 10), (103, 1), (105, 10), (108, 15), (108, 21), (92, 22)],
    [(108, 21), (120, 25), (122, 31), (120, 38), (125, 40), (130, 42), (135, 48), (140, 50), (142, 53)],
    [(130, 32), (133, 34), (139, 35), (141, 38), (141, 43), (145, 44), (141, 45), (138, 37), (131, 33), (130, 32)],
    [(40, 65), (60, 70), (80, 72), (110, 75), (140, 72), (170, 66), (180, 65), (160, 55), (142, 53), (110, 50), (80, 50), (50, 55), (40, 65)],
    [(-168, 66), (-155, 71), (-140, 70), (-120, 70), (-95, 70), (-80, 60), (-65, 60), (-60, 46),
     (-70, 42), (-75, 36), (-80, 30), (-81, 25), (-83, 30), (-90, 30), (-95, 29), (-97, 26)],
    [(-97, 26), (-90, 20), (-87, 16), (-83, 9), (-85, 10), (-90, 14), (-100, 17), (-105, 22), (-110, 23)],
    [(-110, 23), (-117, 32), (-124, 38), (-124, 48), (-130, 54), (-135, 60), (-150, 59), (-165, 55), (-168, 66)],
    [(-50, 60), (-40, 60), (-20, 70), (-20, 80), (-40, 83), (-60, 80), (-55, 70), (-50, 60)],
    [(-75, 10), (-62, 10), (-50, 0), (-35, -5), (-35, -10), (-40, -22), (-50, -30), (-58, -38),
     (-65, -50), (-68, -55), (-75, -50), (-72, -35), (-75, -20), (-80, -5), (-78, 2), (-75, 10)],
    [(115, -22), (124, -15), (130, -12), (136, -12), (142, -10), (145, -15), (153, -28), (150, -37),
     (140, -38), (135, -34), (120, -34), (115, -30), (115, -22)],
    [(173, -35), (178, -38), (175, -42), (170, -45), (167, -46), (170, -43), (173, -35)]
]


class MapTileManager:
    """Fetches and stitches high-resolution colorful maps (CartoDB Voyager / OSM / Satellite)."""
    def __init__(self, cache_dir: str = MAP_CACHE_DIR):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE
        self.mem_cache: Dict[Tuple, Image.Image] = {}

    def get_tile(self, mode: str, z: int, x: int, y: int) -> Optional[Image.Image]:
        key = (mode, z, x, y)
        if key in self.mem_cache:
            return self.mem_cache[key]

        ext = "jpg"
        filepath = os.path.join(self.cache_dir, f"{mode.lower()}_{z}_{x}_{y}.{ext}")

        if os.path.exists(filepath):
            try:
                img = Image.open(filepath).convert("RGBA")
                self.mem_cache[key] = img
                return img
            except Exception:
                pass

        if mode == "SATELLITE":
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}.jpg"
        else:
            # ESRI World Street Map: Bright, vibrant, crisp colorful map (No API key required!)
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}.jpg"

        try:
            req = urllib.request.Request(url, headers={"User-Agent": "BrickDeck-AirRadar/2.0"})
            with urllib.request.urlopen(req, context=self.ctx, timeout=3.5) as resp:
                data = resp.read()
                img = Image.open(io.BytesIO(data)).convert("RGBA")
                img.load()
                with open(filepath, "wb") as f:
                    f.write(data)
                if len(self.mem_cache) > 240:
                    self.mem_cache.clear()
                self.mem_cache[key] = img
                return img
        except Exception:
            return None

    def build_viewport_map(self, mode, lat, lon, zoom_idx, vw, vh):
        """Stitch Esri tiles so the map centre is exactly
        (lat, lon) at the true Web-Mercator scale.

        Audit 2026-12-24: the old 3x3 mosaic was resized to
        the viewport whenever the crop fell outside it, which
        shifted and rescaled the map under the aircraft.
        """
        zoom_map = [4, 6, 7, 8, 9, 10]
        z = zoom_map[min(zoom_idx, len(zoom_map) - 1)]
        n = 2 ** z
        lat = max(-85.0, min(85.0, lat))
        cx_px = (lon + 180.0) / 360.0 * n * 256.0
        cy_px = ((1.0 - math.asinh(math.tan(math.radians(lat)))
                  / math.pi) / 2.0 * n * 256.0)
        x0 = cx_px - vw / 2.0
        y0 = cy_px - vh / 2.0
        mosaic = Image.new(
            "RGBA", (vw, vh),
            (170, 211, 223, 255) if mode == "STREET"
            else (20, 28, 40, 255))
        has_any = False
        tx_first = int(math.floor(x0 / 256.0))
        tx_last = int(math.floor((x0 + vw - 1) / 256.0))
        ty_first = int(math.floor(y0 / 256.0))
        ty_last = int(math.floor((y0 + vh - 1) / 256.0))
        for tx in range(tx_first, tx_last + 1):
            for ty in range(ty_first, ty_last + 1):
                if ty < 0 or ty >= n:
                    continue
                t_img = self.get_tile(mode, z, tx % n, ty)
                if t_img:
                    mosaic.paste(
                        t_img,
                        (int(round(tx * 256 - x0)),
                         int(round(ty * 256 - y0))))
                    has_any = True
        return mosaic if has_any else None


class AirRadarModule(BaseModule):
    name = "Radar samolotów ADS-B i ISS"
    short_name = "Samoloty"
    icon = "✈"
    accent_color = COLOR_ELECTRIC_BLUE

    def __init__(self, app_context=None):
        super().__init__(app_context)
        # Observer Station Coordinates (Default Gorzów Wielkopolski)
        self.obs_name = "Gorzów Wielkopolski"
        self.obs_lat = 52.7333
        self.obs_lon = 15.2333

        # Camera & Globe Orientation
        self.cam_lat = 52.7333
        self.cam_lon = 15.2333
        self.target_cam_lat = 52.7333
        self.target_cam_lon = 15.2333

        # Map modes: Esri street map / Esri satellite / 3D globe
        self.map_modes = ["STREET", "SATELLITE", "CYBER"]
        self.map_mode_idx = 0  # Default: Colorful bright street map!
        # Esri tiles, not Google: name them honestly.
        self.map_mode_names = [
            "MAPA ESRI",
            "SATELITA ESRI",
            "GLOBUS 3D"
        ]
        self.tile_manager = MapTileManager()
        self.current_viewport_map: Optional[Image.Image] = None
        self.last_map_key = None

        # Multi-level Smooth Zoom
        self.zoom = 12.0
        self.target_zoom = 12.0
        self.zoom_levels = [1.0, 2.2, 5.0, 12.0, 25.0, 45.0]
        self.zoom_idx = 3  # ~250 km sector, ADS-B radius 100 NM
        self.zoom_names = [
            "Globus",
            "Kontynent",
            "Polska",
            "250 km",
            "100 km",
            "40 km"
        ]

        # ISS telemetry: None until wheretheiss.at answers.
        # (Audit: fake ISS position, fake Tiangong/NOAA/
        # Starlink markers and an invented "pass in 84 min"
        # were shown as live.)
        self.iss_data = {"lat": None, "lon": None,
                         "alt_km": None, "vel_kmh": None,
                         "visibility": None}
        self.iss_ok = False
        self.iss_last_ok = 0.0
        self.iss_orbit_track = []

        # Air traffic: empty until ADS-B really answers.
        # No synthetic fleet (audit 2026-12-24).
        self.flights: List[Dict] = []
        self.flights_ok = False
        self.flights_failed = False
        self.flights_last_ok = 0.0
        self.flights_source = ""
        self._fetch_busy = False

        # Console Gamepad Target Lock-on Index (TrimUI Brick)
        self.target_flight_idx = 0
        self.selected_flight: Optional[Dict] = None
        self.hovered_flight: Optional[Dict] = None

        # Modals State
        self.flight_modal_open = False
        self.modal_open = False  # Location picker modal
        self.city_picker_idx = 0

        # Background Worker & Sweep
        self.thread_running = False
        self.status_msg = "Łączę z ADS-B (adsb.lol)…"
        self.sweep_angle = 0.0

    def on_load(self):
        pass  # tile screen: no network yet

    def on_activate(self):
        super().on_activate()
        if not self.thread_running:
            self.thread_running = True
            threading.Thread(target=self._background_worker,
                             daemon=True).start()
            threading.Thread(target=self._tile_loader_worker,
                             daemon=True).start()

    def on_deactivate(self):
        super().on_deactivate()
        self.thread_running = False

    def data_status(self):
        if self.flights_ok and self.flights_last_ok:
            when = time.strftime(
                "%H:%M:%S", time.localtime(self.flights_last_ok))
            return ("Samoloty ADS-B (%s): pobrano %s, %d maszyn "
                    "w promieniu 100 NM; ISS z wheretheiss.at"
                    % (self.flights_source or "adsb.lol", when,
                       len(self.flights)), True)
        if self.flights_last_ok:
            when = time.strftime(
                "%H:%M:%S", time.localtime(self.flights_last_ok))
            return ("Brak połączenia z ADS-B, ostatni pobór %s"
                    % when, False)
        if self.flights_failed:
            return ("Brak połączenia z ADS-B. Sprawdź Wi-Fi "
                    "cegły.", False)
        return ("Łączę z ADS-B (adsb.lol)…", True)

    def get_hotkey_hints(self):
        if self.flight_modal_open:
            return [("L1/R1", "Inny samolot"),
                    ("B", "Zamknij kartę")]
        if self.modal_open:
            return [("Góra/Dół", "Wybierz bazę"),
                    ("A", "Leć tam"), ("B", "Anuluj")]
        cur_cs = (self.selected_flight["callsign"]
                  if self.selected_flight else "brak")
        return [
            ("L1/R1", "Cel: %s" % cur_cs),
            ("A", "Karta lotu"),
            ("X/Y", "Zoom %s" % self.zoom_names[self.zoom_idx]),
            ("L2/R2", self.map_mode_names[self.map_mode_idx]),
            ("B", "Baza"),
        ]

    def _generate_iss_orbit_track(self):
        """Generate ground track for 51.6° inclination orbit."""
        track = []
        base_lon = self.iss_data.get("lon")
        if base_lon is None:
            self.iss_orbit_track = []
            return
        for deg in range(-180, 180, 6):
            rad = math.radians(deg)
            lat = 51.6 * math.sin(rad)
            lon = (base_lon + deg)
            if lon > 180: lon -= 360
            if lon < -180: lon += 360
            track.append((lat, lon))
        self.iss_orbit_track = track

    def set_base_location(self, name, lat, lon):
        """Switch base; map and flights load asynchronously."""
        self.obs_name = name
        self.obs_lat = lat
        self.obs_lon = lon
        self.cam_lat = lat
        self.cam_lon = lon
        self.target_cam_lat = lat
        self.target_cam_lon = lon
        if self.map_modes[self.map_mode_idx] != "CYBER":
            self.zoom_idx = 3
        self.current_viewport_map = None
        self.last_map_key = None
        self.flights = []
        self.selected_flight = None
        self.target_flight_idx = 0
        self.flights_ok = False
        self.flights_failed = False
        self.status_msg = "Łączę z ADS-B nad %s…" % name.split()[0]
        threading.Thread(target=self._fetch_live_data,
                         daemon=True).start()

    def update_iss_telemetry(self, data_json: str):
        """Receives live ISS coordinates from WASM JavaScript fetcher."""
        try:
            data = json.loads(data_json)
            if "latitude" in data and "longitude" in data:
                self.iss_data["lat"] = float(data["latitude"])
                self.iss_data["lon"] = float(data["longitude"])
                self.iss_data["alt_km"] = float(data.get("altitude", 416.0))
                self.iss_data["vel_kmh"] = int(data.get("velocity", 27600))
                self.iss_data["visibility"] = data.get("visibility", "daylight")
                self.iss_ok = True
                self.iss_last_ok = time.time()
                self._generate_iss_orbit_track()
        except Exception:
            pass

    # ICAO airline designators (callsign prefix). Route,
    # origin and destination are NOT in ADS-B, so they are
    # never guessed here (audit 2026-12-24).
    _AIRLINES = {
        "LOT": "Polskie Linie Lotnicze LOT",
        "DLH": "Lufthansa", "RYR": "Ryanair", "WZZ": "Wizz Air",
        "ENT": "Enter Air", "UAE": "Emirates",
        "AFR": "Air France", "BAW": "British Airways",
        "KLM": "KLM", "AUA": "Austrian Airlines",
        "SAS": "SAS", "SWR": "Swiss", "THY": "Turkish Airlines",
        "UPS": "UPS Airlines", "FDX": "FedEx Express",
        "BCS": "DHL (European Air Transport)",
        "EZY": "easyJet", "EJU": "easyJet Europe",
        "QTR": "Qatar Airways", "BTI": "airBaltic",
        "FIN": "Finnair", "CSA": "Czech Airlines",
        "TVS": "Smartwings", "CFG": "Condor",
        "EWG": "Eurowings", "VLG": "Vueling",
        "IBE": "Iberia", "TAP": "TAP Air Portugal",
        "AEE": "Aegean Airlines", "LGL": "Luxair",
    }
    _MODELS = {
        "B789": "Boeing 787-9 Dreamliner",
        "B788": "Boeing 787-8 Dreamliner",
        "B77W": "Boeing 777-300ER", "B772": "Boeing 777-200ER",
        "B773": "Boeing 777-300", "B763": "Boeing 767-300",
        "B744": "Boeing 747-400", "B748": "Boeing 747-8",
        "B738": "Boeing 737-800", "B38M": "Boeing 737 MAX 8",
        "B39M": "Boeing 737 MAX 9", "B737": "Boeing 737-700",
        "B736": "Boeing 737-600",
        "A359": "Airbus A350-900", "A35K": "Airbus A350-1000",
        "A333": "Airbus A330-300", "A332": "Airbus A330-200",
        "A339": "Airbus A330-900neo", "A388": "Airbus A380-800",
        "A321": "Airbus A321", "A21N": "Airbus A321neo",
        "A320": "Airbus A320", "A20N": "Airbus A320neo",
        "A319": "Airbus A319", "A318": "Airbus A318",
        "A223": "Airbus A220-300", "BCS3": "Airbus A220-300",
        "A221": "Airbus A220-100", "BCS1": "Airbus A220-100",
        "E75S": "Embraer 175", "E170": "Embraer 170",
        "E190": "Embraer 190", "E195": "Embraer 195",
        "E290": "Embraer E190-E2", "E295": "Embraer E195-E2",
        "AT76": "ATR 72-600", "AT75": "ATR 72-500",
        "CRJ9": "Bombardier CRJ-900", "DH8D": "Dash 8 Q400",
        "C172": "Cessna 172", "C152": "Cessna 152",
        "P28A": "Piper PA-28", "DA40": "Diamond DA40",
        "SR22": "Cirrus SR22",
    }

    def _decode_flight_metadata(self, cs, ac_type):
        """(airline or None, model or None) from real codes."""
        airline = self._AIRLINES.get((cs or "")[:3].upper())
        model = self._MODELS.get((ac_type or "").upper())
        if model is None and ac_type:
            model = "Typ %s" % ac_type.upper()
        return airline, model

    @staticmethod
    def _dist_bearing(lat1, lon1, lat2, lon2):
        """(distance km, bearing deg) between two points."""
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = (math.sin(dp / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
        dist = 6371.0 * 2 * math.atan2(math.sqrt(a),
                                       math.sqrt(1 - a))
        y = math.sin(dl) * math.cos(p2)
        x = (math.cos(p1) * math.sin(p2)
             - math.sin(p1) * math.cos(p2) * math.cos(dl))
        return dist, (math.degrees(math.atan2(y, x)) + 360) % 360

    def _tile_loader_worker(self):
        """Asynchronously preloads high-resolution map tiles on native Linux / TrimUI Brick."""
        while self.thread_running:
            mode = self.map_modes[self.map_mode_idx]
            if mode != "CYBER":
                cur_key = (mode, round(self.obs_lat, 2), round(self.obs_lon, 2), self.zoom_idx)
                if cur_key != self.last_map_key:
                    map_img = self.tile_manager.build_viewport_map(mode, self.obs_lat, self.obs_lon, self.zoom_idx, 602, 500)
                    if map_img:
                        self.current_viewport_map = map_img
                        self.last_map_key = cur_key
            for _ in range(3):
                if not self.thread_running:
                    break
                time.sleep(0.5)

    def get_missing_tiles(self) -> List[Tuple[str, int, int, int]]:
        """Returns list of (mode, z, x, y) tiles needed for current viewport (used by WASM JS fetcher)."""
        mode = self.map_modes[self.map_mode_idx]
        if mode == "CYBER":
            return []

        zoom_map = [4, 6, 7, 8, 9, 10]
        z = zoom_map[min(self.zoom_idx, len(zoom_map) - 1)]

        lat_rad = math.radians(self.obs_lat)
        n = 2.0 ** z
        cx_tile = (self.obs_lon + 180.0) / 360.0 * n
        cy_tile = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n

        center_tx = int(cx_tile)
        center_ty = int(cy_tile)

        missing = []
        for dx in [-1, 0, 1]:
            for dy in [-1, 0, 1]:
                tx = center_tx + dx
                ty = center_ty + dy
                if (mode, z, tx, ty) not in self.tile_manager.mem_cache:
                    missing.append((mode, z, tx, ty))
        return missing

    def receive_tile_bytes(self, mode: str, z: int, x: int, y: int, tile_bytes: bytes):
        """Receives downloaded tile bytes directly from WASM JavaScript fetcher."""
        try:
            img = Image.open(io.BytesIO(tile_bytes)).convert("RGBA")
            self.tile_manager.mem_cache[(mode, z, x, y)] = img
            new_map = self.tile_manager.build_viewport_map(mode, self.obs_lat, self.obs_lon, self.zoom_idx, 602, 500)
            if new_map:
                self.current_viewport_map = new_map
        except Exception:
            pass

    def _fetch_live_data(self):
        """ISS (wheretheiss.at) + ADS-B (adsb.lol, OpenSky
        fallback). Empty sky is a valid live answer; failure
        keeps the last data and says so. Nothing is invented:
        missing fields stay None and render as "brak danych".
        """
        if self._fetch_busy:
            return
        self._fetch_busy = True
        obs_lat, obs_lon = self.obs_lat, self.obs_lon
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        try:
            # 1. ISS position
            try:
                req = urllib.request.Request(
                    WHERETHEISS_URL,
                    headers={"User-Agent": "BrickDeck/2.0"})
                with urllib.request.urlopen(
                        req, context=ssl_ctx, timeout=3.5) as resp:
                    data = json.loads(resp.read().decode())
                self.iss_data = {
                    "lat": float(data["latitude"]),
                    "lon": float(data["longitude"]),
                    "alt_km": float(data["altitude"]),
                    "vel_kmh": float(data["velocity"]),
                    "visibility": data.get("visibility"),
                }
                self.iss_ok = True
                self.iss_last_ok = time.time()
                self._generate_iss_orbit_track()
            except Exception:
                self.iss_ok = False

            # 2. ADS-B traffic within 100 NM of the base
            parsed = None
            source = ""
            try:
                url = ("https://api.adsb.lol/v2/point/"
                       "%.4f/%.4f/100" % (obs_lat, obs_lon))
                req = urllib.request.Request(
                    url, headers={
                        "User-Agent": "BrickDeck-AirRadar/2.0"})
                with urllib.request.urlopen(
                        req, context=ssl_ctx, timeout=4.0) as resp:
                    data = json.loads(resp.read().decode())
                parsed = []
                for a in data.get("ac") or []:
                    if a.get("lat") is None or a.get("lon") is None:
                        continue
                    cs = str(a.get("flight") or "").strip().upper()
                    reg = str(a.get("r") or "").strip().upper()
                    ac_type = str(a.get("t") or "").strip().upper()
                    airline, model = self._decode_flight_metadata(
                        cs, ac_type)
                    alt_raw = a.get("alt_baro")
                    on_ground = alt_raw == "ground"
                    alt_m = (None if on_ground or alt_raw is None
                             else float(alt_raw) * 0.3048)
                    vr = a.get("baro_rate")
                    gs = a.get("gs")
                    dist_km, brg = self._dist_bearing(
                        obs_lat, obs_lon,
                        float(a["lat"]), float(a["lon"]))
                    parsed.append({
                        "icao": str(a.get("hex") or ""),
                        "callsign": cs or reg or str(
                            a.get("hex") or "?").upper(),
                        "airline": airline, "model": model,
                        "reg": reg or None, "country": None,
                        "lat": float(a["lat"]),
                        "lon": float(a["lon"]),
                        "alt_m": alt_m, "on_ground": on_ground,
                        "speed_kmh": (int(gs * 1.852)
                                      if gs is not None else None),
                        "track": (float(a["track"])
                                  if a.get("track") is not None
                                  else None),
                        "vert_rate": (int(vr) if vr is not None
                                      else None),
                        "squawk": (str(a["squawk"])
                                   if a.get("squawk") else None),
                        "dist_km": dist_km, "bearing": brg,
                    })
                source = "adsb.lol"
            except Exception:
                parsed = None

            if parsed is None:
                try:
                    url = ("%s?lamin=%.3f&lomin=%.3f"
                           "&lamax=%.3f&lomax=%.3f"
                           % (OPENSKY_BASE_URL, obs_lat - 1.5,
                              obs_lon - 2.4, obs_lat + 1.5,
                              obs_lon + 2.4))
                    req = urllib.request.Request(
                        url, headers={
                            "User-Agent": "BrickDeck-ADS-B/2.0"})
                    with urllib.request.urlopen(
                            req, context=ssl_ctx,
                            timeout=4.0) as resp:
                        data = json.loads(resp.read().decode())
                    parsed = []
                    for st in data.get("states") or []:
                        if st[5] is None or st[6] is None:
                            continue
                        cs = str(st[1] or "").strip().upper()
                        airline, model = \
                            self._decode_flight_metadata(cs, "")
                        dist_km, brg = self._dist_bearing(
                            obs_lat, obs_lon, st[6], st[5])
                        if dist_km > 185.2:  # 100 NM
                            continue
                        parsed.append({
                            "icao": str(st[0] or ""),
                            "callsign": cs or str(
                                st[0] or "?").upper(),
                            "airline": airline, "model": model,
                            "reg": None,
                            "country": st[2] or None,
                            "lat": float(st[6]),
                            "lon": float(st[5]),
                            "alt_m": (float(st[7])
                                      if st[7] is not None
                                      else None),
                            "on_ground": bool(st[8]),
                            "speed_kmh": (int(st[9] * 3.6)
                                          if st[9] is not None
                                          else None),
                            "track": (float(st[10])
                                      if st[10] is not None
                                      else None),
                            "vert_rate": (int(st[11] * 196.85)
                                          if st[11] is not None
                                          else None),
                            "squawk": (str(st[14])
                                       if st[14] else None),
                            "dist_km": dist_km, "bearing": brg,
                        })
                    source = "OpenSky"
                except Exception:
                    parsed = None

            if parsed is not None:
                if (obs_lat, obs_lon) != (self.obs_lat,
                                          self.obs_lon):
                    return  # base changed meanwhile
                # Nearest first: the cap must not drop the
                # closest aircraft (old code took API order).
                parsed.sort(key=lambda f: f["dist_km"])
                keep_icao = (self.selected_flight or {}).get("icao")
                self.flights = parsed[:40]
                self.target_flight_idx = 0
                for i, fl in enumerate(self.flights):
                    if keep_icao and fl["icao"] == keep_icao:
                        self.target_flight_idx = i
                        break
                self.selected_flight = (
                    self.flights[self.target_flight_idx]
                    if self.flights else None)
                self.flights_ok = True
                self.flights_failed = False
                self.flights_last_ok = time.time()
                self.flights_source = source
                self.status_msg = (
                    "ADS-B (%s): %d maszyn" % (source,
                                               len(self.flights)))
            else:
                self.flights_ok = False
                self.flights_failed = True
                self.status_msg = (
                    "Brak połączenia z ADS-B"
                    + (" (ostatnie dane)" if self.flights else ""))
        finally:
            self._fetch_busy = False

    def _background_worker(self):
        while self.thread_running:
            self._fetch_live_data()
            for _ in range(20):
                if not self.thread_running:
                    break
                time.sleep(0.5)

    def update(self, dt: float):
        self.sweep_angle = (self.sweep_angle + dt * 65.0) % 360.0
        lat_diff = self.target_cam_lat - self.cam_lat
        lon_diff = self.target_cam_lon - self.cam_lon
        self.cam_lat += lat_diff * min(1.0, dt * 6.0)
        self.cam_lon += lon_diff * min(1.0, dt * 6.0)
        target_z = self.zoom_levels[self.zoom_idx]
        self.zoom += (target_z - self.zoom) * min(1.0, dt * 7.5)
        # Short dead-reckoning between 10 s polls, only with
        # fresh data and a real track/speed. Never bounce the
        # aircraft back (old code flipped track by 180 deg).
        age = (time.time() - self.flights_last_ok
               if self.flights_last_ok else 9999)
        if age < 30:
            for fl in self.flights:
                if fl.get("track") is None or not fl.get(
                        "speed_kmh"):
                    continue
                t_rad = math.radians(fl["track"])
                dist_deg = (fl["speed_kmh"] / 3600.0 * dt) / 111.0
                fl["lat"] += math.cos(t_rad) * dist_deg
                fl["lon"] += (math.sin(t_rad) * dist_deg
                              / max(0.2, math.cos(
                                  math.radians(fl["lat"]))))
                fl["dist_km"], fl["bearing"] = self._dist_bearing(
                    self.obs_lat, self.obs_lon, fl["lat"], fl["lon"])

    def _project_ortho(self, lat_deg: float, lon_deg: float, cx: int, cy: int, r: float) -> Tuple[int, int, bool]:
        """Project latitude/longitude onto 3D orthographic sphere centered at (cam_lat, cam_lon)."""
        c_lat = math.radians(self.cam_lat)
        c_lon = math.radians(self.cam_lon)
        lat = math.radians(lat_deg)
        lon = math.radians(lon_deg)

        cos_lat = math.cos(lat)
        sin_lat = math.sin(lat)
        dlon = lon - c_lon

        x = r * cos_lat * math.sin(dlon)
        y = - r * (math.cos(c_lat) * sin_lat - math.sin(c_lat) * cos_lat * math.cos(dlon))
        z = math.sin(c_lat) * sin_lat + math.cos(c_lat) * cos_lat * math.cos(dlon)

        px = int(cx + x)
        py = int(cy + y)
        is_visible = (z > 0.0)
        return px, py, is_visible

    def handle_pointer(self, cx: int, cy: int, is_down: bool):
        """Secondary pointer support for browser simulation."""
        if self.flight_modal_open:
            if is_down:
                mx, my, mw, mh = 160, 60, 704, 648
                close_x0, close_y0 = mx + mw - 54, my + 14
                close_x1, close_y1 = mx + mw - 18, my + 46
                if (close_x0 <= cx <= close_x1 and close_y0 <= cy <= close_y1) or not (mx <= cx <= mx + mw and my <= cy <= my + mh):
                    self.flight_modal_open = False
            return

        best_flight = None
        best_dist = 26.0

        for idx, fl in enumerate(self.flights):
            sx = fl.get("_screen_x")
            sy = fl.get("_screen_y")
            if sx is not None and sy is not None:
                d = math.hypot(cx - sx, cy - sy)
                if d < best_dist:
                    best_dist = d
                    best_flight = fl
                    self.target_flight_idx = idx

        self.hovered_flight = best_flight
        if best_flight:
            self.selected_flight = best_flight
            if is_down:
                self.flight_modal_open = True

    def handle_input(self, event: str) -> bool:
        """Physical Button Controls for TrimUI Brick console."""
        # 1. Modal Navigation (Flight Card Opened)
        if self.flight_modal_open:
            if event in ("BTN_B",):
                self.flight_modal_open = False
                return True
            elif event in ("LEFT", "BTN_L1"):
                if self.flights:
                    self.target_flight_idx = (self.target_flight_idx - 1) % len(self.flights)
                    self.selected_flight = self.flights[self.target_flight_idx]
                    return True
            elif event in ("RIGHT", "BTN_R1"):
                if self.flights:
                    self.target_flight_idx = (self.target_flight_idx + 1) % len(self.flights)
                    self.selected_flight = self.flights[self.target_flight_idx]
                    return True
            elif event in ("BTN_A",):
                return True  # card already shows this flight
            return False

        # 2. Location Picker Modal
        if self.modal_open:
            if event in ("UP",):
                if self.city_picker_idx > 0:
                    self.city_picker_idx -= 1
                    return True
            elif event in ("DOWN",):
                if self.city_picker_idx < len(PRESET_CITIES) - 1:
                    self.city_picker_idx += 1
                    return True
            elif event in ("BTN_A",):
                name, lat, lon, _ = PRESET_CITIES[self.city_picker_idx]
                self.set_base_location(name, lat, lon)
                self.modal_open = False
                return True
            elif event in ("BTN_B",):
                self.modal_open = False
                return True
            return False

        # 3. Main Console Controls (TrimUI Brick)
        # Target Cycling via Shoulder Buttons [L1] / [R1]
        if event in ("BTN_R1",):
            if self.flights:
                self.target_flight_idx = (self.target_flight_idx + 1) % len(self.flights)
                self.selected_flight = self.flights[self.target_flight_idx]
                return True
        elif event in ("BTN_L1",):
            if self.flights:
                self.target_flight_idx = (self.target_flight_idx - 1) % len(self.flights)
                self.selected_flight = self.flights[self.target_flight_idx]
                return True

        # Map mode: L2/R2 (SELECT alone is part of the exit
        # combo, so it is not used here). Tiles load in the
        # background worker; input never blocks on network.
        elif event in ("BTN_L2", "BTN_R2"):
            self.map_mode_idx = (self.map_mode_idx + 1) % len(
                self.map_modes)
            mode = self.map_modes[self.map_mode_idx]
            if mode == "CYBER":
                self.zoom_idx = 0
            elif self.zoom_idx < 2:
                self.zoom_idx = 3
            self.current_viewport_map = None
            self.last_map_key = None
            return True

        # Open Flight Details Card via [A]
        elif event in ("BTN_A",):
            if self.flights:
                self.selected_flight = self.flights[self.target_flight_idx]
                self.flight_modal_open = True
                return True

        # Open City / GPS Picker via [B]
        elif event in ("BTN_B",):
            self.modal_open = True
            return True

        # Zoom in/out: X/Y. The tile worker rebuilds the map;
        # the old map is dropped so aircraft never sit on a
        # wrong-scale background.
        elif event in ("BTN_X",):
            max_idx = (2 if self.map_modes[self.map_mode_idx]
                       == "CYBER" else len(self.zoom_levels) - 1)
            if self.zoom_idx < max_idx:
                self.zoom_idx += 1
                self.current_viewport_map = None
                self.last_map_key = None
            return True
        elif event in ("BTN_Y",):
            if self.zoom_idx > 0:
                self.zoom_idx -= 1
                self.current_viewport_map = None
                self.last_map_key = None
            return True

        # D-Pad Controls:
        # In Tactical Radar mode: D-Pad Left/Right also cycles aircraft targets!
        elif event in ("LEFT",):
            if self.zoom >= 2.2 and self.flights:
                self.target_flight_idx = (self.target_flight_idx - 1) % len(self.flights)
                self.selected_flight = self.flights[self.target_flight_idx]
                return True
            else:
                self.target_cam_lon = (self.target_cam_lon - 22.0 / max(0.5, self.zoom))
                if self.target_cam_lon < -180: self.target_cam_lon += 360
                return True
        elif event in ("RIGHT",):
            if self.zoom >= 2.2 and self.flights:
                self.target_flight_idx = (self.target_flight_idx + 1) % len(self.flights)
                self.selected_flight = self.flights[self.target_flight_idx]
                return True
            else:
                self.target_cam_lon = (self.target_cam_lon + 22.0 / max(0.5, self.zoom))
                if self.target_cam_lon > 180: self.target_cam_lon -= 360
                return True
        elif event in ("UP",):
            self.target_cam_lat = min(85.0, self.target_cam_lat + 16.0 / max(0.5, self.zoom))
            return True
        elif event in ("DOWN",):
            self.target_cam_lat = max(-85.0, self.target_cam_lat - 16.0 / max(0.5, self.zoom))
            return True

        return False

    def _draw_aircraft_photo(self, draw, px: int, py: int, pw: int, ph: int, fl: Dict):
        """Procedural side-view airliner photo in authentic colorful airline livery."""
        # Bright, inviting sky gradient
        draw.rounded_rectangle([(px, py), (px + pw, py + ph)], radius=12, fill=(35, 75, 140), outline=(0, 200, 255), width=2)
        for y_off in range(ph - 4):
            rat = y_off / float(ph)
            r_c = int(35 + rat * 45)
            g_c = int(85 + rat * 75)
            b_c = int(170 + rat * 65)
            draw.line([(px + 2, py + 2 + y_off), (px + pw - 2, py + 2 + y_off)], fill=(r_c, g_c, b_c))

        # Fluffy white clouds
        for cx_c, cy_c, cr_c in [(px + 60, py + 35, 24), (px + 95, py + 30, 30), (px + 130, py + 35, 22),
                                 (px + pw - 120, py + 45, 26), (px + pw - 85, py + 40, 32)]:
            draw.ellipse([(cx_c - cr_c, cy_c - cr_c // 2), (cx_c + cr_c, cy_c + cr_c // 2)], fill=(255, 255, 255, 180))

        # Bright contrail
        contrail_y = py + ph // 2 + 12
        draw.line([(px + 25, contrail_y), (px + pw // 2 - 20, contrail_y)], fill=(255, 255, 255), width=4)
        draw.line([(px + 50, contrail_y - 2), (px + pw // 2 - 40, contrail_y - 2)], fill=(240, 250, 255), width=2)

        airline = fl.get("airline", "")
        callsign = fl.get("callsign", "")

        if "LOT" in airline or "LOT" in callsign:
            body_col = (255, 255, 255)
            belly_col = (14, 42, 110)
            tail_col = (10, 32, 95)
            accent_col = (255, 200, 20)
        elif "Lufthansa" in airline or "DLH" in callsign:
            body_col = (252, 252, 255)
            belly_col = (12, 28, 65)
            tail_col = (8, 22, 55)
            accent_col = (255, 195, 0)
        elif "Ryanair" in airline or "RYR" in callsign:
            body_col = (248, 250, 255)
            belly_col = (10, 35, 115)
            tail_col = (10, 35, 115)
            accent_col = (255, 215, 0)
        elif "Wizz" in airline or "WZZ" in callsign:
            body_col = (255, 255, 255)
            belly_col = (185, 20, 115)
            tail_col = (215, 25, 135)
            accent_col = (0, 210, 255)
        elif "Emirates" in airline or "UAE" in callsign:
            body_col = (255, 255, 255)
            belly_col = (235, 238, 245)
            tail_col = (210, 25, 30)
            accent_col = (220, 180, 45)
        elif "Air France" in airline or "AFR" in callsign:
            body_col = (255, 255, 255)
            belly_col = (18, 38, 85)
            tail_col = (14, 32, 80)
            accent_col = (235, 35, 45)
        elif "Enter" in airline or "ENT" in callsign:
            body_col = (255, 255, 255)
            belly_col = (0, 160, 220)
            tail_col = (0, 160, 220)
            accent_col = (255, 130, 0)
        elif "KLM" in airline or "KLM" in callsign:
            body_col = (0, 168, 240)
            belly_col = (240, 245, 250)
            tail_col = (0, 138, 215)
            accent_col = (255, 255, 255)
        elif "British" in airline or "BAW" in callsign:
            body_col = (255, 255, 255)
            belly_col = (12, 35, 80)
            tail_col = (180, 25, 40)
            accent_col = (20, 50, 120)
        else:
            body_col = (255, 255, 255)
            belly_col = (25, 60, 110)
            tail_col = (0, 175, 240)
            accent_col = (255, 210, 0)

        ac_x = px + pw // 2 + 10
        ac_y = py + ph // 2 + 8
        fuse_len = 240
        fuse_h = 26
        fx0 = ac_x - fuse_len // 2
        fy0 = ac_y - fuse_h // 2

        # Fuselage
        draw.rounded_rectangle([(fx0 + 32, fy0), (fx0 + fuse_len - 32, fy0 + fuse_h)], radius=7, fill=body_col)
        draw.polygon([(fx0 + 34, fy0), (fx0, fy0 + fuse_h // 2), (fx0 + 34, fy0 + fuse_h)], fill=body_col)
        draw.polygon([(fx0 + 8, fy0 + fuse_h // 2 - 4), (fx0, fy0 + fuse_h // 2), (fx0 + 8, fy0 + fuse_h // 2 + 4)], fill=(35, 42, 50))
        draw.polygon([(fx0 + 14, fy0 + 5), (fx0 + 26, fy0 + 3), (fx0 + 28, fy0 + 8), (fx0 + 18, fy0 + 9)], fill=(16, 28, 48))
        draw.rectangle([(fx0 + 28, fy0 + fuse_h // 2 + 2), (fx0 + fuse_len - 38, fy0 + fuse_h)], fill=belly_col)
        draw.polygon([(fx0 + fuse_len - 35, fy0), (fx0 + fuse_len, fy0 + 9), (fx0 + fuse_len - 35, fy0 + fuse_h)], fill=body_col)

        # Tail
        draw.polygon([(fx0 + fuse_len - 58, fy0), (fx0 + fuse_len - 16, fy0 - 48), (fx0 + fuse_len, fy0 - 46), (fx0 + fuse_len - 22, fy0)], fill=tail_col)
        draw.ellipse([(fx0 + fuse_len - 24, fy0 - 36), (fx0 + fuse_len - 10, fy0 - 22)], fill=accent_col)
        draw.polygon([(fx0 + fuse_len - 28, fy0 + 7), (fx0 + fuse_len + 16, fy0 + 9), (fx0 + fuse_len - 12, fy0 + 14)],
                     fill=(min(255, tail_col[0] + 30), min(255, tail_col[1] + 30), min(255, tail_col[2] + 30)))

        # Windows
        win_y = fy0 + 7
        for wx in range(fx0 + 40, fx0 + fuse_len - 48, 6):
            draw.rectangle([(wx, win_y), (wx + 3, win_y + 4)], fill=(20, 45, 80))

        # Swept Wing
        draw.polygon([(ac_x - 38, ac_y + 6), (ac_x - 10, ac_y + 40), (ac_x + 10, ac_y + 40), (ac_x + 18, ac_y + 6)],
                     fill=(210, 218, 228), outline=(160, 172, 188))
        draw.polygon([(ac_x + 10, ac_y + 40), (ac_x + 14, ac_y + 26), (ac_x + 18, ac_y + 40)], fill=accent_col)

        # Jet Engine
        eng_x = ac_x - 20
        eng_y = ac_y + 14
        draw.rounded_rectangle([(eng_x, eng_y), (eng_x + 40, eng_y + 18)], radius=5, fill=(185, 195, 210), outline=(130, 142, 158))
        draw.ellipse([(eng_x - 3, eng_y + 1), (eng_x + 6, eng_y + 17)], fill=(30, 40, 55))
        draw.polygon([(eng_x + 40, eng_y + 3), (eng_x + 46, eng_y + 9), (eng_x + 40, eng_y + 15)], fill=(55, 65, 80))

        # Badges on the drawing (not a photo of this aircraft)
        model_txt = "✈ %s (rysunek poglądowy)" % (
            fl.get('model') or "model nieznany")
        mw_txt = int(draw.textlength(model_txt, font=get_font(11, bold=True))) + 20
        mw_txt = min(mw_txt, pw - 24)
        draw.rounded_rectangle([(px + 12, py + ph - 36), (px + 12 + mw_txt, py + ph - 8)], radius=6, fill=(16, 26, 44, 230), outline=(0, 220, 255))
        draw.text((px + 22, py + ph - 30), model_txt, fill=(0, 240, 255), font=get_font(11, bold=True))
        reg_txt = "REG: %s" % (fl.get('reg') or "brak danych")
        reg_w = draw.textlength(reg_txt, font=get_font(11, bold=True))
        draw.text((px + pw - 16 - reg_w, py + 12), reg_txt, fill=(255, 255, 255), font=get_font(11, bold=True))

    def _draw_flight_modal(self, canvas, fl: Dict):
        """Render welcoming, bright flight details modal card with airliner photo and telemetry stats."""
        canvas.draw.rectangle([(0, 0), (canvas.width, canvas.height)], fill=(4, 8, 16, 220))

        mx, my, mw, mh = 160, 60, 704, 648
        canvas.draw.rounded_rectangle([(mx, my), (mx + mw, my + mh)], radius=16, fill=(24, 34, 52), outline=COLOR_CYBER_CYAN, width=2)

        canvas.draw.rounded_rectangle([(mx + 2, my + 2), (mx + mw - 2, my + 60)], radius=14, fill=(32, 46, 70))
        canvas.draw.line([(mx, my + 60), (mx + mw, my + 60)], fill=COLOR_CYBER_CYAN, width=2)

        airline = (fl.get("airline") or "Linia nieznana z ADS-B").upper()
        canvas.draw.text((mx + 24, my + 10),
                         canvas.fit_text(f"✈ {airline}", get_font(13, bold=True), mw - 110),
                         fill=(255, 255, 255), font=get_font(13, bold=True))
        canvas.draw.text((mx + 24, my + 36),
                         canvas.fit_text("Znak: %s  |  ICAO24: %s  |  Squawk: %s" % (
                             fl['callsign'],
                             (fl.get('icao') or 'brak').upper(),
                             fl.get('squawk') or 'brak'),
                                         get_font(11, bold=True), mw - 110),
                         fill=COLOR_CYBER_CYAN, font=get_font(11, bold=True))

        canvas.draw.rounded_rectangle([(mx + mw - 54, my + 14), (mx + mw - 18, my + 46)], radius=6, fill=(225, 45, 55), outline=(255, 120, 130))
        canvas.draw.text((mx + mw - 41, my + 19), "✕", fill=(255, 255, 255), font=get_font(14, bold=True))

        # Photo Box
        px, py, pw, ph = mx + 20, my + 72, mw - 40, 180
        self._draw_aircraft_photo(canvas.draw, px, py, pw, ph, fl)

        # Position vs base. Origin/destination/progress are
        # not broadcast in ADS-B and are not guessed.
        rx, ry, rw = mx + 20, my + 264, mw - 40
        canvas.draw.rounded_rectangle(
            [(rx, ry), (rx + rw, ry + 88)], radius=10,
            fill=(28, 40, 62), outline=COLOR_BORDER)
        canvas.draw.text(
            (rx + 16, ry + 10),
            canvas.fit_text(
                "Od bazy (%s): %.0f km, namiar %03.0f°"
                % (self.obs_name.split("(")[0].strip(),
                   fl.get("dist_km", 0), fl.get("bearing", 0)),
                get_font(12, bold=True), rw - 32),
            fill=(255, 255, 255), font=get_font(12, bold=True))
        canvas.draw.text(
            (rx + 16, ry + 42),
            canvas.fit_text(
                "Trasa (skąd–dokąd) nie jest nadawana w ADS-B, "
                "więc jej nie pokazuję.",
                get_font(11), rw - 32),
            fill=COLOR_TEXT_SECONDARY, font=get_font(11))

        # Telemetry Stats
        tx, ty, tw = mx + 20, my + 358, mw - 40
        canvas.draw.rounded_rectangle([(tx, ty), (tx + tw, ty + 215)], radius=10, fill=(26, 36, 56), outline=COLOR_BORDER)

        alt = fl.get("alt_m")
        speed = fl.get("speed_kmh")
        age = (time.time() - self.flights_last_ok
               if self.flights_last_ok else None)
        col1 = [
            ("Pułap:", "na ziemi" if fl.get("on_ground") else
             "brak danych" if alt is None else
             "FL%03d (%s m)" % (int(alt * 3.28084 / 100),
                                format(int(alt), ",").replace(
                                    ",", " "))),
            ("Prędkość wzgl. ziemi:",
             "brak danych" if speed is None
             else "%d km/h" % speed),
            ("Kurs:", "brak danych" if fl.get("track") is None
             else "%.0f°" % fl["track"]),
            ("Wznoszenie:", "brak danych"
             if fl.get("vert_rate") is None
             else "%+d ft/min" % fl["vert_rate"]),
        ]
        col2 = [
            ("Squawk:", fl.get("squawk") or "brak danych"),
            ("Pozycja:", "%.4f°, %.4f°" % (fl["lat"], fl["lon"])),
            ("Kraj rejestracji:", fl.get("country")
             or "brak w tym źródle"),
            ("Dane ADS-B:", "brak" if age is None else
             "sprzed %d s (%s)" % (int(age),
                                   self.flights_source)),
        ]

        col_w = tw // 2 - 28
        for idx, (lbl, val) in enumerate(col1):
            sy = ty + 14 + idx * 50
            canvas.draw.text((tx + 16, sy), canvas.fit_text(lbl, get_font(10), col_w),
                             fill=(160, 185, 215), font=get_font(10, bold=False))
            canvas.draw.text((tx + 16, sy + 20),
                             canvas.fit_text(val, get_font(12, bold=True), col_w),
                             fill=(255, 255, 255), font=get_font(12, bold=True))

        for idx, (lbl, val) in enumerate(col2):
            sy = ty + 14 + idx * 50
            canvas.draw.text((tx + tw // 2 + 10, sy),
                             canvas.fit_text(lbl, get_font(10), col_w),
                             fill=(160, 185, 215), font=get_font(10, bold=False))
            col_v = COLOR_PHOSPHOR_GREEN if idx == 3 else (255, 255, 255)
            canvas.draw.text((tx + tw // 2 + 10, sy + 20),
                             canvas.fit_text(val, get_font(12, bold=True), col_w),
                             fill=col_v, font=get_font(12, bold=True))

        nav_txt = "[L1/R1] Inny samolot  |  [B] Zamknij kartę"
        canvas.draw.text((mx + 24, my + mh - 32),
                         canvas.fit_text(nav_txt, get_font(12, bold=True), mw - 48),
                         fill=COLOR_FLIPPER_AMBER, font=get_font(12, bold=True))

    def render(self, canvas):
        card_w_left = 634
        card_w_right = 316

        cur_mode = self.map_modes[self.map_mode_idx]
        cur_mode_name = self.map_mode_names[self.map_mode_idx]

        # ----------------------------------------------------------------------
        # Left Panel: Radar & Global Map Viewport
        # ----------------------------------------------------------------------
        canvas.draw_card(
            32, 66, card_w_left, 634,
            title="SAMOLOTY ADS-B",
            subtitle=f"Baza: {self.obs_name}",
            border_color=COLOR_CYBER_CYAN
        )

        vx = 48
        vy = 118
        vw = card_w_left - 32
        vh = 500

        cx = vx + vw // 2
        cy = vy + vh // 2
        globe_r = int(185 * self.zoom)

        # ----------------------------------------------------------------------
        # 1. MAP LAYER RENDERING
        # ----------------------------------------------------------------------
        if cur_mode != "CYBER":
            # Stitched Esri World Street Map / World Imagery tiles
            if self.current_viewport_map:
                canvas.image.paste(self.current_viewport_map, (vx, vy))
            else:
                fallback_col = (240, 240, 246) if cur_mode == "STREET" else (22, 36, 56)
                canvas.draw.rectangle([(vx, vy), (vx + vw, vy + vh)], fill=fallback_col)
                load_txt = "POBIERANIE KAFELKÓW MAPY…"
                load_w = int(canvas.draw.textlength(load_txt, font=get_font(11, bold=True))) + 24
                canvas.draw.rounded_rectangle([(cx - load_w // 2, vy + 12),
                                               (cx + load_w // 2, vy + 42)],
                                              radius=6, fill=(20, 32, 52),
                                              outline=COLOR_CYBER_CYAN)
                canvas.draw.text((cx - load_w // 2 + 12, vy + 19), load_txt,
                                 fill=(0, 220, 255), font=get_font(11, bold=True))
        else:
            # 3D Super Mario World Globe: Bright Azure Ocean + Lush Emerald Continents
            canvas.draw.rectangle([(vx, vy), (vx + vw, vy + vh)], fill=(16, 24, 40))

            if self.zoom < 10.0:
                # Atmosphere Halo
                for i in range(14, 0, -3):
                    gr = globe_r + i
                    canvas.draw.ellipse([(cx - gr, cy - gr), (cx + gr, cy + gr)], outline=(30, 140, 240), width=2)

                # Bright Azure Ocean Base
                canvas.draw.ellipse([(cx - globe_r, cy - globe_r), (cx + globe_r, cy + globe_r)],
                                    fill=(28, 120, 215), outline=(0, 220, 255), width=2)

                # Meridians & Parallels Graticule
                for m_lon in range(-180, 180, 30):
                    pts = []
                    for m_lat in range(-80, 81, 10):
                        px, py, vis = self._project_ortho(m_lat, m_lon, cx, cy, globe_r)
                        if vis and (vx <= px <= vx + vw and vy <= py <= vy + vh):
                            pts.append((px, py))
                        else:
                            if len(pts) > 1: canvas.draw.line(pts, fill=(40, 150, 245), width=1)
                            pts = []
                    if len(pts) > 1: canvas.draw.line(pts, fill=(40, 150, 245), width=1)

                for p_lat in [-60, -30, 0, 30, 60]:
                    pts = []
                    for p_lon in range(-180, 181, 10):
                        px, py, vis = self._project_ortho(p_lat, p_lon, cx, cy, globe_r)
                        if vis and (vx <= px <= vx + vw and vy <= py <= vy + vh):
                            pts.append((px, py))
                        else:
                            if len(pts) > 1:
                                col = (255, 215, 0) if p_lat == 0 else (40, 150, 245)
                                canvas.draw.line(pts, fill=col, width=1)
                            pts = []
                    if len(pts) > 1:
                        col = (255, 215, 0) if p_lat == 0 else (40, 150, 245)
                        canvas.draw.line(pts, fill=col, width=1)

                # Vibrant Emerald Green Continents with Sandy Gold Coasts
                for cont in CONTINENTS_GEO:
                    c_pts = [self._project_ortho(lat, lon, cx, cy, globe_r) for lon, lat in cont]
                    for i in range(len(c_pts) - 1):
                        p1, p2 = c_pts[i], c_pts[i + 1]
                        if p1[2] and p2[2]:
                            if (vx <= p1[0] <= vx + vw and vy <= p1[1] <= vy + vh) or (vx <= p2[0] <= vx + vw and vy <= p2[1] <= vy + vh):
                                canvas.draw.line([(p1[0], p1[1]), (p2[0], p2[1])], fill=(65, 195, 95), width=3)

                # Global Hubs
                font_city = get_font(10, bold=True)
                for c_name, c_lat, c_lon, iata in GLOBAL_WAYPOINTS:
                    wpx, wpy, wvis = self._project_ortho(c_lat, c_lon, cx, cy, globe_r)
                    if wvis and (vx <= wpx <= vx + vw and vy <= wpy <= vy + vh):
                        canvas.draw.ellipse([(wpx - 3, wpy - 3), (wpx + 3, wpy + 3)], fill=(255, 220, 30), outline=(255, 255, 255))
                        if self.zoom >= 1.5:
                            iw_ = canvas.draw.textlength(iata, font=font_city)
                            canvas.draw.text((min(wpx + 5, vx + vw - iw_ - 4),
                                              min(max(wpy - 8, vy + 4), vy + vh - 22)),
                                             iata, fill=(255, 255, 255), font=font_city)

                # ISS Golden Ground Track
                if self.zoom < 5.0 and self.iss_orbit_track:
                    t_pts = [self._project_ortho(lat, lon, cx, cy, globe_r) for lat, lon in self.iss_orbit_track]
                    for i in range(len(t_pts) - 1):
                        if t_pts[i][2] and t_pts[i + 1][2]:
                            canvas.draw.line([(t_pts[i][0], t_pts[i][1]), (t_pts[i + 1][0], t_pts[i + 1][1])], fill=(255, 195, 0), width=2)

                # ISS marker (real position only)
                if self.iss_data.get("lat") is not None:
                    sx, sy, is_vis = self._project_ortho(
                        self.iss_data["lat"], self.iss_data["lon"],
                        cx, cy, globe_r)
                    if is_vis and vx <= sx <= vx + vw \
                            and vy <= sy <= vy + vh:
                        canvas.draw.ellipse(
                            [(sx - 4, sy - 4), (sx + 4, sy + 4)],
                            fill=COLOR_FLIPPER_AMBER,
                            outline=(255, 255, 255))
                        canvas.draw.line([(sx - 8, sy), (sx + 8, sy)],
                                         fill=COLOR_FLIPPER_AMBER,
                                         width=2)
                        canvas.draw.text(
                            (min(sx + 10, vx + vw - 34),
                             min(max(sy - 8, vy + 4),
                                 vy + vh - 22)),
                            "ISS", fill=(255, 255, 255),
                            font=get_font(10, bold=True))

        # Viewport Outer Border
        canvas.draw.rounded_rectangle([(vx, vy), (vx + vw, vy + vh)], radius=10, outline=COLOR_CYBER_CYAN, width=2)

        # ----------------------------------------------------------------------
        # 2. Sleek Radar Scope Overlay (Dynamic Range Rings, Compass, Sweep)
        # ----------------------------------------------------------------------
        radar_r = 230
        zoom_map = [4, 6, 7, 8, 9, 10]
        z = zoom_map[min(self.zoom_idx, len(zoom_map) - 1)]

        rings_config = {
            4: [300, 600, 1000],
            6: [100, 200, 300],
            7: [50, 100, 150],
            8: [25, 50, 75],
            9: [10, 20, 35],
            10: [5, 10, 18]
        }
        ring_kms = rings_config.get(z, [25, 50, 100])

        if cur_mode != "CYBER":
            px_per_km = (256.0 * (2.0 ** z)) / (40075.0 * math.cos(math.radians(max(0.1, abs(self.obs_lat)))))
        else:
            px_per_km = radar_r / 100.0

        for km_val in ring_kms:
            cr = int(km_val * px_per_km)
            if 12 < cr <= radar_r:
                canvas.draw.ellipse([(cx - cr, cy - cr), (cx + cr, cy + cr)], outline=(0, 160, 240, 130), width=1)
                canvas.draw.text((cx + 6, cy - cr + 4), f"{km_val}km", fill=(0, 140, 220), font=get_font(10, bold=True))

        # Outer Radar Boundary
        canvas.draw.ellipse([(cx - radar_r, cy - radar_r), (cx + radar_r, cy + radar_r)], outline=(0, 180, 255, 170), width=1)

        # Compass Crosshairs
        canvas.draw.line([(cx - radar_r, cy), (cx + radar_r, cy)], fill=(0, 160, 240, 90), width=1)
        canvas.draw.line([(cx, cy - radar_r), (cx, cy + radar_r)], fill=(0, 160, 240, 90), width=1)
        canvas.draw.text((cx - 4, cy - radar_r + 4), "N", fill=(225, 45, 55), font=get_font(11, bold=True))
        canvas.draw.text((cx + radar_r - 14, cy - 6), "E", fill=(0, 140, 220), font=get_font(10, bold=True))
        canvas.draw.text((cx - 4, cy + radar_r - 16), "S", fill=(0, 140, 220), font=get_font(10, bold=True))
        canvas.draw.text((cx - radar_r + 6, cy - 6), "W", fill=(0, 140, 220), font=get_font(10, bold=True))

        # Rotating Radar Sweep Beam
        rad = math.radians(self.sweep_angle)
        sw_x = cx + int(radar_r * math.cos(rad))
        sw_y = cy + int(radar_r * math.sin(rad))
        canvas.draw.line([(cx, cy), (sw_x, sw_y)], fill=(0, 220, 255), width=2)

        # Observer Base Marker
        canvas.draw.ellipse([(cx - 7, cy - 7), (cx + 7, cy + 7)], fill=(235, 45, 55), outline=(255, 255, 255), width=2)
        obs_txt = f"★ {self.obs_name}"
        if canvas.draw.textlength(obs_txt, font=get_font(11, bold=True)) > 180:
            obs_txt = f"★ {self.obs_name.split()[0]}"
        obs_w = int(canvas.draw.textlength(obs_txt, font=get_font(11, bold=True))) + 16
        obs_x = min(cx + 12, vx + vw - obs_w - 6)
        canvas.draw.rounded_rectangle([(obs_x, cy + 12), (obs_x + obs_w, cy + 40)],
                                      radius=5, fill=(20, 32, 52))
        canvas.draw.text((obs_x + 8, cy + 18), obs_txt, fill=(255, 255, 255), font=get_font(11, bold=True))

        # ----------------------------------------------------------------------
        # 3. Aircraft Rendering (Pixel-Perfect Web Mercator / Orthographic)
        # ----------------------------------------------------------------------
        font_plane = get_font(11, bold=True)

        if cur_mode != "CYBER":
            # Exact Web Mercator (EPSG:3857) to match ESRI Map Server Tiles 1:1
            n = 2.0 ** z
            cx_tile = (self.obs_lon + 180.0) / 360.0 * n
            cy_tile = (1.0 - math.asinh(math.tan(math.radians(min(85.0, max(-85.0, self.obs_lat))))) / math.pi) / 2.0 * n

            for idx, fl in enumerate(self.flights):
                fl_lat = max(-85.0, min(85.0, fl["lat"]))
                fl_lon = fl["lon"]
                fl_lat_rad = math.radians(fl_lat)
                fl_x_tile = (fl_lon + 180.0) / 360.0 * n
                fl_y_tile = (1.0 - math.asinh(math.tan(fl_lat_rad)) / math.pi) / 2.0 * n

                ax = cx + int((fl_x_tile - cx_tile) * 256)
                ay = cy + int((fl_y_tile - cy_tile) * 256)

                fl["_screen_x"] = ax
                fl["_screen_y"] = ay
        else:
            # 3D Orthographic Projection for 3D Globe
            for idx, fl in enumerate(self.flights):
                ax, ay, is_vis = self._project_ortho(fl["lat"], fl["lon"], cx, cy, globe_r)
                if is_vis:
                    fl["_screen_x"] = ax
                    fl["_screen_y"] = ay
                else:
                    fl["_screen_x"] = -9999
                    fl["_screen_y"] = -9999

        placed_labels = []
        label_order = sorted(range(len(self.flights)),
                             key=lambda i: i != self.target_flight_idx)
        for idx in label_order:
            fl = self.flights[idx]
            ax = fl.get("_screen_x", -9999)
            ay = fl.get("_screen_y", -9999)

            if vx + 10 <= ax <= vx + vw - 10 and vy + 10 <= ay <= vy + vh - 10:
                t_rad = math.radians((fl.get("track") or 0.0) - 90)
                p_len = 12
                tip_x = ax + int(math.cos(t_rad) * p_len)
                tip_y = ay + int(math.sin(t_rad) * p_len)
                tail_l_x = ax + int(math.cos(t_rad + 2.5) * (p_len * 0.8))
                tail_l_y = ay + int(math.sin(t_rad + 2.5) * (p_len * 0.8))
                tail_r_x = ax + int(math.cos(t_rad - 2.5) * (p_len * 0.8))
                tail_r_y = ay + int(math.sin(t_rad - 2.5) * (p_len * 0.8))

                is_targeted = (idx == self.target_flight_idx)
                p_col = (255, 205, 0) if is_targeted else (0, 180, 240)

                canvas.draw.polygon([(tip_x, tip_y), (tail_l_x, tail_l_y), (ax, ay), (tail_r_x, tail_r_y)],
                                    fill=p_col, outline=(255, 255, 255))
                txt_col = (20, 35, 60) if cur_mode == "STREET" else (255, 255, 255)
                if fl.get("on_ground"):
                    lbl = "%s ziemia" % fl["callsign"]
                elif fl.get("alt_m") is not None:
                    lbl = "%s FL%03d" % (
                        fl["callsign"],
                        int(fl["alt_m"] * 3.28084 / 100))
                else:
                    lbl = fl["callsign"]
                lbl_w = int(canvas.draw.textlength(lbl, font=font_plane)) + 10
                lx = min(ax + 14, vx + vw - lbl_w - 4)
                ly = min(max(ay - 10, vy + 4), vy + vh - 26)
                rect = (lx, ly, lx + lbl_w, ly + 24)
                if not any(rect[0] < r[2] and rect[2] > r[0] and
                           rect[1] < r[3] and rect[3] > r[1]
                           for r in placed_labels):
                    placed_labels.append(rect)
                    bg = (240, 244, 250) if cur_mode == "STREET" else (16, 26, 44)
                    canvas.draw.rounded_rectangle(
                        [(lx, ly), (lx + lbl_w, ly + 24)], radius=4, fill=bg)
                    canvas.draw.text((lx + 5, ly + 4), lbl, fill=txt_col,
                                     font=font_plane)

        # ----------------------------------------------------------------------
        # 4. PHYSICAL GAMEPAD TARGET LOCK-ON HUD (TrimUI Brick)
        # ----------------------------------------------------------------------
        if self.flights and 0 <= self.target_flight_idx < len(self.flights):
            locked_fl = self.flights[self.target_flight_idx]
            lx = locked_fl.get("_screen_x")
            ly = locked_fl.get("_screen_y")

            if lx is not None and ly is not None and (vx <= lx <= vx + vw and vy <= ly <= vy + vh):
                # Pulsing Lock-On Reticle
                pulse_r = 16 + int(abs(math.sin(time.time() * 7.0)) * 4)
                canvas.draw.ellipse([(lx - pulse_r, ly - pulse_r), (lx + pulse_r, ly + pulse_r)],
                                    outline=(255, 200, 0), width=2)

                # Bold Gold Mario-style Target Brackets [ ┌ ┐ └ ┘ ]
                b_size = 22
                c_len = 8
                gold_c = (255, 205, 0)
                canvas.draw.line([(lx - b_size, ly - b_size), (lx - b_size + c_len, ly - b_size)], fill=gold_c, width=3)
                canvas.draw.line([(lx - b_size, ly - b_size), (lx - b_size, ly - b_size + c_len)], fill=gold_c, width=3)
                canvas.draw.line([(lx + b_size, ly - b_size), (lx + b_size - c_len, ly - b_size)], fill=gold_c, width=3)
                canvas.draw.line([(lx + b_size, ly - b_size), (lx + b_size, ly - b_size + c_len)], fill=gold_c, width=3)
                canvas.draw.line([(lx - b_size, ly + b_size), (lx - b_size + c_len, ly + b_size)], fill=gold_c, width=3)
                canvas.draw.line([(lx - b_size, ly + b_size), (lx - b_size, ly + b_size - c_len)], fill=gold_c, width=3)
                canvas.draw.line([(lx + b_size, ly + b_size), (lx + b_size - c_len, ly + b_size)], fill=gold_c, width=3)
                canvas.draw.line([(lx + b_size, ly + b_size), (lx + b_size, ly + b_size - c_len)], fill=gold_c, width=3)

                # Target Info Banner
                tag_txt = "CEL %d/%d: %s, %.0f km [A] KARTA" % (
                    self.target_flight_idx + 1, len(self.flights),
                    locked_fl["callsign"],
                    locked_fl.get("dist_km", 0))
                tag_w = int(canvas.draw.textlength(
                    tag_txt, font=get_font(11, bold=True))) + 14
                tag_x = max(vx + 10, min(vx + vw - tag_w - 10, lx - tag_w // 2))
                tag_y = ly - b_size - 36
                if tag_y < vy + 48:
                    tag_y = ly + b_size + 10
                canvas.draw.line([(lx, ly - b_size), (tag_x + tag_w // 2, tag_y + 26)], fill=gold_c, width=1)
                canvas.draw_badge(tag_x, tag_y, tag_txt, bg_color=(20, 32, 52), text_color=(255, 215, 0))

        # Top-Right Map Mode Pill
        mode_txt = self.map_mode_names[self.map_mode_idx]
        mode_w = int(canvas.draw.textlength(mode_txt, font=get_font(11, bold=True))) + 14
        canvas.draw_badge(vx + vw - mode_w - 10, vy + 10, mode_txt, bg_color=(20, 34, 56), text_color=(0, 220, 255))

        if cur_mode != "CYBER":
            attr = "Mapa: Esri / OpenStreetMap"
            aw = canvas.draw.textlength(attr, font=get_font(10))
            canvas.draw.text((vx + vw - aw - 8, vy + vh - 22),
                             attr, fill=(90, 110, 135),
                             font=get_font(10))
        if not self.flights:
            msg = ("Brak połączenia z ADS-B. Sprawdź Wi-Fi cegły."
                   if self.flights_failed
                   else "Łączę z ADS-B, pobieram samoloty…"
                   if not self.flights_ok
                   else "Brak samolotów w promieniu 100 NM "
                        "od bazy (dane na żywo).")
            canvas.text_box(vx + 20, vy + 52, msg, get_font(13),
                            COLOR_TEXT_SECONDARY, vw - 40,
                            line_h=30, max_lines=2)

        # Bottom Bar: data status, zoom, target prompt
        z_y = vy + vh + 12
        canvas.draw.rounded_rectangle([(vx, z_y), (vx + vw, z_y + 36)], radius=6, fill=(24, 34, 52), outline=COLOR_BORDER)
        cel_txt = "[L1/R1] ZMIEŃ CEL"
        cel_w = int(canvas.draw.textlength(cel_txt, font=get_font(11, bold=True))) + 14
        cam_txt = "%s | %s" % (
            self.status_msg, self.zoom_names[self.zoom_idx])
        canvas.draw.text((vx + 14, z_y + 10),
                         canvas.fit_text(cam_txt, get_font(11, bold=True),
                                         vw - cel_w - 36),
                         fill=(200, 220, 245), font=get_font(11, bold=True))
        canvas.draw_badge(vx + vw - cel_w - 8, z_y + 4, cel_txt, bg_color=(40, 56, 80), text_color=(255, 205, 0))

        # ----------------------------------------------------------------------
        # Right Panel: Telemetry & Aircraft Quick Card
        # ----------------------------------------------------------------------
        canvas.draw_card(
            670, 66, card_w_right, 634,
            title="SZCZEGÓŁY",
            border_color=COLOR_BORDER
        )

        rx = 686
        ry = 118
        rw = card_w_right - 32

        # 1. Observer Station Box
        canvas.draw.rounded_rectangle([(rx, ry), (rx + rw, ry + 115)], radius=8, fill=(26, 36, 56), outline=COLOR_CYBER_CYAN, width=1)
        canvas.draw.text((rx + 12, ry + 8), "BAZA OBSERWACJI:", fill=(160, 185, 215), font=get_font(10, bold=True))
        canvas.draw.text((rx + 12, ry + 28),
                         canvas.fit_text(f"★ {self.obs_name}", get_font(14, bold=True), rw - 24),
                         fill=(255, 255, 255), font=get_font(14, bold=True))
        canvas.draw.text((rx + 12, ry + 54),
                         canvas.fit_text(f"GPS: {self.obs_lat:.4f}°N, {self.obs_lon:.4f}°E",
                                         get_font(11), rw - 24),
                         fill=COLOR_CYBER_CYAN, font=get_font(11, bold=False))
        canvas.draw_badge(rx + 12, ry + 80, "[B] Zmień bazę", bg_color=(38, 54, 80), text_color=COLOR_FLIPPER_AMBER)

        # 2. Selected Aircraft Quick Card (Snapped to locked target)
        ac_y = ry + 126
        sel_fl = self.selected_flight or (self.flights[self.target_flight_idx] if self.flights else None)
        canvas.draw.rounded_rectangle([(rx, ac_y), (rx + rw, ac_y + 216)], radius=8, fill=(26, 36, 56), outline=(255, 205, 0), width=2)
        canvas.draw.text((rx + 12, ac_y + 10),
                         canvas.fit_text(f"CEL #{self.target_flight_idx + 1}: {sel_fl['callsign'] if sel_fl else '---'}",
                                         get_font(12, bold=True), rw - 24),
                         fill=(255, 215, 0), font=get_font(12, bold=True))
        canvas.draw.line([(rx + 12, ac_y + 34), (rx + rw - 12, ac_y + 34)], fill=COLOR_BORDER, width=1)
        if not sel_fl:
            canvas.text_box(
                rx + 12, ac_y + 48,
                "Brak połączenia z ADS-B." if self.flights_failed
                else "Czekam na dane ADS-B…" if not self.flights_ok
                else "Brak samolotów w 100 NM od bazy.",
                get_font(12), COLOR_TEXT_SECONDARY, rw - 24,
                line_h=30, max_lines=3)
        if sel_fl:
            canvas.draw.text((rx + 12, ac_y + 42),
                             canvas.fit_text(str(sel_fl.get('airline') or 'Linia nieznana'),
                                             get_font(11, bold=True), rw - 24),
                             fill=(255, 255, 255), font=get_font(11, bold=True))
            canvas.draw.text((rx + 12, ac_y + 66),
                             canvas.fit_text(str(sel_fl.get('model') or 'Model nieznany'),
                                             get_font(11, bold=True), rw - 24),
                             fill=(200, 220, 245), font=get_font(11, bold=True))
            fl_items = [
                ("Pułap:", "na ziemi" if sel_fl.get("on_ground")
                 else "brak danych" if sel_fl.get("alt_m") is None
                 else "FL%03d (%d m)" % (
                     int(sel_fl["alt_m"] * 3.28084 / 100),
                     int(sel_fl["alt_m"]))),
                ("Prędkość:", "brak danych"
                 if sel_fl.get("speed_kmh") is None
                 else "%d km/h" % sel_fl["speed_kmh"]),
                ("Od bazy:", "%.0f km / %03.0f°" % (
                    sel_fl.get("dist_km", 0),
                    sel_fl.get("bearing", 0))),
            ]
            s_y = ac_y + 94
            for lbl, val in fl_items:
                canvas.draw.text((rx + 12, s_y), lbl, fill=(160, 185, 215), font=get_font(10, bold=False))
                canvas.draw.text((rx + 98, s_y),
                                 canvas.fit_text(val, get_font(11, bold=True), rw - 110),
                                 fill=(255, 255, 255), font=get_font(11, bold=True))
                s_y += 25
            canvas.draw_badge(rx + 12, ac_y + 178, "[A] Karta lotu", bg_color=(34, 52, 78), text_color=(0, 220, 255))

        # 3. ISS Real-Time Flight Card
        iss_y = ac_y + 226
        canvas.draw.rounded_rectangle([(rx, iss_y), (rx + rw, iss_y + 196)], radius=8, fill=(26, 36, 56), outline=COLOR_FLIPPER_AMBER, width=1)
        canvas.draw.text((rx + 12, iss_y + 10), "★ STACJA ISS", fill=COLOR_FLIPPER_AMBER, font=get_font(12, bold=True))
        canvas.draw.line([(rx + 12, iss_y + 34), (rx + rw - 12, iss_y + 34)], fill=COLOR_BORDER, width=1)

        iss = self.iss_data
        if iss.get("lat") is None:
            iss_items = [
                ("Pozycja:", "brak danych"),
                ("Źródło:", "wheretheiss.at"),
                ("Status:", "brak połączenia"
                 if not self.iss_ok and self.flights_failed
                 else "łączę…"),
            ]
        else:
            vis = {"daylight": "światło Słońca",
                   "eclipsed": "cień Ziemi"}.get(
                       iss.get("visibility"),
                       iss.get("visibility") or "brak danych")
            iss_items = [
                ("Szer. geo.:", "%+.3f°" % iss["lat"]),
                ("Dł. geo.:", "%+.3f°" % iss["lon"]),
                ("Pułap:", "%.1f km" % iss["alt_km"]),
                ("Prędkość:", "%s km/h" % format(
                    int(iss["vel_kmh"]), ",").replace(",", " ")),
                ("Oświetlenie:", vis),
                ("Dane z:", time.strftime(
                    "%H:%M:%S",
                    time.localtime(self.iss_last_ok))
                 if self.iss_last_ok else "brak"),
            ]
        s_y = iss_y + 42
        for lbl, val in iss_items:
            canvas.draw.text((rx + 12, s_y), lbl, fill=(160, 185, 215), font=get_font(10, bold=False))
            canvas.draw.text((rx + 122, s_y),
                             canvas.fit_text(val, get_font(11, bold=True), rw - 134),
                             fill=(255, 255, 255), font=get_font(11, bold=True))
            s_y += 25

        # ----------------------------------------------------------------------
        # Modal 1: Flight Details Card with Airliner Photo / Profile
        # ----------------------------------------------------------------------
        if self.flight_modal_open and self.selected_flight:
            self._draw_flight_modal(canvas, self.selected_flight)

        # ----------------------------------------------------------------------
        # Modal 2: Location Picker / Fly-to City
        # ----------------------------------------------------------------------
        if self.modal_open:
            canvas.draw.rectangle([(0, 0), (canvas.width, canvas.height)], fill=(5, 8, 16, 230))
            modal_x = 180
            modal_y = 100
            modal_w = 664
            modal_h = 560
            canvas.draw.rounded_rectangle([(modal_x, modal_y), (modal_x + modal_w, modal_y + modal_h)],
                                          radius=14, fill=(28, 40, 62), outline=COLOR_CYBER_CYAN, width=2)

            canvas.draw.text((modal_x + 24, modal_y + 14),
                             canvas.fit_text("WYBÓR STACJI BAZOWEJ", get_font(15, bold=True), modal_w - 48),
                             fill=(0, 220, 255), font=get_font(15, bold=True))
            canvas.draw.text((modal_x + 24, modal_y + 46),
                             canvas.fit_text("Wybierz stację — mapa i radar przeniosą się do celu",
                                             get_font(11), modal_w - 48),
                             fill=(180, 205, 235), font=get_font(11, bold=False))
            canvas.draw.line([(modal_x + 20, modal_y + 72), (modal_x + modal_w - 20, modal_y + 72)], fill=COLOR_BORDER, width=1)

            list_start_y = modal_y + 84
            row_h = 38
            max_visible_rows = 10
            start_i = max(0, min(self.city_picker_idx - 4, len(PRESET_CITIES) - max_visible_rows))
            for i, (name, lat, lon, country) in enumerate(PRESET_CITIES[start_i:start_i + max_visible_rows]):
                real_idx = start_i + i
                is_cur = (real_idx == self.city_picker_idx)
                cy_row = list_start_y + i * row_h
                bg_col = (42, 62, 92) if is_cur else (30, 42, 64)
                out_col = COLOR_FLIPPER_AMBER if is_cur else COLOR_BORDER

                canvas.draw.rounded_rectangle([(modal_x + 24, cy_row), (modal_x + modal_w - 24, cy_row + 32)],
                                              radius=6, fill=bg_col, outline=out_col, width=2 if is_cur else 1)

                canvas.draw.text((modal_x + 36, cy_row + 7),
                                 canvas.fit_text(name, get_font(12, bold=is_cur), 300),
                                 fill=(255, 255, 255), font=get_font(12, bold=is_cur))
                canvas.draw.text((modal_x + 348, cy_row + 7),
                                 canvas.fit_text(country, get_font(11), 130),
                                 fill=(160, 190, 225), font=get_font(11, bold=False))
                coord_txt = f"{lat:+.2f}°, {lon:+.2f}°"
                coord_w = canvas.draw.textlength(coord_txt, font=get_font(11, bold=True))
                canvas.draw.text((modal_x + modal_w - 36 - coord_w, cy_row + 7),
                                 coord_txt, fill=(0, 220, 255), font=get_font(11, bold=True))

            bot_y = modal_y + modal_h - 60
            canvas.draw.line([(modal_x + 20, bot_y), (modal_x + modal_w - 20, bot_y)], fill=COLOR_BORDER, width=1)
            canvas.draw.text((modal_x + 24, bot_y + 16),
                             canvas.fit_text("[D-Pad G/D] Wybierz  |  [A] Leć do celu  |  [B] Anuluj",
                                             get_font(12, bold=True), modal_w - 48),
                             fill=(255, 255, 255), font=get_font(12, bold=True))
