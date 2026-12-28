"""
BrickDeck Module: Kalkulatory (CIDR / bazy / rezystory).

Audyt 2026-12-24 (partia 3): CIDR liczył dobrze, ale
prefix był ograniczony do /1, a adresy CGNAT/link-local/
multicast nazywał "Publiczny Internet". Radix grupował
binarnie źle powyżej 16 bitów i liczył base64 z napisu
dziesiętnego. Rezystor nie znał mnożników złotego
(x0,1) i srebrnego (x0,01), większości tolerancji,
zaokrąglał 1,05k do "1,1 kΩ" i pozwalał na czarny
pierwszy pasek. Wszystko poprawione; doszedł tryb
5-paskowy. Logika wydzielona do funkcji cidr_info /
format_ohms / resistor_value, testowana przeciw
modułowi ipaddress.
"""

import base64
from typing import List, Dict, Tuple, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN, COLOR_NEON_PINK,
    COLOR_PANEL_BG, COLOR_BORDER, COLOR_BORDER_LIGHT,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED
)
from core.canvas import get_font

RESISTOR_COLORS = [
    ("Czarny", (20, 20, 20), 0, 1),
    ("Brązowy", (139, 69, 19), 1, 10),
    ("Czerwony", (220, 40, 40), 2, 100),
    ("Pomarańczowy", (255, 140, 0), 3, 1000),
    ("Żółty", (240, 220, 40), 4, 10000),
    ("Zielony", (40, 200, 60), 5, 100000),
    ("Niebieski", (30, 140, 255), 6, 1000000),
    ("Fioletowy", (160, 60, 220), 7, 10000000),
    ("Szary", (128, 128, 128), 8, 100000000),
    ("Biały", (240, 240, 240), 9, 1000000000),
]

# Multiplier-only colours (gold x0.1, silver x0.01)
MULT_EXTRA = [
    ("Złoty (×0,1)", (212, 175, 55), 0.1),
    ("Srebrny (×0,01)", (192, 192, 192), 0.01),
]
MULTIPLIERS = [(n, rgb, float(m)) for n, rgb, _d, m
               in RESISTOR_COLORS] + MULT_EXTRA

TOLERANCE_COLORS = [
    ("Brązowy (±1%)", (139, 69, 19), 1.0),
    ("Czerwony (±2%)", (220, 40, 40), 2.0),
    ("Zielony (±0,5%)", (40, 200, 60), 0.5),
    ("Niebieski (±0,25%)", (30, 140, 255), 0.25),
    ("Fioletowy (±0,1%)", (160, 60, 220), 0.1),
    ("Szary (±0,05%)", (128, 128, 128), 0.05),
    ("Złoty (±5%)", (212, 175, 55), 5.0),
    ("Srebrny (±10%)", (192, 192, 192), 10.0),
    ("Brak paska (±20%)", (210, 185, 140), 20.0),
]


def format_ohms(ohms: float) -> str:
    """Exact display: 1050 -> '1,05 kΩ', never rounded away."""
    for limit, unit in [(1e9, "GΩ"), (1e6, "MΩ"),
                        (1e3, "kΩ"), (1.0, "Ω")]:
        if ohms >= limit:
            v = ohms / limit
            txt = ("%.3f" % v).rstrip("0").rstrip(".")
            return txt.replace(".", ",") + " " + unit
    txt = ("%.2f" % ohms).rstrip("0").rstrip(".")
    return txt.replace(".", ",") + " Ω"


def resistor_value(digits, mult_idx, tol_idx):
    """(ohms, tol_percent) for digit list + multiplier index."""
    base = 0
    for d in digits:
        base = base * 10 + d
    return base * MULTIPLIERS[mult_idx][2], \
        TOLERANCE_COLORS[tol_idx][2]


