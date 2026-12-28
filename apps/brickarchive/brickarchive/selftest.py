# -*- coding: utf-8 -*-
"""BrickArchive selftest: render every screen to PNG and check
list scrolling (highlight always visible, down and back up)."""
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

    def shot(name):
        app.draw()
        path = os.path.join(out_dir, name + ".png")
        pygame.image.save(surface, path)
        shots.append(path)

    for name in ["home", "presets", "results", "details",
                 "files", "queue", "help", "osk"]:
        app.screen_name = name
        app.sel = 1
        if name == "osk":
            app.osk_buffer = "dragon"
        shot(name)

    # Scrolling: walk the whole results list down, then back
    # up; the highlighted row must be inside the window at
    # every step, including the very bottom and top.
    app.screen_name = "results"
    app._list_scroll.pop("results", None)
    app.sel = 0
    visible = 7
    for _ in range(len(app.results) - 1):
        app.handle_dpad(0, 1)
        start, sel = app._list_window("results",
                                      len(app.results),
                                      app.sel, visible)
        assert start <= sel < start + visible, (start, sel)
    assert app.sel == len(app.results) - 1
    shot("results-bottom")
    for _ in range(len(app.results) - 1):
        app.handle_dpad(0, -1)
        start, sel = app._list_window("results",
                                      len(app.results),
                                      app.sel, visible)
        assert start <= sel < start + visible, (start, sel)
    assert app.sel == 0
    assert app._list_scroll["results"] == 0
    shot("results-top")

    # Overshoot clamp: a stale selection past the end of a
    # fresh, shorter list must snap back into view at once.
    app.sel = 99
    app.draw()
    assert app.sel == len(app.results) - 1

    # Files list bottom + details data present.
    app.screen_name = "files"
    app.sel = len(app.filtered) - 1
    shot("files-bottom")
    assert "roms/gba" in app._result_desc(app.results[2]) or \
        "roms/mame" in app._result_desc(app.results[2])
    assert "Game Boy Advance (gba)" in \
        app._result_desc(app.results[1])
    assert "system ?" in app._result_desc(app.results[5])

    # Details round-trip keeps the highlighted result.
    app.screen_name = "results"
    app.sel = 3
    app.handle_button(7)          # Y = details
    assert app.screen_name == "details"
    assert app.detail_item is app.results[3]
    app.handle_button(4)          # B = back, same selection
    assert app.screen_name == "results" and app.sel == 3

    # Grid move, B never quits.
    app.screen_name = "home"; app.sel = 0
    app.handle_dpad(1, 0); assert app.sel == 1
    app.handle_dpad(0, 1); assert app.sel == 4
    app.handle_button(4); assert app.screen_name == "home"
    print("selftest shots:", ", ".join(shots))
    print("LOGIC-OK")
    return 0
