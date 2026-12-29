# -*- coding: utf-8 -*-
"""BrickTerm — screen drawing (pygame), BrickRF conventions:
header toolbar, measured footer that shrinks its font so help text
is never wrapped or cut off, tile menu, large fonts.

Trimui Brick / Knulli buttons: A=5 B=4 X=6 Y=7 L1=8 R1=9
Menu=12 Start=13 Select=14, D-pad via evdev (see input.py).
"""
import math
import time

import pygame

from .config import (ACCENT, BG, BORDER, GREEN, MUTED, ORANGE,
                     PANEL, PANEL_SEL, RED, TEXT)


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
        self.big = _font("dejavusans", 52, bold=True)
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
    t = f.title.render("BrickTerm", True, TEXT)
    s.blit(t, (24, 13))
    status = app.status_text()
    col = GREEN
    d = f.sm.render(status, True, col)
    sub_x = 24 + t.get_width() + 18
    avail = app.W - d.get_width() - 24 - sub_x - 12
    sub = f.md.render(subtitle, True, MUTED)
    if sub.get_width() > avail:
        sub = f.sm.render(subtitle, True, MUTED)
    if sub.get_width() <= avail:
        s.blit(sub, (sub_x, 20))
    s.blit(d, (app.W - d.get_width() - 24, 14))
    pygame.draw.circle(s, col, (app.W - d.get_width() - 40, 26), 7)
    src = getattr(app, "source_text", "")
    if src:
        fsurf, _ = fit_text([f.mono_sm], src, 640)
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


def draw_lines(app, lines, top=110, mono=False, line_h=34):
    s, f = app.screen, app.fonts
    font = f.mono if mono else f.md
    y = top
    for line in lines:
        color, text = TEXT, line
        if isinstance(line, tuple):
            text, color = line
        surf, _ = fit_text([font, f.sm, f.mono_sm], text, app.W - 80, color)
        s.blit(surf, (40, y))
        y += line_h
        if y > app.H - 70:
            break
    return y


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


