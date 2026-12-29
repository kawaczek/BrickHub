# -*- coding: utf-8 -*-
"""BrickHub — screen drawing (pygame), BrickLED conventions:
header toolbar, measured footer that shrinks its font so help
text is never wrapped or cut off, nothing disappears on its own.
"""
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
            surf = self._font.render(text, antialias, color,
                                     background) \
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
        self.menu_label = _font("dejavusans", 24, bold=True)
        self.menu_desc = _font("dejavusans", 17)
        self.badge = _font("dejavusans", 17, bold=True)
        self.footer = [_font("dejavusansmono", size)
                       for size in (16, 15, 14, 13)]


def fit_text(font, text, max_width, color):
    if font.size(text)[0] <= max_width:
        return font.render(text, True, color)
    while text and font.size(text + "…")[0] > max_width:
        text = text[:-1].rstrip()
    return font.render(text + "…", True, color)


def draw_header(app, subtitle):
    from .icons import draw_icon
    s, f = app.screen, app.fonts
    s.fill(BG)
    pygame.draw.rect(s, PANEL, (0, 0, app.W, 64))
    pygame.draw.line(s, ACCENT, (0, 64), (app.W, 64), 2)
    draw_icon(s, "brickhub", 20, 10, 44)
    s.blit(f.title.render("BrickHub", True, TEXT), (78, 12))
    sub = f.md.render(subtitle, True, MUTED)
    s.blit(sub, (app.W - 24 - sub.get_width(), 20))


STATUS_BAND_TOP = -90   # pill band sits above the footer


def net_pill_rect(app):
    """(x, y, w, h, text, ok) of the connection pill, or
    None when there is nothing fresh to show. The pill lives
    in a reserved band at the bottom, directly above the
    footer hints - under the header it covered the tab bar
    (2026-12-29)."""
    from . import netstatus
    text, ok, fresh = netstatus.status()
    if not text or not fresh:
        return None
    surf = fit_text(app.fonts.badge, text, 700, TEXT)
    w = surf.get_width() + 52
    return (app.W - 16 - w, app.H + STATUS_BAND_TOP, w, 38,
            text, ok)


