# -*- coding: utf-8 -*-
"""BrickDiag: gamepad / screen / speaker testbench.

Audit batch 4 (2026-12-24), button map verified on the Brick
(PRZYCISKI-BRICK.md): D-pad is ABS_X/ABS_Y axes, ABXY is the
Nintendo layout (A right, B bottom, X top, Y left), top edge
left-to-right is L1 L2 R2 R1, the lit front fn keys are L3/R3.
The old tester knew none of L2/R2/L3/R3/Select/Start, drew
only L1/R1, and switched test mode on X - so X itself could
never be tested. Mode switch is START now (still counted).

Honest limits, shown on screen: short MENU is intercepted by
the runner (back to tiles) and SELECT+START exits the app, so
MENU cannot be tested here and Select/Start must be pressed
one at a time. Volume keys never reach the app. Input events
are press-only, so a highlight means "pressed just now", not
"currently held". The audio test really plays a tone through
aplay (present on the Brick); without aplay it says so.
"""

import glob
import math
import os
import shutil
import struct
import subprocess
import time
import wave

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_NEON_PINK, COLOR_PHOSPHOR_GREEN, COLOR_STATUS_WARN,
    COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY)
from core.canvas import get_font

# event, label, evdev note - full verified map
BUTTONS = [
    ("UP", "D-Pad Góra", "ABS_Y -"),
    ("DOWN", "D-Pad Dół", "ABS_Y +"),
    ("LEFT", "D-Pad Lewo", "ABS_X -"),
    ("RIGHT", "D-Pad Prawo", "ABS_X +"),
    ("BTN_A", "A (prawy)", "305"),
    ("BTN_B", "B (dół)", "304"),
    ("BTN_X", "X (góra)", "307"),
    ("BTN_Y", "Y (lewy)", "308"),
    ("BTN_L1", "L1 (góra, zewn.)", "310"),
    ("BTN_L2", "L2 (góra, środek)", "312"),
    ("BTN_R2", "R2 (góra, środek)", "313"),
    ("BTN_R1", "R1 (góra, zewn.)", "311"),
    ("SELECT", "Select", "316"),
    ("START", "Start", "315"),
    ("BTN_L3", "L3 (fn przód, lewy)", "317"),
    ("BTN_R3", "R3 (fn przód, prawy)", "318"),
]
PATTERNS = [
    ("Czerń - szukaj świecących pikseli", (0, 0, 0)),
    ("Biel - szukaj martwych pikseli", (255, 255, 255)),
    ("Czerwień", (255, 0, 0)),
    ("Zieleń", (0, 255, 0)),
    ("Błękit", (0, 0, 255)),
    ("Szarość 50% - równomierność podświetlenia", (128, 128, 128)),
    ("Siatka ostrości", "grid"),
    ("Gradient 16 stopni", "gradient"),
]
MODES = ["Przyciski", "Ekran", "Głośniki"]


def pad_name():
    """Real evdev device name from /sys, or None."""
    for path in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                name = f.read().strip()
        except OSError:
            continue
        if "TRIMUI" in name.upper() or "Brick" in name:
            return "%s (%s)" % (name, path.split("/")[4])
    return None


def make_tone_wav(path, channel, freq=880, seconds=0.7, rate=44100):
    """Stereo WAV with the tone only in the chosen channel(s)."""
    frames = int(rate * seconds)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        data = bytearray()
        for i in range(frames):
            env = min(1.0, i / 2000, (frames - i) / 2000)
            v = int(12000 * env * math.sin(2 * math.pi * freq * i / rate))
            left = v if channel in ("LEFT", "BOTH") else 0
            right = v if channel in ("RIGHT", "BOTH") else 0
            data += struct.pack("<hh", left, right)
        w.writeframes(bytes(data))
    return path


