import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickcsi import settings as settings_mod
from brickcsi.presence import PresenceDetector


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="brickcsi-test-")
        self.path = os.path.join(self.tmp, "settings.json")

    def test_defaults_when_missing(self):
        loaded = settings_mod.load_settings(self.path)
        self.assertEqual(loaded["ssid"], "")
        self.assertEqual(loaded["channel"], 0)
        self.assertEqual(loaded["ping_ms"], 100)

    def test_roundtrip_and_chmod_600(self):
        settings_mod.save_settings(
            {"ssid": "HomeWiFi", "password": "secret123", "channel": 6,
             "ping_ms": 50, "threshold": 0.4}, self.path)
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = settings_mod.load_settings(self.path)
        self.assertEqual(loaded["ssid"], "HomeWiFi")
        self.assertEqual(loaded["password"], "secret123")
        self.assertEqual(loaded["channel"], 6)

    def test_chmod_600_even_if_file_was_world_readable(self):
        with open(self.path, "w") as fh:
            fh.write("{}")
        os.chmod(self.path, 0o644)
        settings_mod.save_settings({"ssid": "X"}, self.path)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_sanitize_clamps_and_drops_unknown(self):
        out = settings_mod.sanitize(
            {"ssid": "X", "channel": 99, "ping_ms": 1,
             "threshold": 5.0, "evil": "drop me"})
        self.assertEqual(out["channel"], 0)       # invalid -> default
        self.assertEqual(out["ping_ms"], 100)     # invalid -> default
        self.assertEqual(out["threshold"], 0.95)  # clamped
        self.assertNotIn("evil", out)

    def test_corrupt_file_falls_back_to_defaults(self):
        with open(self.path, "w") as fh:
            fh.write("not json {")
        self.assertEqual(settings_mod.load_settings(self.path)["ssid"], "")

    def test_masked_view(self):
        view = settings_mod.masked_view(
            {"ssid": "HomeWiFi", "password": "secret123"})
        self.assertNotIn("secret123", json.dumps(view))
        self.assertEqual(view["password"], "****")

    def test_channel_label_and_ping_steps(self):
        self.assertEqual(settings_mod.channel_label(0), "Auto")
        self.assertEqual(settings_mod.channel_label(6), "Channel 6")
        self.assertEqual(settings_mod.next_ping_ms(100, 1), 200)
        self.assertEqual(settings_mod.next_ping_ms(100, -1), 50)
        self.assertEqual(settings_mod.next_ping_ms(1000, 1), 20)


class TestPresence(unittest.TestCase):
    def test_present_above_threshold(self):
        det = PresenceDetector(threshold=0.35)
        self.assertFalse(det.feed(0.05, now=0.0))
        for i in range(1, 8):
            present = det.feed(0.9, now=i * 0.1)
        self.assertTrue(present)
        self.assertEqual(det.label, "PRESENT")

    def test_hysteresis_no_flapping(self):
        det = PresenceDetector(threshold=0.4)
        for i in range(10):
            det.feed(0.9, now=i * 0.1)
        self.assertTrue(det.present)
        # smoothed settles at 0.32: below threshold 0.4 but above
        # the 0.7*threshold=0.28 clear line -> stays PRESENT
        for i in range(10, 40):
            det.feed(0.32, now=i * 0.1)
        self.assertTrue(det.present)
        # well below the clear line -> CLEAR
        for i in range(40, 70):
            det.feed(0.02, now=i * 0.1)
        self.assertFalse(det.present)
        self.assertEqual(det.label, "CLEAR")

    def test_threshold_change_reevaluates(self):
        det = PresenceDetector(threshold=0.9)
        det.feed(0.5, now=0.0)
        self.assertFalse(det.present)
        det.set_threshold(0.4)
        self.assertTrue(det.present)

    def test_sample_rate(self):
        det = PresenceDetector()
        for i in range(11):           # 10 samples/s for 1 s
            det.feed(0.1, now=i * 0.1)
        self.assertAlmostEqual(det.samples_per_second(now=1.0), 10.0,
                               places=5)
        self.assertEqual(det.samples_per_second(now=100.0), 0.0)


if __name__ == "__main__":
    unittest.main()
