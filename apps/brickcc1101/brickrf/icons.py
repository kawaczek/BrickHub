# -*- coding: utf-8 -*-
"""Vector tile icons for BrickCC1101 (BrickHub style): white glyph
on a coloured rounded square, drawn with pygame primitives and
cached per size. No image files, sharp at any size."""
import math

import pygame

# screen id -> (background colour, glyph name)
ICONS = {
    "read":     ((0, 120, 200), "radar"),
    "capture":  ((0, 140, 170), "wave"),
    "saved":    ((30, 150, 90), "folder"),
    "send":     ((220, 110, 30), "send"),
    "analyzer": ((120, 70, 200), "bars"),
    "sensors":  ((0, 160, 140), "thermo"),
    "manual":   ((200, 70, 120), "plus"),
    "tuner":    ((90, 110, 220), "tune"),
    "settings": ((90, 100, 115), "gear"),
    "help":     ((70, 130, 180), "help"),
    "signal":   ((0, 150, 110), "chip"),
}
_cache = {}


def _glyph(s, kind, cx, cy, r, col):
    w = max(3, r // 7)
    if kind == "radar":
        for f in (1.0, 0.62, 0.28):
            pygame.draw.circle(s, col, (cx, cy), int(r * f), w)
        pygame.draw.line(s, col, (cx, cy),
                         (cx + int(r * .8), cy - int(r * .6)), w + 1)
        pygame.draw.circle(s, col, (cx, cy), max(3, r // 8))
    elif kind == "wave":
        pts = [(cx - r + int(2 * r * i / 24),
                cy + int(r * .65 * math.sin(i / 24 * 4 * math.pi)))
               for i in range(25)]
        pygame.draw.lines(s, col, False, pts, w)
    elif kind == "folder":
        pygame.draw.rect(s, col, (cx - r, cy - r // 2, 2 * r, int(r * 1.25)),
                         border_radius=6)
        pygame.draw.rect(s, col, (cx - r, cy - int(r * .85),
                                   int(r * .95), r // 2), border_radius=5)
    elif kind == "send":
        pygame.draw.polygon(s, col, [(cx - r, cy + r // 2), (cx + r, cy - r),
                                     (cx - r // 4, cy + r), (cx - r // 4, cy)])
        pygame.draw.line(s, (255, 255, 255), (cx - r // 4, cy),
                         (cx + r, cy - r), w)
    elif kind == "bars":
        for i, f in enumerate((.35, .8, .55, 1.0)):
            x = cx - r + i * (r // 2)
            pygame.draw.rect(s, col, (x, cy + r - int(2 * r * f),
                                       max(4, r // 3), int(2 * r * f)))
    elif kind == "thermo":
        pygame.draw.rect(s, col, (cx - r // 5, cy - r, max(6, r // 2),
                                   int(r * 1.5)), border_radius=r // 4)
        pygame.draw.circle(s, col, (cx, cy + int(r * .65)), r // 2)
    elif kind == "plus":
        pygame.draw.rect(s, col, (cx - r // 5, cy - r, max(6, r * 2 // 5), 2 * r))
        pygame.draw.rect(s, col, (cx - r, cy - r // 5, 2 * r, max(6, r * 2 // 5)))
    elif kind == "tune":
        for i, f in enumerate((.3, .75, .5)):
            y = cy - int(r * .7) + i * int(r * .7)
            pygame.draw.line(s, col, (cx - r, y), (cx + r, y), w)
            pygame.draw.circle(s, col, (cx - r + int(2 * r * f), y), r // 4)
    elif kind == "gear":
        for a in range(0, 360, 45):
            x = cx + int(r * .82 * math.cos(math.radians(a)))
            y = cy + int(r * .82 * math.sin(math.radians(a)))
            pygame.draw.line(s, col, (cx, cy), (x, y), w + 3)
        pygame.draw.circle(s, col, (cx, cy), int(r * .62))
        pygame.draw.circle(s, (90, 100, 115), (cx, cy), int(r * .3))
    elif kind == "help":
        pygame.draw.circle(s, col, (cx, cy), r, w)
        pygame.draw.arc(s, col, (cx - r // 2, cy - int(r * .75), r, r),
                        -1.2, 2.4, w + 1)
        pygame.draw.circle(s, col, (cx, cy + int(r * .62)), max(3, r // 7))
    else:  # chip
        pygame.draw.rect(s, col, (cx - int(r * .65), cy - int(r * .65),
                                   int(r * 1.3), int(r * 1.3)), border_radius=6)
        for i in (-1, 0, 1):
            pygame.draw.line(s, col, (cx + i * r // 2, cy - r),
                             (cx + i * r // 2, cy - int(r * .65)), w)
            pygame.draw.line(s, col, (cx + i * r // 2, cy + int(r * .65)),
                             (cx + i * r // 2, cy + r), w)


def draw_icon(surface, icon_id, x, y, size, selected=False):
    key = (icon_id, size)
    surf = _cache.get(key)
    if surf is None:
        bg, glyph = ICONS.get(icon_id, ((80, 90, 110), "chip"))
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.rect(surf, bg, (0, 0, size, size), border_radius=size // 5)
        light = tuple(min(255, c + 45) for c in bg)
        pygame.draw.rect(surf, light, (0, 0, size, size // 2),
                         border_top_left_radius=size // 5,
                         border_top_right_radius=size // 5)
        _glyph(surf, glyph, size // 2, size // 2, int(size * .32),
               (255, 255, 255))
        _cache[key] = surf
    surface.blit(surf, (x, y))
    if selected:
        pygame.draw.rect(surface, (255, 255, 255), (x, y, size, size), 3,
                         border_radius=size // 5)
