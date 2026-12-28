import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickrf.decoder import decode_ev1527
from brickrf.transport import BrickRfClient, SimulatorTransport


class TestSimulatorEndToEnd(unittest.TestCase):
    def setUp(self):
        self.transport = SimulatorTransport()
        self.client = BrickRfClient(self.transport)

    def tearDown(self):
        self.client.close()

    def test_ping_info_labeled_simulator(self):
        self.client.send("ping")
        info = self.client.wait_for("info", timeout=2)
        self.assertIsNotNone(info)
        self.assertIn("SIMULATOR", info["fw"])
        self.assertTrue(info["cc1101"])
        self.assertTrue(self.client.is_simulator)

    def test_scan_points_and_done(self):
        self.client.send("cc_scan", start=432920000, stop=434920000,
                         step=25000)
        done = self.client.wait_for("scan_done", timeout=2)
        self.assertIsNotNone(done)
        self.assertEqual(done["points"], 81)

    def test_rssi_peak_near_43392(self):
        self.client.send("cc_rssi", freq=433920000)
        msg = self.client.wait_for("rssi", timeout=2)
        self.assertGreater(msg["rssi_dbm"], -70)

    def test_capture_streams_decodable_timings(self):
        self.client.send("cc_capture", action="start", freq=433920000)
        self.assertIsNotNone(self.client.wait_for("capture_started", 2))
        timings = []
        deadline = time.time() + 3
        while time.time() < deadline and not timings:
            msg = self.client.wait_for("timings", timeout=1)
            if msg:
                timings.extend(msg["data"])
        self.client.send("cc_capture", action="stop")
        self.assertTrue(timings)
        found = decode_ev1527(timings)
        self.assertEqual(found[0]["code"], 0xA5C3F1)

    def test_tx_roundtrip(self):
        self.client.send("cc_tx", freq=433920000,
                         timings=[350, -1050, 1050, -350], repeat=2)
        msg = self.client.wait_for("tx_done", timeout=2)
        self.assertEqual(msg["sent"], 4)
        self.assertEqual(self.transport.sent_tx,
                         [[350, -1050, 1050, -350]])

    def test_tx_empty_is_error(self):
        self.client.send("cc_tx", freq=433920000, timings=[])
        msg = self.client.wait_for("error", timeout=2)
        self.assertIsNotNone(msg)

    def test_nrf_scan_shape(self):
        self.client.send("nrf_scan", sweeps=30)
        msg = self.client.wait_for("nrf_scan", timeout=2)
        self.assertEqual(len(msg["channels"]), 126)
        self.assertTrue(all(0 <= c <= 30 for c in msg["channels"]))
        # simulated Wi-Fi channel 6 energy near nRF channel 37
        self.assertGreater(msg["channels"][37], msg["channels"][100])

    def test_unknown_command_is_error(self):
        self.transport.write_line('{"cmd":"bogus"}')
        msg = self.client.wait_for("error", timeout=2)
        self.assertIsNotNone(msg)


if __name__ == "__main__":
    unittest.main()