def cidr_info(octets, prefix):
    """Full IPv4 subnet info; verified against ipaddress."""
    ip_int = 0
    for o in octets:
        ip_int = (ip_int << 8) | o
    mask_int = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF \
        if prefix else 0
    wild_int = (~mask_int) & 0xFFFFFFFF
    net_int = ip_int & mask_int
    bcast_int = net_int | wild_int
    total = 2 ** (32 - prefix)
    if prefix == 32:
        first = last = ip_int
        usable = 1
    elif prefix == 31:
        # RFC 3021 point-to-point: both addresses usable
        first, last, usable = net_int, bcast_int, 2
    else:
        first, last = net_int + 1, bcast_int - 1
        usable = total - 2

    def ip(v):
        return "%d.%d.%d.%d" % (v >> 24 & 255, v >> 16 & 255,
                                v >> 8 & 255, v & 255)
    o1, o2 = octets[0], octets[1]
    if o1 == 10 or (o1 == 172 and 16 <= o2 <= 31) \
            or (o1 == 192 and o2 == 168):
        scope = "Prywatny (RFC 1918)"
    elif o1 == 127:
        scope = "Pętla zwrotna (loopback)"
    elif o1 == 169 and o2 == 254:
        scope = "Link-local (APIPA, brak DHCP)"
    elif o1 == 100 and 64 <= o2 <= 127:
        scope = "CGNAT (RFC 6598, za NAT operatora)"
    elif 224 <= o1 <= 239:
        scope = "Multicast"
    elif o1 >= 240:
        scope = "Zarezerwowany / broadcast"
    elif (o1, o2) in [(192, 0), (198, 51), (203, 0)]:
        scope = "Dokumentacja (TEST-NET)"
    elif o1 == 0:
        scope = "Sieć bieżąca (0.0.0.0/8)"
    else:
        scope = "Publiczny Internet"
    note = ""
    if prefix == 31:
        note = "/31: łącze punkt-punkt (RFC 3021)"
    elif prefix == 32:
        note = "/32: pojedynczy host"
    elif ip_int == net_int:
        note = "Uwaga: to adres sieci, nie hosta"
    elif ip_int == bcast_int:
        note = "Uwaga: to adres broadcast"
    return {"netmask": ip(mask_int), "wildcard": ip(wild_int),
            "network": ip(net_int), "broadcast": ip(bcast_int),
            "first_host": ip(first), "last_host": ip(last),
            "total_hosts": total, "usable_hosts": usable,
            "scope": scope, "note": note,
            "mask_bin": format(mask_int, "032b"),
            "ip_bin": format(ip_int, "032b")}