def draw_tiles(app, items, selected, cols=2, top=96, tile_h=240,
               left=40, gap=24, bottom=None):
    """Common Brick tile menu: grid of tiles, icon + label + plain
    description + value. items: (label, description, value, icon)."""
    s, f = app.screen, app.fonts
    tile_w = (app.W - left * 2 - gap * (cols - 1)) // cols
    if bottom is None:
        bottom = app.H - 52
    rows_total = (len(items) + cols - 1) // cols if items else 0
    visible_rows = max(1, (bottom - top + gap) // (tile_h + gap))
    selected = max(0, min(selected, len(items) - 1)) if items else 0
    sel_row = selected // cols if items else 0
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
        icon_id = item[3] if len(item) > 3 else None
        x = left + (i % cols) * (tile_w + gap)
        y = top + (row - scroll) * (tile_h + gap)
        sel = i == selected
        pygame.draw.rect(s, PANEL_SEL if sel else PANEL,
                         (x, y, tile_w, tile_h), border_radius=12)
        if not sel:
            pygame.draw.rect(s, BORDER, (x, y, tile_w, tile_h), 1,
                             border_radius=12)
        desc_color = (210, 225, 245) if sel else MUTED
        tx = x + 20
        if sel:  # breathing accent border (static unless redrawn)
            pulse = 0.5 + 0.5 * math.sin(time.time() * 5)
            bc = tuple(int(c * (0.6 + 0.4 * pulse)) for c in ACCENT)
            pygame.draw.rect(s, bc, (x + 2, y + 2, tile_w - 4, tile_h - 4),
                             3, border_radius=12)
        ly = y + 24
        for line in _wrap(f.lg, label, x + tile_w - tx - 18, 2):
            s.blit(f.lg.render(line, True, TEXT), (tx, ly))
            ly += 34
        dy = ly + 6
        for line in _wrap(f.sm, desc, x + tile_w - tx - 18, 3):
            if dy + 22 > y + tile_h - 48:
                break
            s.blit(f.sm.render(line, True, desc_color), (tx, dy))
            dy += 24
        if value:
            v, _ = fit_text([f.md, f.sm], str(value), tile_w - 36,
                            (140, 255, 170) if sel else GREEN)
            s.blit(v, (x + 20, y + tile_h - 42))


def draw_rows(app, rows, selected, top=104, row_h=72):
    """Settings-style rows: (label, value, hint)."""
    s, f = app.screen, app.fonts
    y = top
    for i, (label, value, hint) in enumerate(rows):
        sel = i == selected
        if sel:
            pygame.draw.rect(s, PANEL_SEL, (40, y - 6, app.W - 80, row_h - 8),
                             border_radius=10)
        s.blit(f.lg.render(label, True, TEXT), (64, y))
        if hint:
            s.blit(f.sm.render(hint, True, (210, 225, 245) if sel else MUTED),
                   (64, y + 36))
        if value:
            v, _ = fit_text([f.lg, f.md, f.sm], str(value), 430,
                            (140, 255, 170) if sel else GREEN)
            s.blit(v, (app.W - 64 - v.get_width(), y + 4))
        y += row_h
    return y


def draw_compact_rows(app, rows, selected, top=150, row_h=46,
                      visible=10):
    """Dense one-line list (BLE/Wi-Fi/chat): rows are
    (left_text, right_text, color). The window follows the
    selection so the highlighted row is never hidden."""
    s, f = app.screen, app.fonts
    if not rows:
        return top
    selected = max(-1, min(selected, len(rows) - 1))
    start = max(0, min(max(0, selected) - visible // 2,
                       max(0, len(rows) - visible)))
    y = top
    for i in range(start, min(len(rows), start + visible)):
        left, right, color = rows[i]
        if i == selected:
            pygame.draw.rect(s, PANEL_SEL,
                             (40, y - 4, app.W - 80, row_h - 6),
                             border_radius=8)
        r_surf = f.mono.render(right, True, MUTED) if right else None
        r_w = r_surf.get_width() + 24 if r_surf else 0
        l_surf, _ = fit_text([f.md, f.sm], left,
                             app.W - 80 - 24 - r_w, color)
        s.blit(l_surf, (64, y + 4))
        if r_surf:
            s.blit(r_surf, (app.W - 64 - r_surf.get_width(), y + 6))
        y += row_h
    if len(rows) > visible:
        note = "%d-%d of %d" % (start + 1,
                                min(len(rows), start + visible),
                                len(rows))
        surf = f.mono_sm.render(note, True, MUTED)
        s.blit(surf, (app.W - 40 - surf.get_width(), top - 28))
    return y


def draw_status(app, text):
    """Reserved status band directly above footer hints.

    Packages content must end above H-86; this band is never
    shared with lists, descriptions, progress or keyboard.
    """
    s, f = app.screen, app.fonts
    top = app.H - 86
    pygame.draw.rect(s, PANEL, (0, top, app.W, 40))
    pygame.draw.line(s, BORDER, (0, top), (app.W, top), 1)
    color = RED if str(text).startswith("ERROR") else GREEN
    surf, _ = fit_text([f.md, f.sm, f.mono_sm], str(text),
                       app.W - 40, color)
    s.blit(surf, (20, top + 7))
    return top


def draw_keyboard(app, rows, sel_row, sel_col, top=250,
                  key_h=62, gap=8):
    """On-screen keyboard. rows: list of lists of key labels;
    the last row holds wide special keys (SPACE/DEL/Aa/OK/BACK)."""
    s, f = app.screen, app.fonts
    left = 40
    y = top
    for r, row in enumerate(rows):
        if r == len(rows) - 1:  # special keys share the width
            kw = (app.W - left * 2 - gap * (len(row) - 1)) // len(row)
            widths = [kw] * len(row)
        else:
            kw = (app.W - left * 2 - gap * (len(row) - 1)) // len(row)
            widths = [kw] * len(row)
        x = left
        for c, label in enumerate(row):
            sel = (r == sel_row and c == sel_col)
            pygame.draw.rect(s, PANEL_SEL if sel else PANEL,
                             (x, y, widths[c], key_h), border_radius=8)
            if not sel:
                pygame.draw.rect(s, BORDER, (x, y, widths[c], key_h), 1,
                                 border_radius=8)
            surf = f.md.render(label, True, TEXT)
            s.blit(surf, (x + (widths[c] - surf.get_width()) // 2,
                          y + (key_h - surf.get_height()) // 2))
            x += widths[c] + gap
        y += key_h + gap
    return y


def draw_progress(app, frac, note, top=None):
    """Progress bar + note. frac None = indeterminate pulse."""
    s, f = app.screen, app.fonts
    if top is None:
        top = app.H - 120
    x, w, h = 40, app.W - 80, 26
    pygame.draw.rect(s, PANEL, (x, top, w, h), border_radius=8)
    pygame.draw.rect(s, BORDER, (x, top, w, h), 1, border_radius=8)
    if frac is None:
        pulse = 0.5 + 0.5 * math.sin(time.time() * 4)
        bw = int(w * 0.3)
        bx = x + int((w - bw) * pulse)
        pygame.draw.rect(s, ACCENT, (bx, top + 3, bw, h - 6),
                         border_radius=6)
        label = note
    else:
        frac = max(0.0, min(1.0, frac))
        pygame.draw.rect(s, GREEN,
                         (x + 3, top + 3, int((w - 6) * frac), h - 6),
                         border_radius=6)
        label = "%s  %d%%" % (note, int(frac * 100))
    surf, _ = fit_text([f.md, f.sm], label, w, TEXT)
    s.blit(surf, (x, top + h + 6))
