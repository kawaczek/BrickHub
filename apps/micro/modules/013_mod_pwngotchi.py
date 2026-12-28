"""
BrickDeck Module: Pwnagotchi companion (mod_pwngotchi.py)

Real companion screen: fetches the Pwnagotchi web UI frame
(GET http://<host>:8080/ui -> PNG) in a background thread and
shows it, optionally recolored. Targets: USB gadget
10.0.0.2, Bluetooth PAN 192.168.44.44, pwnagotchi.local.

If the web UI needs Basic Auth, put credentials in
pwngotchi.json next to the app:
  {"username": "...", "password": "...", "host": "10.0.0.2"}
No default credentials are tried automatically.

Audit 2026-12-24: the old version fetched synchronously in
update() (up to 4 hosts x 0.8 s freezing the UI every second),
kept showing a stale frame as if live, tried 127.0.0.1, and
recolored pixel-by-pixel in Python on every frame.
"""

import base64
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request

from PIL import Image

from core.module_base import BaseModule
from core.canvas import get_font
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_TEXT_MUTED,
    COLOR_STATUS_ERR,
)

THEMES = [
    ("classic", "E-Paper B&W", (245, 245, 245), (20, 20, 20)),
    ("cyberpunk", "Neon Cyber", (14, 18, 24), (0, 216, 255)),
    ("amber", "Retro Amber", (24, 16, 10), (255, 138, 0)),
    ("matrix", "Matrix Green", (8, 16, 8), (57, 211, 83)),
]
DEFAULT_HOSTS = ["10.0.0.2", "192.168.44.44", "pwnagotchi.local"]