class CalcNetModule(BaseModule):
    name = "Kalkulatory"
    short_name = "Kalkulator"
    icon = "🧮"
    accent_color = COLOR_PHOSPHOR_GREEN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.tool_idx = 0  # 0: CIDR Subnet, 1: Radix Converter, 2: Resistor Colors
        self.tool_names = ["Kalkulator Podsieci CIDR", "Konwerter Baz (Radix)", "Dekoder Rezystorów"]

        # Tool 0: CIDR State
        self.ip_octets = [192, 168, 1, 42]
        self.prefix_len = 24
        self.cidr_cursor = 3  # 0..3: octet, 4: prefix

        # Tool 1: Radix State
        self.radix_value = 1337
        self.radix_step = 1

        # Tool 2: Resistor State
        self.band1_idx = 4  # Żółty = 4
        self.band2_idx = 7  # Fioletowy = 7
        self.band_mult_idx = 2  # Czerwony = 100 -> 4.7 kΩ
        self.band_tol_idx = 6  # Złoty = ±5%
        self.five_band = False
        self.band3_idx = 0  # trzecia cyfra (5 pasków)
        self.resistor_cursor = 0  # 0..3: band

    def data_status(self):
        return ("Offline: CIDR, konwerter baz i dekoder "
                "rezystorów liczone w aplikacji.", True)

    def get_hotkey_hints(self):
        if self.tool_idx == 0:
            return [
                ("D-Pad L/P", "Wybór oktetu"),
                ("D-Pad G/D", "Wartość +/-"),
                ("X", "Zmień narzędzie"),
                ("Y", "Reset do /24")
            ]
        elif self.tool_idx == 1:
            return [
                ("D-Pad G/D", f"Wartość +/- ({self.radix_step})"),
                ("D-Pad L/P", "Mnożnik kroku"),
                ("X", "Zmień narzędzie"),
                ("Y", "Wartość = 0")
            ]
        else:
            return [
                ("D-Pad L/P", "Wybór paska"),
                ("D-Pad G/D", "Zmień kolor"),
                ("X", "Zmień narzędzie"),
                ("A", "4 / 5 pasków"),
                ("Y", "Typowe 10k")
            ]

    def _calc_cidr(self) -> Dict:
        return cidr_info(self.ip_octets, self.prefix_len)

    def _render_cidr_tool(self, canvas):
        canvas.draw_card(
            32, 66, 960, 634, title="KALKULATOR CIDR IPv4",
            subtitle="[X] zmienia narzędzie", border_color=self.accent_color)
        cx, cy = 56, 118
        canvas.draw.text((cx, cy), "WPROWADŹ ADRES IP ORAZ PREFIX CIDR:",
                         fill=COLOR_TEXT_SECONDARY, font=get_font(12, bold=True))
        inp_y = cy + 28
        oct_x = cx
        for i in range(4):
            is_cur = (self.cidr_cursor == i)
            canvas.draw.rounded_rectangle(
                [(oct_x, inp_y), (oct_x + 76, inp_y + 48)], radius=6,
                fill=(36, 50, 72) if is_cur else (20, 26, 36),
                outline=COLOR_CYBER_CYAN if is_cur else COLOR_BORDER,
                width=2 if is_cur else 1)
            val = str(self.ip_octets[i])
            canvas.draw.text((oct_x + 38 - canvas.draw.textlength(
                val, font=get_font(18, bold=True)) / 2, inp_y + 10), val,
                fill=COLOR_TEXT_PRIMARY, font=get_font(18, bold=True))
            if i < 3:
                canvas.draw.text((oct_x + 84, inp_y + 14), ".",
                                 fill=COLOR_TEXT_MUTED, font=get_font(18, bold=True))
            oct_x += 98
        canvas.draw.text((oct_x, inp_y + 8), "/",
                         fill=COLOR_CYBER_CYAN, font=get_font(20, bold=True))
        oct_x += 24
        is_cur = (self.cidr_cursor == 4)
        canvas.draw.rounded_rectangle(
            [(oct_x, inp_y), (oct_x + 68, inp_y + 48)], radius=6,
            fill=(36, 50, 72) if is_cur else (20, 26, 36),
            outline=COLOR_CYBER_CYAN if is_cur else COLOR_BORDER,
            width=2 if is_cur else 1)
        pfx = str(self.prefix_len)
        canvas.draw.text((oct_x + 34 - canvas.draw.textlength(
            pfx, font=get_font(18, bold=True)) / 2, inp_y + 10), pfx,
            fill=COLOR_FLIPPER_AMBER, font=get_font(18, bold=True))
        canvas.draw.text((cx, inp_y + 58),
                         "D-Pad Lewo/Prawo wybiera pole, Góra/Dół zmienia wartość",
                         fill=COLOR_TEXT_MUTED, font=get_font(11))

        cidr = self._calc_cidr()
        res_y, card_h, card_w = inp_y + 86, 452, 445
        # Stacked label-over-value rows: side-by-side columns overlapped
        canvas.draw.rounded_rectangle([(cx, res_y), (cx + card_w, res_y + card_h)],
                                      radius=8, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((cx + 16, res_y + 12), "PARAMETRY SIECI I MASKI",
                         fill=COLOR_CYBER_CYAN, font=get_font(12, bold=True))
        canvas.draw.line([(cx + 16, res_y + 40), (cx + card_w - 16, res_y + 40)],
                         fill=COLOR_BORDER, width=1)
        left_items = [
            ("Maska podsieci (netmask)", cidr["netmask"]),
            ("Maska odwrotna (wildcard)", cidr["wildcard"]),
            ("Adres sieci (network)", cidr["network"]),
            ("Adres rozgłoszeniowy (broadcast)", cidr["broadcast"]),
            ("Zakres hostów", f"{cidr['first_host']}  –  {cidr['last_host']}"),
            ("Klasa / przeznaczenie", cidr["scope"]
             + ((" • " + cidr["note"]) if cidr["note"] else "")),
        ]
        row_y = res_y + 52
        for lbl, val in left_items:
            canvas.draw.text((cx + 16, row_y), lbl,
                             fill=COLOR_TEXT_SECONDARY, font=get_font(11))
            canvas.draw.text((cx + 16, row_y + 24),
                             canvas.fit_text(val, get_font(12, bold=True), card_w - 32),
                             fill=COLOR_TEXT_PRIMARY, font=get_font(12, bold=True))
            row_y += 64

        rcx = cx + card_w + 20
        canvas.draw.rounded_rectangle([(rcx, res_y), (rcx + card_w, res_y + card_h)],
                                      radius=8, fill=(18, 22, 30), outline=COLOR_BORDER)
        canvas.draw.text((rcx + 16, res_y + 12), "POJEMNOŚĆ I BITY",
                         fill=COLOR_CYBER_CYAN, font=get_font(12, bold=True))
        canvas.draw.line([(rcx + 16, res_y + 40), (rcx + card_w - 16, res_y + 40)],
                         fill=COLOR_BORDER, width=1)
        right_items = [
            ("Łączna liczba adresów IP",
             f"{cidr['total_hosts']:,} adresów".replace(",", " ")),
            ("Użyteczne hosty",
             f"{cidr['usable_hosts']:,} maszyn".replace(",", " ")),
            ("Długość prefiksu CIDR", f"/{self.prefix_len} bitów"),
            ("Bity części hosta", f"{32 - self.prefix_len} bitów"),
        ]
        row_y = res_y + 52
        for lbl, val in right_items:
            canvas.draw.text((rcx + 16, row_y), lbl,
                             fill=COLOR_TEXT_SECONDARY, font=get_font(11))
            canvas.draw.text((rcx + 16, row_y + 24),
                             canvas.fit_text(val, get_font(12, bold=True), card_w - 32),
                             fill=COLOR_PHOSPHOR_GREEN, font=get_font(12, bold=True))
            row_y += 58
        for lbl, bits, col in [("Maska (binarnie)", cidr["mask_bin"], COLOR_FLIPPER_AMBER),
                               ("Adres IP (binarnie)", cidr["ip_bin"], COLOR_CYBER_CYAN)]:
            fmt = f"{bits[:8]} {bits[8:16]} {bits[16:24]} {bits[24:]}"
            canvas.draw.text((rcx + 16, row_y), lbl,
                             fill=COLOR_TEXT_SECONDARY, font=get_font(11))
            canvas.draw.text((rcx + 16, row_y + 24),
                             canvas.fit_text(fmt, get_font(12, bold=True), card_w - 32),
                             fill=col, font=get_font(12, bold=True))
            row_y += 62

    def _render_radix_tool(self, canvas):
        canvas.draw_card(
            32, 66, 960, 634, title="KONWERTER BAZ (RADIX)",
            subtitle="Wartość: %d  |  Krok: %d" % (
                self.radix_value, self.radix_step),
            border_color=COLOR_CYBER_CYAN)
        cx, val = 56, self.radix_value
        bits = format(val, "032b")
        bin_grouped = " ".join(bits[i:i + 8]
                               for i in range(0, 32, 8))
        be = val.to_bytes(4, "big")
        ascii_txt = ("'%s' (kod %d)" % (chr(val), val)
                     if 32 <= val <= 126
                     else "poza zakresem ASCII 32-126")
        conversions = [
            ("DZIESIĘTNY (BASE 10)", "%d" % val, COLOR_CYBER_CYAN),
            ("SZESNASTKOWY (BASE 16)", "0x%08X" % val,
             COLOR_FLIPPER_AMBER),
            ("DWÓJKOWY 32-BIT (BASE 2)", bin_grouped,
             COLOR_PHOSPHOR_GREEN),
            ("ÓSEMKOWY (BASE 8)", "0o%o" % val, (180, 140, 255)),
            ("BAJTY BIG-ENDIAN", " ".join("%02X" % b for b in be)
             + "   little-endian: "
             + " ".join("%02X" % b for b in be[::-1]),
             COLOR_TEXT_PRIMARY),
            ("ZNAK ASCII", ascii_txt, COLOR_TEXT_PRIMARY),
            ("BASE64 (4 BAJTY BIG-ENDIAN)",
             base64.b64encode(be).decode(), COLOR_NEON_PINK),
            ("PRZESUNIĘCIA 32-BIT",
             "<<1 = %d   >>1 = %d   ~x = %d"
             % ((val << 1) & 0xFFFFFFFF, val >> 1,
                (~val) & 0xFFFFFFFF),
             COLOR_TEXT_SECONDARY),
        ]
        row_y = 124
        for title, value, col in conversions:
            canvas.draw.rounded_rectangle(
                [(cx, row_y), (cx + 912, row_y + 60)], radius=6,
                fill=(20, 26, 36), outline=COLOR_BORDER)
            canvas.draw.text((cx + 16, row_y + 6), title,
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(10, bold=True))
            canvas.draw.text(
                (cx + 16, row_y + 28),
                canvas.fit_text(value, get_font(15, bold=True), 880),
                fill=col, font=get_font(15, bold=True))
            row_y += 66

    def _resistor_bands(self):
        """[(name, rgb, label)] for current 4/5-band setup."""
        bands = []
        for idx in ([self.band1_idx, self.band2_idx,
                     self.band3_idx] if self.five_band
                    else [self.band1_idx, self.band2_idx]):
            n, rgb, d, _m = RESISTOR_COLORS[idx]
            bands.append((n, rgb, "cyfra %d" % d))
        n, rgb, m = MULTIPLIERS[self.band_mult_idx]
        bands.append((n, rgb, "mnożnik ×%s"
                      % ("%g" % m).replace(".", ",")))
        n, rgb, t = TOLERANCE_COLORS[self.band_tol_idx]
        bands.append((n, rgb, "tolerancja ±%s%%"
                      % ("%g" % t).replace(".", ",")))
        return bands

    def _render_resistor_tool(self, canvas):
        nb = 5 if self.five_band else 4
        canvas.draw_card(
            32, 66, 960, 634, title="DEKODER REZYSTORA",
            subtitle="%d paski: rezystancja i tolerancja "
                     "([A] przełącza 4/5)" % nb,
            border_color=COLOR_FLIPPER_AMBER)
        cx, cy = 512, 262
        bands = self._resistor_bands()
        digits = [RESISTOR_COLORS[i][2] for i in
                  ([self.band1_idx, self.band2_idx, self.band3_idx]
                   if self.five_band
                   else [self.band1_idx, self.band2_idx])]
        ohms, tol = resistor_value(digits, self.band_mult_idx,
                                   self.band_tol_idx)
        lo = ohms * (1 - tol / 100.0)
        hi = ohms * (1 + tol / 100.0)
        canvas.draw.line([(cx - 320, cy), (cx + 320, cy)],
                         fill=(180, 190, 200), width=6)
        r_w, r_h = 380, 100
        canvas.draw.rounded_rectangle(
            [(cx - r_w // 2, cy - r_h // 2),
             (cx + r_w // 2, cy + r_h // 2)],
            radius=20, fill=(210, 185, 140),
            outline=(140, 120, 90), width=2)
        xs = ([cx - 130, cx - 80, cx - 30, cx + 30, cx + 120]
              if self.five_band
              else [cx - 110, cx - 50, cx + 20, cx + 110])
        for i, ((n, rgb, _lbl), bx) in enumerate(zip(bands, xs)):
            canvas.draw.rectangle(
                [(bx - 12, cy - r_h // 2), (bx + 12, cy + r_h // 2)],
                fill=rgb)
            if self.resistor_cursor == i:
                canvas.draw.text((bx - 9, cy + r_h // 2 + 8), "▲",
                                 fill=COLOR_CYBER_CYAN,
                                 font=get_font(14, bold=True))
        canvas.draw.rounded_rectangle(
            [(cx - 260, cy + 92), (cx + 260, cy + 176)], radius=10,
            fill=(18, 24, 34), outline=COLOR_FLIPPER_AMBER, width=2)
        res_full = "%s  ±%s%%" % (format_ohms(ohms),
                                  ("%g" % tol).replace(".", ","))
        canvas.draw.text(
            (cx - canvas.draw.textlength(
                res_full, font=get_font(20, bold=True)) / 2, cy + 104),
            res_full, fill=COLOR_TEXT_PRIMARY,
            font=get_font(20, bold=True))
        rng = "zakres: %s … %s" % (format_ohms(lo),
                                    format_ohms(hi))
        canvas.draw.text(
            (cx - canvas.draw.textlength(rng, font=get_font(12)) / 2,
             cy + 142), rng, fill=COLOR_TEXT_SECONDARY,
            font=get_font(12))
        t_y = cy + 200
        for i, (n, _rgb, lbl) in enumerate(bands):
            x = 120 if i % 2 == 0 else 540
            y = t_y + (i // 2) * 32
            canvas.draw.text(
                (x, y),
                canvas.fit_text("Pasek %d: %s (%s)" % (i + 1, n, lbl),
                                get_font(12), 420),
                fill=COLOR_TEXT_SECONDARY, font=get_font(12))
        hint = "D-Pad L/P wybiera pasek, G/D zmienia kolor"
        canvas.draw.text(
            (cx - canvas.draw.textlength(hint, font=get_font(11)) / 2,
             t_y + 104), hint, fill=COLOR_TEXT_MUTED,
            font=get_font(11))

    def render(self, canvas):
        if self.tool_idx == 0:
            self._render_cidr_tool(canvas)
        elif self.tool_idx == 1:
            self._render_radix_tool(canvas)
        else:
            self._render_resistor_tool(canvas)

    def handle_input(self, event: str) -> bool:
        if event == "BTN_X":
            self.tool_idx = (self.tool_idx + 1) % len(self.tool_names)
            return True

        if self.tool_idx == 0:
            # CIDR Subnet Calculator
            if event == "LEFT":
                self.cidr_cursor = (self.cidr_cursor - 1) % 5
                return True
            elif event == "RIGHT":
                self.cidr_cursor = (self.cidr_cursor + 1) % 5
                return True
            elif event == "UP":
                if self.cidr_cursor < 4:
                    self.ip_octets[self.cidr_cursor] = (self.ip_octets[self.cidr_cursor] + 1) % 256
                else:
                    self.prefix_len = min(32, self.prefix_len + 1)
                return True
            elif event == "DOWN":
                if self.cidr_cursor < 4:
                    self.ip_octets[self.cidr_cursor] = (self.ip_octets[self.cidr_cursor] - 1) % 256
                else:
                    self.prefix_len = max(0, self.prefix_len - 1)
                return True
            elif event == "BTN_Y":
                self.ip_octets = [192, 168, 1, 1]
                self.prefix_len = 24
                return True

        elif self.tool_idx == 1:
            # Radix Converter
            if event == "UP":
                self.radix_value = min(0xFFFFFFFF, self.radix_value + self.radix_step)
                return True
            elif event == "DOWN":
                self.radix_value = max(0, self.radix_value - self.radix_step)
                return True
            elif event == "RIGHT":
                self.radix_step = min(1000000, self.radix_step * 10)
                return True
            elif event == "LEFT":
                self.radix_step = max(1, self.radix_step // 10)
                return True
            elif event == "BTN_Y":
                self.radix_value = 0
                return True

        elif self.tool_idx == 2:
            nb = 5 if self.five_band else 4
            if event == "BTN_A":
                self.five_band = not self.five_band
                self.resistor_cursor = min(self.resistor_cursor,
                                           nb)
                return True
            if event == "LEFT":
                self.resistor_cursor = \
                    (self.resistor_cursor - 1) % nb
                return True
            if event == "RIGHT":
                self.resistor_cursor = \
                    (self.resistor_cursor + 1) % nb
                return True
            if event in ("UP", "DOWN"):
                delta = 1 if event == "UP" else -1
                cur = self.resistor_cursor
                digit_slots = 3 if self.five_band else 2
                if cur < digit_slots:
                    attr = ["band1_idx", "band2_idx",
                            "band3_idx"][cur]
                    lo = 1 if cur == 0 else 0  # no black first
                    val = getattr(self, attr) + delta
                    if val > 9:
                        val = lo
                    elif val < lo:
                        val = 9
                    setattr(self, attr, val)
                elif cur == digit_slots:
                    self.band_mult_idx = (self.band_mult_idx
                                          + delta) \
                        % len(MULTIPLIERS)
                else:
                    self.band_tol_idx = (self.band_tol_idx
                                         + delta) \
                        % len(TOLERANCE_COLORS)
                return True
            if event == "BTN_Y":
                # Standard 10k, 4-band, gold tolerance
                self.five_band = False
                self.band1_idx = 1
                self.band2_idx = 0
                self.band_mult_idx = 3
                self.band_tol_idx = 6
                return True

        return False