class DiagModule(BaseModule):
    name = "Hardware Diagnostic Lab"
    short_name = "Diag Lab"
    icon = "🛠️"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.mode = 0
        self.counts = {ev: 0 for ev, _, _ in BUTTONS}
        self.last_at = {ev: 0.0 for ev, _, _ in BUTTONS}
        self.events = []
        self.pattern_idx = 0
        self.pattern_since = time.time()
        self.audio_channel = "IDLE"
        self.audio_until = 0.0
        self.audio_msg = ""
        self.aplay = shutil.which("aplay")
        self.pad = pad_name()

    def data_status(self):
        return ("Dane z samej cegły: przyciski przez evdev%s, "
                "ekran i głośniki lokalnie."
                % (" (" + self.pad + ")" if self.pad else ""), True)

    def get_hotkey_hints(self):
        if self.mode == 0:
            return [("Przyciski", "Test"), ("START", "Następny test"),
                    ("L3+R3", "Zeruj liczniki")]
        if self.mode == 1:
            return [("A", "Następna plansza"), ("B", "Poprzednia"),
                    ("START", "Następny test")]
        return [("A", "Lewy"), ("B", "Prawy"), ("Y", "Oba"),
                ("START", "Następny test")]

    def update(self, dt):
        if self.audio_channel != "IDLE" and time.time() > self.audio_until:
            self.audio_channel = "IDLE"

    def _pressed(self, ev):
        return time.time() - self.last_at.get(ev, 0) < 0.6

    # -------------------------------------------------- draw: pad
    def _render_pad(self, canvas):
        canvas.draw_card(32, 66, 560, 634, title="TESTER PRZYCISKÓW",
                         subtitle="wciskaj po kolei",
                         border_color=self.accent_color)
        d = canvas.draw

        def center(cx, y, txt, col, fnt):
            d.text((cx - d.textlength(txt, font=fnt) / 2, y), txt,
                   fill=col, font=fnt)

        def pill(x, y, w, h, label, ev, col=COLOR_CYBER_CYAN):
            on = self._pressed(ev)
            d.rounded_rectangle([(x, y), (x + w, y + h)], radius=7,
                                fill=col if on else (36, 48, 64),
                                outline=COLOR_BORDER, width=1)
            center(x + w // 2, y + h // 2 - 10, label,
                   (10, 14, 20) if on else COLOR_TEXT_PRIMARY,
                   get_font(11, bold=True))

        bx, by, bw, bh = 92, 168, 440, 470
        # top edge, left to right: L1 L2 R2 R1 (verified)
        for i, (ev, label) in enumerate(
                (("BTN_L1", "L1"), ("BTN_L2", "L2"),
                 ("BTN_R2", "R2"), ("BTN_R1", "R1"))):
            pill(bx + 8 + i * 108, by - 44, 96, 36, label, ev)
        d.rounded_rectangle([(bx, by), (bx + bw, by + bh)], radius=24,
                            fill=(24, 30, 42), outline=COLOR_BORDER,
                            width=2)
        # screen
        d.rounded_rectangle([(bx + 50, by + 24), (bx + bw - 50, by + 244)],
                            radius=10, fill=(10, 14, 20),
                            outline=(40, 52, 70), width=2)
        center(bx + bw // 2, by + 104, "1024×768 IPS",
               (120, 145, 175), get_font(16, bold=True))
        center(bx + bw // 2, by + 140,
               self.pad or "pad: brak nazwy w /sys",
               COLOR_PHOSPHOR_GREEN if self.pad else COLOR_STATUS_WARN,
               get_font(11, bold=True))
        # D-pad (axes)
        dcx, dcy = bx + 95, by + 340
        d.rectangle([(dcx - 15, dcy - 44), (dcx + 15, dcy + 44)],
                    fill=(32, 40, 54))
        d.rectangle([(dcx - 44, dcy - 15), (dcx + 44, dcy + 15)],
                    fill=(32, 40, 54))
        for ev, dx, dy, arrow in (("UP", 0, -30, "▲"),
                                  ("DOWN", 0, 30, "▼"),
                                  ("LEFT", -30, 0, "◀"),
                                  ("RIGHT", 30, 0, "▶")):
            on = self._pressed(ev)
            d.rounded_rectangle(
                [(dcx + dx - 14, dcy + dy - 14),
                 (dcx + dx + 14, dcy + dy + 14)], radius=4,
                fill=COLOR_CYBER_CYAN if on else (44, 56, 76))
            center(dcx + dx, dcy + dy - 9, arrow,
                   (10, 14, 20) if on else COLOR_TEXT_PRIMARY,
                   get_font(10, bold=True))
        center(dcx, dcy + 56, "D-pad = osie ABS",
               COLOR_TEXT_MUTED, get_font(10))
        # ABXY Nintendo layout
        acx, acy = bx + bw - 95, by + 340
        for ev, dx, dy, label, col in (
                ("BTN_X", 0, -40, "X", COLOR_FLIPPER_AMBER),
                ("BTN_A", 40, 0, "A", COLOR_PHOSPHOR_GREEN),
                ("BTN_B", 0, 40, "B", COLOR_NEON_PINK),
                ("BTN_Y", -40, 0, "Y", COLOR_CYBER_CYAN)):
            on = self._pressed(ev)
            d.ellipse([(acx + dx - 20, acy + dy - 20),
                       (acx + dx + 20, acy + dy + 20)],
                      fill=col if on else (44, 56, 76),
                      outline=COLOR_BORDER)
            center(acx + dx, acy + dy - 10, label,
                   (10, 14, 20) if on else COLOR_TEXT_PRIMARY,
                   get_font(13, bold=True))
        # Select / Menu / Start
        pill(bx + 120, by + 420, 84, 32, "SELECT", "SELECT")
        d.rounded_rectangle([(bx + 212, by + 420), (bx + 296, by + 452)],
                            radius=7, fill=(30, 34, 44),
                            outline=COLOR_BORDER, width=1)
        center(bx + 254, by + 426, "MENU*",
               COLOR_TEXT_MUTED, get_font(11, bold=True))
        pill(bx + 304, by + 420, 84, 32, "START", "START")
        # L3/R3 lit fn keys, front bottom corners
        pill(bx + 8, by + bh + 8, 96, 32, "L3 fn", "BTN_L3",
             COLOR_FLIPPER_AMBER)
        pill(bx + bw - 104, by + bh + 8, 96, 32, "R3 fn", "BTN_R3",
             COLOR_FLIPPER_AMBER)
        # right: counters
        canvas.draw_card(612, 66, 380, 634, title="LICZNIK WCISNIĘĆ",
                         subtitle="evdev",
                         border_color=COLOR_BORDER)
        rx, ry, rw = 628, 118, 348
        for ev, label, note in BUTTONS:
            on = self._pressed(ev)
            d.rounded_rectangle(
                [(rx, ry), (rx + rw, ry + 27)], radius=4,
                fill=(36, 50, 70) if on else (20, 24, 32),
                outline=COLOR_CYBER_CYAN if on else None,
                width=2 if on else 1)
            d.text((rx + 10, ry + 4),
                   canvas.fit_text(label, get_font(11), 200),
                   fill=COLOR_TEXT_PRIMARY, font=get_font(11))
            d.text((rx + 218, ry + 4), note, fill=COLOR_TEXT_MUTED,
                   font=get_font(10))
            cnt = str(self.counts[ev])
            fnt = get_font(12, bold=True)
            d.text((rx + rw - 12 - d.textlength(cnt, font=fnt), ry + 3),
                   cnt, fill=COLOR_PHOSPHOR_GREEN, font=fnt)
            ry += 30
        canvas.text_box(
            rx, ry + 8,
            "* MENU wraca do kafelków, tu go nie przetestujesz. "
            "SELECT+START razem zamyka aplikację - wciskaj "
            "pojedynczo. Głośność nie dociera do aplikacji.",
            get_font(11), COLOR_STATUS_WARN, rw,
            line_h=23, max_lines=4)

    # -------------------------------------------------- draw: screen
    def _render_screen(self, canvas):
        name, val = PATTERNS[self.pattern_idx]
        vx, vy, vw, vh = 32, 66, 960, 634
        d = canvas.draw
        if val == "grid":
            d.rectangle([(vx, vy), (vx + vw, vy + vh)], fill=(0, 0, 0))
            for gx in range(vx, vx + vw, 32):
                d.line([(gx, vy), (gx, vy + vh)], fill=(60, 75, 100))
            for gy in range(vy, vy + vh, 32):
                d.line([(vx, gy), (vx + vw, gy)], fill=(60, 75, 100))
            d.line([(vx + vw // 2, vy), (vx + vw // 2, vy + vh)],
                   fill=COLOR_CYBER_CYAN, width=2)
            d.line([(vx, vy + vh // 2), (vx + vw, vy + vh // 2)],
                   fill=COLOR_CYBER_CYAN, width=2)
        elif val == "gradient":
            step = vw // 16
            for i in range(16):
                g = int(i / 15 * 255)
                d.rectangle([(vx + i * step, vy),
                             (vx + (i + 1) * step, vy + vh)],
                            fill=(g, g, g))
        else:
            d.rectangle([(vx, vy), (vx + vw, vy + vh)], fill=val)
        # overlay hides itself so the pattern is truly pure
        if time.time() - self.pattern_since < 2.5:
            d.rounded_rectangle([(vx + 20, vy + 20),
                                 (vx + vw - 20, vy + 118)], radius=8,
                                fill=(16, 20, 28),
                                outline=COLOR_CYBER_CYAN, width=2)
            canvas.text_box(
                vx + 36, vy + 30,
                "Plansza %d/%d: %s. Napis zniknie za chwilę, "
                "żeby plansza była czysta (paski runnera u góry "
                "i dołu zostają)." % (self.pattern_idx + 1,
                                      len(PATTERNS), name),
                get_font(13, bold=True), COLOR_TEXT_PRIMARY, vw - 72,
                line_h=27, max_lines=2)
            d.text((vx + 36, vy + 88),
                   "A: następna  B: poprzednia  START: głośniki",
                   fill=COLOR_CYBER_CYAN, font=get_font(11))

    # -------------------------------------------------- draw: audio
    def _render_audio(self, canvas):
        canvas.draw_card(32, 66, 960, 634, title="TEST GŁOŚNIKÓW",
                         subtitle="prawdziwy ton 880 Hz przez aplay",
                         border_color=COLOR_PHOSPHOR_GREEN)
        d = canvas.draw

        def center(cx, y, txt, col, fnt):
            d.text((cx - d.textlength(txt, font=fnt) / 2, y), txt,
                   fill=col, font=fnt)

        for cx, chan, title, hint in (
                (292, "LEFT", "LEWY (L)", "A: graj lewy"),
                (732, "RIGHT", "PRAWY (R)", "B: graj prawy")):
            active = self.audio_channel in (chan, "BOTH")
            d.rounded_rectangle(
                [(cx - 180, 210), (cx + 180, 490)], radius=16,
                fill=(24, 46, 36) if active else (20, 24, 32),
                outline=COLOR_PHOSPHOR_GREEN if active else COLOR_BORDER,
                width=3 if active else 1)
            center(cx, 240, title, COLOR_TEXT_PRIMARY,
                   get_font(18, bold=True))
            if active:
                for r in (46, 72):
                    d.ellipse([(cx - r, 360 - r), (cx + r, 360 + r)],
                              outline=COLOR_PHOSPHOR_GREEN, width=2)
            d.ellipse([(cx - 30, 330), (cx + 30, 390)],
                      fill=(40, 56, 70), outline=COLOR_CYBER_CYAN)
            center(cx, 430, hint, COLOR_CYBER_CYAN,
                   get_font(12, bold=True))
        center(512, 530, "Y: oba kanały naraz",
               COLOR_TEXT_SECONDARY, get_font(13, bold=True))
        if not self.aplay:
            msg = ("Brak programu aplay w systemie - nie mogę "
                   "zagrać tonu. Na cegle aplay jest.")
            col = COLOR_STATUS_WARN
        else:
            msg = self.audio_msg or (
                "Naciśnij A albo B. Ton gra tylko w wybranym "
                "kanale - drugi ma być cicho.")
            col = COLOR_TEXT_SECONDARY
        canvas.text_box(112, 580, msg, get_font(13), col, 800,
                        line_h=30, max_lines=3)

    def render(self, canvas):
        if self.mode == 0:
            self._render_pad(canvas)
        elif self.mode == 1:
            self._render_screen(canvas)
        else:
            self._render_audio(canvas)

    # -------------------------------------------------- audio play
    def _play(self, channel):
        self.audio_channel = channel
        self.audio_until = time.time() + 0.9
        if not self.aplay:
            self.audio_msg = "Brak aplay - ton nie zagrał."
            return
        try:
            path = make_tone_wav("/tmp/brickdiag_tone.wav", channel)
            subprocess.Popen([self.aplay, "-q", path],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            self.audio_msg = "Gram ton 880 Hz: %s." % {
                "LEFT": "tylko lewy kanał",
                "RIGHT": "tylko prawy kanał",
                "BOTH": "oba kanały"}[channel]
        except Exception as e:
            self.audio_msg = "Nie udało się zagrać: %s" % e

    # -------------------------------------------------- input
    def handle_input(self, event):
        if event in self.counts:
            self.counts[event] += 1
            self.last_at[event] = time.time()
            self.events.append(event)
            del self.events[:-8]
        if event == "START":
            self.mode = (self.mode + 1) % len(MODES)
            self.pattern_since = time.time()
            return True
        if self.mode == 0:
            # reset is L3+R3 together: every single button must
            # stay testable, Y included
            if event in ("BTN_L3", "BTN_R3"):
                other = "BTN_R3" if event == "BTN_L3" else "BTN_L3"
                if time.time() - self.last_at[other] < 0.5:
                    for k in self.counts:
                        self.counts[k] = 0
            return event in self.counts
        if self.mode == 1:
            if event in ("BTN_A", "RIGHT"):
                self.pattern_idx = (self.pattern_idx + 1) % len(PATTERNS)
            elif event in ("BTN_B", "LEFT"):
                self.pattern_idx = (self.pattern_idx - 1) % len(PATTERNS)
            else:
                return False
            self.pattern_since = time.time()
            return True
        # audio
        if event == "BTN_A":
            self._play("LEFT")
        elif event == "BTN_B":
            self._play("RIGHT")
        elif event == "BTN_Y":
            self._play("BOTH")
        else:
            return False
        return True