def load_config():
    """Optional pwngotchi.json in app root / cwd. {} if absent."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "..", "pwngotchi.json"),
                 os.path.join(os.getcwd(), "pwngotchi.json")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return {}


def theme_image(png_bytes, bg, fg, max_w=800, max_h=420):
    """PNG -> recolored RGBA image (fast, C-level operations)."""
    img = Image.open(io.BytesIO(png_bytes)).convert("L")
    scale = min(max_w / img.width, max_h / img.height)
    if scale != 1.0:
        img = img.resize((max(1, int(img.width * scale)),
                          max(1, int(img.height * scale))),
                         Image.NEAREST)
    mask = img.point(lambda p: 255 if p < 128 else 0)
    fg_img = Image.new("RGBA", img.size, fg + (255,))
    bg_img = Image.new("RGBA", img.size, bg + (255,))
    return Image.composite(fg_img, bg_img, mask)


class PwngotchiModule(BaseModule):
    name = "Pwnagotchi Companion"
    short_name = "Pwnagotchi"
    icon = "P"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        config = load_config()
        self.username = config.get("username") or ""
        self.password = config.get("password") or ""
        hosts = list(DEFAULT_HOSTS)
        if config.get("host"):
            hosts.insert(0, str(config["host"]))
        self.hosts = hosts
        self.host_idx = 0
        self.port = int(config.get("port") or 8080)
        self.theme_idx = 1
        self.connected = False
        self.status = "Nie próbowano jeszcze połączenia"
        self.frame_png = None
        self.frame_at = 0.0
        self._themed_cache = None     # (png id, theme idx, image)
        self._stop = False
        self._thread = None
        self._wake = threading.Event()

    # ---------------------------------------------------------- data
    @property
    def active_host(self):
        return self.hosts[self.host_idx % len(self.hosts)]

    def on_activate(self):
        super().on_activate()
        self._start()

    def on_deactivate(self):
        super().on_deactivate()
        self._stop = True
        self._wake.set()

    def _start(self):
        if self._thread and self._thread.is_alive():
            self._stop = False
            self._wake.set()
            return
        self._stop = False
        self._thread = threading.Thread(target=self._poll,
                                        daemon=True)
        self._thread.start()

    def _poll(self):
        while not self._stop:
            self._fetch_once()
            self._wake.wait(1.0 if self.connected else 3.0)
            self._wake.clear()

    def _fetch_from(self, host):
        url = "http://%s:%d/ui" % (host, self.port)
        req = urllib.request.Request(
            url, headers={"User-Agent": "BrickDeck/2.0"})
        if self.username:
            token = base64.b64encode(
                ("%s:%s" % (self.username,
                            self.password)).encode()).decode()
            req.add_header("Authorization", "Basic " + token)
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            data = resp.read(2_000_000)
        if len(data) > 100 and data[:8] == b"\x89PNG\r\n\x1a\n":
            return data
        raise ValueError("odpowiedź to nie obraz PNG")

    def _fetch_once(self):
        # Active host first, then the others (auto-discovery).
        order = [self.active_host] + [h for h in self.hosts
                                      if h != self.active_host]
        auth_failed = False
        for host in order:
            if self._stop:
                return
            try:
                data = self._fetch_from(host)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    auth_failed = True
                continue
            except Exception:
                continue
            self.host_idx = self.hosts.index(host)
            self.frame_png = data
            self.frame_at = time.time()
            self.connected = True
            self.status = "Połączono: %s:%d" % (host, self.port)
            return
        self.connected = False
        if auth_failed and not self.username:
            self.status = ("Pwnagotchi wymaga logowania (401). "
                           "Wpisz login/hasło do pwngotchi.json "
                           "obok aplikacji.")
        elif auth_failed:
            self.status = ("Logowanie odrzucone (401) — sprawdź "
                           "pwngotchi.json.")
        else:
            self.status = ("Nie znaleziono Pwnagotchi (USB "
                           "10.0.0.2, BT PAN 192.168.44.44, "
                           "pwnagotchi.local).")

    def data_status(self):
        if self.connected:
            return ("Pwnagotchi: ekran na żywo z %s:%d/ui."
                    % (self.active_host, self.port), True)
        return ("Pwnagotchi: brak połączenia. " + self.status,
                False)

    # ---------------------------------------------------------- input
    def get_hotkey_hints(self):
        return [("X", "Motyw"), ("Y", "Host"), ("A", "Odśwież")]

    def update(self, dt):
        pass

    def handle_input(self, event):
        if event == "BTN_X":
            self.theme_idx = (self.theme_idx + 1) % len(THEMES)
            return True
        if event == "BTN_Y":
            self.host_idx = (self.host_idx + 1) % len(self.hosts)
            self.status = "Próbuję hosta %s..." % self.active_host
            self._start()
            self._wake.set()
            return True
        if event == "BTN_A":
            self._start()
            self._wake.set()
            return True
        return False

    # ---------------------------------------------------------- render
    def render(self, canvas):
        _key, theme_name, bg, fg = THEMES[self.theme_idx]
        age = time.time() - self.frame_at if self.frame_at else None
        if self.connected:
            subtitle = "%s:%d  •  motyw: %s" % (
                self.active_host, self.port, theme_name)
        elif self.frame_png and age is not None:
            subtitle = ("OSTATNI OBRAZ sprzed %d s — brak "
                        "połączenia" % int(age))
        else:
            subtitle = "brak połączenia"
        canvas.draw_card(x=24, y=60, w=976, h=652,
                         title="PWNAGOTCHI", subtitle=subtitle,
                         border_color=self.accent_color)
        cx = 512
        if self.frame_png:
            cache_key = (id(self.frame_png), self.theme_idx)
            if not self._themed_cache \
                    or self._themed_cache[0] != cache_key:
                try:
                    img = theme_image(self.frame_png, bg, fg)
                except Exception:
                    img = None
                self._themed_cache = (cache_key, img)
            img = self._themed_cache[1]
            if img is not None:
                ix = cx - img.width // 2
                iy = 140 + (440 - img.height) // 2
                canvas.draw.rounded_rectangle(
                    [(ix - 10, iy - 10),
                     (ix + img.width + 10, iy + img.height + 10)],
                    radius=12, fill=(20, 24, 32),
                    outline=(COLOR_STATUS_ERR if not self.connected
                             else fg), width=2)
                canvas.image.paste(img, (ix, iy))
                canvas.draw.text(
                    (cx, 632),
                    canvas.fit_text(
                        "%s  •  [X] Motyw  •  [Y] Host  •  [A] Odśwież"
                        % self.status, get_font(12), 900),
                    fill=COLOR_TEXT_SECONDARY, font=get_font(12),
                    anchor="mm")
                return
        # No frame yet: honest detector / instructions
        canvas.draw.rounded_rectangle(
            [(212, 160), (812, 590)], radius=14,
            fill=(20, 24, 32), outline=self.accent_color, width=2)
        canvas.draw.text((cx, 205), "PWNAGOTCHI: BRAK OBRAZU",
                         fill=COLOR_CYBER_CYAN,
                         font=get_font(19, bold=True), anchor="mm")
        lines = canvas.wrap_text(
            "Włącz Pwnagotchi i połącz cegłę z jego siecią: "
            "kabel USB (10.0.0.2), Bluetooth PAN "
            "(192.168.44.44) albo Wi-Fi (pwnagotchi.local). "
            "Aplikacja sama szuka urządzenia co kilka sekund; "
            "[A] ponawia od razu, [Y] zmienia hosta.",
            get_font(13), 540, max_lines=6)
        ly = 245
        for line in lines:
            canvas.draw.text((cx, ly), line,
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(13), anchor="mm")
            ly += 30
        ly += 12
        canvas.draw.text((cx, ly), "Próbuję kolejno:",
                         fill=COLOR_TEXT_PRIMARY,
                         font=get_font(12, bold=True), anchor="mm")
        ly += 32
        for host in self.hosts:
            mark = " <- wybrany" if host == self.active_host else ""
            canvas.draw.text((cx, ly),
                             "http://%s:%d/ui%s"
                             % (host, self.port, mark),
                             fill=COLOR_TEXT_MUTED, font=get_font(12),
                             anchor="mm")
            ly += 28
        canvas.text_box(252, 500, self.status, get_font(12),
                        COLOR_TEXT_SECONDARY, 520, line_h=24,
                        max_lines=3)
