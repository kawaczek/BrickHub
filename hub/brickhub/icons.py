# -*- coding: utf-8 -*-
"""BrickHub app icons: one vector glyph per app, drawn with
pygame primitives (no image files, crisp at any size).
White line glyph on a coloured rounded square; the colour
groups apps: hub/tools blue, radio violet, sky/weather teal,
transport orange, data green, fun pink."""
import math

import pygame

# id -> (background, glyph name)
ICONS = {
    "brickhub": ((0, 92, 168), "grid"),
    "brickled": ((168, 92, 0), "bulb"),
    "bricksdr": ((92, 44, 168), "wave"),
    "brickrf": ((120, 40, 150), "chipwave"),
    "brickcsi": ((90, 60, 180), "wifi"),
    "brickesp": ((140, 40, 170), "chipwifi"),
    "brickterm": ((30, 110, 90), "terminal"),
    "brickmesh": ((0, 120, 110), "nodes"),
    "brickarchive": ((110, 84, 40), "box"),
    "brickgps": ((190, 60, 40), "pin"),
    "brickclock": ((40, 90, 170), "clock"),
    "bricktransit": ((200, 110, 0), "bus"),
    "brickrain": ((40, 110, 180), "rain"),
    "brickair": ((30, 130, 190), "plane"),
    "brickmarine": ((0, 100, 160), "ship"),
    "brickblitz": ((180, 140, 0), "bolt"),
    "bricksky": ((44, 52, 140), "planet"),
    "brickspace": ((0, 130, 90), "aurora"),
    "brickcrypto": ((90, 90, 100), "lock"),
    "brickseismo": ((170, 60, 30), "pulse"),
    "bricksurvival": ((60, 130, 60), "tent"),
    "brickflipper": ((230, 110, 20), "dolphin"),
    "brickpwngotchi": ((150, 60, 140), "ghost"),
    "brickradio": ((190, 50, 90), "radio"),
    "bricknetscan": ((0, 140, 120), "scan"),
    "brickradar": ((30, 150, 80), "radar"),
    "brickwifi": ((20, 120, 200), "wifi"),
    "brickpinouts": ((100, 110, 40), "chip"),
    "brickcalc": ((70, 80, 170), "calc"),
    "brickqr": ((50, 50, 60), "qr"),
    "bricksandbox": ((190, 140, 60), "sand"),
    "brickhass": ((0, 150, 170), "house"),
    "brickuart": ((80, 70, 160), "terminal"),
    "brickcamera": ((90, 100, 120), "camera"),
    "brickdiag": ((170, 90, 20), "wrench"),
    "bricksystem": ((40, 140, 140), "gauge"),
}

W = (245, 248, 252)


class _G:
    """Glyph canvas: coordinates 0..100, scaled to the icon."""

    def __init__(self, s, x, y, size):
        self.s, self.x, self.y, self.k = s, x, y, size / 100.0
        self.lw = max(3, int(size * 0.07))

    def p(self, px, py):
        return (self.x + px * self.k, self.y + py * self.k)

    def line(self, a, b, color=W, w=None):
        pygame.draw.line(self.s, color, self.p(*a), self.p(*b),
                         w or self.lw)

    def lines(self, pts, color=W, closed=False, w=None):
        pygame.draw.lines(self.s, color, closed,
                          [self.p(*q) for q in pts], w or self.lw)

    def circle(self, c, r, color=W, w=0):
        pygame.draw.circle(self.s, color, self.p(*c),
                           max(2, int(r * self.k)), w)

    def rect(self, x, y, w, h, color=W, width=0, rad=6):
        pygame.draw.rect(self.s, color,
                         (self.x + x * self.k, self.y + y * self.k,
                          w * self.k, h * self.k), width,
                         border_radius=max(2, int(rad * self.k)))

    def poly(self, pts, color=W, w=0):
        pygame.draw.polygon(self.s, color,
                            [self.p(*q) for q in pts], w)

    def arc(self, c, r, a1, a2, color=W, w=None):
        rect = (self.x + (c[0] - r) * self.k,
                self.y + (c[1] - r) * self.k,
                2 * r * self.k, 2 * r * self.k)
        pygame.draw.arc(self.s, color, rect, a1, a2, w or self.lw)


