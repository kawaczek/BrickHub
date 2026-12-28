# -*- coding: utf-8 -*-
"""BrickCamera: USB inspection camera / endoscope monitor.

Audit batch 4 (2026-12-24): the old module drew a synthetic
PCB, labelled it "LIVE (30 FPS)", invented a Wi-Fi camera at
192.168.1.100, called a colour ramp "thermal vision" and a
pixel grid "1.0 mm / DIV". All of that is gone.

Now: real /dev/video* detection (rescanned every second),
real frames via ffmpeg's v4l2 input (ffmpeg is on the Brick,
OpenCV/v4l2-ctl are not), measured FPS, actual resolution,
and with no camera plugged in a plain "podłącz kamerę"
screen. Filters are honest image processing on the real
frame - false colour is labelled as false colour, the grid
has no millimetre scale because scale depends on distance.
"""

import glob
import io
import os
import shutil
import subprocess
import threading
import time

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_BORDER_LIGHT, COLOR_CYBER_CYAN,
    COLOR_FLIPPER_AMBER, COLOR_STATUS_ERR, COLOR_STATUS_OK,
    COLOR_STATUS_WARN, COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY)
from core.canvas import get_font

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAPTURES_DIR = os.path.join(APP_DIR, "captures")

FILTERS = [
    ("Normalny", "Obraz tak, jak widzi kamera."),
    ("Noktowizor (zielony)", "Zielony luminofor + kontrast. "
     "Nie widzi w ciemności lepiej niż kamera."),
    ("Fałszywe kolory", "Jasność zamieniona na kolory. "
     "To NIE jest termowizja."),
    ("Czarno-biały", "Sam kontrast, bez kolorów."),
    ("Krawędzie", "Wykrywanie krawędzi - pęknięcia, ścieżki PCB."),
]
GRATICULES = ["Brak", "Celownik", "Siatka (bez skali)", "Okręgi"]
ZOOMS = [1.0, 1.5, 2.0, 4.0]


def scan_cameras():
    return sorted(glob.glob("/dev/video*"))


class JpegStreamParser:
    """Split an MJPEG byte stream into complete JPEG frames."""

    def __init__(self):
        self.buf = b""

    def feed(self, chunk):
        self.buf += chunk
        frames = []
        while True:
            soi = self.buf.find(b"\xff\xd8")
            if soi < 0:
                self.buf = self.buf[-1:]
                break
            eoi = self.buf.find(b"\xff\xd9", soi + 2)
            if eoi < 0:
                self.buf = self.buf[soi:]
                break
            frames.append(self.buf[soi:eoi + 2])
            self.buf = self.buf[eoi + 2:]
        return frames


