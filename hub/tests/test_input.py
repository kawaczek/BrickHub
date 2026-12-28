# -*- coding: utf-8 -*-
"""D-pad evdev modes: hat -1/0/1 (2026-12-27) and
ABS_X/Y +-32767 (2026-12-24) must both produce dpad events."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "hub"))
from brickhub.input import (  # noqa: E402
    ABS_HAT0X, ABS_HAT0Y, ABS_X, ABS_Y, EV_ABS, InputReader)


def bare_reader():
    r = InputReader.__new__(InputReader)
    r.fds = {}
    r.pressed = set()
    r.dpad = (0, 0)
    r._axis = {ABS_X: 0, ABS_Y: 0, ABS_HAT0X: 0, ABS_HAT0Y: 0}
    r.fn = None
    r._tail = {}
    return r


class HatModeTest(unittest.TestCase):
    def test_hat_press_release(self):
        r = bare_reader()
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_HAT0Y, -1)
        self.assertEqual(ev[:3], ("dpad", 0, -1))   # Up
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_HAT0Y, 0)
        self.assertEqual(ev[:3], ("dpad", 0, 0))    # center
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_HAT0X, 1)
        self.assertEqual(ev[:3], ("dpad", 1, 0))    # Right
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_HAT0X, -1)
        self.assertEqual(ev[:3], ("dpad", -1, 0))   # Left
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_HAT0Y, 1)
        self.assertEqual(ev[:3], ("dpad", -1, 1))   # Left+Down


class AxisModeTest(unittest.TestCase):
    def test_axis_press_release(self):
        r = bare_reader()
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_Y, -32767)
        self.assertEqual(ev[:3], ("dpad", 0, -1))   # Up
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_Y, 0)
        self.assertEqual(ev[:3], ("dpad", 0, 0))
        ev = r._handle("/dev/input/event3", EV_ABS, ABS_X, 32767)
        self.assertEqual(ev[:3], ("dpad", 1, 0))    # Right
        # below threshold = no press
        r2 = bare_reader()
        ev = r2._handle("/dev/input/event3", EV_ABS, ABS_X, 8000)
        self.assertIsNone(ev)


if __name__ == "__main__":
    unittest.main()
