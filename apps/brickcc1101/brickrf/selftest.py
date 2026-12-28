# -*- coding: utf-8 -*-
"""BrickRF selftest: render every screen with simulator data to PNG
and verify every footer fits the screen width (BrickSDR rule).
Run: BRICKRF_SELFTEST=1 python3 -m brickrf [outdir]
"""
import os
import sys
import time

import pygame

from . import ui
from .app import SCREENS


def run_selftest(app, outdir=None):
    outdir = outdir or os.environ.get("BRICKRF_SELFTEST_DIR", "selftest")
    os.makedirs(outdir, exist_ok=True)
    # let the simulator answer ping, then visit every screen
    deadline = time.time() + 2.0
    while app.client.info is None and time.time() < deadline:
        app.handle_messages()
        time.sleep(0.02)
    failures = []
    for name in ["menu"] + SCREENS:
        if name == "menu":
            app.screen_name = "menu"
        else:
            app.enter_screen(name)
        # pump messages / scans for a moment so screens have data
        end = time.time() + (1.6 if name in ("capture", "read") else 0.8)
        if name in ("capture", "read"):
            if not app.capturing:
                app.toggle_capture()
        while time.time() < end:
            app.tick()
            time.sleep(0.03)
        app.draw()
        path = os.path.join(outdir, "brickrf-selftest-%s.png" % name)
        pygame.image.save(app.screen, path)
        print("saved", path)
        if name in ("capture", "read") and app.capturing:
            app.toggle_capture()
            app.handle_messages()
    # 0.4.0 signal screens with simulator-decoded rows
    app.enter_screen("read")
    end = time.time() + 1.6
    while time.time() < end:
        app.tick(); time.sleep(0.03)
    # deterministic Princeton row for the rich signal screen
    # (Flipper reference: Key 0x00C73201 Yek 0x00804CE3 Te 303)
    app.signals = [{
        "name": "Princeton/EV1527", "bits": 24, "code": 0xC73201,
        "hex": "C73201", "te_us": 303, "repeats": 29,
        "rolling": False, "key": ("Princeton/EV1527", 0xC73201, 24),
        "first_seen": time.time(), "last_seen": time.time(),
        "rssi": -57, "freq": 433920000, "preset": "AM270",
        "gap_us": 31 * 303, "gt_ratio": 31, "timings": []}]
    app.signal_sel = 0
    for name, setup in (
            ("read-list", lambda: setattr(app, "screen_name", "read")),
            ("signal", app.open_signal),
            ("signal-raw", lambda: setattr(app, "screen_name",
                                           "signal_raw")),
            ("signal-edit", app.open_signal_edit)):
        setup()
        app.draw()
        path = os.path.join(outdir, "brickrf-selftest-%s.png" % name)
        pygame.image.save(app.screen, path)
        print("saved", path)
    app.screen_name = "read"
    if app.capturing or app._capture_wanted:
        app.toggle_capture()
    # footer width check for every footer string used in app.py
    footers = [
        "D-pad move   A select   SELECT+START exit",
        "A start/stop  D-pad freq/preset  X clear  Y save .sub  B back  SELECT+START exit",
        "A listen  X decode rtl_433  Y clear  D-pad freq/preset  B back  SELECT+START",
        "D-pad left/right band   B back   SELECT+START exit",
        "D-pad choose  A replay x3  X decode  Y refresh  B back  SELECT+START exit",
        "D-pad choose  A transmit x3  Y refresh  B back  SELECT+START exit",
        "A timing tuner  X rtl_433 decode  B back  SELECT+START exit",
        "D-pad edit code  A save .sub  B back  SELECT+START exit",
        "D-pad up/down choose  left/right change  B back  SELECT+START exit",
        "A rescan   B back   SELECT+START exit",
        "B back   SELECT+START exit",
        "D-pad choose  A open  X pause  Y save  L1/R1 preset  B back  SELECT+START",
        "D-pad choose  A do it  B back to list  SELECT+START exit",
        "D-pad edit  A save .sub  Y send x3  B back  SELECT+START exit",
    ]
    for text in footers:
        width = ui.draw_footer(app, text)
        ok = width <= app.W - 40
        print("footer %-70r width %d %s" % (text, width, "OK" if ok else "TOO WIDE"))
        if not ok:
            failures.append(text)
    print("info:", app.fw_text)
    print("capture timings:", len(app.capture_timings),
          "decoded:", app.decoded)
    if not app.capture_timings or not app.decoded:
        failures.append("simulator capture/decode produced nothing")
    app.client.close()
    if failures:
        print("SELFTEST FAILED:", failures)
        return 1
    print("SELFTEST OK")
    return 0
