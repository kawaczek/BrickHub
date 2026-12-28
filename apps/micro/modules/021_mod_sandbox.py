# -*- coding: utf-8 -*-
"""BrickSandbox: falling-sand physics toy (offline simulation).

Audit batch 4 (2026-12-24): this one is honest by design - a
cellular-automaton toy, clearly labelled as a simulation, no
pretend measurements. Fixes: pause is actually reachable
(START; it was dead code before), FPS is measured instead of
starting at a made-up 60, the frame counter no longer doubles
as the scan-direction parity (it was reset every 0.5 s), the
brush/acid can no longer eat the container floor, particle
count excludes the stone walls, and rendering uses a palette
image instead of a per-pixel Python loop.
"""

import random
import time

from PIL import Image

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_TEXT_MUTED,
    COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY)
from core.canvas import get_font

GRID_W = 160
GRID_H = 140

E_AIR, E_SAND, E_WATER, E_FIRE, E_POWDER = 0, 1, 2, 3, 4
E_WOOD, E_ACID, E_LAVA, E_STONE, E_SPARK = 5, 6, 7, 8, 9

# id, name, badge, colour, plain-language description
ELEMENTS = [
    (E_SAND, "Piasek", "SYPIE SIĘ", (235, 195, 75),
     "Sypie się i tworzy stożki. Tonie w wodzie."),
    (E_WATER, "Woda", "CIECZ", (40, 140, 245),
     "Płynie, gasi ogień, lawę zamienia w kamień."),
    (E_FIRE, "Ogień", "PALI", (255, 75, 20),
     "Unosi się, podpala drewno, detonuje proch."),
    (E_POWDER, "Proch", "WYBUCHA", (150, 150, 160),
     "Sypki jak piasek. Ogień = eksplozja."),
    (E_WOOD, "Drewno", "STAŁE", (150, 95, 50),
     "Budulec na tamy i półki. Może spłonąć."),
    (E_ACID, "Kwas", "ŻRĄCY", (50, 255, 70),
     "Rozpuszcza piasek, drewno i kamień."),
    (E_LAVA, "Lawa", "GORĄCA", (255, 130, 0),
     "Płynie powoli i podpala. Z wodą twardnieje."),
    (E_STONE, "Kamień", "STAŁY", (110, 115, 125),
     "Ściana do budowy zbiorników."),
    (E_SPARK, "Iskra", "ZAPALNIK", (225, 245, 255),
     "Gaśnie od razu, ale detonuje proch."),
]
PALETTE = [(12, 16, 24)] + [e[3] for e in ELEMENTS]
# palette order must match element ids 0..9
PALETTE = [(12, 16, 24), (235, 195, 75), (40, 140, 245),
           (255, 75, 20), (150, 150, 160), (150, 95, 50),
           (50, 255, 70), (255, 130, 0), (110, 115, 125),
           (225, 245, 255)]


