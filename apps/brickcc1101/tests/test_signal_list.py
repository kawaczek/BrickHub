# -*- coding: utf-8 -*-
"""0.4.0 Read signal list: dedup interpretations, stable selection,
actions (send/save/edit/delete), rolling display-only."""
import os
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("BRICKRF_SELFTEST", "1")

from brickrf.decoder import decode_static, encode_ev1527
from tests.fixture_princeton import TIMINGS as PRINCETON_TIMINGS

try:
    import pygame  # noqa: F401
    from brickrf import app as appmod
except ImportError:
    appmod = None


class DedupTest(unittest.TestCase):
    def test_princeton_frame_one_interpretation(self):
        entries = decode_static(list(PRINCETON_TIMINGS))
        names = [e["name"] for e in entries]
        self.assertIn("Princeton/EV1527", names)
        self.assertNotIn("CAME 24bit", names)
        self.assertNotIn("SMC5326 25bit", names)
        self.assertNotIn("PT2262 (tri-state)", names)
        codes = {e["code"] for e in entries
                 if e["name"] == "Princeton/EV1527"}
        self.assertIn(0xC73201, codes)

    def test_came_without_princeton_still_decodes(self):
        # CAME 12bit shape: 12 PWM bits period 3Te, Te 320
        timings = []
        for _ in range(4):
            for shift in range(11, -1, -1):
                if (0xA5C >> shift) & 1:
                    timings += [640, -320]
                else:
                    timings += [320, -640]
            timings += [320, -12000]
        names = [e["name"] for e in decode_static(timings)]
        self.assertTrue(any(n.startswith("CAME") for n in names), names)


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
class SignalListTest(unittest.TestCase):
    def setUp(self):
        self.app = appmod.BrickRF(client=MockClient())
        self.app.live_rssi = -40
        self.app.static_decoded = decode_static(list(PRINCETON_TIMINGS))
        self.app._merge_signals(list(PRINCETON_TIMINGS))

    def test_list_rows_and_stable_selection(self):
        self.assertTrue(self.app.signals)
        self.assertEqual(self.app.signals[0]["name"],
                         "Princeton/EV1527")
        self.app.on_dpad(0, 1)
        sel = self.app.signal_sel
        # new decode pass must not move selection or duplicate rows
        n = len(self.app.signals)
        self.app._merge_signals(list(PRINCETON_TIMINGS))
        self.assertEqual(len(self.app.signals), n)
        self.assertEqual(self.app.signal_sel, sel)

    def test_open_and_actions(self):
        self.app.screen_name = "read"
        self.app.on_button(appmod.BTN_A)
        self.assertEqual(self.app.screen_name, "signal")
        # Send tile
        self.app.signal_action_sel = 0
        self.app.signal_action()
        tx = [f for c, f in self.app.client.sent if c == "cc_tx"]
        self.assertEqual(len(tx), 1)
        self.assertEqual(tx[0]["repeat"], 3)
        # RAW tile, B back to list
        self.app.tx_busy = False
        self.app.signal_action_sel = 3
        self.app.signal_action()
        self.assertEqual(self.app.screen_name, "signal_raw")
        self.app.on_button(appmod.BTN_B)
        self.assertEqual(self.app.screen_name, "read")

    def test_edit_and_save(self):
        with tempfile.TemporaryDirectory() as td:
            old = appmod.CAPTURES_DIR
            appmod.CAPTURES_DIR = td
            try:
                self.app.open_signal_edit()
                self.assertEqual(self.app.screen_name, "signal_edit")
                self.assertEqual(len(self.app.edit_code), 6)
                self.app.on_dpad(0, -1)  # bump first digit
                name = self.app.save_signal(
                    self.app.current_signal(),
                    code=self.app.edited_code_value())
                self.assertTrue(name.endswith(".sub"))
                self.assertTrue(os.path.exists(os.path.join(td, name)))
            finally:
                appmod.CAPTURES_DIR = old

    def test_delete(self):
        n = len(self.app.signals)
        self.app.screen_name = "signal"
        self.app.signal_action_sel = 4
        self.app.signal_action()
        self.assertEqual(len(self.app.signals), n - 1)
        self.assertEqual(self.app.screen_name, "read")

    def test_rolling_display_only(self):
        sig = {"name": "Chamberlain (rolling, read-only)", "bits": 41,
               "code": 0, "hex": "0", "te_us": 250, "repeats": 3,
               "rolling": True, "freq": 433920000, "preset": "AM270",
               "timings": encode_ev1527(0x123456)}
        self.assertFalse(self.app.send_signal(sig))
        self.assertIsNone(self.app.save_signal(sig))
        self.app.signals = [dict(sig, key=("x", 0, 41), last_seen=0,
                                 rssi=-50)]
        self.app.signal_sel = 0
        self.app.open_signal_edit()
        self.assertNotEqual(self.app.screen_name, "signal_edit")


if __name__ == "__main__":
    unittest.main()


class YekTest(unittest.TestCase):
    def test_yek_princeton_flipper_reference(self):
        from brickrf.decoder import guard_time, key_hex, reverse_bits, yek_hex
        self.assertEqual(reverse_bits(0xC73201, 24), 0x804CE3)
        self.assertEqual(yek_hex(0xC73201, 24), "0x00804CE3")
        self.assertEqual(key_hex(0xC73201, 24), "0x00C73201")
        gap, ratio = guard_time([303, -31 * 303, 303, -31 * 303], 303)
        self.assertEqual(ratio, 31)
        self.assertGreater(gap, 9000)
