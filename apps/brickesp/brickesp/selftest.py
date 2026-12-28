# -*- coding: utf-8 -*-
"""BrickESP selftest: render every screen with simulator data to
PNG and verify every footer fits the screen width (BrickSDR rule).
Run: BRICKESP_SELFTEST=1 python3 -m brickesp [outdir]

Uses a throwaway settings file in a temp dir; the demo password
is only ever shown masked (****) in the screenshots. Also checks
the start/stop contract: nothing streams before Start, and
leaving a screen stops what it started.
"""
import os
import sys
import tempfile
import time

import pygame

from . import ui
from .app import FOOTERS, BrickESP
from .settings import save_settings
from .transport import BrickEspClient, SimulatorTransport


def _pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.tick()
        time.sleep(0.03)


def _pump_until(app, predicate, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        app.tick()
        if predicate():
            return True
        time.sleep(0.03)
    return predicate()


def run_selftest(outdir=None):
    outdir = outdir or os.environ.get("BRICKESP_SELFTEST_DIR",
                                      "selftest")
    if len(sys.argv) > 1 and not outdir.endswith("selftest"):
        outdir = sys.argv[1]
    os.makedirs(outdir, exist_ok=True)
    failures = []

    tmp = tempfile.mkdtemp(prefix="brickesp-selftest-")
    settings_path = os.path.join(tmp, "settings.json")
    save_settings({"ssid": "SIMULATOR-WIFI", "password": "demo",
                   "ota_url": "https://example.invalid/brickesp.bin",
                   "espnow_channel": 6, "led_preset": 5,
                   "led_mode": "blink", "led_brightness": 80,
                   "scan_mode": "ble"},
                  settings_path)
    transport = SimulatorTransport(ble_interval=0.12,
                                   temp_interval=0.35,
                                   ota_interval=0.15)
    app = BrickESP(client=BrickEspClient(transport),
                   settings_path=settings_path)

    if not _pump_until(app, lambda: app.support is not None, 2.0):
        failures.append("simulator info never arrived")
    elif not all(app.support.values()):
        failures.append("simulator info missing features: %r"
                        % (app.support,))

    def shot(name):
        app.draw()
        path = os.path.join(outdir, "brickesp-selftest-%s.png" % name)
        pygame.image.save(app.screen, path)
        print("saved", path)

    # menu: nothing may stream before an explicit Start
    app.go_to("menu")
    _pump(app, 0.4)
    for cmd in ("ble_scan_start", "temp_stream", "espnow_start",
                "ota_start"):
        if cmd in transport.commands:
            failures.append("%s sent before Start" % cmd)
    shot("menu")

    # scan: BLE list, then Wi-Fi list + channel chart
    app.go_to("scan")
    if not app.start_ble():
        failures.append("start_ble failed in simulator")
    _pump(app, 2.0)
    if len(app.ble) < 4:
        failures.append("too few BLE devices: %d" % len(app.ble))
    shot("scan")
    app.set_scan_mode("wifi")       # must stop the BLE scan
    if "ble_scan_stop" not in transport.commands:
        failures.append("switching to Wi-Fi did not stop BLE")
    app.start_wifi_scan()
    _pump(app, 0.6)
    if not app.networks:
        failures.append("wifi_scan returned no networks")
    shot("scan-wifi")
    app.set_scan_mode("ble")

    # LED: send the preset/mode/brightness to the board
    app.go_to("led")
    if not app.send_led():
        failures.append("send_led failed in simulator")
    _pump(app, 0.3)
    shot("led")

    # temp: stream, chart, leaving stops the stream
    app.go_to("temp")
    if not app.start_temp():
        failures.append("start_temp failed in simulator")
    _pump(app, 2.4)
    if len(app.temp.values) < 4:
        failures.append("too few temp samples: %d"
                        % len(app.temp.values))
    shot("temp")

    # OTA: two-step arm, progress bar mid-flight, then complete
    app.go_to("ota")                # leaving temp must stop stream
    if app.temp_wanted:
        failures.append("leaving temp did not stop the stream")
    _pump(app, 0.4)                 # ota_info reply
    if not app.ota_info:
        failures.append("ota_info reply missing")
    app.ota_sel = 3
    if app.start_ota() or not app.ota_armed:
        failures.append("first OTA press should only arm")
    if not app.start_ota():
        failures.append("second OTA press should start")
    if not _pump_until(app, lambda: (app.ota_pct or 0) >= 35):
        failures.append("OTA progress stuck at %r" % app.ota_pct)
    shot("ota")
    if not _pump_until(app, lambda: app.ota_pct == 100):
        failures.append("OTA never reached 100%% (%r)" % app.ota_pct)

    # ESP-NOW chat: start, send, simulated peer replies
    app.go_to("chat")
    if not app.start_chat():
        failures.append("start_chat failed in simulator")
    _pump(app, 0.3)
    if not app.send_chat("hello from BrickESP selftest"):
        failures.append("send_chat failed in simulator")
    _pump(app, 0.6)
    if len(app.chat) < 2:
        failures.append("no ESP-NOW reply in chat: %r" % (app.chat,))
    shot("chat")
    app.go_to("help")               # leaving chat must stop ESP-NOW
    if "espnow_stop" not in transport.commands:
        failures.append("leaving chat did not stop ESP-NOW")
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

    app.shutdown()
    if "demo" in repr(transport.commands):
        failures.append("password leaked into recorded commands")
    print("info:", app.fw_text)
    print("ble devices:", len(app.ble), "networks:", len(app.networks),
          "temp samples:", len(app.temp.values),
          "chat messages:", len(app.chat))
    print("commands:", transport.commands)
    if failures:
        print("SELFTEST FAILED:", failures)
        return 1
    print("SELFTEST OK")
    return 0
