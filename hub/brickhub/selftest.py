# -*- coding: utf-8 -*-
"""BrickHub selftest: render every screen to PNG.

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
    from . import netstatus, ui
    from .app import App
    app = App()
    app.screen = surface
    # fresh download status + a message, so every shot proves
    # the bottom status band overlaps nothing (2026-12-29)
    import time
    netstatus._set(phase="ok",
                   host="raw.githubusercontent.com",
                   bytes=40 * 1024, finished=time.time())
    app.say("Katalog odswiezony (GitHub): 36 aplikacji",
            seconds=600)
    real_draw = app.draw

    def draw_with_pill():
        real_draw()
        ui.draw_net_pill(app)
    app.draw = draw_with_pill
    shots = []
    # tabs: store (last tile selected, grid scrolls), favorites
    # with two marked apps, installed (empty state here)
    app.store.favorites = ["brickled", "brickarchive"]
    app.screen_name = "main"
    app.set_tab("store")
    app.sel = len(app.apps()) - 1
    app.draw()
    path = os.path.join(out_dir, "main-last.png")
    pygame.image.save(surface, path)
    shots.append(path)
    for tab in ["store", "favorites", "installed"]:
        app.screen_name = "main"
        app.set_tab(tab)
        app.sel = 0
        app.draw()
        path = os.path.join(out_dir, "tab-" + tab + ".png")
        pygame.image.save(surface, path)
        shots.append(path)
    app.set_tab("store")
    for name in ["main", "detail", "confirm", "help"]:
        app.screen_name = name
        app.sel = 1
        app.draw()
        path = os.path.join(out_dir, name + ".png")
        pygame.image.save(surface, path)
        shots.append(path)
    app.busy = ("Odswiezam katalog", 0, 0,
                "Pobieram katalog: LAN leszy")
    app.draw()
    path = os.path.join(out_dir, "progress.png")
    pygame.image.save(surface, path)
    shots.append(path)
    app.busy = None
    # tab bar focus (D-pad up from the top row): store and
    # favorites, active tab framed, no tile highlighted
    for tab in ["store", "favorites"]:
        app.screen_name = "main"
        app.set_tab(tab)
        app.sel = 0
        app.focus_tabs = True
        app.draw()
        path = os.path.join(out_dir, "tab-focus-" + tab + ".png")
        pygame.image.save(surface, path)
        shots.append(path)
    app.focus_tabs = False
    _logic_checks(app)
    print("selftest shots:", ", ".join(shots))
    return 0


def _logic_checks(app):
    """Tab focus / L3-R3 / X tap-vs-hold state machine."""
    from . import app as app_mod
    app.screen_name = "main"
    app.set_tab("store")
    app.sel = 0
    app.focus_tabs = False
    app.handle_dpad(0, -1)               # up from top row
    assert app.focus_tabs, "up from top row focuses tabs"
    app.handle_dpad(1, 0)                # right: next tab
    assert app.tab == "favorites" and app.focus_tabs
    app.handle_dpad(1, 0, repeat=True)   # hold: no spinning
    assert app.tab == "favorites"
    app.handle_dpad(-1, 0)               # left: back to store
    assert app.tab == "store"
    app.handle_dpad(0, 1)                # down: back to tiles
    assert not app.focus_tabs
    app.sel = 2                          # second row
    app.handle_dpad(0, -1)
    assert not app.focus_tabs and app.sel == 0
    app.handle_dpad(0, -1)
    assert app.focus_tabs
    app.handle_button(app_mod.A_BTN)     # A returns to tiles
    assert not app.focus_tabs
    app.handle_button(app_mod.R3)        # R3 next tab
    assert app.tab == "favorites"
    app.handle_button(app_mod.L3)        # L3 previous tab
    assert app.tab == "store"
    app.handle_button(app_mod.R1)        # L1/R1 kept as well
    assert app.tab == "favorites"
    app.handle_button(app_mod.L1)
    assert app.tab == "store"
    # X tap = install, X held = favorite (stubbed actions)
    calls = []
    app.install_current = lambda: calls.append("install")
    app.toggle_favorite_current = lambda: calls.append("fav")
    app.handle_button(app_mod.X_BTN, down=True)
    app.handle_button(app_mod.X_BTN, down=False)
    assert calls == ["install"], calls
    app.handle_button(app_mod.X_BTN, down=True)
    app._x_held_since -= app_mod.X_HOLD_SECONDS + 1
    # same threshold poll as run()
    import time
    if app._x_held_since is not None and not app._x_hold_done \
            and time.time() - app._x_held_since \
            >= app_mod.X_HOLD_SECONDS:
        app._x_hold_done = True
        app.toggle_favorite_current()
    app.handle_button(app_mod.X_BTN, down=False)
    assert calls == ["install", "fav"], calls
    app.focus_tabs = False
    app.sel = 0
    print("LOGIC-OK tabs focus, L3/R3, X tap/hold")
