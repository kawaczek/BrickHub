# -*- coding: utf-8 -*-
"""Vector tile icons for BrickESP (BrickHub/BrickRF style): white
glyph on a coloured rounded square, drawn with pygame primitives
and cached per size. No image files, sharp at any size."""
import math

import pygame

# screen id -> (background colour, glyph name)
ICONS = {
    "scan":     ((0, 150, 170), "radar"),
    "led":      ((200, 150, 20), "bulb"),
    "temp":     ((200, 80, 50), "thermo"),
    "ota":      ((30, 160, 80), "download"),
    "chat":     ((120, 80, 200), "chat"),
    "help":     ((70, 130, 180), "help"),
    "wifi":     ((0, 150, 170), "wifi"),
    "lock":     ((150, 90, 200), "lock"),
    "settings": ((90, 100, 115), "gear"),
    "start":    ((30, 160, 80), "play"),
    "stop":     ((200, 60, 50), "stop"),
}
_cache = {}


def _glyph(s, kind, cx, cy, r, col):
    w = max(3, r // 7)
    if kind == "play":
        pygame.draw.polygon(s, col, [(cx - r // 2, cy - r),
                                     (cx + r, cy),
                                     (cx - r // 2, cy + r)])
    elif kind == "stop":
        pygame.draw.rect(s, col, (cx - r, cy - r, 2 * r, 2 * r),
                         border_radius=6)
    elif kind == "wave":
        pts = [(cx - r + int(2 * r * i / 24),
                cy + int(r * .65 * math.sin(i / 24 * 4 * math.pi)))
               for i in range(25)]
        pygame.draw.lines(s, col, False, pts, w)
    elif kind == "radar":
        for f in (1.0, 0.62, 0.3):
            pygame.draw.circle(s, col, (cx, cy), int(r * f), w)
        pygame.draw.line(s, col, (cx, cy),
                         (cx + int(r * .8), cy - int(r * .6)), w + 1)
        pygame.draw.circle(s, col, (cx - int(r * .45),
                                    cy + int(r * .4)), max(3, r // 6))
    elif kind == "bulb":
        pygame.draw.circle(s, col, (cx, cy - int(r * .25)),
                           int(r * .72), w + 1)
        for a in (-50, 0, 50):
            x1 = cx + int(r * .95 * math.sin(math.radians(a)))
            y1 = cy - int(r * .25) - int(r * .95 * math.cos(math.radians(a)))
            pygame.draw.line(s, col, (cx + int(x1 - cx) * 4 // 5,
                                      cy - int(r * .25)
                                      + int(y1 - cy + r * .25) * 4 // 5),
                             (x1, y1), w)
        pygame.draw.rect(s, col, (cx - r // 3, cy + int(r * .45),
                                  2 * r // 3, int(r * .45)),
                         border_radius=4)
    elif kind == "thermo":
        pygame.draw.rect(s, col, (cx - r // 4, cy - r, r // 2,
                                  int(r * 1.5)), border_radius=r // 4)
        pygame.draw.circle(s, col, (cx, cy + int(r * .62)),
                           int(r * .45))
        pygame.draw.circle(s, (200, 80, 50), (cx, cy + int(r * .62)),
                           int(r * .22))
    elif kind == "download":
        pygame.draw.line(s, col, (cx, cy - r), (cx, cy + int(r * .45)),
                         w + 2)
        pygame.draw.polygon(s, col, [(cx - int(r * .55), cy),
                                     (cx + int(r * .55), cy),
                                     (cx, cy + int(r * .8))])
        pygame.draw.line(s, col, (cx - r, cy + r), (cx + r, cy + r), w + 1)
    elif kind == "chat":
        pygame.draw.rect(s, col, (cx - r, cy - int(r * .8), 2 * r,
                                  int(r * 1.3)), border_radius=8)
        pygame.draw.polygon(s, col, [(cx - int(r * .5), cy + int(r * .45)),
                                     (cx - int(r * .1), cy + int(r * .45)),
                                     (cx - int(r * .5), cy + r)])
        for i in (-1, 0, 1):
            pygame.draw.circle(s, (120, 80, 200),
                               (cx + i * int(r * .5), cy - int(r * .15)),
                               max(3, r // 6))
    elif kind == "wifi":
        for f in (1.0, 0.66, 0.34):
            pygame.draw.arc(s, col,
                            (cx - int(r * f), cy - int(r * f),
                             int(2 * r * f), int(2 * r * f)),
                            math.radians(35), math.radians(145), w)
        pygame.draw.circle(s, col, (cx, cy + int(r * .55)),
                           max(3, r // 7))
    elif kind == "lock":
        pygame.draw.rect(s, col, (cx - r, cy - r // 5, 2 * r,
                                  int(r * 1.2)), border_radius=6)
        pygame.draw.arc(s, col, (cx - r // 2, cy - r, r, r),
                        0, math.pi, w + 1)
        pygame.draw.circle(s, (150, 90, 200), (cx, cy + r // 3),
                           max(3, r // 7))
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
    else:  # wifi fallback
        pygame.draw.circle(s, col, (cx, cy), r, w)


def draw_icon(surface, icon_id, x, y, size, selected=False):
    key = (icon_id, size)
    surf = _cache.get(key)
    if surf is None:
        bg, glyph = ICONS.get(icon_id, ((80, 90, 110), "wifi"))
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
