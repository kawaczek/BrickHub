# -*- coding: utf-8 -*-
"""BrickCSI selftest: render every screen with simulator data to
PNG and verify every footer fits the screen width (BrickSDR rule).
Run: BRICKCSI_SELFTEST=1 python3 -m brickcsi [outdir]

Uses a throwaway settings file in a temp dir; the demo password
is only ever shown masked (****) in the screenshots.
"""
import os
import sys
import tempfile
import time

import pygame

from . import ui
from .app import FOOTERS, BrickCSI
from .settings import save_settings
from .transport import BrickCsiClient, SimulatorTransport


def _pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.tick()
        time.sleep(0.03)


def run_selftest(outdir=None):
    outdir = outdir or os.environ.get("BRICKCSI_SELFTEST_DIR", "selftest")
    if len(sys.argv) > 1 and not outdir.endswith("selftest"):
        outdir = sys.argv[1]
    os.makedirs(outdir, exist_ok=True)
    failures = []

    tmp = tempfile.mkdtemp(prefix="brickcsi-selftest-")
    settings_path = os.path.join(tmp, "settings.json")
    save_settings({"ssid": "SIMULATOR-WIFI", "password": "demo",
                   "channel": 6, "ping_ms": 50, "threshold": 0.35},
                  settings_path)
    transport = SimulatorTransport()
    app = BrickCSI(client=BrickCsiClient(transport),
                   settings_path=settings_path)

    # let the simulator answer ping
    deadline = time.time() + 2.0
    while app.csi_ok is None and time.time() < deadline:
        app.handle_messages()
        time.sleep(0.02)
    if app.csi_ok is not True:
        failures.append("simulator info did not report csi:true")

    def shot(name):
        app.draw()
        path = os.path.join(outdir, "brickcsi-selftest-%s.png" % name)
        pygame.image.save(app.screen, path)
        print("saved", path)

    # menu (CSI still stopped: samples must not flow before Start)
    app.screen_name = "menu"
    _pump(app, 0.4)
    if app.detector.samples:
        failures.append("CSI samples arrived before Start")
    shot("menu")

    # live: explicit Start, then let the motion wave run
    if not app.start_csi():
        failures.append("start_csi failed in simulator")
    app.screen_name = "live"
    _pump(app, 3.0)
    if app.detector.samples < 20:
        failures.append("too few CSI samples: %d" % app.detector.samples)
    shot("live")

    # settings (password masked) + scan list + keyboard + help
    app.screen_name = "settings"
    _pump(app, 0.2)
    shot("settings")
    app.start_scan()
    _pump(app, 0.6)
    if not app.networks:
        failures.append("csi_scan returned no networks")
    shot("scan")
    app.open_keyboard("password")
    _pump(app, 0.2)
    shot("keyboard")
    app.screen_name = "help"
    _pump(app, 0.2)
    shot("help")

    # footer width check for every footer string
    for name, text in sorted(FOOTERS.items()):
        width = ui.draw_footer(app, text)
        ok = width <= app.W - 40
        print("footer %-9s %-70r width %d %s"
              % (name, text, width, "OK" if ok else "TOO WIDE"))
        if not ok:
            failures.append("footer too wide: %s" % name)

    # shutdown must send csi_stop
    app.shutdown()
    if "csi_stop" not in transport.commands:
        failures.append("shutdown did not send csi_stop")
    if "demo" in repr(transport.commands):
        failures.append("password leaked into recorded commands")
    print("info:", app.fw_text)
    print("samples:", app.detector.samples,
          "presence:", app.detector.label,
          "rate: %.1f/s" % app.detector.samples_per_second())
    print("commands:", transport.commands)
    if failures:
        print("SELFTEST FAILED:", failures)
        return 1
    print("SELFTEST OK")
    return 0
