import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickcsi.transport import BrickCsiClient, SimulatorTransport


class TestSimulator(unittest.TestCase):
    def setUp(self):
        self.transport = SimulatorTransport()
        self.client = BrickCsiClient(self.transport)

    def tearDown(self):
        self.client.close()

    def test_info_reports_csi_and_simulator(self):
        self.client.send("ping")
        info = self.client.wait_for("info", timeout=2.0)
        self.assertTrue(info["csi"])
        self.assertIn("SIMULATOR", info["fw"])
        self.assertTrue(self.client.is_simulator)

    def test_scan_lists_networks(self):
        self.client.send("csi_scan")
        msg = self.client.wait_for("csi_scan", timeout=2.0)
        ssids = [n["ssid"] for n in msg["networks"]]
        self.assertIn("SIMULATOR-WIFI", ssids)
        for net in msg["networks"]:
            self.assertIn("rssi", net)
            self.assertIn("channel", net)

    def test_no_samples_before_start_then_wave_then_stop(self):
        time.sleep(0.3)
        self.assertEqual(
            [m for m in self.client.poll() if m["type"] == "csi"], [])
        self.client.send("csi_start", ssid="SIMULATOR-WIFI",
                         password="secret123", channel=6, ping_ms=20)
        started = self.client.wait_for("csi_started", timeout=2.0)
        self.assertIsNotNone(started)
        samples = []
        deadline = time.time() + 2.0
        while len(samples) < 10 and time.time() < deadline:
            samples.extend(m for m in self.client.poll()
                           if m["type"] == "csi")
            time.sleep(0.02)
        self.assertGreaterEqual(len(samples), 10)
        for sample in samples:
            for key in ("t", "rssi", "amp_mean", "amp_var", "motion"):
                self.assertIn(key, sample)
            self.assertGreaterEqual(sample["motion"], 0.0)
            self.assertLessEqual(sample["motion"], 1.0)
        # password never recorded anywhere in the simulator
        self.assertNotIn("secret123", repr(self.transport.commands))
        self.client.send("csi_stop")
        self.assertIsNotNone(self.client.wait_for("csi_stopped",
                                                 timeout=2.0))
        self.client.poll()
        time.sleep(0.3)
        self.assertEqual(
            [m for m in self.client.poll() if m["type"] == "csi"], [])

    def test_start_without_ssid_is_error(self):
        self.transport.write_line(json.dumps({"cmd": "csi_start"}))
        msg = self.client.wait_for("error", timeout=2.0)
        self.assertEqual(msg["cmd"], "csi_start")

    def test_unknown_command_is_error(self):
        self.transport.write_line(json.dumps({"cmd": "nope"}))
        msg = self.client.wait_for("error", timeout=2.0)
        self.assertIn("unknown", msg["error"])


if __name__ == "__main__":
    unittest.main()
