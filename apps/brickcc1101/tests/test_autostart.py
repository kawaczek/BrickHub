# -*- coding: utf-8 -*-
"""Read/RAW/Sensors auto-start capture on entry (Flipper style),
B stops, A pauses/resumes, lost capture_started retries once."""
import os
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("BRICKRF_SELFTEST", "1")

try:
    import pygame  # noqa: F401
    from brickrf import app as appmod
except ImportError:
    appmod = None


class MockClient:
    is_simulator = False
    disconnected = False
    name = "USB mock"
    info = {"cc1101": True}

    def __init__(self):
        self.sent = []

    def send(self, cmd, **fields):
        self.sent.append((cmd, fields))
        return True

    def poll(self):
        return []

    def close(self):
        pass


@unittest.skipIf(appmod is None, "pygame not available")
class AutoStartTest(unittest.TestCase):
    def setUp(self):
        self.app = appmod.BrickRF(client=MockClient())
        self.app.client.sent.clear()

    def starts(self):
        return [f for c, f in self.app.client.sent
                if c == "cc_capture" and f.get("action") == "start"]

    def stops(self):
        return [f for c, f in self.app.client.sent
                if c == "cc_capture" and f.get("action") == "stop"]

    def test_enter_read_starts_capture(self):
        for screen in ("read", "capture", "sensors"):
            self.app.client.sent.clear()
            self.app.enter_screen(screen)
            self.assertEqual(len(self.starts()), 1, screen)
            self.assertEqual(self.starts()[0]["freq"], 433920000)
            self.assertEqual(self.starts()[0]["preset"], "AM270")
            self.assertTrue(self.app._capture_wanted)

    def test_menu_screens_do_not_start(self):
        self.app.enter_screen("help")
        self.assertEqual(self.starts(), [])

    def test_leave_stops(self):
        self.app.enter_screen("read")
        self.app.capturing = True
        self.app.leave_screen()
        self.assertEqual(len(self.stops()), 1)
        self.assertFalse(self.app._capture_wanted)
        self.assertEqual(self.app.screen_name, "menu")

    def test_a_pauses_and_resumes(self):
        self.app.enter_screen("read")
        self.app.capturing = True
        self.app.toggle_capture()
        self.assertEqual(len(self.stops()), 1)
        self.assertFalse(self.app._capture_wanted)
        self.app.toggle_capture()
        self.assertEqual(len(self.starts()), 2)
        self.assertTrue(self.app._capture_wanted)

    def test_watchdog_retries_once_then_gives_up(self):
        self.app.enter_screen("read")
        self.app._capture_pending_since = time.time() - 3
        self.app._capture_watchdog()
        self.assertEqual(len(self.starts()), 2)
        self.assertIn("retrying", self.app.message)
        self.app._capture_pending_since = time.time() - 3
        self.app._capture_watchdog()
        self.assertEqual(len(self.starts()), 2)
        self.assertFalse(self.app._capture_wanted)
        self.assertIn("did not start", self.app.message)

    def test_capture_started_clears_pending(self):
        self.app.enter_screen("read")

        class OneMsg(MockClient):
            def poll(self):
                return [{"type": "capture_started", "freq": 433920000,
                         "preset": "AM650"}]
        self.app.client = OneMsg()
        self.app.handle_messages()
        self.assertTrue(self.app.capturing)
        self.assertIsNone(self.app._capture_pending_since)


if __name__ == "__main__":
    unittest.main()
