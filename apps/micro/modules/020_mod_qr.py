"""
BrickDeck Module: Generator QR i kodów kreskowych.

Audyt 2026-12-24 (partia 3): kody QR z core/qr_engine
NIE dekodowały się wcale (zweryfikowane dekoderem
zxing-cpp: 0/5 presetów, Code128 i EAN-13 OK).
Przyczyna: bity informacji o formacie wpisywane
transponowanie (wiersz<->kolumna) i w złej kolejności.
core/ jest poza zakresem tej partii, więc moduł naprawia
format lokalnie w fix_qr_format() - po naprawie wszystkie
presety dekodują się poprawnie (test w raporcie partii).
Do zgłoszenia: naprawić core/qr_engine.py u źródła.

Poprzednie presety udawały prawdziwe dane (hasło Wi-Fi
konsoli, portfel BTC z kwotą, telefon, repo user/brick).
Teraz: prawdziwe adresy kawak.pl + wyraźnie oznaczone
PRZYKŁADY. Strefa ciszy QR = 4 moduły (wcześniej ~2).
[A] pełny ekran działa (wcześniej tylko napis w stopce).
"""

from typing import List, Dict, Any, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_BORDER_LIGHT,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED
)
from core.canvas import get_font
from core.i18n import t
from core.qr_engine import (generate_qr_matrix, generate_code128,
                            generate_ean13, get_format_info)


def fix_qr_format(matrix, ec_level):
    """Rewrite format-information bits correctly in-place.

    core/qr_engine places them transposed, which makes
    every QR undecodable. Correct placement: 15-bit word
    MSB-first along (8,0..5),(8,7),(8,8),(7,8),(5..0,8)
    and split copy (n-1..n-7,8),(8,n-8..n-1); dark module
    at (n-8,8). Verified with zxing-cpp decoder.
    """
    n = len(matrix)
    fmt = get_format_info(0 if ec_level == 'M' else 1, 0)
    bits = [(fmt >> (14 - i)) & 1 for i in range(15)]
    tl = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5),
          (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8),
          (2, 8), (1, 8), (0, 8)]
    split = [(n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8),
             (n - 5, 8), (n - 6, 8), (n - 7, 8),
             (8, n - 8), (8, n - 7), (8, n - 6), (8, n - 5),
             (8, n - 4), (8, n - 3), (8, n - 2), (8, n - 1)]
    for (r, c), b in zip(tl, bits):
        matrix[r][c] = b
    for (r, c), b in zip(split, bits):
        matrix[r][c] = b
    matrix[n - 8][8] = 1
    return matrix


# core caps at QR version 6 and silently truncates longer
# input; refuse instead of showing a wrong code.
QR_MAX_BYTES = {'M': 106, 'L': 134}

PRESETS = [
    {"id": "kawak", "title": "kawak.pl - kalendarz Gorzowa",
     "badge": "URL", "type": "qr",
     "content": "https://kawak.pl",
     "desc": "Prawdziwy adres: kalendarz wydarzeń Gorzowa."},
    {"id": "meshcore", "title": "kawak.pl/meshcore - mapa węzłów",
     "badge": "URL", "type": "qr",
     "content": "https://kawak.pl/meshcore",
     "desc": "Prawdziwy adres: mapa sieci MeshCore."},
    {"id": "wifi", "title": "Wi-Fi (PRZYKŁAD szablonu)",
     "badge": "WI-FI QR", "type": "qr",
     "content": "WIFI:S:PRZYKLAD;T:WPA;P:przyklad123;;",
     "desc": "PRZYKŁAD formatu, nie prawdziwa sieć. "
             "Telefon zaproponuje połączenie z PRZYKLAD."},
    {"id": "geo", "title": "Gorzów Wielkopolski (geo)",
     "badge": "GEO", "type": "qr",
     "content": "geo:52.7333,15.2333?q=Gorzow+Wielkopolski",
     "desc": "Otwiera Gorzów w aplikacji map telefonu."},
    {"id": "vcard", "title": "Wizytówka vCard (PRZYKŁAD)",
     "badge": "KONTAKT", "type": "qr",
     "content": "BEGIN:VCARD\nVERSION:3.0\n"
                "FN:Jan Przykladowy\nORG:Przyklad\n"
                "TEL:+48000000000\nEND:VCARD",
     "desc": "PRZYKŁAD formatu vCard, dane fikcyjne."},
    {"id": "serial128", "title": "Code 128 (PRZYKŁAD)",
     "badge": "CODE 128", "type": "code128",
     "content": "PRZYKLAD-2026-001",
     "desc": "Przykładowy kod logistyczny Code 128."},
    {"id": "ean13", "title": "EAN-13 (PRZYKŁAD, prefiks 590)",
     "badge": "EAN-13", "type": "ean13",
     "content": "590123456789",
     "desc": "Przykładowy kod towarowy; ostatnia cyfra "
             "kontrolna liczona automatycznie."},
]


