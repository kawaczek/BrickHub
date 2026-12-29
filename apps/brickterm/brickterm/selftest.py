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
    # Fake catalog rows so the screenshot shows every state.
    app.pkg_rows = [
        {"id": "bricksdr", "name": "BrickSDR", "version": "1.1.0",
         "size": 4406399, "description": "RTL-SDR receiver",
         "installed": True, "installed_version": "1.0.0",
         "update_available": True},
        {"id": "brickmesh", "name": "BrickMesh", "version": "1.0.0",
         "size": 512000, "description": "MeshCore chat",
         "installed": True, "installed_version": "1.0.0",
         "update_available": False},
        {"id": "brickcsi", "name": "BrickCSI", "version": "0.1.0",
         "size": 88000, "description": "Wi-Fi CSI motion",
         "installed": False, "installed_version": None,
         "update_available": False},
    ]
    app.pkg_status = "catalog: GitHub (36 apps)  Entware not installed"
    app.pkg_busy = True
    app.pkg_progress = 0.62
    app.pkg_note = "downloading BrickSDR 2.7 MB"
    app.draw()
    shots.append("packages")
    pygame.image.save(screen, os.path.join(out_dir, "packages.png"))
    app.pkg_busy = False
    app.pkg_tab = 1
    app.draw()
    shots.append("packages-entware")
    pygame.image.save(screen, os.path.join(
        out_dir, "packages-entware.png"))
    app.pkg_tab = 2
    app.ent_search_mode = True
    app.ent_search = "nmap"
    app.draw()
    shots.append("packages-search")
    pygame.image.save(screen, os.path.join(
        out_dir, "packages-search.png"))
    app.ent_search_mode = False
    app.pkg_tab = 1
    app.open_pkg_app({"id": "nmap", "name": "nmap",
                      "description": "scan your own LAN",
                      "installed": True,
                      "installed_version": "7.95"})
    app.pkg_app_info = {"version": "7.95", "size": 5242880,
                        "description": "scan your own LAN, open ports",
                        "binaries": ["/opt/bin/nmap"]}
    app.pkg_status = "nmap 7.95 installed - A opens an action"
    app.draw()
    shots.append("pkgapp-nmap")
    pygame.image.save(screen, os.path.join(out_dir, "pkgapp-nmap.png"))
    app.start_live(["echo", "Nmap scan report for 192.168.1.205"],
                   "Scan home LAN")
    import time as _t
    for _ in range(30):
        if app.live.done:
            break
        _t.sleep(0.1)
    app.draw()
    shots.append("toolrun")
    pygame.image.save(screen, os.path.join(out_dir, "toolrun.png"))
    app.screen_name = "packages"
    app.pkg_tab = 0
    app.open_tile(3)
    app.draw()
    shots.append("help")
    pygame.image.save(screen, os.path.join(out_dir, "help.png"))
    print("screens OK:", ", ".join(shots))
    return 0
