# -*- coding: utf-8 -*-
"""BrickTerm selftest: renders every screen to PNG, checks the
safe-command allowlist. BRICKTERM_SELFTEST=1 python3 brickterm.py"""
import os

import pygame

from . import runner
from .app import App
from .config import APP_DIR, H, W


def main():
    assert runner.validate("uptime") == ["uptime"]
    assert runner.validate("ping 192.168.1.205")[1:3] == ["-c", "4"]
    for bad in ("rm -rf /", "ls; cat /etc/shadow", "echo $(id)",
                "bettercap", "cat ~/.ssh/id_ed25519"):
        try:
            runner.validate(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("should be blocked: %s" % bad)
    print("allowlist OK")

    pygame.init()
    screen = pygame.display.set_mode((W, H))
    app = App(screen)
    out_dir = os.path.join(APP_DIR, "selftest")
    os.makedirs(out_dir, exist_ok=True)
    shots = []
    app.draw()
    shots.append("menu")
    pygame.image.save(screen, os.path.join(out_dir, "menu.png"))
    app.open_tile(0)
    app.run_command("uptime")
    app.draw()
    shots.append("term")
    pygame.image.save(screen, os.path.join(out_dir, "term.png"))
    app.show_quick = True
    app.draw()
    shots.append("quick")
    pygame.image.save(screen, os.path.join(out_dir, "quick.png"))
    app.open_tile(2)
    app.draw()
    shots.append("packages")
    pygame.image.save(screen, os.path.join(out_dir, "packages.png"))
    app.open_tile(3)
    app.draw()
    shots.append("help")
    pygame.image.save(screen, os.path.join(out_dir, "help.png"))
    print("screens OK:", ", ".join(shots))
    return 0
