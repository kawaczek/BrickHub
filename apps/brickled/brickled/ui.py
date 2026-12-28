# -*- coding: utf-8 -*-
"""BrickLED — screen drawing (pygame), BrickSDR conventions:
header toolbar, measured footer that shrinks its font so help
text is never wrapped or cut off, nothing disappears on its own.

Trimui Brick / Knulli raw buttons: Vol-=0 Vol+=1 B=4 A=5
X=6 Y=7 L1=8 R1=9 L2=10 R2=11 Menu=12 Start=13 Select=14
L3=15 R3=16 (illuminated front fn keys), D-pad = ABS_X/Y axes.
Full map: PRZYCISKI-BRICK.md.
"""
import math
import time

import pygame

from .config import (ACCENT, BG, BORDER, GREEN, MUTED, ORANGE, PANEL,
                     PANEL_SEL, RED, TEXT)


class _CachedFont:
    def __init__(self, font):
        self._font = font
        self._cache = {}

    def render(self, text, antialias, color, background=None):
        key = (text, color, background)
        surf = self._cache.get(key)
        if surf is None:
            if len(self._cache) > 384:
                self._cache.clear()
            surf = self._font.render(text, antialias, color, background) \
                if background is not None else \
                self._font.render(text, antialias, color)
            self._cache[key] = surf
        return surf

    def size(self, text):
        return self._font.size(text)


def _font(name, size, bold=False):
    return _CachedFont(pygame.font.SysFont(name, size, bold=bold))


class Fonts:
    def __init__(self):
        self.title = _font("dejavusans", 34, bold=True)
        self.lg = _font("dejavusans", 25, bold=True)
        self.md = _font("dejavusans", 23)
        self.sm = _font("dejavusans", 18)
        self.mono_sm = _font("dejavusansmono", 16)
        # Menu rows: label + description must fit inside one row
        # (52 px on the main menu) without touching each other
        # or the highlight edge.
        self.menu_label = _font("dejavusans", 23, bold=True)
        self.menu_desc = _font("dejavusans", 17)
        self.menu_value = _font("dejavusans", 21)
        self.btn_name = _font("dejavusans", 16, bold=True)
        self.btn_code = _font("dejavusansmono", 13)
        self.footer = [_font("dejavusansmono", size)
                       for size in (16, 15, 14, 13)]


def fit_text(fonts, text, max_width, color=None):
    for font in fonts:
        if font.size(text)[0] <= max_width:
            return font.render(text, True,
                               MUTED if color is None else color), font
    font = fonts[-1]
    while text and font.size(text + "…")[0] > max_width:
        text = text[:-1].rstrip()
    return font.render(text + "…", True,
                       MUTED if color is None else color), font


def draw_header(app, subtitle):
    s, f = app.screen, app.fonts
    s.fill(BG)
    pygame.draw.rect(s, PANEL, (0, 0, app.W, 64))
    pygame.draw.line(s, ACCENT, (0, 64), (app.W, 64), 2)
    t = f.title.render("BrickLED", True, TEXT)
    s.blit(t, (24, 13))
    status, col = app.status_text()
    d = f.sm.render(status, True, col)
    sub_x = 24 + t.get_width() + 18
    avail = app.W - d.get_width() - 24 - sub_x - 12
    sub = f.md.render(subtitle, True, MUTED)
    if sub.get_width() > avail:
        sub = f.sm.render(subtitle, True, MUTED)
    if sub.get_width() <= avail:
        s.blit(sub, (sub_x, 20))
    s.blit(d, (app.W - d.get_width() - 24, 22))


def draw_footer(app, text):
    s, f = app.screen, app.fonts
    pygame.draw.rect(s, PANEL, (0, app.H - 46, app.W, 46))
    pygame.draw.line(s, BORDER, (0, app.H - 46), (app.W, app.H - 46), 1)
    t, _ = fit_text(f.footer, text, app.W - 40)
    s.blit(t, (20, app.H - 33))
    return t.get_width()


def _truncate(font, text, max_width):
    if font.size(text)[0] <= max_width:
        return text
    while text and font.size(text + "…")[0] > max_width:
        text = text[:-1].rstrip()
    return text + "…"


