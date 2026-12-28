# -*- coding: utf-8 -*-
"""BrickRF — screen drawing (pygame), BrickSDR conventions:
header toolbar, measured footer that shrinks its font so help text
is never wrapped or cut off, nothing disappears on its own.

Trimui Brick / Knulli buttons (from BrickMesh): A=5 B=4 X=6 Y=7
L1=8 R1=9 Menu=12 Start=13 Select=14, D-pad = hat.
"""
import math
import time

import pygame

from . import icons

from .config import (ACCENT, BG, BORDER, GREEN, GRID, MUTED, ORANGE,
                     PANEL, PANEL_SEL, PEAK, RED, SPEC_BG, TEXT, TRACE)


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
        self.lg = _font("dejavusans", 28, bold=True)
        self.md = _font("dejavusans", 23)
        self.sm = _font("dejavusans", 19)
        self.mono = _font("dejavusansmono", 20)
        self.mono_sm = _font("dejavusansmono", 16)
        # footer sizes, largest first: draw_footer picks the largest
        # that fits the screen width, so help text is never cut off
        self.footer = [_font("dejavusansmono", size)
                       for size in (16, 15, 14, 13)]


def fit_text(fonts, text, max_width, color=None):
    """Largest font whose rendering fits max_width; if none fits,
    the smallest font plus an ellipsis. Returns (surface, font)."""
    for font in fonts:
        if font.size(text)[0] <= max_width:
            return font.render(text, True, MUTED if color is None else color), font
    font = fonts[-1]
    while text and font.size(text + "…")[0] > max_width:
        text = text[:-1].rstrip()
    return font.render(text + "…", True, MUTED if color is None else color), font


def draw_header(app, subtitle):
    s, f = app.screen, app.fonts
    s.fill(BG)
    pygame.draw.rect(s, PANEL, (0, 0, app.W, 64))
    pygame.draw.line(s, ACCENT, (0, 64), (app.W, 64), 2)
    t = f.title.render("BrickCC1101", True, TEXT)
    s.blit(t, (24, 13))
    status = app.status_text()
    col = ORANGE if app.client.is_simulator else GREEN
    d = f.sm.render(status, True, col)
    sub_x = 24 + t.get_width() + 18
    avail = app.W - d.get_width() - 24 - sub_x - 12
    sub = f.md.render(subtitle, True, MUTED)
    if sub.get_width() > avail:
        sub = f.sm.render(subtitle, True, MUTED)
    if sub.get_width() <= avail:
        s.blit(sub, (sub_x, 20))
    s.blit(d, (app.W - d.get_width() - 24, 14))
    pulse = 0.5 + 0.5 * math.sin(time.time() * 4)
    dot_col = tuple(int(c * (0.55 + 0.45 * pulse)) for c in col)
    pygame.draw.circle(s, dot_col,
                       (app.W - d.get_width() - 40, 26), 7)
    fw = getattr(app, "fw_text", "")
    if fw and "waiting" not in fw:
        short = fw.split("|")[1].strip() if "|" in fw else fw
        fsurf, _ = fit_text([f.mono_sm], short, 420)
        s.blit(fsurf, (app.W - fsurf.get_width() - 24, 42))


def draw_footer(app, text):
    """One measured line: the font shrinks so the text is never
    wrapped or cut off at the right edge (BrickSDR rule)."""
    s, f = app.screen, app.fonts
    pygame.draw.rect(s, PANEL, (0, app.H - 46, app.W, 46))
    pygame.draw.line(s, BORDER, (0, app.H - 46), (app.W, app.H - 46), 1)
    t, _font = fit_text(f.footer, text, app.W - 40)
    s.blit(t, (20, app.H - 33))
    return t.get_width()


def draw_menu(app, items, selected, top=110):
    """items: list of (label, description)."""
    s, f = app.screen, app.fonts
    y = top
    for i, (label, desc) in enumerate(items):
        if i == selected:
            pygame.draw.rect(s, PANEL_SEL, (40, y - 6, app.W - 80, 68),
                             border_radius=8)
        s.blit(f.lg.render(label, True, TEXT), (64, y))
        if desc:
            s.blit(f.sm.render(desc, True, MUTED), (64, y + 34))
        y += 72
    return y


def draw_lines(app, lines, top=110, mono=False, line_h=30):
    s, f = app.screen, app.fonts
    font = f.mono if mono else f.md
    y = top
    for line in lines:
        color = TEXT
        text = line
        if isinstance(line, tuple):
            text, color = line
        surf, _ = fit_text([font, f.sm, f.mono_sm], text, app.W - 80, color)
        s.blit(surf, (40, y))
        y += line_h
        if y > app.H - 70:
            break
    return y