def _glyph(g, name):
    if name == "grid":
        for dx in (22, 54):
            for dy in (22, 54):
                g.rect(dx, dy, 24, 24, rad=5)
    elif name == "bulb":
        g.circle((50, 42), 22, w=g.lw)
        g.line((42, 66), (58, 66)); g.line((44, 76), (56, 76))
        for a in range(0, 360, 60):
            r = math.radians(a)
            g.line((50 + 30 * math.cos(r), 42 + 30 * math.sin(r)),
                   (50 + 38 * math.cos(r), 42 + 38 * math.sin(r)))
    elif name == "wave":
        pts = [(12 + i * 4, 50 + 26 * math.sin(i / 3.2))
               for i in range(20)]
        g.lines(pts)
        g.line((12, 82), (88, 82), w=max(2, g.lw - 2))
    elif name == "chipwave":
        g.rect(34, 34, 32, 32, width=g.lw, rad=4)
        g.circle((50, 50), 6)
        for d in (-14, 0, 14):
            g.line((50 + d, 22), (50 + d, 34))
            g.line((50 + d, 66), (50 + d, 78))
        g.arc((50, 50), 40, 0.6, 1.6); g.arc((50, 50), 40, 3.7, 4.7)
    elif name == "chipwifi":
        # ESP32 chip below, Wi-Fi arcs above it
        for r in (13, 23, 33):
            g.arc((50, 40), r, 0.65, 2.49)
        g.circle((50, 40), 5)
        g.rect(33, 52, 34, 34, width=g.lw, rad=4)
        g.rect(43, 62, 14, 14)
        for d in (-11, 0, 11):
            g.line((50 + d, 86), (50 + d, 94))
            g.line((22, 69 + d), (33, 69 + d))
            g.line((67, 69 + d), (78, 69 + d))
    elif name == "nodes":
        pts = [(50, 22), (24, 62), (76, 62), (50, 82)]
        for a in pts:
            for b in pts:
                if a < b:
                    g.line(a, b, w=max(2, g.lw - 2))
        for q in pts:
            g.circle(q, 9)
    elif name == "box":
        g.rect(18, 30, 64, 48, width=g.lw, rad=4)
        g.line((18, 46), (82, 46)); g.line((40, 46), (40, 60))
        g.line((60, 46), (60, 60)); g.line((40, 60), (60, 60))
    elif name == "pin":
        g.poly([(50, 88), (28, 52), (72, 52)])
        g.circle((50, 40), 24)
        g.circle((50, 40), 10, color=(190, 60, 40))
    elif name == "clock":
        g.circle((50, 50), 34, w=g.lw)
        g.line((50, 50), (50, 30)); g.line((50, 50), (66, 58))
    elif name == "bus":
        g.rect(20, 18, 60, 52, width=g.lw, rad=8)
        g.line((20, 44), (80, 44))
        g.circle((34, 78), 8); g.circle((66, 78), 8)
        g.circle((34, 58), 4); g.circle((66, 58), 4)
    elif name == "rain":
        g.circle((38, 40), 18); g.circle((62, 40), 20)
        g.rect(20, 40, 62, 16)
        for dx in (30, 50, 70):
            g.line((dx, 66), (dx - 6, 84))
    elif name == "plane":
        g.poly([(88, 50), (34, 34), (46, 50), (34, 66)])
        g.poly([(46, 50), (22, 78), (34, 78), (52, 58)])
        g.poly([(46, 50), (22, 22), (34, 22), (52, 42)])
    elif name == "ship":
        g.poly([(16, 62), (84, 62), (72, 82), (28, 82)])
        g.line((50, 62), (50, 22)); g.poly([(50, 24), (50, 52), (72, 52)])
        g.poly([(46, 30), (46, 52), (30, 52)])
    elif name == "bolt":
        g.poly([(56, 10), (28, 56), (46, 56), (40, 90),
                (74, 42), (54, 42)])
    elif name == "planet":
        g.circle((50, 50), 22)
        g.arc((50, 50), 40, 3.4, 6.0); g.arc((50, 50), 40, 0.2, 2.8)
        g.circle((78, 24), 5)
    elif name == "aurora":
        for i, dy in enumerate((0, 16, 32)):
            pts = [(14 + j * 6, 34 + dy + 8 * math.sin(j / 3.0 + i * 0.7))
                   for j in range(13)]
            g.lines(pts, w=max(2, g.lw - 1))
        g.circle((24, 18), 3); g.circle((70, 14), 3)
        g.circle((86, 24), 3)
    elif name == "lock":
        g.rect(26, 44, 48, 40, rad=6)
        g.arc((50, 44), 18, 0, math.pi)
        g.circle((50, 62), 7, color=(90, 90, 100))
        g.line((50, 62), (50, 74), color=(90, 90, 100))
    elif name == "pulse":
        g.lines([(10, 56), (34, 56), (44, 28), (56, 80),
                 (66, 56), (90, 56)])
    elif name == "tent":
        g.poly([(50, 20), (88, 82), (12, 82)], w=g.lw)
        g.poly([(50, 48), (66, 82), (34, 82)])
    elif name == "dolphin":
        g.arc((48, 52), 34, 0.2, 3.4)
        g.poly([(78, 30), (92, 18), (88, 40)])
        g.poly([(40, 30), (52, 14), (56, 32)])
        g.circle((30, 44), 4)
        g.lines([(16, 84), (34, 76), (52, 84), (70, 76), (88, 84)],
                w=max(2, g.lw - 2))
    elif name == "ghost":
        g.arc((50, 48), 28, 0, math.pi)
        g.line((22, 48), (22, 80)); g.line((78, 48), (78, 80))
        g.lines([(22, 80), (36, 68), (50, 80), (64, 68), (78, 80)])
        g.circle((40, 46), 5); g.circle((60, 46), 5)
    elif name == "radio":
        g.rect(16, 38, 68, 44, width=g.lw, rad=6)
        g.line((24, 38), (78, 14))
        g.circle((36, 60), 11, w=g.lw)
        g.line((56, 52), (76, 52)); g.line((56, 66), (76, 66))
    elif name == "scan":
        g.circle((42, 42), 24, w=g.lw)
        g.line((60, 60), (84, 84))
        g.circle((42, 42), 5)
        g.arc((42, 42), 14, 0.4, 2.2)
    elif name == "radar":
        for r in (14, 26, 38):
            g.circle((50, 50), r, w=max(2, g.lw - 2))
        g.line((50, 50), (78, 24))
        g.circle((66, 62), 5); g.circle((34, 34), 5)
    elif name == "wifi":
        for r in (16, 28, 40):
            g.arc((50, 72), r, 0.65, 2.49)
        g.circle((50, 72), 6)
    elif name == "chip":
        g.rect(30, 30, 40, 40, width=g.lw, rad=4)
        g.rect(42, 42, 16, 16)
        for d in (-12, 0, 12):
            g.line((50 + d, 16), (50 + d, 30))
            g.line((50 + d, 70), (50 + d, 84))
            g.line((16, 50 + d), (30, 50 + d))
            g.line((70, 50 + d), (84, 50 + d))
    elif name == "calc":
        g.rect(28, 14, 44, 72, width=g.lw, rad=6)
        g.line((28, 38), (72, 38))
        for dx in (40, 50, 60):
            for dy in (50, 62, 74):
                g.circle((dx, dy), 3)
    elif name == "qr":
        for (x, y) in ((18, 18), (58, 18), (18, 58)):
            g.rect(x, y, 24, 24, width=g.lw, rad=3)
            g.rect(x + 7, y + 7, 10, 10)
        for (x, y) in ((58, 58), (72, 58), (58, 72), (72, 72),
                       (65, 65)):
            g.rect(x, y, 9, 9, rad=2)
    elif name == "sand":
        g.poly([(50, 22), (84, 82), (16, 82)])
        for (x, y) in ((42, 62), (56, 54), (50, 72), (64, 70),
                       (36, 74)):
            g.circle((x, y), 3, color=(190, 140, 60))
        g.circle((50, 14), 4)
    elif name == "house":
        g.poly([(50, 16), (86, 48), (74, 48), (74, 84),
                (26, 84), (26, 48), (14, 48)])
        g.rect(42, 60, 16, 24, color=(0, 150, 170), rad=3)
    elif name == "terminal":
        g.rect(14, 20, 72, 60, width=g.lw, rad=6)
        g.lines([(28, 38), (44, 50), (28, 62)])
        g.line((52, 64), (72, 64))
    elif name == "camera":
        g.rect(14, 32, 72, 48, width=g.lw, rad=8)
        g.rect(36, 20, 28, 12)
        g.circle((50, 56), 15, w=g.lw)
        g.circle((50, 56), 6)
    elif name == "wrench":
        g.arc((36, 34), 17, 0.8, 5.4)
        g.poly([(36, 34), (58, 14), (44, 44)])
        g.line((46, 46), (80, 80), w=g.lw + 4)
    elif name == "gauge":
        g.arc((50, 58), 36, 0, math.pi)
        g.line((50, 58), (72, 36))
        g.circle((50, 58), 7)
        g.line((18, 76), (82, 76))
    else:
        g.circle((50, 50), 26, w=g.lw)
        g.circle((50, 50), 8)