def draw_menu(app, items, selected, top=110, row_h=72):
    """items: (label, description, value_text_or_None[, swatches]).

    swatches is an optional tuple of RGB colors drawn as circles
    left of the label (color and palette lists). The highlight
    covers the whole row, label and description included, and
    text is measured so nothing overlaps the value column.
    """
    s, f = app.screen, app.fonts
    y = top
    for i, item in enumerate(items):
        label, desc = item[0], item[1]
        value = item[2] if len(item) > 2 else None
        swatches = item[3] if len(item) > 3 else None
        sel = i == selected
        if sel:
            pygame.draw.rect(s, PANEL_SEL, (40, y, app.W - 80,
                                            row_h - 6),
                             border_radius=8)
        text_x = 64
        if swatches:
            for j, rgb in enumerate(swatches):
                cx = 78 + j * 30
                cy = y + (row_h - 6) // 2
                pygame.draw.circle(s, rgb, (cx, cy), 13)
                pygame.draw.circle(s, BORDER, (cx, cy), 13, 2)
            text_x = 64 + 30 * len(swatches) + 18
        value_w = 0
        if value:
            v = f.menu_value.render(
                _truncate(f.menu_value, value, 360), True,
                TEXT if sel else ACCENT)
            value_w = v.get_width()
            s.blit(v, (app.W - 64 - value_w, y + 4))
        avail = app.W - 64 - value_w - 24 - text_x
        s.blit(f.menu_label.render(
            _truncate(f.menu_label, label, avail), True, TEXT),
            (text_x, y + 2))
        if desc:
            desc_col = (190, 212, 235) if sel else MUTED
            s.blit(f.menu_desc.render(
                _truncate(f.menu_desc, desc, avail), True, desc_col),
                (text_x, y + min(row_h - 27, 36)))
        y += row_h
    return y


def _scale(rgb, frac):
    return tuple(max(0, min(255, int(c * frac))) for c in rgb)