class CameraModule(BaseModule):
    name = "Tactical Inspection Cam (Borescope)"
    short_name = "CamScope"
    icon = "📹"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.devices = scan_cameras()
        self.device_idx = 0
        self.ffmpeg_path = shutil.which("ffmpeg")
        self.filter_idx = 0
        self.graticule_idx = 1
        self.zoom_idx = 0
        self.brightness = 0.0
        self.frame = None            # PIL Image, real frame only
        self.frame_size = None
        self.fps = None              # measured
        self.state = "no-camera"     # no-camera|starting|live|error
        self.error = ""
        self.toast = ""
        self.toast_at = 0.0
        self.snapshot_count = 0
        self._proc = None
        self._thread = None
        self._stop = threading.Event()
        self._last_scan = 0.0
        self._frames = 0
        self._fps_since = time.time()

    # -------------------------------------------------- lifecycle
    def on_activate(self):
        self.is_active = True
        self.devices = scan_cameras()
        self._maybe_start()

    def on_deactivate(self):
        self.is_active = False
        self._stop_capture()

    @property
    def device(self):
        if self.devices:
            return self.devices[min(self.device_idx,
                                    len(self.devices) - 1)]
        return None

    def data_status(self):
        if self.state == "live":
            return ("Kamera %s działa: %dx%d, %.0f FPS (mierzone)."
                    % (self.device, self.frame_size[0],
                       self.frame_size[1], self.fps or 0), True)
        if not self.devices:
            return ("Brak kamery USB (/dev/video*). Podłącz kamerę "
                    "albo endoskop kablem USB.", False)
        if not self.ffmpeg_path:
            return ("Jest %s, ale brakuje ffmpeg do odczytu obrazu."
                    % self.device, False)
        if self.state == "error":
            return ("Kamera %s nie ruszyła: %s"
                    % (self.device, self.error), False)
        return ("Wykryto %s, uruchamiam podgląd..." % self.device,
                False)

    def get_hotkey_hints(self):
        return [("A", "Zdjęcie"), ("X", "Filtr"), ("Y", "Siatka"),
                ("L/P", "Zoom")]

    # -------------------------------------------------- capture
    def _maybe_start(self):
        if not self.is_active or self._proc is not None:
            return
        if not self.devices:
            self.state = "no-camera"
            return
        if not self.ffmpeg_path:
            self.state = "error"
            self.error = "brak ffmpeg w systemie"
            return
        self.state = "starting"
        self.error = ""
        self._frames = 0
        self._fps_since = time.time()
        self._stop.clear()
        cmd = [self.ffmpeg_path, "-hide_banner", "-loglevel", "error",
               "-f", "v4l2", "-framerate", "15",
               "-i", self.device,
               "-vf", "scale=640:-2", "-f", "image2pipe",
               "-vcodec", "mjpeg", "-q:v", "5", "-"]
        try:
            self._proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            self._proc = None
            self.state = "error"
            self.error = str(e)
            return
        self._thread = threading.Thread(target=self._reader,
                                        daemon=True)
        self._thread.start()

    def _reader(self):
        proc = self._proc
        parser = JpegStreamParser()
        try:
            while not self._stop.is_set():
                # raw os.read: buffered read(65536) would wait
                # for a full buffer and delay every frame
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                for jpeg in parser.feed(chunk):
                    try:
                        img = Image.open(io.BytesIO(jpeg))
                        img.load()
                    except Exception:
                        continue
                    self.frame = img.convert("RGB")
                    self.frame_size = img.size
                    self.state = "live"
                    self._frames += 1
                    now = time.time()
                    if now - self._fps_since >= 1.0:
                        self.fps = self._frames / (now - self._fps_since)
                        self._frames = 0
                        self._fps_since = now
        except Exception:
            pass
        if not self._stop.is_set():
            err = ""
            try:
                err = proc.stderr.read().decode(
                    "utf-8", "replace").strip().splitlines()
                err = err[-1] if err else ""
            except Exception:
                pass
            self.state = "error"
            self.error = (err or "ffmpeg zakończył pracę")[:150]
            self.frame = None
        if self._proc is proc:
            self._proc = None

    def _stop_capture(self):
        self._stop.set()
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.frame = None
        self.fps = None
        if self.state == "live":
            self.state = "starting"

    def update(self, dt):
        if self.toast and time.time() - self.toast_at > 2.5:
            self.toast = ""
        now = time.time()
        if now - self._last_scan > 1.0:
            self._last_scan = now
            found = scan_cameras()
            if found != self.devices:
                was = self.device
                self.devices = found
                self.device_idx = min(self.device_idx,
                                      max(0, len(found) - 1))
                if self.device != was:
                    self._stop_capture()
            if self.is_active and self._proc is None \
                    and self.state != "error":
                self._maybe_start()
            elif self.is_active and self.state == "error" \
                    and self.devices:
                # retry at most via scan tick, camera may settle
                self.state = "starting"
                self._maybe_start()

    # -------------------------------------------------- image ops
    def _filtered(self, img):
        if abs(self.brightness) > 0.05:
            img = ImageEnhance.Brightness(img).enhance(
                max(0.2, 1.0 + self.brightness))
        i = self.filter_idx
        if i == 0:
            return img
        gray = ImageOps.grayscale(img)
        if i == 1:
            return ImageOps.colorize(gray, black=(0, 20, 4),
                                     white=(40, 255, 60))
        if i == 2:
            return ImageOps.colorize(gray, black=(20, 0, 80),
                                     mid=(240, 60, 20),
                                     white=(255, 255, 120))
        if i == 3:
            return ImageEnhance.Contrast(gray).enhance(1.6).convert("RGB")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        return ImageOps.colorize(
            ImageEnhance.Contrast(edges).enhance(2.0),
            black=(10, 14, 20), white=(0, 220, 255))

    def _snapshot(self):
        if self.frame is None:
            self.toast = "Brak obrazu z kamery - nie ma czego zapisać."
            self.toast_at = time.time()
            return
        try:
            os.makedirs(CAPTURES_DIR, exist_ok=True)
            name = "CAP_%s.png" % time.strftime("%Y%m%d_%H%M%S")
            self._filtered(self.frame.copy()).save(
                os.path.join(CAPTURES_DIR, name), format="PNG")
            self.snapshot_count += 1
            self.toast = "Zapisano zdjęcie: captures/" + name
        except Exception as e:
            self.toast = "Błąd zapisu: %s" % e
        self.toast_at = time.time()

    # -------------------------------------------------- draw
    def render(self, canvas):
        vx, vy, vw, vh = 44, 118, 616, 560
        live = self.state == "live" and self.frame is not None
        subtitle = ("LIVE %s %dx%d %.0f FPS"
                    % (self.device, self.frame_size[0],
                       self.frame_size[1], self.fps or 0)
                    if live else "brak obrazu")
        canvas.draw_card(32, 66, 640, 634, title="KAMERA INSPEKCYJNA",
                         subtitle=canvas.fit_text(subtitle,
                                                  get_font(12), 330),
                         border_color=self.accent_color)
        if live:
            img = self.frame
            zoom = ZOOMS[self.zoom_idx]
            if zoom > 1.0:
                fw, fh = img.size
                cw, ch = int(fw / zoom), int(fh / zoom)
                img = img.crop(((fw - cw) // 2, (fh - ch) // 2,
                                (fw + cw) // 2, (fh + ch) // 2))
            canvas.image.paste(
                self._filtered(img).resize((vw, vh), Image.BILINEAR),
                (vx, vy))
            canvas.draw.rectangle([(vx, vy), (vx + vw, vy + vh)],
                                  outline=COLOR_BORDER_LIGHT, width=2)
            canvas.draw_badge(vx + 14, vy + 12,
                              "● LIVE %.0f FPS" % (self.fps or 0),
                              bg_color=(20, 100, 50),
                              text_color=COLOR_TEXT_PRIMARY)
            if self.graticule_idx:
                self._graticule(canvas, vx, vy, vw, vh)
        else:
            canvas.draw.rounded_rectangle(
                [(vx, vy), (vx + vw, vy + vh)], radius=8,
                fill=(12, 16, 24), outline=COLOR_BORDER, width=2)
            y = vy + 60
            if not self.devices:
                lines = [
                    ("Podłącz kamerę USB / endoskop do cegły.", True,
                     COLOR_TEXT_PRIMARY),
                    ("Szukam /dev/video* co sekundę. Jak tylko "
                     "kamera się pojawi, podgląd ruszy sam.",
                     False, COLOR_TEXT_SECONDARY),
                    ("Bez kamery nie pokazuję żadnego obrazu "
                     "zastępczego.", False, COLOR_TEXT_MUTED),
                ]
            elif not self.ffmpeg_path:
                lines = [("Jest kamera %s, ale w systemie brakuje "
                          "ffmpeg, którym czytam obraz."
                          % self.device, True, COLOR_STATUS_WARN)]
            elif self.state == "error":
                lines = [
                    ("Kamera %s nie ruszyła." % self.device, True,
                     COLOR_STATUS_ERR),
                    (self.error or "nieznany błąd", False,
                     COLOR_TEXT_SECONDARY),
                    ("Sprawdź kabel i czy inna aplikacja nie trzyma "
                     "kamery. Próbuję ponownie co sekundę.",
                     False, COLOR_TEXT_SECONDARY),
                ]
            else:
                lines = [("Uruchamiam kamerę %s..." % self.device,
                          True, COLOR_TEXT_PRIMARY)]
            for text, bold, col in lines:
                y = canvas.text_box(vx + 36, y, text,
                                    get_font(15, bold=bold), col,
                                    vw - 72, line_h=36,
                                    max_lines=4) + 18
        if self.toast:
            tf = get_font(12, bold=True)
            txt = canvas.fit_text(self.toast, tf, vw - 64)
            tw = int(canvas.draw.textlength(txt, font=tf)) + 32
            tx = vx + (vw - tw) // 2
            canvas.draw.rounded_rectangle(
                [(tx, vy + vh - 52), (tx + tw, vy + vh - 12)],
                radius=8, fill=(20, 30, 42),
                outline=COLOR_STATUS_OK, width=2)
            canvas.draw.text((tx + 16, vy + vh - 41), txt,
                             fill=COLOR_STATUS_OK, font=tf)
        self._side_panel(canvas)

    def _graticule(self, canvas, vx, vy, vw, vh):
        cx, cy = vx + vw // 2, vy + vh // 2
        d = canvas.draw
        if self.graticule_idx == 1:
            d.line([(vx + 40, cy), (vx + vw - 40, cy)],
                   fill=COLOR_CYBER_CYAN, width=1)
            d.line([(cx, vy + 30), (cx, vy + vh - 30)],
                   fill=COLOR_CYBER_CYAN, width=1)
            d.rectangle([(cx - 16, cy - 16), (cx + 16, cy + 16)],
                        outline=COLOR_FLIPPER_AMBER, width=2)
        elif self.graticule_idx == 2:
            for gx in range(vx + 40, vx + vw, 40):
                d.line([(gx, vy), (gx, vy + vh)],
                       fill=(50, 90, 120), width=1)
            for gy in range(vy + 40, vy + vh, 40):
                d.line([(vx, gy), (vx + vw, gy)],
                       fill=(50, 90, 120), width=1)
            d.line([(cx, vy), (cx, vy + vh)],
                   fill=COLOR_FLIPPER_AMBER, width=1)
            d.line([(vx, cy), (vx + vw, cy)],
                   fill=COLOR_FLIPPER_AMBER, width=1)
        else:
            for r in (50, 100, 160, 220):
                d.ellipse([(cx - r, cy - r), (cx + r, cy + r)],
                          outline=COLOR_CYBER_CYAN, width=1)

    def _side_panel(self, canvas):
        canvas.draw_card(682, 66, 310, 634, title="OBIEKTYW",
                         subtitle="filtry i narzędzia",
                         border_color=COLOR_BORDER)
        rx, rw = 698, 278
        y = 118
        canvas.draw.rounded_rectangle(
            [(rx, y), (rx + rw, y + 104)], radius=8,
            fill=(22, 28, 38), outline=COLOR_CYBER_CYAN, width=1)
        canvas.draw.text((rx + 12, y + 8), "WEJŚCIE WIDEO",
                         fill=COLOR_TEXT_SECONDARY,
                         font=get_font(11, bold=True))
        src = self.device or "brak kamery USB"
        canvas.draw.text((rx + 12, y + 32),
                         canvas.fit_text(src, get_font(14, bold=True),
                                         rw - 24),
                         fill=COLOR_TEXT_PRIMARY,
                         font=get_font(14, bold=True))
        state_pl = {"live": "działa", "starting": "uruchamiam...",
                    "error": "błąd", "no-camera": "podłącz kamerę"}
        canvas.draw.text((rx + 12, y + 66),
                         "Stan: " + state_pl[self.state],
                         fill=COLOR_STATUS_OK if self.state == "live"
                         else COLOR_STATUS_WARN, font=get_font(12))
        y += 116
        canvas.draw.rounded_rectangle(
            [(rx, y), (rx + rw, y + 238)], radius=8,
            fill=(20, 24, 34), outline=COLOR_FLIPPER_AMBER, width=1)
        canvas.draw.text((rx + 12, y + 8), "FILTR [X]",
                         fill=COLOR_FLIPPER_AMBER,
                         font=get_font(11, bold=True))
        name, desc = FILTERS[self.filter_idx]
        canvas.draw.text((rx + 12, y + 32),
                         canvas.fit_text(name, get_font(14, bold=True),
                                         rw - 24),
                         fill=COLOR_TEXT_PRIMARY,
                         font=get_font(14, bold=True))
        canvas.text_box(rx + 12, y + 62, desc, get_font(11),
                        COLOR_TEXT_SECONDARY, rw - 24,
                        line_h=23, max_lines=3)
        ry = y + 132
        for i, (fname, _) in enumerate(FILTERS):
            active = i == self.filter_idx
            canvas.draw.ellipse([(rx + 14, ry + 5), (rx + 22, ry + 13)],
                                fill=COLOR_FLIPPER_AMBER if active
                                else (60, 70, 80))
            canvas.draw.text(
                (rx + 30, ry),
                canvas.fit_text(fname, get_font(11, bold=active),
                                rw - 44),
                fill=COLOR_TEXT_PRIMARY if active else COLOR_TEXT_MUTED,
                font=get_font(11, bold=active))
            ry += 19
        y += 250
        for text in (
                "Siatka [Y]: %s" % GRATICULES[self.graticule_idx],
                "Zoom [L/P]: %.1fx" % ZOOMS[self.zoom_idx],
                "Jasność programowa [Góra/Dół]: %+.0f%%"
                % (self.brightness * 100),
                "Zdjęcia w sesji: %d (captures/)"
                % self.snapshot_count,
                "B: następna kamera (gdy jest kilka)"):
            y = canvas.text_box(rx + 2, y, text, get_font(12),
                                COLOR_TEXT_SECONDARY, rw - 4,
                                line_h=26, max_lines=2) + 4

    # -------------------------------------------------- input
    def handle_input(self, event):
        if event == "BTN_A":
            self._snapshot()
        elif event == "BTN_X":
            self.filter_idx = (self.filter_idx + 1) % len(FILTERS)
        elif event == "BTN_Y":
            self.graticule_idx = (self.graticule_idx + 1) % \
                len(GRATICULES)
        elif event == "RIGHT":
            self.zoom_idx = min(len(ZOOMS) - 1, self.zoom_idx + 1)
        elif event == "LEFT":
            self.zoom_idx = max(0, self.zoom_idx - 1)
        elif event == "UP":
            self.brightness = min(0.6, self.brightness + 0.1)
        elif event == "DOWN":
            self.brightness = max(-0.5, self.brightness - 0.1)
        elif event == "BTN_B":
            if len(self.devices) > 1:
                self.device_idx = (self.device_idx + 1) % \
                    len(self.devices)
                self._stop_capture()
                self.state = "starting"
                self._maybe_start()
        else:
            return False
        return True
