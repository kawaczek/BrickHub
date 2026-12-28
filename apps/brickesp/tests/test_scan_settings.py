import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from brickesp.scan import BleTable, TempHistory, channel_chart, \
    quietest_channel
from brickesp.settings import led_rgb, load_settings, masked_view, \
    sanitize, save_settings


def dev(mac, name="", rssi=-60, adv="ADV_IND"):
    return {"mac": mac, "name": name, "rssi": float(rssi),
            "adv_type": adv}


class TestBleTable(unittest.TestCase):
    def test_dedup_case_insensitive_and_name_kept(self):
        table = BleTable()
        table.feed(dev("aa:bb:cc:00:00:01", "", -70), now=0)
        table.feed(dev("AA:BB:CC:00:00:01", "Phone", -55), now=1)
        # later nameless advert must not erase the learned name
        entry = table.feed(dev("Aa:Bb:Cc:00:00:01", "", -60), now=2)
        self.assertEqual(len(table), 1)
        self.assertEqual(entry["name"], "Phone")
        self.assertEqual(entry["rssi"], -60.0)
        self.assertEqual(entry["seen"], 3)

    def test_sorted_strongest_first(self):
        table = BleTable()
        table.feed(dev("AA:01", rssi=-80), now=0)
        table.feed(dev("AA:02", rssi=-40), now=0)
        table.feed(dev("AA:03", rssi=-60), now=0)
        self.assertEqual([d["mac"] for d in table.sorted()],
                         ["AA:02", "AA:03", "AA:01"])

    def test_prune_stale(self):
        table = BleTable(stale_s=30)
        table.feed(dev("AA:01"), now=0)
        table.feed(dev("AA:02"), now=25)
        self.assertEqual(table.prune(now=31), 1)
        self.assertEqual([d["mac"] for d in table.sorted()], ["AA:02"])
        table.clear()
        self.assertEqual(len(table), 0)


class TestChannelChart(unittest.TestCase):
    NETS = [
        {"ssid": "A", "rssi": -46, "channel": 6, "auth": "WPA2"},
        {"ssid": "B", "rssi": -68, "channel": 6, "auth": "WPA2"},
        {"ssid": "C", "rssi": -74, "channel": 1, "auth": "WPA3"},
        {"ssid": "D", "rssi": -82, "channel": 11, "auth": "open"},
    ]

    def test_counts_and_strongest(self):
        chart = channel_chart(self.NETS)
        self.assertEqual(len(chart), 13)
        self.assertEqual([c["channel"] for c in chart],
                         list(range(1, 14)))
        self.assertEqual(chart[5]["count"], 2)          # channel 6
        self.assertEqual(chart[5]["strongest"], -46.0)
        self.assertEqual(chart[0]["count"], 1)
        self.assertEqual(chart[3]["count"], 0)
        self.assertIsNone(chart[3]["strongest"])

    def test_overlap_load(self):
        chart = channel_chart(self.NETS)
        # busy channel 6 spills into neighbours, fading with distance
        self.assertGreater(chart[5]["load"], chart[4]["load"])
        self.assertGreater(chart[4]["load"], chart[2]["load"])
        self.assertGreater(chart[5]["load"], chart[10]["load"])

    def test_quietest_and_empty(self):
        self.assertEqual(quietest_channel(self.NETS), 11)
        self.assertIsNone(quietest_channel([]))
        chart = channel_chart([])
        self.assertTrue(all(c["load"] == 0 for c in chart))
        # out-of-range channels are ignored, not a crash
        chart = channel_chart([{"ssid": "X", "rssi": -40,
                                "channel": 36}])
        self.assertTrue(all(c["count"] == 0 for c in chart))


class TestTempHistory(unittest.TestCase):
    def test_stats_and_bound(self):
        hist = TempHistory(maxlen=3)
        self.assertIsNone(hist.last)
        self.assertIsNone(hist.stats())
        for value in (10.0, 20.0, 30.0, 40.0):
            hist.feed(value)
        self.assertEqual(list(hist.values), [20.0, 30.0, 40.0])
        stats = hist.stats()
        self.assertEqual((stats["min"], stats["max"], stats["avg"]),
                         (20.0, 40.0, 30.0))


class TestSettings(unittest.TestCase):
    def test_sanitize_clamps(self):
        got = sanitize({"ssid": "Home", "password": "secret",
                        "ota_url": "https://x/fw.bin",
                        "espnow_channel": 99, "led_preset": 99,
                        "led_mode": "strobe", "led_brightness": 250,
                        "scan_mode": "everything", "junk": 1})
        self.assertEqual(got["ssid"], "Home")
        self.assertEqual(got["espnow_channel"], 1)      # default
        self.assertEqual(got["led_brightness"], 100)
        self.assertEqual(got["led_mode"], "on")
        self.assertEqual(got["scan_mode"], "ble")
        self.assertNotIn("junk", got)
        self.assertEqual(sanitize("garbage")["espnow_channel"], 1)
        self.assertEqual(sanitize({"espnow_channel": 13})
                         ["espnow_channel"], 13)

    def test_save_load_chmod600_and_masked(self):
        tmp = tempfile.mkdtemp(prefix="brickesp-settings-test-")
        path = os.path.join(tmp, "settings.json")
        with open(path, "w") as fh:      # pre-existing loose file
            fh.write("{}")
        os.chmod(path, 0o644)
        save_settings({"ssid": "Home", "password": "secret123",
                       "espnow_channel": 6}, path)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        loaded = load_settings(path)
        self.assertEqual(loaded["ssid"], "Home")
        self.assertEqual(loaded["espnow_channel"], 6)
        view = masked_view(loaded)
        self.assertEqual(view["password"], "****")
        self.assertNotIn("secret123", json.dumps(view))
        self.assertEqual(load_settings(path + ".missing")["ssid"], "")

    def test_led_rgb_brightness_scaling(self):
        base = sanitize({"led_preset": 0, "led_brightness": 100})
        self.assertEqual(led_rgb(base), (255, 0, 0))    # Red
        base["led_brightness"] = 50
        self.assertEqual(led_rgb(base), (128, 0, 0))
        base["led_brightness"] = 0
        self.assertEqual(led_rgb(base), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