class QRModule(BaseModule):
    name = "QR i kody kreskowe"
    short_name = "QR / Kody"
    icon = "📱"
    accent_color = (0, 210, 255)

    def __init__(self, app_context=None):
        super().__init__(app_context)

        self.preset_idx = 0
        # High-contrast scanner mode: True = solid white plate for 100% camera scanning
        self.high_contrast = True
        # Error correction: 'M' (15%) or 'L' (7%)
        self.ec_level = 'M'
        # Cached render data
        self.cached_qr: Optional[List[List[int]]] = None
        self.cached_barcode: Optional[List[int]] = None
        self.cached_qr_version = 1
        self.cached_ean_full = ""
        self.last_preset_rendered = -1
        self.fullscreen = False
        self.error = ""

        self._regenerate_code()

    def _regenerate_code(self):
        p = PRESETS[self.preset_idx]
        p_type = p["type"]
        text = p["content"]

        if p_type == "qr":
            if len(text.encode("utf-8")) > QR_MAX_BYTES[self.ec_level]:
                self.cached_qr = None
                self.error = ("Treść za długa dla QR wersji 6 "
                              "przy korekcji %s." % self.ec_level)
            else:
                self.error = ""
                self.cached_qr, self.cached_qr_version = \
                    generate_qr_matrix(text, self.ec_level)
                fix_qr_format(self.cached_qr, self.ec_level)
            self.cached_barcode = None
        elif p_type == "code128":
            self.cached_barcode = generate_code128(text)
            self.cached_qr = None
        elif p_type == "ean13":
            self.cached_barcode, self.cached_ean_full = generate_ean13(text)
            self.cached_qr = None

        self.last_preset_rendered = self.preset_idx

    def data_status(self):
        return ("Offline: kody generowane w aplikacji, "
                "zweryfikowane dekoderem.", True)

    def get_hotkey_hints(self):
        cur_p = PRESETS[self.preset_idx]
        return [
            ("D-Pad G/D", "Wybierz szablon"),
            ("A", "Pełny ekran"),
            ("X", "Kontrast"),
            ("Y", "Korekcja: %s" % self.ec_level),
        ]

    def update(self, dt: float):
        if self.last_preset_rendered != self.preset_idx:
            self._regenerate_code()

    def render(self, canvas):
        p = PRESETS[self.preset_idx]
        if self.fullscreen:
            self._render_fullscreen(canvas, p)
            return
        canvas.draw_card(
            x=25, y=66, w=974, h=638,
            title="GENERATOR QR I KODÓW",
            subtitle=p["badge"], border_color=self.accent_color)

        # Left panel: code plate, smaller so captions fit below it
        lx, ly, lw, lh = 40, 116, 500, 570
        canvas.draw.rounded_rectangle([(lx, ly), (lx + lw, ly + lh)], radius=10,
                                      fill=(14, 18, 24), outline=COLOR_BORDER, width=1)
        plate_w = plate_h = 400
        px = lx + (lw - plate_w) // 2
        py = ly + 20
        plate_bg = (255, 255, 255) if self.high_contrast else (20, 26, 36)
        plate_border = (200, 200, 200) if self.high_contrast else COLOR_CYBER_CYAN
        canvas.draw.rounded_rectangle([(px, py), (px + plate_w, py + plate_h)],
                                      radius=12, fill=plate_bg,
                                      outline=plate_border, width=2)
        if self.error:
            canvas.text_box(px + 24, py + 160, self.error,
                            get_font(13, bold=True),
                            (200, 60, 60), plate_w - 48,
                            line_h=30, max_lines=4)
        elif p["type"] == "qr" and self.cached_qr:
            matrix = self.cached_qr
            grid_size = len(matrix)
            cell_size = max(4, 400 // (grid_size + 8))
            qr_px = grid_size * cell_size
            ox, oy = px + (plate_w - qr_px) // 2, py + (plate_h - qr_px) // 2
            bar_color = (0, 0, 0) if self.high_contrast else COLOR_CYBER_CYAN
            for r in range(grid_size):
                for c in range(grid_size):
                    if matrix[r][c] == 1:
                        canvas.draw.rectangle(
                            [(ox + c * cell_size, oy + r * cell_size),
                             (ox + (c + 1) * cell_size - 1, oy + (r + 1) * cell_size - 1)],
                            fill=bar_color)
        elif self.cached_barcode:
            bits = self.cached_barcode
            bar_w = max(1, min(4, 340 // len(bits)))
            total_px = len(bits) * bar_w
            bar_x = px + (plate_w - total_px) // 2
            bar_y, bar_h = py + 60, 220
            bar_color = (0, 0, 0) if self.high_contrast else COLOR_PHOSPHOR_GREEN
            for i, bit in enumerate(bits):
                if bit == 1:
                    canvas.draw.rectangle(
                        [(bar_x + i * bar_w, bar_y),
                         (bar_x + (i + 1) * bar_w - 1, bar_y + bar_h)], fill=bar_color)
            text_str = self.cached_ean_full if p["type"] == "ean13" else p["content"]
            font_bc = get_font(14, bold=True)
            if canvas.draw.textlength(text_str, font=font_bc) > plate_w - 24:
                font_bc = get_font(11, bold=True)
            canvas.draw.text((px + plate_w // 2, bar_y + bar_h + 34), text_str,
                             fill=(0, 0, 0) if self.high_contrast else COLOR_TEXT_PRIMARY,
                             font=font_bc, anchor="mm")

        def centred(y, text, font, fill):
            text = canvas.fit_text(text, font, lw - 32)
            canvas.draw.text((lx + lw // 2 - canvas.draw.textlength(text, font=font) / 2, y),
                             text, fill=fill, font=font)

        centred(ly + lh - 136, p["title"], get_font(12, bold=True), COLOR_TEXT_PRIMARY)
        centred(ly + lh - 104,
                "TRYB SKANERA: czysta biel" if self.high_contrast
                else "TRYB CYBER: ozdoba, NIE do skanowania",
                get_font(11, bold=True),
                COLOR_PHOSPHOR_GREEN if self.high_contrast else COLOR_CYBER_CYAN)
        centred(ly + lh - 74, "[X] kontrast tła   [Y] korekcja błędów",
                get_font(11), COLOR_TEXT_MUTED)

        # Right panel: windowed preset list + content inspector
        rx, ry, rw, rh = 560, 116, 424, 570
        canvas.draw.rounded_rectangle([(rx, ry), (rx + rw, ry + rh)], radius=10,
                                      fill=(16, 20, 28), outline=COLOR_BORDER, width=1)
        canvas.draw.text((rx + 16, ry + 14), "SZABLONY KODÓW",
                         fill=COLOR_CYBER_CYAN, font=get_font(12, bold=True))
        pos = f"{self.preset_idx + 1}/{len(PRESETS)} ▲▼"
        canvas.draw.text((rx + rw - 16 - canvas.draw.textlength(pos, font=get_font(11)),
                          ry + 16), pos, fill=COLOR_TEXT_SECONDARY, font=get_font(11))
        canvas.draw.line([(rx + 14, ry + 44), (rx + rw - 14, ry + 44)],
                         fill=COLOR_BORDER, width=1)

        visible = 5
        start = max(0, min(self.preset_idx - visible // 2,
                           max(0, len(PRESETS) - visible)))
        item_y = ry + 54
        for idx in range(start, min(len(PRESETS), start + visible)):
            preset = PRESETS[idx]
            is_sel = (idx == self.preset_idx)
            canvas.draw.rounded_rectangle(
                [(rx + 10, item_y), (rx + rw - 10, item_y + 54)], radius=6,
                fill=(26, 40, 52) if is_sel else (20, 24, 34),
                outline=COLOR_CYBER_CYAN if is_sel else (34, 42, 56),
                width=2 if is_sel else 1)
            canvas.draw.text((rx + 18, item_y + 6),
                             canvas.fit_text(preset["title"],
                                             get_font(11, bold=is_sel), rw - 44),
                             fill=COLOR_TEXT_PRIMARY if is_sel else COLOR_TEXT_SECONDARY,
                             font=get_font(11, bold=is_sel))
            canvas.draw.text((rx + 18, item_y + 30), preset["badge"],
                             fill=COLOR_FLIPPER_AMBER if is_sel else COLOR_TEXT_MUTED,
                             font=get_font(10, bold=True))
            item_y += 60

        insp_y = item_y + 8
        canvas.draw.line([(rx + 14, insp_y), (rx + rw - 14, insp_y)],
                         fill=COLOR_BORDER, width=1)
        canvas.draw.text((rx + 16, insp_y + 10), "ZAKODOWANA ZAWARTOŚĆ:",
                         fill=COLOR_FLIPPER_AMBER, font=get_font(11, bold=True))
        box_y = insp_y + 38
        canvas.draw.rounded_rectangle([(rx + 12, box_y), (rx + rw - 12, box_y + 76)],
                                      radius=6, fill=(12, 16, 22), outline=COLOR_BORDER)
        lines = []
        for raw in p["content"].split("\n"):
            # hard-split single long words (BTC address) that
            # word-wrap alone would leave wider than the box
            chunk = ""
            for ch in raw:
                if canvas.draw.textlength(chunk + ch, font=get_font(10)) > rw - 44 and chunk:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            lines.extend(canvas.wrap_text(chunk, get_font(10), rw - 44) or [""])
        if len(lines) > 3:
            lines = lines[:3]
            lines[-1] = canvas.fit_text(lines[-1] + " …", get_font(10), rw - 44)
        prev_y = box_y + 10
        for line in lines:
            canvas.draw.text((rx + 20, prev_y), line,
                             fill=COLOR_TEXT_PRIMARY, font=get_font(10))
            prev_y += 20
        canvas.text_box(rx + 16, box_y + 86, p["desc"], get_font(10),
                        COLOR_TEXT_SECONDARY, rw - 32, line_h=20, max_lines=2)
        if p["type"] == "qr":
            spec = (f"QR wersja {self.cached_qr_version} "
                    f"({len(self.cached_qr)}x{len(self.cached_qr)})  |  "
                    f"Korekcja: {self.ec_level}")
        else:
            spec = f"{p['type'].upper()}  |  {len(self.cached_barcode)} modułów"
        canvas.draw.text((rx + 16, ry + rh - 28),
                         canvas.fit_text(spec, get_font(10), rw - 32),
                         fill=COLOR_TEXT_MUTED, font=get_font(10))

    def _render_fullscreen(self, canvas, p):
        """Whole screen white plate: easiest for a camera."""
        canvas.draw.rectangle([(0, 52), (1024, 724)],
                              fill=(255, 255, 255))
        if p["type"] == "qr" and self.cached_qr:
            m = self.cached_qr
            n = len(m)
            cell = 640 // (n + 8)
            size = cell * n
            ox, oy = (1024 - size) // 2, 52 + (672 - size) // 2
            for r in range(n):
                for c in range(n):
                    if m[r][c] == 1:
                        canvas.draw.rectangle(
                            [(ox + c * cell, oy + r * cell),
                             (ox + (c + 1) * cell - 1,
                              oy + (r + 1) * cell - 1)],
                            fill=(0, 0, 0))
        elif self.cached_barcode:
            bits = self.cached_barcode
            bw = max(1, 940 // len(bits))
            total = bw * len(bits)
            bx, by = (1024 - total) // 2, 220
            for i, bit in enumerate(bits):
                if bit == 1:
                    canvas.draw.rectangle(
                        [(bx + i * bw, by),
                         (bx + (i + 1) * bw - 1, by + 260)],
                        fill=(0, 0, 0))
            txt = (self.cached_ean_full if p["type"] == "ean13"
                   else p["content"])
            canvas.draw.text((512, 540), txt, fill=(0, 0, 0),
                             font=get_font(16, bold=True),
                             anchor="mm")
        canvas.draw.text((512, 700), "[A]/[B] powrót",
                         fill=(0, 0, 0), font=get_font(12),
                         anchor="mm")

    # -----------------------------------------------------------------
    # INPUT HANDLING
    # -----------------------------------------------------------------
    def handle_input(self, event: str) -> bool:
        if event in ("BTN_A", "BTN_B"):
            self.fullscreen = not self.fullscreen \
                if event == "BTN_A" else False
            return True
        if self.fullscreen:
            return False
        # Switch Preset: D-Pad Up / Down
        if event in ("DPAD_UP", "w", "W", "UP"):
            self.preset_idx = (self.preset_idx - 1) % len(PRESETS)
            self._regenerate_code()
            return True
        elif event in ("DPAD_DOWN", "s", "S", "DOWN"):
            self.preset_idx = (self.preset_idx + 1) % len(PRESETS)
            self._regenerate_code()
            return True

        # Switch Symbology / Category: L1 / R1
        elif event in ("BTN_L1", "l1", "L1"):
            # Jump to previous format type
            cur_type = PRESETS[self.preset_idx]["type"]
            for offset in range(1, len(PRESETS)):
                prev_i = (self.preset_idx - offset) % len(PRESETS)
                if PRESETS[prev_i]["type"] != cur_type:
                    self.preset_idx = prev_i
                    self._regenerate_code()
                    break
            return True
        elif event in ("BTN_R1", "r1", "R1"):
            # Jump to next format type
            cur_type = PRESETS[self.preset_idx]["type"]
            for offset in range(1, len(PRESETS)):
                next_i = (self.preset_idx + offset) % len(PRESETS)
                if PRESETS[next_i]["type"] != cur_type:
                    self.preset_idx = next_i
                    self._regenerate_code()
                    break
            return True

        # Toggle Scanner High-Contrast Mode: X
        elif event in ("BTN_X", "x", "X"):
            self.high_contrast = not self.high_contrast
            return True

        # Toggle Error Correction: Y
        elif event in ("BTN_Y", "y", "Y"):
            self.ec_level = 'L' if self.ec_level == 'M' else 'M'
            self._regenerate_code()
            return True

        return False
