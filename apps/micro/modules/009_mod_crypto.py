"""
BrickDeck Module: Tactical Cryptography & Enigma Machine Simulator (mod_crypto.py)
Historical 3-rotor Wehrmacht Enigma M3 simulator, One-Time Pad (OTP) generator, and SSH Randomart visualizer.
100% offline, standalone, zero-dongle: uses CPU hardware entropy (/dev/urandom) and mathematical cryptography.
"""

import os
import time
import hashlib
import secrets
from typing import List, Dict, Tuple, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_BORDER_LIGHT,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED,
    COLOR_STATUS_OK, COLOR_STATUS_WARN
)
from core.canvas import get_font
from core.i18n import t

# Historical Enigma M3 Rotor Wirings & Notches
ROTOR_WIRINGS = {
    "I":   {"wire": "EKMFLGDQVZNTOWYHXUSPAIBRCJ", "notch": "Q"},
    "II":  {"wire": "AJDKSIRUXBLHWTMCQGZNPYFVOE", "notch": "E"},
    "III": {"wire": "BDFHJLCPRTXVZNYEIWGAKMUSQO", "notch": "V"}
}
REFLECTOR_B = "YRUHQSLDPXNGOKMIEBFZCWVJAT"

KEYBOARD_ROWS = [
    "QWERTZUIO",
    "ASDFGHJK",
    "PYXCVBNML"
]


def drunken_bishop(digest):
    """OpenSSH randomart for a digest (17x9 field).

    Same algorithm as ssh-keygen -lv: bishop starts in the
    centre, each byte gives four diagonal steps (2 bits, LSB
    first), walls clamp the position, visit counts map to the
    character ramp, S = start, E = end.
    """
    width, height = 17, 9
    field = [[0] * width for _ in range(height)]
    x, y = width // 2, height // 2
    for byte in digest:
        for shift in (0, 2, 4, 6):
            bits = (byte >> shift) & 0x3
            x += 1 if bits & 0x1 else -1
            y += 1 if bits & 0x2 else -1
            x = max(0, min(width - 1, x))
            y = max(0, min(height - 1, y))
            field[y][x] += 1
    ramp = " .o+=*BOX@%&#/^"
    lines = ["+---[SHA256]---+"]
    for row in range(height):
        chars = []
        for col in range(width):
            if col == width // 2 and row == height // 2:
                chars.append("S")
            elif col == x and row == y:
                chars.append("E")
            else:
                chars.append(ramp[min(field[row][col],
                                      len(ramp) - 1)])
        lines.append("|" + "".join(chars) + "|")
    lines.append("+----[1024]-----+")
    return lines


