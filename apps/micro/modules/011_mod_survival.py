"""
BrickDeck Module: Tactical Survival & Off-Grid Platform (mod_survival.py)
Extensible, data-driven survival field manual and interactive off-grid utility suite.
Features:
- Dynamic discovery of JSON and Markdown (.md) guides from data/survival/
- Interactive offline survival calculators (WHO ORS, Battery Runtime, Solar Compass, Water Reserves)
- Tactical Knots ASCII atlas
- Optical SOS / Beacon / Lantern emergency flasher
- 100% standalone and offline, zero-dongle.
"""

import os
import math
import time
from typing import List, Dict, Tuple, Optional, Any

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_BORDER_LIGHT,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED,
    COLOR_STATUS_OK, COLOR_STATUS_WARN, COLOR_STATUS_ERR
)
from core.canvas import get_font
from core.i18n import t
from core.survival_engine import SurvivalEngine


# SOS as lit/dark units: ... --- ... with Morse spacing.
SOS_TIMELINE = (
    [1, 0, 1, 0, 1] + [0, 0, 0] +
    [1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1] + [0, 0, 0] +
    [1, 0, 1, 0, 1] + [0] * 7
)


def clean_text(text):
    """Drop emoji / pictographs: the Brick font has no glyphs
    for them (they render as empty boxes). Category and guide
    names come from data files we do not edit here."""
    return "".join(ch for ch in str(text)
                   if ord(ch) < 0x1F000 and ch != "\uFE0F").strip()