_ICON_CACHE = {}


def draw_icon(surface, app_id, x, y, size, selected=False):
    # render each icon once per size; redrawing vector glyphs
    # every frame was part of the 98% CPU loop (2026-12-27)
    key = (app_id, size, selected)
    cached = _ICON_CACHE.get(key)
    if cached is None:
        pad = 3 if selected else 0
        cached = pygame.Surface((size + 2 * pad, size + 2 * pad),
                                pygame.SRCALPHA)
        _draw_icon_uncached(cached, app_id, pad, pad, size,
                            selected)
        _ICON_CACHE[key] = cached
    pad = 3 if selected else 0
    surface.blit(cached, (x - pad, y - pad))


def _draw_icon_uncached(surface, app_id, x, y, size,
                        selected=False):
    bg, glyph = ICONS.get(app_id, ((70, 80, 100), "dot"))
    if selected:
        pygame.draw.rect(surface, W, (x - 3, y - 3, size + 6,
                                      size + 6),
                         border_radius=int(size * 0.24))
    pygame.draw.rect(surface, bg, (x, y, size, size),
                     border_radius=int(size * 0.2))
    # lighter top half, like a glossy tile
    top = tuple(min(255, c + 34) for c in bg)
    pygame.draw.rect(surface, top, (x, y, size, size // 2),
                     border_top_left_radius=int(size * 0.2),
                     border_top_right_radius=int(size * 0.2))
    _glyph(_G(surface, x, y, size), glyph)
