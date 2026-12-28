# -*- coding: utf-8 -*-
"""BrickLED selftest: render every screen to PNG.

The Brick SDL has no dummy/offscreen driver, so render onto a
plain Surface instead of opening a display.
"""
import os

import pygame

from .config import H, W


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    pygame.init()
    pygame.font.init()
    surface = pygame.Surface((W, H))
    pygame.display.set_mode = lambda *a, **k: surface
    pygame.display.flip = lambda: None
    pygame.mouse.set_visible = lambda v: None
    from .app import App
    app = App()
    app.screen = surface
    shots = []
    for name in ["menu", "brightness", "effect", "primary",
                 "secondary", "palettes", "presets", "extras",
                 "buttons", "help"]:
        app.screen_name = name
        app.list_sel = 1 if app.list_items() else 0
        if name == "buttons":
            # simulated live presses for the render
            app.reader.pressed = {5, 8, 15}
            app.reader.dpad = (0, -1)
            app.last_input = "D-pad Up (ABS_Y -32767)"
            app.assign_mode = True
            app.assign_sel = 1
        app.draw()
        path = os.path.join(out_dir, name + ".png")
        pygame.image.save(surface, path)
        shots.append(path)
    print("selftest shots:", ", ".join(shots))
    return 0