def draw_net_pill(app):
    """Connection indicator: connecting / downloaded / no
    connection, source host + fetch time (2026-12-24)."""
    rect = net_pill_rect(app)
    if rect is None:
        return
    x, y, w, _h, text, ok = rect
    s, f = app.screen, app.fonts
    surf = fit_text(f.badge, text, 700, TEXT)
    pygame.draw.rect(s, (18, 24, 34), (x, y, w, 38),
                     border_radius=19)
    pygame.draw.rect(s, ACCENT if ok else ORANGE, (x, y, w, 38),
                     width=2, border_radius=19)
    pygame.draw.circle(s, GREEN if ok else ORANGE, (x + 21, y + 19), 7)
    s.blit(surf, (x + 38, y + (38 - surf.get_height()) // 2))


def draw_footer(app, text):
    s, f = app.screen, app.fonts
    pygame.draw.rect(s, PANEL, (0, app.H - 44, app.W, 44))
    pygame.draw.line(s, BORDER, (0, app.H - 44), (app.W, app.H - 44))
    for font in f.footer:
        if font.size(text)[0] <= app.W - 48:
            break
    surf = fit_text(font, text, app.W - 48, MUTED)
    s.blit(surf, (24, app.H - 44 + (44 - surf.get_height()) // 2))


def badge(app, x, y, text, color):
    s, f = app.screen, app.fonts
    surf = f.badge.render(text, True, (10, 12, 16))
    w = surf.get_width() + 20
    pygame.draw.rect(s, color, (x - w, y, w, 30), border_radius=8)
    s.blit(surf, (x - w + 10, y + 4))
    return w


def draw_app_row(app, entry, x, y, w, selected):
    """One catalog row: name, plain description, status badge."""
    s, f = app.screen, app.fonts
    h = 92
    if selected:
        pygame.draw.rect(s, PANEL_SEL, (x, y, w, h), border_radius=10)
    else:
        pygame.draw.rect(s, PANEL, (x, y, w, h), border_radius=10)
        pygame.draw.rect(s, BORDER, (x, y, w, h), 1,
                         border_radius=10)
    name_color = TEXT
    desc_color = (210, 225, 245) if selected else MUTED
    s.blit(fit_text(f.menu_label, entry.get("name", "?"),
                    w - 300, name_color), (x + 20, y + 12))
    s.blit(fit_text(f.menu_desc, entry.get("description", ""),
                    w - 40, desc_color), (x + 20, y + 52))
    if entry.get("update_available"):
        badge(app, x + w - 16, y + 14,
              "update %s" % entry.get("version"), ORANGE)
    elif entry.get("installed"):
        version = entry.get("installed_version") or "installed"
        badge(app, x + w - 16, y + 14, str(version), GREEN)
    else:
        badge(app, x + w - 16, y + 14,
              "get %s" % entry.get("version"), ACCENT)
    return h


def draw_progress(app, title, done, total, note):
    s, f = app.screen, app.fonts
    draw_header(app, "working")
    s.blit(f.lg.render(title, True, TEXT), (48, 220))
    bar_x, bar_y, bar_w, bar_h = 48, 290, app.W - 96, 34
    pygame.draw.rect(s, PANEL, (bar_x, bar_y, bar_w, bar_h),
                     border_radius=8)
    pygame.draw.rect(s, BORDER, (bar_x, bar_y, bar_w, bar_h), 1,
                     border_radius=8)
    if total:
        filled = int(bar_w * min(1.0, done / float(total)))
        if filled:
            pygame.draw.rect(s, ACCENT,
                             (bar_x, bar_y, filled, bar_h),
                             border_radius=8)
        label = "%.1f / %.1f MB" % (done / 1048576.0,
                                    total / 1048576.0)
    else:
        label = "%.1f MB" % (done / 1048576.0)
    s.blit(f.md.render(label, True, MUTED), (48, 345))
    if note:
        s.blit(fit_text(f.sm, note, app.W - 96, MUTED), (48, 395))
    draw_footer(app, "Please wait - do not switch the Brick off")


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
    # selected None/-1: nothing highlighted (e.g. BrickHub tab
    # bar has focus); keep the scroll position as it was
    if items and selected is not None and selected >= 0:
        selected = max(0, min(selected, len(items) - 1))
        sel_row = selected // cols
    else:
        selected = -1
        sel_row = None
    # keep the scroll position between frames so moving up from
    # the last row does not jump the whole grid
    key = (cols, top, tile_h, left)
    scroll_key, scroll = getattr(app, "_tile_scroll", (None, 0))
    if scroll_key != key:
        scroll = 0
    if sel_row is not None and sel_row < scroll:
        scroll = sel_row
    elif sel_row is not None and sel_row >= scroll + visible_rows:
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
        # optional app icon (4th item element) on the left
        icon_id = item[3] if len(item) > 3 else None
        tx = x + 16
        if icon_id:
            from .icons import draw_icon
            icon_size = min(96, tile_h - 48)
            draw_icon(s, icon_id, x + 16,
                      y + (tile_h - icon_size) // 2 - 8,
                      icon_size, selected=sel)
            tx = x + 32 + icon_size
        text_w = x + tile_w - 16 - tx
        # label, wrapped to at most two lines
        ly = y + 14
        for line in _wrap(label_font, label, text_w, 2):
            s.blit(label_font.render(line, True, TEXT), (tx, ly))
            ly += 30
        dy = max(ly + 2, y + 76)
        for line in _wrap(desc_font, desc, text_w, 2):
            if dy + 20 > y + tile_h - 34:
                break
            s.blit(desc_font.render(line, True, desc_color),
                   (tx, dy))
            dy += 22
        if value:
            v = value_font.render(str(value), True,
                                  (140, 255, 170) if sel else GREEN)
            s.blit(v, (tx, y + tile_h - 36))
    if rows_total > visible_rows:
        track_h = visible_rows * (tile_h + gap) - gap
        thumb_h = max(36, track_h * visible_rows // rows_total)
        thumb_y = top + (track_h - thumb_h) * scroll // \
            max(1, rows_total - visible_rows)
        pygame.draw.rect(s, BORDER, (app.W - 20, top, 6, track_h),
                         border_radius=3)
        pygame.draw.rect(s, ACCENT, (app.W - 20, thumb_y, 6,
                                     thumb_h), border_radius=3)
