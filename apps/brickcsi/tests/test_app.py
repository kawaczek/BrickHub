import json
import os
import stat
import sys
import tempfile
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ["BRICKCSI_SELFTEST"] = "1"   # surface screen, no evdev

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickcsi.app import BTN_A, BTN_B, BTN_SELECT, BTN_START, BrickCSI
from brickcsi.settings import load_settings, save_settings
from brickcsi.transport import BrickCsiClient, SimulatorTransport


def pump(app, seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.handle_messages()
        time.sleep(0.02)


class NoCsiTransport:
    """Board with old firmware: info without csi."""
    is_simulator = False
    name = "USB 303a:0002"

    def __init__(self):
        self._queue = []
        self.lines = []

    def write_line(self, line):
        msg = json.loads(line)
        self.lines.append(msg)
        if msg["cmd"] in ("ping", "info"):
            self._queue.append(json.dumps(
                {"type": "info", "fw": "BrickCC1101 0.2.1",
                 "cc1101": True}))
        else:
            self._queue.append(json.dumps(
                {"type": "error", "cmd": msg["cmd"],
                 "error": "unknown cmd"}))

    def read_line(self, timeout=0.1):
        if self._queue:
            return self._queue.pop(0)
        time.sleep(min(timeout, 0.05))
        return None

    def close(self):
        pass


class AppTestCase(unittest.TestCase):
    def make_app(self, transport=None, settings=None):
        tmp = tempfile.mkdtemp(prefix="brickcsi-app-test-")
        self.settings_path = os.path.join(tmp, "settings.json")
        save_settings(settings or {"ssid": "SIMULATOR-WIFI",
                                   "password": "secret123",
                                   "channel": 6, "ping_ms": 20,
                                   "threshold": 0.35},
                      self.settings_path)
        self.transport = transport or SimulatorTransport()
        app = BrickCSI(client=BrickCsiClient(self.transport),
                       settings_path=self.settings_path)
        self.addCleanup(app.shutdown)
        pump(app, 0.4)
        return app


class TestNavigation(AppTestCase):
    def test_b_never_exits(self):
        app = self.make_app()
        for screen in ("menu", "live", "settings", "help", "scan"):
            app.screen_name = screen
            app.on_button(BTN_B)
            self.assertTrue(app.running, "B exited from %s" % screen)
        self.assertEqual(app.screen_name, "settings")  # scan -> settings

    def test_select_start_is_the_exit(self):
        app = self.make_app()
        import pygame
        for btn in (BTN_SELECT, BTN_START):
            app.handle_event(pygame.event.Event(
                pygame.JOYBUTTONDOWN, button=btn))
        self.assertFalse(app.running)

    def test_menu_tiles(self):
        app = self.make_app()
        labels = [item[0] for item in app.menu_items()]
        self.assertEqual(labels,
                         ["Start CSI", "Live", "Settings", "Help"])
        app.on_dpad(1, 0)
        app.on_button(BTN_A)
        self.assertEqual(app.screen_name, "live")


class TestCsiLifecycle(AppTestCase):
    def test_start_stop_and_exit_sends_csi_stop(self):
        app = self.make_app()
        self.assertEqual(app.detector.samples, 0)   # nothing pre-Start
        app.enter_menu_item(0)                      # Start CSI tile
        self.assertTrue(app.csi_wanted)
        pump(app, 0.8)
        self.assertGreater(app.detector.samples, 0)
        self.assertEqual(app.menu_items()[0][0], "Stop CSI")
        app.enter_menu_item(0)                      # Stop CSI tile
        self.assertFalse(app.csi_wanted)
        pump(app, 0.3)
        self.assertIn("csi_stop", self.transport.commands)
        # start again, then leaving the app must stop it too
        app.start_csi()
        pump(app, 0.3)
        before = self.transport.commands.count("csi_stop")
        app.shutdown()
        self.assertEqual(self.transport.commands.count("csi_stop"),
                         before + 1)

    def test_start_without_ssid_goes_to_settings(self):
        app = self.make_app(settings={"ssid": "", "password": ""})
        self.assertFalse(app.start_csi())
        self.assertEqual(app.screen_name, "settings")
        self.assertNotIn("csi_start", self.transport.commands)


class TestNoCsiBoard(AppTestCase):
    def test_honest_firmware_message_and_no_start(self):
        transport = NoCsiTransport()
        app = self.make_app(transport=transport)
        self.assertFalse(app.csi_ok)
        self.assertIn("Flash firmware 0.3.0 to enable CSI", app.message)
        self.assertFalse(app.start_csi())
        cmds = [line["cmd"] for line in transport.lines]
        self.assertNotIn("csi_start", cmds)


class TestSettingsUi(AppTestCase):
    def test_scan_select_sets_ssid_and_channel(self):
        app = self.make_app(settings={"ssid": "", "password": ""})
        app.start_scan()
        pump(app, 0.6)
        self.assertTrue(app.networks)
        app.on_button(BTN_A)    # strongest = SIMULATOR-WIFI ch 6
        self.assertEqual(app.screen_name, "settings")
        saved = load_settings(self.settings_path)
        self.assertEqual(saved["ssid"], "SIMULATOR-WIFI")
        self.assertEqual(saved["channel"], 6)
        self.assertEqual(stat.S_IMODE(os.stat(self.settings_path).st_mode),
                         0o600)

    def test_keyboard_password_masked_and_saved(self):
        app = self.make_app(settings={"ssid": "X", "password": ""})
        app.open_keyboard("password")
        for ch in "abc":
            rows = app.keyboard_rows()
            for r, row in enumerate(rows):
                if ch in row:
                    app.kb_row, app.kb_col = r, row.index(ch)
            app.on_button(BTN_A)
        self.assertEqual(app.kb_text, "abc")
        app.draw()              # renders masked, must not raise
        rows = app.keyboard_rows()
        app.kb_row = len(rows) - 1
        app.kb_col = rows[-1].index("OK")
        app.on_button(BTN_A)
        self.assertEqual(app.screen_name, "settings")
        self.assertEqual(load_settings(self.settings_path)["password"],
                         "abc")
        self.assertNotIn("abc", app.message)

    def test_adjust_channel_ping_threshold(self):
        app = self.make_app()
        app.screen_name = "settings"
        app.settings_sel = 2
        app.on_dpad(1, 0)
        self.assertEqual(app.settings["channel"], 7)
        app.settings_sel = 3
        app.on_dpad(1, 0)
        self.assertEqual(app.settings["ping_ms"], 50)
        app.settings_sel = 4
        app.on_dpad(-1, 0)
        self.assertAlmostEqual(app.settings["threshold"], 0.30)
        self.assertAlmostEqual(app.detector.threshold, 0.30)


if __name__ == "__main__":
    unittest.main()