class CryptoLabModule(BaseModule):
    name = "Tactical Cipher & Enigma Lab"
    short_name = "Enigma Lab"
    icon = "E"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.mode = "ENIGMA"  # "ENIGMA", "OTP", "RANDOMART"

        # Enigma State: Rotors left to right: [Rotor I, Rotor II, Rotor III]
        self.rotor_pos = [0, 0, 0]  # Offsets 0..25 (A..Z)
        self.rotor_names = ["I", "II", "III"]
        self.plugboard = {"A": "Z", "Z": "A", "B": "Y", "Y": "B", "C": "X", "X": "C"}

        self.last_input_char = ""
        self.last_lamp_char = ""
        self.lamp_timer = 0

        self.input_text = ""
        self.output_text = ""
        self._history = []      # rotor positions before each char
        self.sel_rotor = 2      # rotor adjusted with [Y]

        # Virtual Keyboard Cursor: (row, col)
        self.kb_row = 1
        self.kb_col = 0

        # OTP State
        self.otp_keys: List[str] = []
        self._generate_otp_keys()

    def _generate_otp_keys(self):
        """Generate military 5-character OTP groups using true Linux CPU entropy."""
        self.otp_keys.clear()
        try:
            with open("/dev/urandom", "rb") as f:
                raw = f.read(64)
        except Exception:
            raw = os.urandom(64)

        chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        # secrets = system CSPRNG, unbiased selection. (The raw
        # read above only proves /dev/urandom is reachable.)
        self.otp_keys = ["".join(secrets.choice(chars)
                                 for _ in range(5))
                         for _ in range(8)]

    def _encrypt_enigma_char(self, ch: str) -> str:
        """Step rotors and pass character through plugboard, rotors, reflector, and reverse."""
        if not ch.isalpha():
            return ch
        ch = ch.upper()

        # 1. Step rotors BEFORE enciphering, with the historical
        # double-stepping anomaly: the middle rotor steps when the
        # right rotor is at its notch AND when the middle rotor
        # itself is at its notch (carrying the left rotor with it).
        # Verified: I-II-III, AAA, no plugboard: AAAAA -> BDZGO;
        # stepping from ADU: ADV, AEW, BFX, BFY.
        r3_notch = ord(ROTOR_WIRINGS[self.rotor_names[2]]["notch"]) - ord("A")
        r2_notch = ord(ROTOR_WIRINGS[self.rotor_names[1]]["notch"]) - ord("A")
        if self.rotor_pos[1] == r2_notch:
            self.rotor_pos[1] = (self.rotor_pos[1] + 1) % 26
            self.rotor_pos[0] = (self.rotor_pos[0] + 1) % 26
        elif self.rotor_pos[2] == r3_notch:
            self.rotor_pos[1] = (self.rotor_pos[1] + 1) % 26
        self.rotor_pos[2] = (self.rotor_pos[2] + 1) % 26

        # 2. Steckerbrett (Plugboard input swap)
        c = self.plugboard.get(ch, ch)
        val = ord(c) - ord("A")

        # 3. Forward through Rotors (Right to Left: 2 -> 1 -> 0)
        for i in (2, 1, 0):
            pos = self.rotor_pos[i]
            wire = ROTOR_WIRINGS[self.rotor_names[i]]["wire"]
            val = (val + pos) % 26
            val = ord(wire[val]) - ord("A")
            val = (val - pos) % 26

        # 4. Reflector B
        val = ord(REFLECTOR_B[val]) - ord("A")

        # 5. Reverse through Rotors (Left to Right: 0 -> 1 -> 2)
        for i in (0, 1, 2):
            pos = self.rotor_pos[i]
            wire = ROTOR_WIRINGS[self.rotor_names[i]]["wire"]
            val = (val + pos) % 26
            val = wire.index(chr(val + ord("A")))
            val = (val - pos) % 26

        # 6. Steckerbrett output swap
        final_ch = chr(val + ord("A"))
        final_ch = self.plugboard.get(final_ch, final_ch)
        return final_ch

    def data_status(self):
        return ("Offline: Enigma I-II-III + reflektor B liczona "
                "w aplikacji (pierścienie AAA, łącznica "
                "A-Z/B-Y/C-X).", True)

    def get_hotkey_hints(self):
        return [
            ("D-Pad", "Wybierz"),
            ("A", "Wciśnij"),
            ("X", f"Tryb: {self.mode}"),
            ("L1/R1", "Bęben"),
            ("Y", "Obróć")
        ]

    def update(self, dt: float):
        if time.time() > self.lamp_timer:
            self.last_lamp_char = ""

    def render(self, canvas):
        # Short title/subtitle so draw_card never clips them;
        # every panel string is fitted/wrapped to its panel.
        canvas.draw_card(
            x=24, y=60, w=976, h=652,
            title=f"ENIGMA LAB [{self.mode}]",
            subtitle=(f"Rotory: {'-'.join(chr(ord('A') + p) for p in self.rotor_pos)}"
                      f"  •  Łącznica: {len(self.plugboard) // 2} pary"),
            border_color=self.accent_color
        )
        if self.mode == "ENIGMA":
            self._render_enigma(canvas)
        elif self.mode == "OTP":
            self._render_otp(canvas)
        else:
            self._render_randomart(canvas)

    def _panel(self, canvas, x, y, w, h, title, color):
        canvas.draw.rounded_rectangle([(x, y), (x + w, y + h)], radius=10,
                                      fill=(18, 22, 30), outline=COLOR_BORDER, width=1)
        f = get_font(12, bold=True)
        canvas.draw.text((x + 16, y + 12), canvas.fit_text(title, f, w - 32),
                         fill=color, font=f)

    def _render_enigma(self, canvas):
        now = time.time()
        f_key = get_font(14, bold=True)  # 20 px letters

        # 1. Rotors (top-left)
        rx, ry, rw, rh = 40, 112, 500, 168
        self._panel(canvas, rx, ry, rw, rh, "BĘBNY SZYFRUJĄCE (ROTORY)",
                    COLOR_FLIPPER_AMBER)
        for idx in range(3):
            bx = rx + 24 + idx * 156
            by = ry + 46
            canvas.draw.rounded_rectangle([(bx, by), (bx + 132, by + 100)],
                                          radius=8, fill=(30, 38, 50),
                                          outline=(COLOR_FLIPPER_AMBER if idx == self.sel_rotor else COLOR_CYBER_CYAN), width=3 if idx == self.sel_rotor else 2)
            canvas.draw.line([(bx + 16, by), (bx + 16, by + 10)],
                             fill=COLOR_FLIPPER_AMBER, width=2)
            canvas.draw.line([(bx + 116, by), (bx + 116, by + 10)],
                             fill=COLOR_FLIPPER_AMBER, width=2)
            cur_ch = chr(ord("A") + self.rotor_pos[idx])
            canvas.draw.text((bx + 66, by + 36), cur_ch, fill=(255, 255, 255),
                             font=get_font(32, bold=True), anchor="mm")
            canvas.draw.text((bx + 66, by + 80), f"Rotor {self.rotor_names[idx]}" + (" [Y]" if idx == self.sel_rotor else ""),
                             fill=COLOR_TEXT_MUTED, font=get_font(11), anchor="mm")

        # 2. Virtual keyboard (bottom-left), rows centred in the panel
        kx, ky, kw, kh = 40, 292, 500, 220
        self._panel(canvas, kx, ky, kw, kh, "KLAWIATURA (D-PAD + A)",
                    COLOR_CYBER_CYAN)
        for r_idx, row in enumerate(KEYBOARD_ROWS):
            row_y = ky + 74 + r_idx * 56
            start_x = kx + (kw - (len(row) - 1) * 50) // 2
            for c_idx, ch in enumerate(row):
                ch_x = start_x + c_idx * 50
                is_sel = (r_idx == self.kb_row and c_idx == self.kb_col)
                canvas.draw.rounded_rectangle(
                    [(ch_x - 22, row_y - 22), (ch_x + 22, row_y + 22)], radius=6,
                    fill=(36, 60, 90) if is_sel else (24, 30, 42),
                    outline=COLOR_CYBER_CYAN if is_sel else (44, 56, 74),
                    width=2 if is_sel else 1)
                canvas.draw.text((ch_x, row_y), ch, fill=COLOR_TEXT_PRIMARY,
                                 font=f_key, anchor="mm")

        # 3. Lampboard (right)
        lx, ly, lw, lh = 556, 112, 428, 400
        self._panel(canvas, lx, ly, lw, lh, "TABLICA ŻARÓWEK",
                    COLOR_FLIPPER_AMBER)
        for r_idx, row in enumerate(KEYBOARD_ROWS):
            row_y = ly + 92 + r_idx * 86
            start_x = lx + (lw - (len(row) - 1) * 46) // 2
            for c_idx, ch in enumerate(row):
                ch_x = start_x + c_idx * 46
                is_lit = (ch == self.last_lamp_char and now < self.lamp_timer)
                canvas.draw.ellipse([(ch_x - 20, row_y - 20), (ch_x + 20, row_y + 20)],
                                    fill=(255, 210, 40) if is_lit else (24, 30, 40),
                                    outline=(255, 255, 180) if is_lit else (40, 52, 70),
                                    width=2)
                canvas.draw.text((ch_x, row_y), ch,
                                 fill=(20, 10, 0) if is_lit else (180, 190, 210),
                                 font=f_key, anchor="mm")
        canvas.draw.text((lx + lw // 2, ly + lh - 30),
                         "Łącznica kablowa: A–Z • B–Y • C–X",
                         fill=COLOR_TEXT_MUTED, font=get_font(11), anchor="mm")

        # 4. Ticker tape (full width, bottom)
        tx, ty, tw, th = 40, 524, 944, 172
        self._panel(canvas, tx, ty, tw, th, "TAŚMA DALEKOPISU",
                    COLOR_TEXT_PRIMARY)
        canvas.draw.line([(tx + 16, ty + 40), (tx + tw - 16, ty + 40)],
                         fill=COLOR_BORDER, width=1)
        f_lbl = get_font(11, bold=True)
        f_in = get_font(15, bold=True)
        f_out = get_font(16, bold=True)
        in_disp = self.input_text[-30:]
        out_disp = self.output_text[-30:]
        formatted = " ".join(out_disp[i:i + 5]
                             for i in range(0, len(out_disp), 5))
        rows = [("WEJŚCIE (PLAIN):", in_disp or "(Wprowadzaj litery powyżej)",
                 COLOR_CYBER_CYAN, f_in),
                ("WYJŚCIE (ENIGMA):", formatted or "(Szyfrogram w grupach po 5)",
                 COLOR_FLIPPER_AMBER, f_out)]
        for i, (label, value, col, f_val) in enumerate(rows):
            row_y = ty + 58 + i * 46
            canvas.draw.text((tx + 16, row_y + 4), label,
                             fill=COLOR_TEXT_SECONDARY, font=f_lbl)
            canvas.draw.text((tx + 210, row_y),
                             canvas.fit_text(value, f_val, tw - 226),
                             fill=col, font=f_val)
        canvas.draw.text((tx + 16, ty + th - 30),
                         canvas.fit_text("[B] Cofnij znak  •  [L1/R1] Bęben  •  [Y] Obróć  •  "
                                         "[X] Zmień tryb (OTP / Randomart)",
                                         get_font(11), tw - 32),
                         fill=COLOR_TEXT_MUTED, font=get_font(11))

    def _render_otp(self, canvas):
        ox, oy, ow, oh = 40, 112, 944, 584
        self._panel(canvas, ox, oy, ow, oh, "ONE-TIME PAD (OTP) — KLUCZE JEDNORAZOWE",
                    COLOR_PHOSPHOR_GREEN)
        canvas.text_box(ox + 16, oy + 44,
                        "Generator kluczy z losowości systemu (/dev/urandom). "
                        "To tylko generator: szyfrujesz ręcznie. "
                        "Każdy klucz użyj tylko raz, potem zniszcz!",
                        get_font(12), COLOR_TEXT_SECONDARY, ow - 32,
                        line_h=23, max_lines=2)
        canvas.draw.line([(ox + 16, oy + 96), (ox + ow - 16, oy + 96)],
                         fill=COLOR_BORDER, width=1)
        # 8 groups in a 4x2 grid of roomy cards
        f_otp = get_font(18, bold=True)
        col_w = (ow - 32 - 3 * 16) // 4
        for idx, grp in enumerate(self.otp_keys):
            gx = ox + 16 + (idx % 4) * (col_w + 16)
            gy = oy + 116 + (idx // 4) * 112
            canvas.draw.rounded_rectangle([(gx, gy), (gx + col_w, gy + 92)],
                                          radius=8, fill=(24, 32, 44),
                                          outline=COLOR_BORDER, width=1)
            canvas.draw.text((gx + col_w // 2, gy + 24), f"Grupa #{idx + 1:02d}",
                             fill=COLOR_TEXT_MUTED, font=get_font(11), anchor="mm")
            canvas.draw.text((gx + col_w // 2, gy + 62), grp,
                             fill=COLOR_CYBER_CYAN, font=f_otp, anchor="mm")
        info_y = oy + 116 + 2 * 112 + 16
        canvas.draw.rounded_rectangle([(ox + 16, info_y), (ox + ow - 16, info_y + 108)],
                                      radius=8, fill=(16, 26, 22), outline=COLOR_BORDER)
        canvas.text_box(ox + 32, info_y + 14,
                        "Jak używać: nadawca i odbiorca mają ten sam zestaw. "
                        "Każdą literę wiadomości przesuwasz o literę klucza, "
                        "a zużytą grupę skreślasz. Bez klucza szyfrogramu "
                        "nie da się złamać — nawet komputerem kwantowym.",
                        get_font(12), COLOR_TEXT_SECONDARY, ow - 64,
                        line_h=23, max_lines=4)
        canvas.draw_badge(ox + 16, oy + oh - 44, "[A] Nowy zestaw kluczy OTP",
                          bg_color=(20, 36, 48), text_color=COLOR_CYBER_CYAN)

    def _render_randomart(self, canvas):
        rx, ry, rw, rh = 40, 112, 944, 584
        self._panel(canvas, rx, ry, rw, rh, "SSH RANDOMART (DRUNKEN BISHOP)",
                    COLOR_CYBER_CYAN)
        canvas.draw.text((rx + 16, ry + 44),
                         "Graficzna reprezentacja hasha SHA-256 klucza.",
                         fill=COLOR_TEXT_SECONDARY, font=get_font(12))
        canvas.draw.line([(rx + 16, ry + 76), (rx + rw - 16, ry + 76)],
                         fill=COLOR_BORDER, width=1)
        sample = self.output_text or "BRICKDECK"
        digest = hashlib.sha256(sample.encode("utf-8")).digest()
        h = digest.hex()
        canvas.draw.text((rx + 16, ry + 90),
                         canvas.fit_text(
                             ("Wejście (szyfrogram): "
                              if self.output_text
                              else "Wejście (przykład): ") + sample,
                             get_font(13, bold=True), rw - 32),
                         fill=COLOR_FLIPPER_AMBER, font=get_font(13, bold=True))
        # Hash wrapped by characters so nothing is truncated
        f_hash = get_font(11)
        hash_lines = [h[i:i + 48] for i in range(0, len(h), 48)]
        for i, part in enumerate(hash_lines):
            canvas.draw.text((rx + 16, ry + 120 + i * 22),
                             ("SHA256: " if i == 0 else "        ") + part,
                             fill=COLOR_TEXT_PRIMARY, font=f_hash)
        # Bishop field (left)
        bx, by, bw, bh = rx + 16, ry + 176, 420, 376
        canvas.draw.rounded_rectangle([(bx, by), (bx + bw, by + bh)], radius=8,
                                      fill=(12, 16, 22), outline=COLOR_CYBER_CYAN, width=2)
        # Real OpenSSH drunken bishop of the hash above.
        # (The old screen showed the same hard-coded picture
        # for every input.)
        lines = drunken_bishop(digest)
        f_mono = get_font(15, bold=True)
        for i, line in enumerate(lines):
            canvas.draw.text((bx + bw // 2, by + 28 + i * 31), line,
                             fill=COLOR_PHOSPHOR_GREEN, font=f_mono, anchor="mm")
        # Explanation (right), wrapped to its column
        ex = rx + 460
        canvas.draw.text((ex, by + 6), "ALGORYTM DRUNKEN BISHOP:",
                         fill=COLOR_TEXT_PRIMARY, font=get_font(13, bold=True))
        canvas.text_box(ex, by + 44,
                        "Symulacja pijanego gońca szachowego, który wędruje "
                        "po planszy 9×17 według bitów hasha i zostawia ślad. "
                        "Powstały obrazek jest odciskiem palca klucza: "
                        "człowiek od razu zauważy, gdy klucz zostanie "
                        "podmieniony, bo rysunek będzie zupełnie inny.",
                        get_font(12), COLOR_TEXT_SECONDARY, rw - 460 - 16,
                        line_h=24, max_lines=12)

    def handle_input(self, event: str) -> bool:
        if event in ("BTN_X", "x", "X"):
            modes = ["ENIGMA", "OTP", "RANDOMART"]
            cur_i = modes.index(self.mode)
            self.mode = modes[(cur_i + 1) % len(modes)]
            return True
        elif event in ("BTN_L1", "BTN_R1"):
            if self.mode == "ENIGMA":
                step = -1 if event == "BTN_L1" else 1
                self.sel_rotor = (self.sel_rotor + step) % 3
                return True
        elif event in ("BTN_Y", "y", "Y"):
            if self.mode == "ENIGMA":
                # Set start position of the selected rotor.
                # History is cleared so [B] cannot resurrect a
                # stale position after a manual change.
                self.rotor_pos[self.sel_rotor] = \
                    (self.rotor_pos[self.sel_rotor] + 1) % 26
                self._history.clear()
                return True
        elif event in ("BTN_B", "b", "B"):
            if self.mode == "ENIGMA":
                if self.input_text:
                    self.input_text = self.input_text[:-1]
                    self.output_text = self.output_text[:-1]
                    if self._history:
                        self.rotor_pos = self._history.pop()
                return True
        elif event in ("BTN_A", "a", "A", " "):
            if self.mode == "ENIGMA":
                # Type selected character
                ch = KEYBOARD_ROWS[self.kb_row][self.kb_col]
                self._history.append(list(self.rotor_pos))
                cipher_ch = self._encrypt_enigma_char(ch)
                self.input_text += ch
                self.output_text += cipher_ch
                self.last_input_char = ch
                self.last_lamp_char = cipher_ch
                self.lamp_timer = time.time() + 0.45
                return True
            elif self.mode == "OTP":
                self._generate_otp_keys()
                return True
        elif event in ("DPAD_UP", "w", "W", "UP"):
            self.kb_row = (self.kb_row - 1) % len(KEYBOARD_ROWS)
            self.kb_col = min(self.kb_col, len(KEYBOARD_ROWS[self.kb_row]) - 1)
            return True
        elif event in ("DPAD_DOWN", "s", "S", "DOWN"):
            self.kb_row = (self.kb_row + 1) % len(KEYBOARD_ROWS)
            self.kb_col = min(self.kb_col, len(KEYBOARD_ROWS[self.kb_row]) - 1)
            return True
        elif event in ("DPAD_LEFT", "a", "A", "LEFT"):
            cur_len = len(KEYBOARD_ROWS[self.kb_row])
            self.kb_col = (self.kb_col - 1) % cur_len
            return True
        elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
            cur_len = len(KEYBOARD_ROWS[self.kb_row])
            self.kb_col = (self.kb_col + 1) % cur_len
            return True
        return False