def draw_bars(app, values, vmin, vmax, rect, peak_values=None,
              y_labels=("-50", "-75", "-100"), x_labels=None):
    """Vertical bar chart (RSSI scan / nRF24 channels)."""
    s, f = app.screen, app.fonts
    x0, y0, w, h = rect
    pygame.draw.rect(s, SPEC_BG, rect)
    pygame.draw.rect(s, BORDER, rect, 1)
    # horizontal grid + labels
    for frac, label in zip((1.0, 0.5, 0.0), y_labels):
        gy = y0 + h - int(frac * h)
        pygame.draw.line(s, GRID, (x0, gy), (x0 + w, gy), 1)
        s.blit(f.mono_sm.render(label, True, MUTED), (x0 + 6, gy - 18))
    if x_labels:
        for frac, label in x_labels:
            surf = f.mono_sm.render(label, True, MUTED)
            lx = x0 + int(frac * w) - surf.get_width() // 2
            lx = max(4, min(lx, app.W - surf.get_width() - 4))
            s.blit(surf, (lx, y0 + h + 6))
    if not values:
        surf = f.md.render("No data yet", True, MUTED)
        s.blit(surf, (x0 + (w - surf.get_width()) // 2, y0 + h // 2 - 14))
        return
    n = len(values)
    bw = max(1, w // n)
    span = float(vmax - vmin) or 1.0
    for i, v in enumerate(values):
        if v is None:
            continue
        frac = max(0.0, min(1.0, (v - vmin) / span))
        bh = int(frac * (h - 4))
        bx = x0 + i * bw
        if bh > 0:
            pygame.draw.rect(s, TRACE, (bx, y0 + h - bh, max(1, bw - 1), bh))
        if peak_values and peak_values[i] is not None:
            pf = max(0.0, min(1.0, (peak_values[i] - vmin) / span))
            py = y0 + h - int(pf * (h - 4))
            pygame.draw.line(s, PEAK, (bx, py), (bx + max(1, bw - 1), py), 2)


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
        icon_id = item[3] if len(item) > 3 else None
        tx = x + 16
        if icon_id:
            isz = min(72, tile_h - 44)
            icons.draw_icon(s, icon_id, x + 14, y + 14, isz, sel)
            tx = x + 14 + isz + 14
        if sel:  # animated highlight: breathing accent border
            pulse = 0.5 + 0.5 * math.sin(time.time() * 5)
            bc = tuple(int(c * (0.6 + 0.4 * pulse)) for c in ACCENT)
            pygame.draw.rect(s, bc, (x + 2, y + 2, tile_w - 4, tile_h - 4),
                             3, border_radius=12)
        # label, wrapped to at most two lines
        ly = y + 14
        for line in _wrap(label_font, label, x + tile_w - tx - 14, 2):
            s.blit(label_font.render(line, True, TEXT), (tx, ly))
            ly += 30
        dy = ly + 2 if icon_id else max(ly + 2, y + min(76, tile_h - 46))
        for line in _wrap(desc_font, desc, x + tile_w - tx - 14, 2):
            if dy + 20 > y + tile_h - 12:
                break
            s.blit(desc_font.render(line, True, desc_color),
                   (tx, dy))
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


def draw_rssi_bar(app, rssi, x, y, w, h=16):
    """Live RSSI bar: -110..-30 dBm, green->orange by strength."""
    pygame.draw.rect(app.screen, SPEC_BG, (x, y, w, h), border_radius=6)
    pygame.draw.rect(app.screen, BORDER, (x, y, w, h), 1, border_radius=6)
    if rssi is None:
        return
    frac = max(0.0, min(1.0, (rssi + 110) / 80.0))
    col = GREEN if rssi > -70 else ORANGE if rssi > -90 else ACCENT
    if frac > 0:
        pygame.draw.rect(app.screen, col,
                         (x + 2, y + 2, int((w - 4) * frac), h - 4),
                         border_radius=5)


def draw_waterfall(app, history, rect):
    """Analyzer waterfall: past sweeps as rows, newest at top.
    Colour = strength (dark blue -> cyan -> yellow -> red)."""
    s = app.screen
    x0, y0, w, h = rect
    pygame.draw.rect(s, SPEC_BG, rect)
    pygame.draw.rect(s, BORDER, rect, 1)
    if not history:
        surf = app.fonts.sm.render("waterfall: waiting for sweeps",
                                   True, MUTED)
        s.blit(surf, (x0 + 10, y0 + 8))
        return
    rows = history[-h // 3:] if h >= 3 else history[-1:]
    rh = max(2, h // max(1, len(rows)))
    for ri, sweep in enumerate(reversed(rows)):
        n = len(sweep)
        if not n:
            continue
        bw = max(1, w // n)
        yy = y0 + ri * rh
        for i, v in enumerate(sweep):
            if v is None:
                continue
            f = max(0.0, min(1.0, (v + 110) / 70.0))
            if f < 0.08:
                continue
            col = (int(255 * max(0, f - .55) * 2.2),
                   int(220 * f), int(255 * (1 - f)))
            pygame.draw.rect(s, col, (x0 + i * bw, yy,
                                      max(1, bw - 1), rh))