class SurvivalModule(BaseModule):
    name = "Tactical Survival & Off-Grid Platform"
    short_name = "Survival"
    icon = "S"
    accent_color = COLOR_PHOSPHOR_GREEN

    def __init__(self, app_context=None):
        super().__init__(app_context)

        # Initialize survival data engine
        self.engine = SurvivalEngine()

        # Navigation state
        self.cat_idx = 0
        self.article_idx = 0
        self.scroll_y = 0
        self.reading_mode = False

        # Status notification message (e.g. after database reload)
        self.status_msg = ""
        self.status_msg_timer = 0.0

        # Emergency Flasher State
        self.flasher_active = False
        self.flasher_mode = 0  # 0: SOS Morse, 1: Beacon (100ms/2s), 2: High White Lantern
        self.flasher_step = 0
        self.last_flash_time = 0.0

        # Interactive Tools State
        self.tool_idx = 0
        self.tools_list = [
            {"id": "ors", "name": "Kalkulator WHO ORS (Elektrolity)", "icon": "🧪"},
            {"id": "battery", "name": "Magazyn Energii & Czas Pracy", "icon": "🔋"},
            {"id": "compass", "name": "Kompas Słoneczny & Zegarkowy", "icon": "🧭"},
            {"id": "water", "name": "Planer Zapasów Wody Pitnej", "icon": "💧"},
            {"id": "knots", "name": "Atlas Węzłów Ratowniczych", "icon": "🪢"}
        ]

        # Tool 1: ORS state
        self.ors_volumes = [0.5, 1.0, 1.5, 2.0, 5.0]
        self.ors_vol_idx = 1  # 1.0 L default
        self.ors_patients = [
            ("Dorosły (>30 kg)", 1.0, 1000),
            ("Dziecko (10-30 kg)", 0.6, 500),
            ("Niemowlę (<10 kg)", 0.3, 250)
        ]
        self.ors_patient_idx = 0

        # Tool 2: Battery Runtime state
        # (name, nominal Wh, chemistry, usable fraction incl.
        # converter losses; lead-acid only ~50% DoD if it is to
        # survive, lithium/NiMH can go deeper)
        self.batteries = [
            ("Akumulator Samochodowy 12V 50Ah", 600.0, "Ołowiowy 12V", 0.45),
            ("Akumulator AGM Alarm 12V 7Ah", 84.0, "AGM 12V", 0.45),
            ("Powerbank USB 20000mAh 3.7V", 74.0, "Li-Poly 3.7V", 0.80),
            ("Ogniwo Li-Ion 18650 3000mAh", 11.1, "Li-Ion 3.7V", 0.80),
            ("4x AA NiMH Eneloop 2000mAh", 9.6, "NiMH 4.8V", 0.80)
        ]
        self.batt_idx = 0
        self.loads = [
            ("Konsola TrimUI Brick (Ekran 40%)", 2.0),
            ("Smartfon (Szybkie ładowanie 5V)", 5.0),
            ("Radio PMR446 (Nasłuch / Nadawanie)", 1.2),
            ("Latarka Czołowa LED (High)", 1.5),
            ("Latarka Czołowa LED (Low / Eco)", 0.2)
        ]
        self.load_idx = 0

        # Tool 3: Sun Compass state
        self.compass_hour = 14  # 14:00 default
        self.compass_is_dst = True  # Czas letni UTC+2
        self.compass_hemisphere_north = True  # Półkula Północna

        # Tool 4: Water Reserves state
        self.water_persons = 2
        self.water_days = 7
        self.water_modes = [
            ("Umiarkowane warunki (2.5 L/os/dzień)", 2.5),
            ("Upał / Ciężki wysiłek (4.5 L/os/dzień)", 4.5),
            ("Racjonowanie awaryjne (1.5 L/os/dzień)", 1.5)
        ]
        self.water_mode_idx = 0

        # Tool 5: Tactical Knots state
        self.knot_idx = 0
        self.knots_data = [
            {
                "name": "WĘZEŁ RATOWNICZY / TATRZAŃSKI (BOWLINE)",
                "alias": "Król Węzłów – Pętla nie zaciskająca się",
                "strength": "ok. 60-70% wytrzymałości liny",
                "use": "Pętla cumownicza i ratunkowa. Sam węzeł nie zastępuje sprzętu asekuracyjnego!",
                "ascii": [
                    "       ___             ",
                    "      /   \\   (WĄŻ)   ",
                    "  ---(  O  )----->     ",
                    "      \\___/            ",
                    "     JEZIORKO & DRZEWO "
                ],
                "steps": [
                    "1. Zrób małą pętelkę na linie głównej (to jest 'jeziorko').",
                    "2. Koniec roboczy liny ('wąż') wychodzi od dołu z jeziorka.",
                    "3. Wąż okrąża od tyłu linę główną ('drzewo').",
                    "4. Wąż nurkuje z powrotem w to samo jeziorko.",
                    "5. Zaciągnij pętlę – węzeł NIGDY nie zaciśnie się pod ciężarem!"
                ]
            },
            {
                "name": "WYBLINKA (CLOVE HITCH)",
                "alias": "Mocowanie do drzewa, rury, żerdzi",
                "strength": "ok. 60% wytrzymałości liny",
                "use": "Budowa szałasów, pionierka obozowa, tratwy, rozpoczęcie oplotów krzyżowych.",
                "ascii": [
                    "     //=====//         ",
                    "    //  X   //         ",
                    "   //======//  (SŁUP)  ",
                    "  PODWÓJNY OPLOT       "
                ],
                "steps": [
                    "1. Owiń linę wokół pnia drzewa lub rury.",
                    "2. Skrzyżuj linę tworząc literę 'X' na powierzchni pnia.",
                    "3. Zrób kolejny obrót i przełóż koniec roboczy pod ostatnim oplotem.",
                    "4. Zaciągnij oba końce. Trzyma pewnie pod stałym naciągiem."
                ]
            },
            {
                "name": "WĘZEŁ ZACISKOWY (TAUT-LINE HITCH)",
                "alias": "Samozaciskowy regulator odciągów",
                "strength": "zależna od liny i oplotów",
                "use": "Regulacja naciągu plandeki, tropiku namiotu, hamaka bez rozwiązywania.",
                "ascii": [
                    "  ====(@@@)==========> ",
                    "    OPLOTY ZACISKOWE   ",
                    "  PRZESUWNY W JEDNĄ    ",
                    "  STRONĘ POD NACISKIEM "
                ],
                "steps": [
                    "1. Owiń koniec liny wokół odciągu lub drzewa.",
                    "2. Zrób dwa pełne oploty roboczym końcem WEWNĄTRZ pętli.",
                    "3. Wyprowadź koniec i zrób jeden oplot na zewnątrz pętli.",
                    "4. Przesuwaj węzeł dłonią, by napiąć linkę – pod obciążeniem blokuje się sam!"
                ]
            },
            {
                "name": "WĘZEŁ SZOTOWY (SHEET BEND)",
                "alias": "Łączenie dwóch lin o RÓŻNEJ grubości",
                "strength": "ok. 60-65% wytrzymałości liny",
                "use": "Bezpieczne łączenie cienkiego sznurka z grubą liną, łączenie lin z tkaniną.",
                "ascii": [
                    "  GRUBY:  ====)        ",
                    "  CIENKI: ----(==#==>  ",
                    "  NIE ROZŁĄCZA SIĘ!    "
                ],
                "steps": [
                    "1. Zegnij grubszą linę w zwykłą pętlę (bight).",
                    "2. Przełóż cieńszą linę od dołu przez tę pętlę.",
                    "3. Owiń cieńszą linę wokół OBU ramion grubej pętli.",
                    "4. Przełóż koniec cieńszej liny pod nią samą (nie przez pętlę).",
                    "5. Zaciągnij – nie ślizga się nawet przy dużej różnicy średnic!"
                ]
            },
            {
                "name": "WĘZEŁ PŁASKI (SQUARE / REEF KNOT)",
                "alias": "Wiązanie bandaży i jednakowych lin",
                "strength": "ok. 50% wytrzymałości liny",
                "use": "Pierwsza pomoc, wiązanie chust trójkątnych, pakunków (NIE używać do asekuracji!).",
                "ascii": [
                    "  ---\\---/---          ",
                    "      \\ /              ",
                    "  ---/---\\---          ",
                    "  PRAWA NA LEWĄ, LEWA  ",
                    "  NA PRAWĄ             "
                ],
                "steps": [
                    "1. Chwyć dwa końce tej samej liny lub bandaża.",
                    "2. Załóż prawy koniec na lewy i przewlecz (półwęzeł).",
                    "3. Następnie załóż lewy koniec na prawy i przewlecz.",
                    "4. Oba końce leżą równolegle do liny macierzystej. Płaski pod opatrunkiem."
                ]
            }
        ]

    def data_status(self):
        n = len(self.engine.all_guides)
        return ("Offline: %d poradników z data/survival + "
                "kalkulatory. Poradniki to wiedza ogólna, "
                "nie zastępują pomocy medycznej." % n, n > 0)

    def get_hotkey_hints(self):
        cats = self.engine.get_categories()
        cur_cat = cats[self.cat_idx]["id"] if self.cat_idx < len(cats) else "water"

        if self.flasher_active:
            mode_names = ["SOS Morse", "Stroboskop Beacon", "Latarka Biała"]
            return [
                ("X", "Flasher: WYŁĄCZ"),
                ("Y", f"Tryb: {mode_names[self.flasher_mode]}"),
                ("B", "Powrót")
            ]

        if cur_cat == "tools":
            return [
                ("L1/R1", "Kategoria"),
                ("D-Pad", "Narzędzie/wartość"),
                ("X/A", "Opcja"),
                ("Y", "Tryb"),
                ("B", "Flasher SOS")
            ]

        if self.reading_mode:
            return [
                ("D-Pad G/D", "Przewiń"),
                ("D-Pad L/P", "Skok"),
                ("B", "Lista"),
                ("X", "Flasher SOS"),
                ("Y", "Odśwież")
            ]

        return [
            ("L1/R1", "Kategoria"),
            ("D-Pad G/D", "Poradnik"),
            ("A", "Czytaj"),
            ("X", "Flasher SOS"),
            ("Y", "Skanuj")
        ]

    def update(self, dt: float):
        now = time.time()

        # Handle SOS / Beacon flasher pulsing
        if self.flasher_active:
            if self.flasher_mode == 0:
                # Morse SOS, unit = 0.25 s: dot 1, dash 3, gap
                # between signs 1, between letters 3, pause 7.
                # SOS_TIMELINE is a flat list of lit/dark units.
                if now - self.last_flash_time > 0.25:
                    self.flasher_step = (self.flasher_step + 1) % len(SOS_TIMELINE)
                    self.last_flash_time = now
            elif self.flasher_mode == 1:
                # Beacon: 100ms flash every 2.0s
                # Step 0 = flash, Steps 1..19 = dark
                if now - self.last_flash_time > 0.10:
                    self.flasher_step = (self.flasher_step + 1) % 20
                    self.last_flash_time = now

        # Clear temporary status banner after 3 seconds
        if self.status_msg and (now - self.status_msg_timer > 3.0):
            self.status_msg = ""

    # --- layout helpers (enlarged fonts: measure everything) ---
    def _badge_right(self, canvas, x_right, y, text, bg, col):
        bw = int(canvas.draw.textlength(text, font=get_font(11, bold=True))) + 14
        canvas.draw_badge(x_right - bw, y, text, bg_color=bg, text_color=col)
        return bw

    def _wrap(self, canvas, text, font, max_w):
        """Word-wrap; hard-split single words wider than the box."""
        lines = []
        for part in canvas.wrap_text(text, font, max_w):
            while canvas.draw.textlength(part, font=font) > max_w and len(part) > 1:
                cut = len(part)
                while cut > 1 and canvas.draw.textlength(part[:cut], font=font) > max_w:
                    cut -= 1
                lines.append(part[:cut])
                part = part[cut:]
            lines.append(part)
        return lines or [""]

    def _bullets(self, canvas, x, y, w, items, line_h=21, gap=7):
        """items: list of (text, color, bold). Returns bottom y."""
        for text, col, bold in items:
            font = get_font(11, bold=bold)
            for line in self._wrap(canvas, text, font, w):
                canvas.draw.text((x, y), line, fill=col, font=font)
                y += line_h
            y += gap
        return y

    def _tool_head(self, canvas, x, y, w, title, badge, badge_bg, badge_col):
        bw = self._badge_right(canvas, x + w - 20, y + 10, badge,
                               badge_bg, badge_col)
        f = get_font(14, bold=True)
        canvas.draw.text((x + 20, y + 14),
                         canvas.fit_text(title, f, w - 40 - bw - 12),
                         fill=COLOR_FLIPPER_AMBER, font=f)
        canvas.draw.line([(x + 20, y + 46), (x + w - 20, y + 46)],
                         fill=COLOR_BORDER, width=1)

    def render(self, canvas):
        # -------------------------------------------------------------
        # EMERGENCY FLASHER OVERLAY (centred, fitted, wrapped)
        # -------------------------------------------------------------
        if self.flasher_active:
            if self.flasher_mode == 0:
                is_lit = SOS_TIMELINE[self.flasher_step % len(SOS_TIMELINE)]
            elif self.flasher_mode == 1:
                is_lit = (self.flasher_step == 0)
            else:
                is_lit = True
            bg = (255, 255, 255) if is_lit else (12, 14, 18)
            fg = (0, 0, 0) if is_lit else (255, 255, 255)
            canvas.draw.rectangle([(0, 52), (1024, 724)], fill=bg)
            mode_titles = ["SOS MORSE'A",
                           "LATARKA POZYCYJNA",
                           "LATARKA 100% BIAŁA"]
            mode_sub = ["Pulsuje kodem SOS:  •••  ———  •••",
                        "Błysk co 2 sekundy — oszczędność baterii w terenie",
                        "Równomierne białe światło do namiotu lub pokoju"]
            f_big = get_font(26, bold=True)
            canvas.draw.text((512, 320),
                             canvas.fit_text(mode_titles[self.flasher_mode],
                                             f_big, 940),
                             fill=fg, font=f_big, anchor="mm")
            ly = 380
            for line in self._wrap(canvas, mode_sub[self.flasher_mode],
                                   get_font(15), 900):
                canvas.draw.text((512, ly), line, fill=fg,
                                 font=get_font(15), anchor="mm")
                ly += 32
            canvas.draw.text((512, 470), "[X] Wyłącz  •  [Y] Tryb  •  [B] Powrót",
                             fill=fg, font=get_font(13, bold=True), anchor="mm")
            return

        # -------------------------------------------------------------
        # CATEGORY TABS: measured widths, window keeps active visible
        # -------------------------------------------------------------
        categories = self.engine.get_categories()
        if not categories:
            return
        self.cat_idx = max(0, min(len(categories) - 1, self.cat_idx))
        active_cat = categories[self.cat_idx]
        cat_y, cat_h = 58, 40
        labels, widths = [], []
        for cat in categories:
            lbl = clean_text(cat['name'].split('&')[0])
            labels.append(lbl)
            widths.append(int(canvas.draw.textlength(
                lbl, font=get_font(12, bold=True))) + 24)
        avail = 976 - 24  # room for ‹ › arrows
        start_i, end_i = self.cat_idx, self.cat_idx + 1
        used = widths[self.cat_idx]
        grew = True
        while grew:
            grew = False
            if start_i > 0 and used + 6 + widths[start_i - 1] <= avail:
                start_i -= 1
                used += 6 + widths[start_i]
                grew = True
            if end_i < len(categories) and used + 6 + widths[end_i] <= avail:
                used += 6 + widths[end_i]
                end_i += 1
                grew = True
        cx = 24 + (976 - used) // 2
        if start_i > 0:
            canvas.draw.text((cx - 20, cat_y + 8), "‹",
                             fill=COLOR_CYBER_CYAN, font=get_font(15, bold=True))
        for i in range(start_i, end_i):
            cat = categories[i]
            is_active = (i == self.cat_idx)
            tab_col = tuple(cat.get("color", [0, 210, 255]))
            canvas.draw.rounded_rectangle(
                [(cx, cat_y), (cx + widths[i], cat_y + cat_h)], radius=6,
                fill=(28, 38, 48) if is_active else (18, 22, 28),
                outline=tab_col if is_active else (38, 46, 58),
                width=2 if is_active else 1)
            canvas.draw.text((cx + widths[i] // 2, cat_y + cat_h // 2),
                             labels[i],
                             fill=(COLOR_TEXT_PRIMARY if is_active
                                   else COLOR_TEXT_MUTED),
                             font=get_font(12, bold=is_active), anchor="mm")
            cx += widths[i] + 6
        if end_i < len(categories):
            canvas.draw.text((cx - 2, cat_y + 8), "›",
                             fill=COLOR_CYBER_CYAN, font=get_font(15, bold=True))

        if active_cat["id"] == "tools":
            self._render_tools_view(canvas)
        else:
            self._render_guides_view(canvas, active_cat)

    def _subtitle(self, default):
        return self.status_msg if self.status_msg else default

    # -----------------------------------------------------------------
    # RENDER VIEW: SURVIVAL GUIDES & ARTICLES
    # -----------------------------------------------------------------
    def _render_guides_view(self, canvas, active_cat):
        guides = self.engine.get_guides_for_category(active_cat["id"])
        cat_col = tuple(active_cat.get("color", [0, 230, 118]))
        canvas.draw_card(
            x=24, y=106, w=976, h=606,
            title=clean_text(active_cat['name']).upper(),
            subtitle=self._subtitle(
                f"{active_cat['badge']}  •  {len(guides)} poradników  •  offline"),
            border_color=cat_col
        )
        f_bold = get_font(11, bold=True)
        f_body = get_font(11)

        # Left: chapter list (scrollable, selection always visible)
        lx, ly, lw, lh = 40, 158, 320, 542
        canvas.draw.rounded_rectangle([(lx, ly), (lx + lw, ly + lh)], radius=8,
                                      fill=(16, 20, 26), outline=COLOR_BORDER, width=1)
        canvas.draw.text((lx + 14, ly + 12), f"ROZDZIAŁY ({len(guides)})",
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(12, bold=True))
        canvas.draw.line([(lx + 14, ly + 40), (lx + lw - 14, ly + 40)],
                         fill=COLOR_BORDER, width=1)
        if not guides:
            canvas.text_box(lx + 14, ly + 56,
                            "Brak poradników w tej kategorii. Wrzuć plik "
                            ".md lub .json do data/survival/custom/ "
                            "i naciśnij [Y], aby odświeżyć!",
                            f_body, COLOR_TEXT_SECONDARY, lw - 28,
                            line_h=23, max_lines=8)
            return
        self.article_idx = max(0, min(len(guides) - 1, self.article_idx))
        active_guide = guides[self.article_idx]
        visible = 5
        start_i = max(0, min(self.article_idx - visible // 2,
                             len(guides) - visible))
        item_y = ly + 52
        for idx in range(start_i, min(len(guides), start_i + visible)):
            g = guides[idx]
            is_sel = (idx == self.article_idx)
            canvas.draw.rounded_rectangle(
                [(lx + 8, item_y), (lx + lw - 8, item_y + 78)], radius=6,
                fill=(26, 38, 34) if is_sel else (20, 24, 32),
                outline=cat_col if is_sel else (34, 42, 54),
                width=2 if is_sel else 1)
            title_lines = self._wrap(canvas, clean_text(g["title"]), f_bold, lw - 40)[:2]
            ty = item_y + 8
            for line in title_lines:
                canvas.draw.text((lx + 16, ty), line,
                                 fill=(COLOR_TEXT_PRIMARY if is_sel
                                       else COLOR_TEXT_SECONDARY), font=f_bold)
                ty += 20
            badge = canvas.fit_text(clean_text(g.get("badge", "PORADNIK")), f_bold, lw - 40)
            canvas.draw.text((lx + 16, item_y + 52), badge,
                             fill=(COLOR_CYBER_CYAN if is_sel
                                   else COLOR_TEXT_MUTED), font=f_bold)
            if g.get("is_custom"):
                self._badge_right(canvas, lx + lw - 16, item_y + 46, "CUSTOM",
                                  (45, 30, 60), COLOR_NEON_PINK)
            item_y += 86
        hint = "[D-Pad G/D] Wybór  •  [A] Czytaj"
        if len(guides) > visible:
            hint += f"  •  {self.article_idx + 1}/{len(guides)}"
        canvas.draw.text((lx + 14, ly + lh - 30),
                         canvas.fit_text(hint, f_body, lw - 28),
                         fill=COLOR_TEXT_MUTED, font=f_body)

        # Right: article reader (word-wrapped, height-aware scrolling)
        rx, ry, rw, rh = 376, 158, 608, 542
        canvas.draw.rounded_rectangle(
            [(rx, ry), (rx + rw, ry + rh)], radius=8,
            fill=(12, 16, 22) if self.reading_mode else (14, 18, 24),
            outline=cat_col if self.reading_mode else COLOR_BORDER,
            width=2 if self.reading_mode else 1)
        bw = self._badge_right(canvas, rx + rw - 16, ry + 10,
                               clean_text(active_guide.get("badge", "SURVIVAL")),
                               (20, 36, 28), COLOR_PHOSPHOR_GREEN)
        f_rtitle = get_font(12, bold=True)
        title_lines = self._wrap(canvas, clean_text(active_guide["title"]), f_rtitle,
                                 rw - 32 - bw - 10)[:2]
        if len(title_lines) == 2:
            title_lines[1] = canvas.fit_text(title_lines[1], f_rtitle,
                                             rw - 32 - bw - 10)
        ty = ry + 12
        for line in title_lines:
            canvas.draw.text((rx + 16, ty), line,
                             fill=COLOR_FLIPPER_AMBER, font=f_rtitle)
            ty += 22
        content_top = max(ry + 54, ty + 10)
        canvas.draw.line([(rx + 16, content_top - 12),
                          (rx + rw - 16, content_top - 12)],
                         fill=COLOR_BORDER, width=1)

        # Wrap every parsed line to the reader width, remember heights
        text_w = rw - 52
        wrapped = []  # (text, style, height)
        for text_line, style in active_guide.get("parsed_lines", []):
            if style == "empty" or not text_line:
                wrapped.append(("", "empty", 10))
                continue
            font = get_font(12, bold=True) if style == "header" else f_body
            indent = 22 if style in ("step", "bullet") else 0
            for part in self._wrap(canvas, clean_text(text_line), font,
                                   text_w - indent):
                if style == "header":
                    h = 32
                elif style in ("warn", "tip"):
                    h = 26
                elif style == "subheader":
                    h = 25
                else:
                    h = 22
                wrapped.append((part, style, h))
        budget = (ry + rh - 40) - content_top
        # Largest scroll offset whose remaining lines still fill the page
        max_scroll, acc = len(wrapped), 0
        for i in range(len(wrapped) - 1, -1, -1):
            acc += wrapped[i][2]
            if acc > budget:
                max_scroll = i + 1
                break
        else:
            max_scroll = 0
        self.scroll_y = max(0, min(max_scroll, self.scroll_y))

        line_y = content_top
        bottom = line_y + budget
        for text_line, style, h in wrapped[self.scroll_y:]:
            if line_y + h > bottom:
                break
            if style == "empty":
                line_y += h
                continue
            if style == "header":
                canvas.draw.text((rx + 16, line_y), text_line,
                                 fill=COLOR_FLIPPER_AMBER,
                                 font=get_font(12, bold=True))
                canvas.draw.line([(rx + 16, line_y + 23), (rx + rw - 36, line_y + 23)],
                                 fill=(70, 50, 20), width=1)
            elif style == "subheader":
                canvas.draw.text((rx + 16, line_y), text_line,
                                 fill=COLOR_CYBER_CYAN, font=f_bold)
            elif style in ("warn", "tip"):
                canvas.draw.rounded_rectangle(
                    [(rx + 12, line_y - 2), (rx + rw - 28, line_y + 22)],
                    radius=4,
                    fill=(45, 18, 20) if style == "warn" else (18, 35, 30))
                canvas.draw.text((rx + 20, line_y), text_line,
                                 fill=((255, 120, 120) if style == "warn"
                                       else COLOR_PHOSPHOR_GREEN),
                                 font=f_bold if style == "warn" else f_body)
            elif style in ("step", "bullet"):
                canvas.draw.text((rx + 38, line_y), text_line,
                                 fill=(COLOR_TEXT_PRIMARY if style == "step"
                                       else COLOR_TEXT_SECONDARY), font=f_body)
            else:
                canvas.draw.text((rx + 16, line_y), text_line,
                                 fill=COLOR_TEXT_SECONDARY, font=f_body)
            line_y += h

        if max_scroll > 0:
            track_y, track_h = content_top, budget
            thumb_h = max(28, int(track_h * budget /
                                  max(1, sum(h for _, _, h in wrapped))))
            thumb_y = int(track_y + (self.scroll_y / max_scroll) *
                          (track_h - thumb_h))
            canvas.draw.rounded_rectangle([(rx + rw - 12, track_y),
                                           (rx + rw - 7, track_y + track_h)],
                                          radius=2, fill=(30, 38, 48))
            canvas.draw.rounded_rectangle([(rx + rw - 12, thumb_y),
                                           (rx + rw - 7, thumb_y + thumb_h)],
                                          radius=2, fill=COLOR_CYBER_CYAN)
        if self.reading_mode:
            hint = "CZYTANIE: [D-Pad G/D] przewija  •  [B] lista"
            hint_col = COLOR_PHOSPHOR_GREEN
        else:
            hint = (f"{os.path.basename(active_guide.get('file_path', ''))}"
                    "  •  [A] pełny czytnik")
            hint_col = COLOR_TEXT_MUTED
        canvas.draw.text((rx + 16, ry + rh - 30),
                         canvas.fit_text(hint, f_bold, rw - 32),
                         fill=hint_col, font=f_bold)

    # -----------------------------------------------------------------
    # RENDER VIEW: INTERACTIVE SURVIVAL TOOLS
    # -----------------------------------------------------------------
    def _render_tools_view(self, canvas):
        canvas.draw_card(
            x=24, y=106, w=976, h=606,
            title="KALKULATORY PRZETRWANIA",
            subtitle=self._subtitle("Kalkulatory offline, kompas, atlas węzłów"),
            border_color=(187, 134, 252)
        )
        # Left: tools list, names wrapped to two lines
        lx, ly, lw, lh = 40, 158, 300, 542
        canvas.draw.rounded_rectangle([(lx, ly), (lx + lw, ly + lh)], radius=8,
                                      fill=(16, 20, 26), outline=COLOR_BORDER, width=1)
        canvas.draw.text((lx + 14, ly + 12), "NARZĘDZIA",
                         fill=(187, 134, 252), font=get_font(12, bold=True))
        canvas.draw.line([(lx + 14, ly + 40), (lx + lw - 14, ly + 40)],
                         fill=COLOR_BORDER, width=1)
        tool_y = ly + 52
        for idx, t_info in enumerate(self.tools_list):
            is_sel = (idx == self.tool_idx)
            canvas.draw.rounded_rectangle(
                [(lx + 8, tool_y), (lx + lw - 8, tool_y + 78)], radius=6,
                fill=(34, 28, 48) if is_sel else (20, 24, 32),
                outline=(187, 134, 252) if is_sel else (34, 42, 54),
                width=2 if is_sel else 1)
            font = get_font(11, bold=is_sel)
            lines = self._wrap(canvas, t_info['name'],
                               font, lw - 40)[:2]
            ty = tool_y + (78 - len(lines) * 21) // 2
            for line in lines:
                canvas.draw.text((lx + 16, ty), line,
                                 fill=(COLOR_TEXT_PRIMARY if is_sel
                                       else COLOR_TEXT_SECONDARY), font=font)
                ty += 21
            tool_y += 86
        canvas.draw.text((lx + 14, ly + lh - 30), "[D-Pad G/D] Wybór narzędzia",
                         fill=COLOR_TEXT_MUTED, font=get_font(11))

        rx, ry, rw, rh = 356, 158, 628, 542
        canvas.draw.rounded_rectangle([(rx, ry), (rx + rw, ry + rh)], radius=8,
                                      fill=(14, 18, 24), outline=COLOR_BORDER, width=1)
        cur_tool_id = self.tools_list[self.tool_idx]["id"]
        if cur_tool_id == "ors":
            self._render_tool_ors(canvas, rx, ry, rw, rh)
        elif cur_tool_id == "battery":
            self._render_tool_battery(canvas, rx, ry, rw, rh)
        elif cur_tool_id == "compass":
            self._render_tool_compass(canvas, rx, ry, rw, rh)
        elif cur_tool_id == "water":
            self._render_tool_water(canvas, rx, ry, rw, rh)
        elif cur_tool_id == "knots":
            self._render_tool_knots(canvas, rx, ry, rw, rh)

    def _render_tool_ors(self, canvas, x, y, w, h):
        self._tool_head(canvas, x, y, w, "ELEKTROLITY (WHO ORS)",
                        "przepis domowy WHO", (20, 45, 30), COLOR_PHOSPHOR_GREEN)
        cur_vol = self.ors_volumes[self.ors_vol_idx]
        pat_name, pat_mult, pat_dose = self.ors_patients[self.ors_patient_idx]
        f_bold, f_body = get_font(12, bold=True), get_font(11)

        canvas.draw.rounded_rectangle([(x + 20, y + 58), (x + w - 20, y + 142)],
                                      radius=6, fill=(20, 26, 36), outline=(40, 52, 70))
        col_w = (w - 40) // 2
        cols = [(f"Objętość wody: {cur_vol:.1f} l", COLOR_CYBER_CYAN,
                 "[D-Pad L/P] 0,5 / 1 / 1,5 / 2 / 5 l"),
                (f"Pacjent: {pat_name}", COLOR_PHOSPHOR_GREEN,
                 "[X/A] grupa wiekowa")]
        for i, (label, col, hint) in enumerate(cols):
            cx = x + 36 + i * col_w
            canvas.draw.text((cx, y + 72),
                             canvas.fit_text(label, f_bold, col_w - 24),
                             fill=col, font=f_bold)
            canvas.text_box(cx, y + 100, hint, f_body, COLOR_TEXT_MUTED,
                            col_w - 24, line_h=20, max_lines=2)

        cards = [("CUKIER", f"{cur_vol * 6.0:.1f}",
                  "płaskich łyżeczek", COLOR_PHOSPHOR_GREEN, (22, 32, 28)),
                 ("SÓL KUCHENNA", f"{cur_vol * 0.5:.2f}",
                  "płaskiej łyżeczki", COLOR_CYBER_CYAN, (28, 28, 38)),
                 ("WODA", f"{cur_vol:.1f} l",
                  "przegotowanej", COLOR_FLIPPER_AMBER, (35, 28, 24))]
        card_w = (w - 40 - 24) // 3
        for i, (title, value, unit, col, fill_c) in enumerate(cards):
            cx = x + 20 + i * (card_w + 12)
            canvas.draw.rounded_rectangle([(cx, y + 154), (cx + card_w, y + 266)],
                                          radius=6, fill=fill_c, outline=col)
            canvas.draw.text((cx + 14, y + 166),
                             canvas.fit_text(title, get_font(11, bold=True),
                                             card_w - 28),
                             fill=col, font=get_font(11, bold=True))
            canvas.draw.text((cx + 14, y + 192), value,
                             fill=COLOR_TEXT_PRIMARY, font=get_font(26, bold=True))
            canvas.text_box(cx + 14, y + 234, unit, f_body,
                            COLOR_TEXT_SECONDARY, card_w - 28,
                            line_h=19, max_lines=2)

        canvas.draw.rounded_rectangle([(x + 20, y + 278), (x + w - 20, y + 488)],
                                      radius=6, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((x + 36, y + 292), "PROTOKÓŁ PODAWANIA:",
                         fill=COLOR_TEXT_PRIMARY, font=f_bold)
        self._bullets(canvas, x + 36, y + 322, w - 72, [
            (f"• Orientacyjnie pierwsze 4 godz.: ok. {pat_dose} ml.",
             COLOR_PHOSPHOR_GREEN, False),
            ("• Pij małymi łykami co 5–10 min — duszkiem wywoła wymioty!",
             COLOR_TEXT_SECONDARY, False),
            ("• Po każdym luźnym stolcu: dodatkowe 100–200 ml.",
             COLOR_TEXT_SECONDARY, False),
            ("• Bez glukozy jelita nie wchłoną sodu ani wody!",
             COLOR_STATUS_WARN, True),
            ("• Nie przekraczaj soli! Odwodnienie: lekarz/112.",
             (255, 120, 120), True),
        ], line_h=23, gap=10)
        canvas.draw.text((x + 20, y + h - 30),
                         canvas.fit_text("Przegotuj wodę. Roztwór zużyj w 24 godziny.",
                                         f_body, w - 40),
                         fill=COLOR_TEXT_MUTED, font=f_body)

    def _render_tool_battery(self, canvas, x, y, w, h):
        self._tool_head(canvas, x, y, w, "CZAS PRACY BATERII",
                        "szacunek", (30, 40, 20), COLOR_PHOSPHOR_GREEN)
        batt_name, batt_wh, batt_chem, usable_frac = \
            self.batteries[self.batt_idx]
        load_name, load_watts = self.loads[self.load_idx]
        usable_wh = batt_wh * usable_frac
        runtime_hours = usable_wh / max(load_watts, 0.01)
        f_bold, f_body = get_font(12, bold=True), get_font(11)

        canvas.draw.rounded_rectangle([(x + 20, y + 58), (x + w - 20, y + 162)],
                                      radius=6, fill=(20, 26, 36), outline=(40, 52, 70))
        rows = [(f"Źródło: {batt_name} ({batt_wh:.1f} Wh)", COLOR_CYBER_CYAN,
                 "[D-Pad L/P] zmień magazyn energii"),
                (f"Odbiornik: {load_name} ({load_watts:.1f} W)", COLOR_FLIPPER_AMBER,
                 "[X/A] zmień urządzenie")]
        ry = y + 70
        for label, col, hint in rows:
            canvas.draw.text((x + 36, ry),
                             canvas.fit_text(label, f_bold, w - 72),
                             fill=col, font=f_bold)
            canvas.draw.text((x + 36, ry + 24), hint,
                             fill=COLOR_TEXT_MUTED, font=f_body)
            ry += 50

        card_w = (w - 40 - 16) // 2
        cards = [("CZAS PRACY CIĄGŁEJ", f"{runtime_hours:.1f} godz.",
                  f"czyli ok. {runtime_hours / 24.0:.1f} dnia",
                  COLOR_PHOSPHOR_GREEN, (20, 36, 28)),
                 ("ŁADOWANIA BRICKA (SZAC.)",
                  f"{usable_wh * 0.85 / 11.0:.1f}×",
                  "pełnych ładowań (straty wliczone)",
                  COLOR_CYBER_CYAN, (28, 28, 42))]
        for i, (title, value, sub, col, fill_c) in enumerate(cards):
            cx = x + 20 + i * (card_w + 16)
            canvas.draw.rounded_rectangle([(cx, y + 174), (cx + card_w, y + 286)],
                                          radius=6, fill=fill_c, outline=col)
            canvas.draw.text((cx + 14, y + 188),
                             canvas.fit_text(title, get_font(11, bold=True),
                                             card_w - 28),
                             fill=col, font=get_font(11, bold=True))
            canvas.draw.text((cx + 14, y + 214), value,
                             fill=COLOR_TEXT_PRIMARY, font=get_font(24, bold=True))
            canvas.text_box(cx + 14, y + 254, sub, f_body,
                            COLOR_TEXT_SECONDARY, card_w - 28,
                            line_h=19, max_lines=2)

        canvas.draw.rounded_rectangle([(x + 20, y + 298), (x + w - 20, y + 508)],
                                      radius=6, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((x + 36, y + 312), "BILANS I ZASADY:",
                         fill=COLOR_TEXT_PRIMARY, font=f_bold)
        self._bullets(canvas, x + 36, y + 342, w - 72, [
            (f"• Nominalnie {batt_wh:.1f} Wh, użytecznie ok. "
             f"{usable_wh:.1f} Wh ({batt_chem}, {int(usable_frac*100)}%).",
             COLOR_TEXT_SECONDARY, False),
            ("• Wynik to szacunek: zależy od wieku baterii i temperatury.",
             COLOR_TEXT_SECONDARY, False),
            ("• Akumulator 12 V: nie rozładowuj poniżej 10,5 V!",
             COLOR_STATUS_WARN, False),
            ("• Poniżej 0 °C pojemność spada o 30–40%.",
             (255, 120, 120), False),
        ], line_h=23, gap=10)

    def _render_tool_compass(self, canvas, x, y, w, h):
        dst_str = "CZAS LETNI UTC+2" if self.compass_is_dst else "CZAS ZIMOWY UTC+1"
        self._tool_head(canvas, x, y, w, "KOMPAS SŁONECZNY",
                        dst_str, (25, 35, 45), COLOR_CYBER_CYAN)
        f_bold, f_body = get_font(12, bold=True), get_font(11)

        canvas.draw.rounded_rectangle([(x + 20, y + 58), (x + w - 20, y + 130)],
                                      radius=6, fill=(20, 26, 36), outline=(40, 52, 70))
        canvas.draw.text((x + 36, y + 70),
                         f"Godzina: {self.compass_hour:02d}:00",
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(13, bold=True))
        canvas.draw.text((x + 36, y + 100),
                         "[D-Pad L/P] godzina  •  [X] czas letni/zimowy",
                         fill=COLOR_TEXT_MUTED, font=f_body)

        clock_cx, clock_cy, clock_r = x + 150, y + 272, 102
        canvas.draw.ellipse([(clock_cx - clock_r, clock_cy - clock_r),
                             (clock_cx + clock_r, clock_cy + clock_r)],
                            outline=COLOR_CYBER_CYAN, width=2, fill=(16, 22, 30))
        for hr in (12, 3, 6, 9):
            ang = math.radians((hr % 12) * 30 - 90)
            canvas.draw.text((clock_cx + int((clock_r - 20) * math.cos(ang)),
                              clock_cy + int((clock_r - 20) * math.sin(ang))),
                             str(hr), fill=COLOR_TEXT_SECONDARY,
                             font=get_font(11, bold=True), anchor="mm")
        hour_angle_deg = (self.compass_hour % 12) * 30 - 90
        hour_rad = math.radians(hour_angle_deg)
        hx = clock_cx + int((clock_r - 34) * math.cos(hour_rad))
        hy = clock_cy + int((clock_r - 34) * math.sin(hour_rad))
        canvas.draw.line([(clock_cx, clock_cy), (hx, hy)],
                         fill=COLOR_FLIPPER_AMBER, width=4)
        canvas.draw.ellipse([(hx - 9, hy - 9), (hx + 9, hy + 9)],
                            fill=COLOR_FLIPPER_AMBER, outline=(255, 220, 160))
        # Bisector on the dial: average of hour-hand dial angle
        # (unwrapped so morning hours take the short branch) and
        # the reference mark (1:00 in DST, 12:00 otherwise).
        # Old formula picked the long way round before noon.
        hour_dial = (self.compass_hour % 12) * 30.0
        if self.compass_hour < 12:
            hour_dial -= 360.0
        ref_dial = 30.0 if self.compass_is_dst else 0.0
        south_angle_deg = (hour_dial + ref_dial) / 2.0 - 90.0
        for ang_deg, letter, col in [(south_angle_deg, "S", (255, 80, 80)),
                                     (south_angle_deg + 180, "N", COLOR_CYBER_CYAN)]:
            rad = math.radians(ang_deg)
            px = clock_cx + int((clock_r - 14) * math.cos(rad))
            py = clock_cy + int((clock_r - 14) * math.sin(rad))
            canvas.draw.line([(clock_cx, clock_cy), (px, py)], fill=col, width=3)
            canvas.draw.text((px, py), letter, fill=col,
                             font=get_font(14, bold=True), anchor="mm")
        canvas.draw.ellipse([(clock_cx - 4, clock_cy - 4),
                             (clock_cx + 4, clock_cy + 4)], fill=(255, 255, 255))
        canvas.draw.text((clock_cx, y + 392), "Słońce = kierunek wskazówki",
                         fill=COLOR_FLIPPER_AMBER, font=f_body, anchor="mm")

        tx = x + 282
        canvas.draw.text((tx, y + 146), "JAK WYZNACZYĆ PÓŁNOC:",
                         fill=COLOR_TEXT_PRIMARY, font=f_bold)
        ref = "1:00" if self.compass_is_dst else "12:00"
        self._bullets(canvas, tx, y + 176, w - 282 - 20, [
            ("1. Trzymaj zegarek poziomo.", COLOR_TEXT_SECONDARY, False),
            ("2. Wskazówkę godzinową skieruj na Słońce.",
             COLOR_FLIPPER_AMBER, True),
            (f"3. Znajdź kąt między wskazówką a {ref}.",
             COLOR_TEXT_SECONDARY, False),
            ("4. Dwusieczna kąta = POŁUDNIE (S).", (255, 100, 100), True),
            ("5. Przeciwny kierunek = PÓŁNOC (N).", COLOR_CYBER_CYAN, True),
            ("Dokładność orientacyjna (czas słoneczny, pora roku).",
             COLOR_TEXT_MUTED, False),
        ], gap=9)

        canvas.draw.rounded_rectangle([(x + 20, y + 428), (x + w - 20, y + 528)],
                                      radius=6, fill=(20, 26, 36), outline=COLOR_BORDER)
        canvas.draw.text((x + 36, y + 440), "METODA PATYKA I CIENIA:",
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(11, bold=True))
        self._bullets(canvas, x + 36, y + 466, w - 72, [
            ("• Zaznacz czubek cienia patyka (A), odczekaj 15–20 min (B).",
             COLOR_TEXT_SECONDARY, False),
            ("• Linia A → B wyznacza kierunek WSCHÓD–ZACHÓD.",
             COLOR_TEXT_PRIMARY, True),
        ], gap=4)

    def _render_tool_water(self, canvas, x, y, w, h):
        self._tool_head(canvas, x, y, w, "ZAPASY WODY PITNEJ",
                        "MIN. 2,0 L/OS.", (20, 35, 45), COLOR_CYBER_CYAN)
        mode_name, per_day = self.water_modes[self.water_mode_idx]
        total = self.water_persons * self.water_days * per_day
        f_bold, f_body = get_font(12, bold=True), get_font(11)

        canvas.draw.rounded_rectangle([(x + 20, y + 58), (x + w - 20, y + 154)],
                                      radius=6, fill=(20, 26, 36), outline=(40, 52, 70))
        canvas.draw.text((x + 36, y + 70),
                         canvas.fit_text(f"Osoby: {self.water_persons}  •  "
                                         f"Dni kryzysu: {self.water_days}",
                                         get_font(13, bold=True), w - 72),
                         fill=COLOR_CYBER_CYAN, font=get_font(13, bold=True))
        canvas.draw.text((x + 36, y + 98),
                         "[D-Pad L/P] osoby  •  [X/A] dni  •  [Y] tryb",
                         fill=COLOR_TEXT_MUTED, font=f_body)
        canvas.draw.text((x + 36, y + 122),
                         canvas.fit_text(f"Warunki: {mode_name}",
                                         get_font(11, bold=True), w - 72),
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(11, bold=True))

        card_w = (w - 40 - 16) // 2
        canvas.draw.rounded_rectangle([(x + 20, y + 166), (x + 20 + card_w, y + 284)],
                                      radius=6, fill=(18, 36, 42), outline=COLOR_CYBER_CYAN)
        canvas.draw.text((x + 34, y + 180), "WYMAGANY ZAPAS",
                         fill=COLOR_CYBER_CYAN, font=get_font(11, bold=True))
        canvas.draw.text((x + 34, y + 206), f"{total:.1f} l",
                         fill=COLOR_TEXT_PRIMARY, font=get_font(28, bold=True))
        canvas.text_box(x + 34, y + 250,
                        f"Masa {total:.0f} kg  •  butle 5 l: "
                        f"{math.ceil(total / 5.0)} szt.",
                        f_body, COLOR_TEXT_SECONDARY, card_w - 28,
                        line_h=19, max_lines=2)
        cx2 = x + 36 + card_w
        canvas.draw.rounded_rectangle([(cx2, y + 166), (x + w - 20, y + 284)],
                                      radius=6, fill=(22, 34, 28),
                                      outline=COLOR_PHOSPHOR_GREEN)
        canvas.draw.text((cx2 + 14, y + 180), "STRUKTURA RACJONOWANIA",
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(11, bold=True))
        rows = [(f"Picie: {total * 0.65:.1f} l", get_font(13, bold=True),
                 COLOR_TEXT_PRIMARY),
                (f"Gotowanie i higiena: {total * 0.35:.1f} l", f_bold,
                 COLOR_TEXT_SECONDARY),
                (f"Na osobę: {per_day:.1f} l/dobę", get_font(11, bold=True),
                 COLOR_FLIPPER_AMBER)]
        ry = y + 208
        for text, font, col in rows:
            canvas.draw.text((cx2 + 14, ry),
                             canvas.fit_text(text, font, card_w - 28),
                             fill=col, font=font)
            ry += 26

        canvas.draw.rounded_rectangle([(x + 20, y + 296), (x + w - 20, y + 508)],
                                      radius=6, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((x + 36, y + 310), "ZASADY PRZY BRAKU WODY:",
                         fill=COLOR_TEXT_PRIMARY, font=f_bold)
        self._bullets(canvas, x + 36, y + 340, w - 72, [
            ("• Unikaj słonych i białkowych posiłków (trawienie zużywa wodę).",
             COLOR_TEXT_SECONDARY, False),
            ("• Oddychaj przez nos — mniej wilgoci ucieka z płuc.",
             COLOR_TEXT_SECONDARY, False),
            ("• Pracuj o świcie i po zmierzchu, odpoczywaj w upał.",
             COLOR_TEXT_SECONDARY, False),
            ("• 1,5 l/dobę to poniżej potrzeb — tylko awaryjnie, krótko.",
             COLOR_STATUS_ERR, True),
        ], line_h=23, gap=10)

    def _render_tool_knots(self, canvas, x, y, w, h):
        self.knot_idx = max(0, min(len(self.knots_data) - 1, self.knot_idx))
        k = self.knots_data[self.knot_idx]
        self._tool_head(canvas, x, y, w, "ATLAS WĘZŁÓW",
                        f"WĘZEŁ {self.knot_idx + 1}/5",
                        (35, 30, 20), COLOR_FLIPPER_AMBER)
        f_bold, f_body = get_font(12, bold=True), get_font(11)

        canvas.draw.rounded_rectangle([(x + 20, y + 58), (x + w - 20, y + 130)],
                                      radius=6, fill=(20, 26, 36), outline=(40, 52, 70))
        canvas.draw.text((x + 36, y + 70),
                         canvas.fit_text(k["name"], get_font(13, bold=True), w - 72),
                         fill=COLOR_PHOSPHOR_GREEN, font=get_font(13, bold=True))
        canvas.draw.text((x + 36, y + 100),
                         canvas.fit_text(f"{k['alias']}  •  [D-Pad L/P] następny",
                                         f_body, w - 72),
                         fill=COLOR_TEXT_MUTED, font=f_body)

        canvas.draw.rounded_rectangle([(x + 20, y + 140), (x + w - 20, y + 216)],
                                      radius=6, fill=(22, 28, 38), outline=COLOR_BORDER)
        canvas.draw.text((x + 36, y + 152),
                         canvas.fit_text(f"Wytrzymałość: {k['strength']}",
                                         f_bold, w - 72),
                         fill=COLOR_CYBER_CYAN, font=f_bold)
        canvas.text_box(x + 36, y + 180, f"Zastosowanie: {k['use']}",
                        f_body, COLOR_TEXT_SECONDARY, w - 72,
                        line_h=20, max_lines=2)

        # ASCII schematic (left) + wrapped steps (right)
        canvas.draw.rounded_rectangle([(x + 20, y + 226), (x + 292, y + 528)],
                                      radius=6, fill=(12, 16, 22), outline=COLOR_BORDER)
        canvas.draw.text((x + 34, y + 240), "SCHEMAT:",
                         fill=COLOR_FLIPPER_AMBER, font=get_font(11, bold=True))
        ascii_y = y + 274
        for line in k["ascii"]:
            canvas.draw.text((x + 34, ascii_y),
                             canvas.fit_text(line.strip(),
                                             get_font(11, bold=True), 244),
                             fill=COLOR_PHOSPHOR_GREEN, font=get_font(11, bold=True))
            ascii_y += 27

        sx2 = x + 304
        canvas.draw.rounded_rectangle([(sx2, y + 226), (x + w - 20, y + 528)],
                                      radius=6, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((sx2 + 14, y + 240), "KROK PO KROKU:",
                         fill=COLOR_TEXT_PRIMARY, font=get_font(11, bold=True))
        self._bullets(canvas, sx2 + 14, y + 270, w - 20 - 304 - 28,
                      [(step, COLOR_TEXT_SECONDARY, False) for step in k["steps"]],
                      gap=8)

    # -----------------------------------------------------------------
    # INPUT HANDLING
    # -----------------------------------------------------------------
    def handle_input(self, event: str) -> bool:
        categories = self.engine.get_categories()
        cur_cat = categories[self.cat_idx]["id"] if self.cat_idx < len(categories) else "water"

        # SOS flasher: [X] in guides, [B] in tools (there [X]/[Y]
        # are tool options — the old code stole them, so several
        # calculator options were unreachable).
        if self.flasher_active:
            if event in ("BTN_X", "BTN_B"):
                self.flasher_active = False
                return True
            if event == "BTN_Y":
                self.flasher_mode = (self.flasher_mode + 1) % 3
                self.flasher_step = 0
                return True
            return False
        if event == "BTN_X" and cur_cat != "tools":
            self.flasher_active = True
            self.flasher_step = 0
            self.last_flash_time = time.time()
            return True
        if event == "BTN_B" and cur_cat == "tools":
            self.flasher_active = True
            self.flasher_step = 0
            self.last_flash_time = time.time()
            return True

        # Hotkey [Y]: Refresh Database (guides only; in tools
        # [Y] is a tool option, e.g. water mode)
        if event == "BTN_Y" and cur_cat != "tools":
            self.engine.load_all()
            self.status_msg = f"Baza odświeżona! ({len(self.engine.all_guides)} poradników)"
            self.status_msg_timer = time.time()
            return True

        # Category Carousel: L1 / R1
        if event in ("BTN_L1", "l1", "L1"):
            self.cat_idx = (self.cat_idx - 1) % len(categories)
            self.article_idx = 0
            self.scroll_y = 0
            self.reading_mode = False
            return True
        elif event in ("BTN_R1", "r1", "R1"):
            self.cat_idx = (self.cat_idx + 1) % len(categories)
            self.article_idx = 0
            self.scroll_y = 0
            self.reading_mode = False
            return True

        # -------------------------------------------------------------
        # Category: TOOLS
        # -------------------------------------------------------------
        if cur_cat == "tools":
            cur_tool_id = self.tools_list[self.tool_idx]["id"]

            if event in ("DPAD_UP", "w", "W", "UP"):
                self.tool_idx = (self.tool_idx - 1) % len(self.tools_list)
                return True
            elif event in ("DPAD_DOWN", "s", "S", "DOWN"):
                self.tool_idx = (self.tool_idx + 1) % len(self.tools_list)
                return True

            # Tool specific controls
            if cur_tool_id == "ors":
                if event in ("DPAD_LEFT", "a", "A", "LEFT"):
                    self.ors_vol_idx = (self.ors_vol_idx - 1) % len(self.ors_volumes)
                    return True
                elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                    self.ors_vol_idx = (self.ors_vol_idx + 1) % len(self.ors_volumes)
                    return True
                elif event in ("BTN_A", "BTN_X", "BTN_Y"):
                    self.ors_patient_idx = (self.ors_patient_idx + 1) % len(self.ors_patients)
                    return True

            elif cur_tool_id == "battery":
                if event in ("DPAD_LEFT", "a", "A", "LEFT"):
                    self.batt_idx = (self.batt_idx - 1) % len(self.batteries)
                    return True
                elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                    self.batt_idx = (self.batt_idx + 1) % len(self.batteries)
                    return True
                elif event in ("BTN_A", "BTN_X", "BTN_Y"):
                    self.load_idx = (self.load_idx + 1) % len(self.loads)
                    return True

            elif cur_tool_id == "compass":
                if event in ("DPAD_LEFT", "a", "A", "LEFT"):
                    self.compass_hour = (self.compass_hour - 1) % 24
                    return True
                elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                    self.compass_hour = (self.compass_hour + 1) % 24
                    return True
                elif event in ("BTN_A", "BTN_X", "BTN_Y"):
                    self.compass_is_dst = not self.compass_is_dst
                    return True

            elif cur_tool_id == "water":
                if event in ("DPAD_LEFT", "a", "A", "LEFT"):
                    self.water_persons = max(1, self.water_persons - 1)
                    return True
                elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                    self.water_persons = min(10, self.water_persons + 1)
                    return True
                elif event in ("BTN_A", "BTN_X"):
                    days = [1, 3, 5, 7, 14, 30]
                    cur_d_idx = days.index(self.water_days) if self.water_days in days else 3
                    self.water_days = days[(cur_d_idx + 1) % len(days)]
                    return True
                elif event in ("BTN_Y", "y", "Y"):
                    self.water_mode_idx = (self.water_mode_idx + 1) % len(self.water_modes)
                    return True

            elif cur_tool_id == "knots":
                if event in ("DPAD_LEFT", "a", "A", "LEFT"):
                    self.knot_idx = (self.knot_idx - 1) % len(self.knots_data)
                    return True
                elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                    self.knot_idx = (self.knot_idx + 1) % len(self.knots_data)
                    return True

            return False

        # -------------------------------------------------------------
        # Category: ARTICLES & GUIDES
        # -------------------------------------------------------------
        guides = self.engine.get_guides_for_category(cur_cat)
        if not guides:
            return False

        if self.reading_mode:
            # When in reading mode, D-Pad Up/Down scrolls text
            if event in ("DPAD_UP", "w", "W", "UP"):
                self.scroll_y = max(0, self.scroll_y - 2)
                return True
            elif event in ("DPAD_DOWN", "s", "S", "DOWN"):
                self.scroll_y = self.scroll_y + 2
                return True
            elif event in ("DPAD_LEFT", "a", "A", "LEFT"):
                self.scroll_y = max(0, self.scroll_y - 6)
                return True
            elif event in ("DPAD_RIGHT", "d", "D", "RIGHT"):
                self.scroll_y = self.scroll_y + 6
                return True
            elif event in ("BTN_B", "b", "B"):
                self.reading_mode = False
                return True
            return False

        # Normal list navigation mode
        if event in ("DPAD_UP", "w", "W", "UP"):
            self.article_idx = (self.article_idx - 1) % len(guides)
            self.scroll_y = 0
            return True
        elif event in ("DPAD_DOWN", "s", "S", "DOWN"):
            self.article_idx = (self.article_idx + 1) % len(guides)
            self.scroll_y = 0
            return True
        elif event in ("BTN_A", "a", "A"):
            self.reading_mode = True
            return True
        elif event in ("DPAD_LEFT", "a", "LEFT"):
            self.scroll_y = max(0, self.scroll_y - 4)
            return True
        elif event in ("DPAD_RIGHT", "d", "RIGHT"):
            self.scroll_y = self.scroll_y + 4
            return True

        return False