class SandboxModule(BaseModule):
    name = "Powder & Physics Sandbox"
    short_name = "Sandbox"
    icon = "💥"
    accent_color = (255, 170, 0)

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.cursor_x = GRID_W // 2
        self.cursor_y = GRID_H // 3
        self.brush_sizes = [1, 2, 4, 7]
        self.brush_idx = 1
        self.elem_idx = 0  # sand
        self.is_pouring = False
        self.is_erasing = False
        self.is_paused = False
        self.active_particles = 0
        self.sim_fps = None  # measured, never invented
        self._fps_frames = 0
        self._fps_since = time.time()
        self._tick = 0
        self._scene()

    # ------------------------------------------------------ scene
    def _scene(self):
        self.grid = bytearray(GRID_W * GRID_H)
        self.fire_life = bytearray(GRID_W * GRID_H)
        g = self.grid
        for x in range(GRID_W):
            g[(GRID_H - 1) * GRID_W + x] = E_STONE
            g[(GRID_H - 2) * GRID_W + x] = E_STONE
            g[x] = E_STONE
        for y in range(GRID_H):
            g[y * GRID_W] = E_STONE
            g[y * GRID_W + GRID_W - 1] = E_STONE
        for x in range(25, 75):
            g[60 * GRID_W + x] = E_WOOD
        for x in range(85, 135):
            g[85 * GRID_W + x] = E_WOOD
        for x in range(20, 70):  # stone basin so the pool stays put
            g[116 * GRID_W + x] = E_STONE
        for y in range(95, 117):
            g[y * GRID_W + 20] = E_STONE
            g[y * GRID_W + 69] = E_STONE
        for y in range(95, 116):
            for x in range(25, 65):
                g[y * GRID_W + x] = E_WATER
        for y in range(122, 138):
            for x in range(95, 130):
                g[y * GRID_W + x] = E_POWDER

    def on_deactivate(self):
        self.is_active = False
        self.is_pouring = self.is_erasing = False

    def data_status(self):
        return ("Symulacja fizyki liczona w aplikacji, offline. "
                "To zabawa, nie pomiar.", True)

    def get_hotkey_hints(self):
        return [("D-Pad", "Kursor"), ("A", "Syp / stop"),
                ("L1/R1", "Materiał"), ("X/Y", "Pędzel / scena")]

    # ------------------------------------------------------ brush
    def _brush(self, elem):
        r = self.brush_sizes[self.brush_idx]
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy > r * r:
                    continue
                gx, gy = self.cursor_x + dx, self.cursor_y + dy
                # never touch the container border/floor
                if 1 <= gx < GRID_W - 1 and 1 <= gy < GRID_H - 2:
                    idx = gy * GRID_W + gx
                    self.grid[idx] = elem
                    if elem == E_FIRE:
                        self.fire_life[idx] = random.randint(15, 30)

    # ------------------------------------------------------ sim
    def update(self, dt):
        now = time.time()
        self._fps_frames += 1
        if now - self._fps_since >= 0.5:
            self.sim_fps = self._fps_frames / (now - self._fps_since)
            self._fps_frames = 0
            self._fps_since = now
        if self.is_pouring:
            self._brush(ELEMENTS[self.elem_idx][0])
        elif self.is_erasing:
            self._brush(E_AIR)
        if self.is_paused:
            return
        self._tick += 1
        g, life = self.grid, self.fire_life
        xs = list(range(1, GRID_W - 1))
        if self._tick % 2:
            xs.reverse()
        count = 0
        for y in range(GRID_H - 3, 0, -1):
            row, below, above = y * GRID_W, (y + 1) * GRID_W, \
                (y - 1) * GRID_W
            for x in xs:
                idx = row + x
                cell = g[idx]
                if cell == E_AIR:
                    continue
                if cell != E_STONE:
                    count += 1
                b = below + x
                if cell == E_SAND:
                    if g[b] in (E_AIR, E_WATER):
                        g[idx] = g[b]
                        g[b] = E_SAND
                    else:
                        d = random.choice((-1, 1))
                        for s in (b + d, b - d):
                            if g[s] in (E_AIR, E_WATER):
                                g[idx] = g[s]
                                g[s] = E_SAND
                                break
                elif cell == E_POWDER:
                    if g[b] == E_AIR:
                        g[b], g[idx] = E_POWDER, E_AIR
                    else:
                        s = b + random.choice((-1, 1))
                        if g[s] == E_AIR:
                            g[s], g[idx] = E_POWDER, E_AIR
                elif cell == E_WATER:
                    if g[b] == E_AIR:
                        g[b], g[idx] = E_WATER, E_AIR
                    elif g[b] == E_FIRE:
                        g[b] = g[idx] = E_AIR
                    elif g[b] == E_LAVA:
                        g[b], g[idx] = E_STONE, E_AIR
                    else:
                        d = random.choice((-1, 1))
                        for s in (row + x + d, row + x - d):
                            if g[s] == E_AIR:
                                g[s], g[idx] = E_WATER, E_AIR
                                break
                            if g[s] == E_FIRE:
                                g[s] = g[idx] = E_AIR
                                break
                elif cell == E_FIRE:
                    if life[idx]:
                        life[idx] -= 1
                    else:
                        g[idx] = E_AIR
                        continue
                    dead = False
                    for nx, ny in ((x + 1, y), (x - 1, y),
                                   (x, y + 1), (x, y - 1)):
                        n = ny * GRID_W + nx
                        v = g[n]
                        if v == E_POWDER:
                            for ex in range(max(1, nx - 3),
                                            min(GRID_W - 1, nx + 4)):
                                for ey in range(max(1, ny - 3),
                                                min(GRID_H - 2, ny + 4)):
                                    e = ey * GRID_W + ex
                                    if g[e] in (E_POWDER, E_WOOD, E_AIR):
                                        g[e] = E_FIRE
                                        life[e] = random.randint(20, 45)
                        elif v == E_WOOD and random.random() < 0.15:
                            g[n] = E_FIRE
                            life[n] = random.randint(25, 50)
                        elif v == E_WATER:
                            g[idx] = E_AIR
                            dead = True
                            break
                    if not dead:
                        up = above + x + random.choice((-1, 0, 1))
                        if g[up] == E_AIR and random.random() < 0.5:
                            g[up], life[up] = E_FIRE, life[idx]
                            g[idx] = E_AIR
                elif cell == E_ACID:
                    # floor rows (GRID_H-2/-1) are indestructible
                    if g[b] == E_AIR:
                        g[b], g[idx] = E_ACID, E_AIR
                    elif y + 1 < GRID_H - 2 and g[b] in (
                            E_SAND, E_WOOD, E_STONE, E_POWDER):
                        g[b] = g[idx] = E_AIR
                    else:
                        s = row + x + random.choice((-1, 1))
                        if g[s] == E_AIR:
                            g[s], g[idx] = E_ACID, E_AIR
                        elif g[s] in (E_SAND, E_WOOD, E_STONE):
                            g[s] = g[idx] = E_AIR
                elif cell == E_LAVA:
                    if g[b] == E_AIR:
                        g[b], g[idx] = E_LAVA, E_AIR
                    elif g[b] == E_WATER:
                        g[b], g[idx] = E_STONE, E_AIR
                    elif random.random() < 0.4:
                        s = row + x + random.choice((-1, 1))
                        if g[s] == E_AIR:
                            g[s], g[idx] = E_LAVA, E_AIR
                        elif g[s] == E_WATER:
                            g[s], g[idx] = E_STONE, E_AIR
                elif cell == E_SPARK:
                    for nx, ny in ((x + 1, y), (x - 1, y),
                                   (x, y + 1), (x, y - 1)):
                        n = ny * GRID_W + nx
                        if g[n] == E_POWDER:
                            g[n] = E_FIRE
                            life[n] = random.randint(30, 60)
                    g[idx] = E_AIR
        self.active_particles = count

    # ------------------------------------------------------ draw
    def render(self, canvas):
        elem = ELEMENTS[self.elem_idx]
        brush = self.brush_sizes[self.brush_idx] * 2 + 1
        fps = ("pauza" if self.is_paused else
               "— FPS" if self.sim_fps is None
               else "%.0f FPS" % self.sim_fps)
        canvas.draw_card(
            25, 66, 974, 638,
            title="SANDBOX: " + elem[1].upper(),
            subtitle="cząstki: %d | pędzel: %d | %s"
                     % (self.active_particles, brush, fps),
            border_color=self.accent_color)
        vx, vy, vw, vh = 40, 116, 640, 560
        img = Image.frombytes("L", (GRID_W, GRID_H), bytes(self.grid))
        pal = list(PALETTE)
        flick = random.randint(-25, 25)  # fire shimmer, visual only
        pal[E_FIRE] = (255, max(30, 75 + flick), 20)
        flat = []
        for rgb in pal:
            flat += list(rgb)
        flat += [0] * (768 - len(flat))
        img.putpalette(flat)
        canvas.image.paste(
            img.convert("RGB").resize((vw - 4, vh - 4), Image.NEAREST),
            (vx + 2, vy + 2))
        canvas.draw.rounded_rectangle(
            [(vx, vy), (vx + vw, vy + vh)], radius=8,
            outline=COLOR_BORDER, width=2)
        sx, sy = (vw - 4) / GRID_W, (vh - 4) / GRID_H
        cpx = int(vx + 2 + self.cursor_x * sx)
        cpy = int(vy + 2 + self.cursor_y * sy)
        rp = max(4, int(self.brush_sizes[self.brush_idx] * sx))
        col = (255, 80, 80) if self.is_erasing else elem[3]
        canvas.draw.ellipse([(cpx - rp, cpy - rp), (cpx + rp, cpy + rp)],
                            outline=col, width=2)
        canvas.draw.line([(cpx - rp - 5, cpy), (cpx + rp + 5, cpy)],
                         fill=col, width=1)
        canvas.draw.line([(cpx, cpy - rp - 5), (cpx, cpy + rp + 5)],
                         fill=col, width=1)
        if self.is_paused:
            badge, bg = "PAUZA [START: dalej]", (90, 60, 20)
        elif self.is_pouring:
            badge, bg = "SYPANIE WŁĄCZONE [A: stop]", (20, 110, 50)
        elif self.is_erasing:
            badge, bg = "GUMKA WŁĄCZONA [B: stop]", (120, 30, 30)
        else:
            badge, bg = "A: syp  B: gumka  START: pauza", (36, 46, 64)
        canvas.draw_badge(vx + 14, vy + 12, badge, bg_color=bg,
                          text_color=COLOR_TEXT_PRIMARY)
        # right palette
        rx, ry, rw, rh = 700, 116, 284, 560
        canvas.draw.rounded_rectangle(
            [(rx, ry), (rx + rw, ry + rh)], radius=8,
            fill=(16, 20, 28), outline=COLOR_BORDER, width=1)
        canvas.draw.text((rx + 14, ry + 10), "MATERIAŁY (L1/R1)",
                         fill=COLOR_CYBER_CYAN,
                         font=get_font(12, bold=True))
        item_y = ry + 42
        for i, e in enumerate(ELEMENTS):
            sel = i == self.elem_idx
            canvas.draw.rounded_rectangle(
                [(rx + 10, item_y), (rx + rw - 10, item_y + 40)],
                radius=5, fill=(26, 36, 48) if sel else (20, 24, 32),
                outline=e[3] if sel else (34, 42, 54),
                width=2 if sel else 1)
            canvas.draw.rectangle(
                [(rx + 18, item_y + 10), (rx + 38, item_y + 30)],
                fill=e[3])
            bf = get_font(10, bold=True)
            bw = canvas.draw.textlength(e[2], font=bf)
            canvas.draw.text((rx + rw - 18 - bw, item_y + 12), e[2],
                             fill=COLOR_TEXT_MUTED, font=bf)
            fnt = get_font(12, bold=sel)
            canvas.draw.text(
                (rx + 46, item_y + 10),
                canvas.fit_text(e[1], fnt, rw - 74 - bw),
                fill=COLOR_TEXT_PRIMARY if sel else COLOR_TEXT_SECONDARY,
                font=fnt)
            item_y += 42
        info_y = item_y + 6
        canvas.draw.line([(rx + 12, info_y), (rx + rw - 12, info_y)],
                         fill=COLOR_BORDER, width=1)
        canvas.draw.text((rx + 14, info_y + 8), elem[1].upper(),
                         fill=elem[3], font=get_font(12, bold=True))
        bottom = canvas.text_box(rx + 14, info_y + 34, elem[4],
                                 get_font(11), COLOR_TEXT_SECONDARY,
                                 rw - 28, line_h=23, max_lines=2)
        canvas.text_box(
            rx + 14, bottom + 4,
            "X: pędzel (%d)  Y: nowa scena  L2/R2: pędzel" % brush,
            get_font(11), COLOR_TEXT_MUTED, rw - 28,
            line_h=23, max_lines=2)

    # ------------------------------------------------------ input
    def handle_input(self, event):
        step = 3
        if event == "UP":
            self.cursor_y = max(2, self.cursor_y - step)
        elif event == "DOWN":
            self.cursor_y = min(GRID_H - 4, self.cursor_y + step)
        elif event == "LEFT":
            self.cursor_x = max(2, self.cursor_x - step)
        elif event == "RIGHT":
            self.cursor_x = min(GRID_W - 3, self.cursor_x + step)
        elif event == "BTN_A":
            self.is_pouring = not self.is_pouring
            self.is_erasing = False
        elif event == "BTN_B":
            self.is_erasing = not self.is_erasing
            self.is_pouring = False
        elif event == "BTN_L1":
            self.elem_idx = (self.elem_idx - 1) % len(ELEMENTS)
        elif event == "BTN_R1":
            self.elem_idx = (self.elem_idx + 1) % len(ELEMENTS)
        elif event in ("BTN_X", "BTN_R2"):
            self.brush_idx = (self.brush_idx + 1) % len(self.brush_sizes)
        elif event == "BTN_L2":
            self.brush_idx = (self.brush_idx - 1) % len(self.brush_sizes)
        elif event == "BTN_Y":
            self._scene()
        elif event == "START":
            self.is_paused = not self.is_paused
        else:
            return False
        return True