def draw_preview(app, top=560):
    """Live preview of the 14 LEDs: top bar 8, L1 L2 R2 R1,
    Select, Start — colors and brightness as set, effect animated."""
    s, f = app.screen, app.fonts
    st = app.settings
    bright = st["brightness"] / 100.0
    if app.fn_silence or st["mode"] == "null":
        bright = 0.0
    t = time.time()
    prim, sec = app.color_rgb(st["color.primary"]), \
        app.color_rgb(st["color.secondary"])

    def led_color(idx, base):
        mode = st["mode"]
        if mode == "shimmer":
            return _scale(base, bright * (0.55 + 0.45 * math.sin(t * 2)))
        if mode in ("rainbow", "single_rainbow"):
            hue = (t * 0.08 + (idx / 14.0 if mode == "rainbow" else 0)) % 1
            c = pygame.Color(0)
            c.hsva = (hue * 360, 100, 100, 100)
            return _scale((c.r, c.g, c.b), bright)
        if mode == "wave":
            frac = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 3 - idx * 0.7))
            return _scale(base, bright * frac)
        if mode == "knight_rider":
            pos = 3.5 + 3.5 * math.sin(t * 2.2)
            frac = max(0.08, 1 - abs(idx - pos) / 3.0)
            return _scale(base, bright * frac)
        if mode == "glitch":
            frac = 1.0 if (int(t * 9) + idx * 7) % 5 else 0.15
            return _scale(base, bright * frac)
        return _scale(base, bright)

    label = "Preview: top bar, triggers, Select/Start"
    if app.fn_silence:
        label = "FN silence is ON: LEDs stay off, settings are saved"
    col = ORANGE if app.fn_silence else MUTED
    s.blit(f.sm.render(label, True, col), (64, top))
    # top bar: 8 LEDs (primary)
    for i in range(8):
        x = 232 + i * 80
        pygame.draw.circle(s, led_color(i, prim), (x, top + 52), 20)
        pygame.draw.circle(s, BORDER, (x, top + 52), 20, 2)
    # triggers + select/start
    spots = [("L1", sec, 120), ("L2", sec, 220), ("Select", prim, 420),
             ("Start", sec, 580), ("R2", sec, 780), ("R1", sec, 880)]
    for j, (name, base, x) in enumerate(spots):
        pygame.draw.circle(s, led_color(8 + j, base), (x, top + 98), 16)
        pygame.draw.circle(s, BORDER, (x, top + 98), 16, 2)
        n = f.mono_sm.render(name, True, MUTED)
        s.blit(n, (x - n.get_width() // 2, top + 118))


def draw_buttons(app):
    """Buttons / Input test: schematic Brick, every physical
    button lights up live with its raw evdev code; right panel
    shows the last input and function assignments."""
    from . import input as brick_input
    s, f = app.screen, app.fonts
    pressed = set(app.reader.pressed) | set(app._buttons_down)
    dpad = app.reader.dpad if app.reader.available else app._hat_dir
    fn_on = app.fn_switch if app.fn_switch is not None \
        else (1 if app.fn_silence else 0)

    def btn_rect(idx, rect, label=None, radius=8):
        on = idx in pressed
        pygame.draw.rect(s, ACCENT if on else PANEL, rect,
                         border_radius=radius)
        pygame.draw.rect(s, TEXT if on else BORDER, rect, 2,
                         border_radius=radius)
        name = label or brick_input.BUTTON_NAMES[idx]
        code = brick_input.BUTTON_TO_EVDEV.get(idx, "")
        t = f.btn_name.render(name, True, (10, 14, 20) if on else TEXT)
        c = f.btn_code.render(str(code), True,
                              (10, 14, 20) if on else MUTED)
        total = t.get_height() + c.get_height() - 4
        ty = rect[1] + rect[3] // 2 - total // 2
        s.blit(t, (rect[0] + rect[2] // 2 - t.get_width() // 2, ty))
        s.blit(c, (rect[0] + rect[2] // 2 - c.get_width() // 2,
                   ty + t.get_height() - 4))

    def btn_circle(idx, center, r=30):
        on = idx in pressed
        pygame.draw.circle(s, ACCENT if on else PANEL, center, r)
        pygame.draw.circle(s, TEXT if on else BORDER, center, r, 2)
        name = brick_input.BUTTON_NAMES[idx]
        code = brick_input.BUTTON_TO_EVDEV.get(idx, "")
        t = f.btn_name.render(name, True, (10, 14, 20) if on else TEXT)
        c = f.btn_code.render(str(code), True,
                              (10, 14, 20) if on else MUTED)
        total = t.get_height() + c.get_height() - 4
        ty = center[1] - total // 2
        s.blit(t, (center[0] - t.get_width() // 2, ty))
        s.blit(c, (center[0] - c.get_width() // 2,
                   ty + t.get_height() - 4))

    # body first, shoulders on top so their codes stay visible
    pygame.draw.rect(s, (24, 27, 36), (110, 134, 504, 548),
                     border_radius=26)
    pygame.draw.rect(s, BORDER, (110, 134, 504, 548), 2,
                     border_radius=26)
    # physical layout: L1/R1 outside, L2/R2 in the middle
    btn_rect(8, (130, 86, 92, 40))    # L1
    btn_rect(10, (232, 86, 92, 40))   # L2
    btn_rect(11, (400, 86, 92, 40))   # R2
    btn_rect(9, (502, 86, 92, 40))    # R1
    # top LED bar (decorative, current colors)
    prim = app.color_rgb(app.settings["color.primary"])
    for i in range(8):
        pygame.draw.circle(s, prim, (196 + i * 47, 162), 9)
    # screen
    pygame.draw.rect(s, (8, 10, 14), (162, 186, 400, 250),
                     border_radius=10)
    pygame.draw.rect(s, BORDER, (162, 186, 400, 250), 2,
                     border_radius=10)
    scr = f.md.render("D-pad = ABS_X / ABS_Y axes", True, MUTED)
    s.blit(scr, (362 - scr.get_width() // 2, 282))
    scr2 = f.sm.render("not a hat - verified live", True, MUTED)
    s.blit(scr2, (362 - scr2.get_width() // 2, 316))
    # volume on the left edge, FN + power on the right edge
    btn_rect(0, (62, 300, 42, 64), "V-")
    btn_rect(1, (62, 216, 42, 64), "V+")
    fn_rect = (620, 216, 42, 96)
    pygame.draw.rect(s, ORANGE if fn_on else PANEL, fn_rect,
                     border_radius=8)
    pygame.draw.rect(s, TEXT if fn_on else BORDER, fn_rect, 2,
                     border_radius=8)
    t = f.sm.render("FN", True, (10, 14, 20) if fn_on else TEXT)
    s.blit(t, (641 - t.get_width() // 2, 226))
    knob_y = 282 if fn_on else 252
    pygame.draw.rect(s, (10, 14, 20) if fn_on else MUTED,
                     (628, knob_y, 26, 18), border_radius=4)
    btn_rect(17, (620, 330, 42, 64), "Pwr")
    # D-pad cross
    cx, cy, arm, half = 218, 540, 34, 58
    pygame.draw.rect(s, PANEL, (cx - arm, cy - half, arm * 2,
                                 half * 2), border_radius=8)
    pygame.draw.rect(s, PANEL, (cx - half, cy - arm, half * 2,
                                 arm * 2), border_radius=8)
    arrows = {(0, -1): [(cx, cy - half + 8), (cx - 16, cy - arm - 6),
                        (cx + 16, cy - arm - 6)],
              (0, 1): [(cx, cy + half - 8), (cx - 16, cy + arm + 6),
                       (cx + 16, cy + arm + 6)],
              (-1, 0): [(cx - half + 8, cy), (cx - arm - 6, cy - 16),
                        (cx - arm - 6, cy + 16)],
              (1, 0): [(cx + half - 8, cy), (cx + arm + 6, cy - 16),
                       (cx + arm + 6, cy + 16)]}
    for direction, pts in arrows.items():
        on = dpad == direction
        pygame.draw.polygon(s, ACCENT if on else MUTED, pts)
    dlabel = f.mono_sm.render("ABS_X/Y", True, MUTED)
    s.blit(dlabel, (cx - dlabel.get_width() // 2, cy + half + 8))
    # ABXY diamond: X top, Y left, A right, B bottom
    bx, by, off = 492, 540, 56
    btn_circle(6, (bx, by - off))
    btn_circle(7, (bx - off, by))
    btn_circle(5, (bx + off, by))
    btn_circle(4, (bx, by + off))
    # L3/R3 illuminated front fn keys + Select/Menu/Start
    btn_circle(15, (168, 652), 24)
    btn_circle(16, (556, 652), 24)
    btn_rect(14, (238, 632, 78, 40), "Select")
    btn_rect(12, (326, 632, 72, 40), "Menu")
    btn_rect(13, (408, 632, 72, 40), "Start")

    # right panel: last input + assignments
    px = 692
    s.blit(f.lg.render("Last input", True, TEXT), (px, 92))
    last = app.last_input
    y = 130
    while last:
        line = _truncate(f.md, last, app.W - px - 24)
        if line.endswith("…"):
            cut = len(line) - 1
            space = last.rfind(" ", 0, cut)
            if space > 8:
                line, last = last[:space], last[space + 1:]
            else:
                line, last = last[:cut], last[cut:]
        else:
            last = ""
        s.blit(f.md.render(line, True, ACCENT), (px, y))
        y += 30
    y = max(y + 8, 200)
    s.blit(f.lg.render("Assignments", True, TEXT), (px, y))
    y += 40
    fn_labels = dict(brick_input.FUNCTIONS)
    for i, idx in enumerate(brick_input.ASSIGNABLE):
        sel = app.assign_mode and i == app.assign_sel
        if sel:
            pygame.draw.rect(s, PANEL_SEL, (px - 8, y - 4, 300, 36),
                             border_radius=6)
        name = brick_input.BUTTON_NAMES[idx]
        label = fn_labels.get(app.assignments.get(idx, "none"), "")
        s.blit(f.md.render("%s" % name, True, TEXT), (px, y))
        s.blit(f.md.render(label, True,
                           (210, 228, 245) if sel else MUTED),
               (px + 64, y))
        y += 38
    y += 10
    hints = (["Left/Right changes the", "function, saved at once.",
              "Y resets defaults.", "B finishes."]
             if app.assign_mode else
             ["Every press lights up.", "X assigns functions to",
              "L1 R1 L2 R2 L3 R3 X Y.", "B goes back."])
    for hint in hints:
        s.blit(f.sm.render(hint, True, MUTED), (px, y))
        y += 26


def _wrap(font, text, max_width, max_lines=2):
    words, lines, cur = str(text).split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if font.size(trial)[0] <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
            if len(lines) == max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines[:max_lines]


def draw_tiles(app, items, selected, cols=3, top=88, tile_h=150,
               left=32, gap=16, bottom=None):
    """Common Brick tile menu (same in BrickHub/BrickLED/BrickRF/
    BrickSDR): grid of tiles, label + plain description + value.
    items: (label, description, value_text_or_None).

    The grid scrolls by whole rows: only rows that fit fully
    above the footer are drawn, and the selected tile is always
    one of them, title and description included. A scrollbar on
    the right edge shows where in the grid you are."""
    s, f = app.screen, app.fonts
    label_font = getattr(f, "menu_label", None) or f.lg
    desc_font = getattr(f, "menu_desc", None) or f.sm
    value_font = getattr(f, "menu_value", None) or f.md
    tile_w = (app.W - left * 2 - gap * (cols - 1)) // cols
    if bottom is None:
        bottom = app.H - 52          # footer starts at H - 44
    rows_total = (len(items) + cols - 1) // cols if items else 0
    visible_rows = max(1, (bottom - top + gap) // (tile_h + gap))
    selected = max(0, min(selected, len(items) - 1)) if items else 0
    sel_row = selected // cols if items else 0
    # keep the scroll position between frames so moving up from
    # the last row does not jump the whole grid
    key = (cols, top, tile_h, left)
    scroll_key, scroll = getattr(app, "_tile_scroll", (None, 0))
    if scroll_key != key:
        scroll = 0
    if sel_row < scroll:
        scroll = sel_row
    elif sel_row >= scroll + visible_rows:
        scroll = sel_row - visible_rows + 1
    scroll = max(0, min(scroll, max(0, rows_total - visible_rows)))
    app._tile_scroll = (key, scroll)
    for i, item in enumerate(items):
        row = i // cols
        if row < scroll or row >= scroll + visible_rows:
            continue
        label, desc = item[0], item[1]
        value = item[2] if len(item) > 2 else None
        x = left + (i % cols) * (tile_w + gap)
        y = top + (row - scroll) * (tile_h + gap)
        sel = i == selected
        pygame.draw.rect(s, PANEL_SEL if sel else PANEL,
                         (x, y, tile_w, tile_h), border_radius=12)
        if not sel:
            pygame.draw.rect(s, BORDER, (x, y, tile_w, tile_h), 1,
                             border_radius=12)
        desc_color = (210, 225, 245) if sel else MUTED
        # label, wrapped to at most two lines
        ly = y + 14
        for line in _wrap(label_font, label, tile_w - 32, 2):
            s.blit(label_font.render(line, True, TEXT), (x + 16, ly))
            ly += 30
        dy = max(ly + 2, y + 76)
        for line in _wrap(desc_font, desc, tile_w - 32, 2):
            if dy + 20 > y + tile_h - 34:
                break
            s.blit(desc_font.render(line, True, desc_color),
                   (x + 16, dy))
            dy += 22
        if value:
            v = value_font.render(str(value), True,
                                  (140, 255, 170) if sel else GREEN)
            s.blit(v, (x + 16, y + tile_h - 36))
    if rows_total > visible_rows:
        track_h = visible_rows * (tile_h + gap) - gap
        thumb_h = max(36, track_h * visible_rows // rows_total)
        thumb_y = top + (track_h - thumb_h) * scroll // \
            max(1, rows_total - visible_rows)
        pygame.draw.rect(s, BORDER, (app.W - 20, top, 6, track_h),
                         border_radius=3)
        pygame.draw.rect(s, ACCENT, (app.W - 20, thumb_y, 6,
                                     thumb_h), border_radius=3)
