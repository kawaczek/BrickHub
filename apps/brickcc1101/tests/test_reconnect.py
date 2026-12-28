# -*- coding: utf-8 -*-
"""Reconnect must close the dead real transport BEFORE opening a
new one (Errno 16/5 usbfs claim fight, live 2026-12-27)."""
import os
import unittest
from unittest import mock

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("BRICKRF_SELFTEST", "1")

try:
    import pygame  # noqa: F401
    from brickrf import app as appmod
except ImportError:
    appmod = None
from brickrf.transport import BrickRfClient, SimulatorTransport


class FakeRealTransport:
    is_simulator = False
    name = "USB 303a:1001"

    def __init__(self, log, tag):
        self.log, self.tag = log, tag

    def write_line(self, line):
        self.log.append((self.tag, "write"))

    def read_line(self, timeout=0.1):
        import time
        time.sleep(0.01)
        return None

    def close(self):
        self.log.append((self.tag, "close"))


@unittest.skipIf(appmod is None, "pygame not available")
class ReconnectTest(unittest.TestCase):
    def _app_with_dead_client(self, log):
        app = appmod.BrickRF.__new__(appmod.BrickRF)
        app.client = BrickRfClient(FakeRealTransport(log, "old"))
        app.client.disconnected = True
        app.capturing = True
        app.scan_busy = True
        app._reconnect_at = 0
        app.message = ""
        app.message_color = None
        return app

    def test_old_closed_before_new_opened(self):
        log = []
        app = self._app_with_dead_client(log)
        with mock.patch.object(appmod, "SELFTEST", False), \
                mock.patch.object(
                    appmod, "try_real_transport",
                    side_effect=lambda: (log.append(("new", "open")),
                                         FakeRealTransport(log, "new"))[1]):
            app.maybe_reconnect()
        self.assertEqual(log[0], ("old", "close"))
        self.assertEqual(log[1], ("new", "open"))
        self.assertFalse(app.client.is_simulator)
        app.client.close()

    def test_falls_back_to_simulator_when_board_gone(self):
        log = []
        app = self._app_with_dead_client(log)
        with mock.patch.object(appmod, "SELFTEST", False), \
                mock.patch.object(appmod, "try_real_transport",
                                  return_value=None):
            app.maybe_reconnect()
        self.assertEqual(log[0], ("old", "close"))
        self.assertTrue(app.client.is_simulator)
        app.client.close()


if __name__ == "__main__":
    unittest.main()
