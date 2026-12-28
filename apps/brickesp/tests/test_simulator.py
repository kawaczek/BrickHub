import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from brickesp.transport import BrickEspClient, SimulatorTransport


class SimulatorTestCase(unittest.TestCase):
    def make_client(self, **kwargs):
        kwargs.setdefault("ble_interval", 0.02)
        kwargs.setdefault("temp_interval", 0.02)
        kwargs.setdefault("ota_interval", 0.01)
        self.transport = SimulatorTransport(**kwargs)
        self.client = BrickEspClient(self.transport)
        self.addCleanup(self.client.close)
        return self.client

    def collect(self, seconds=0.4):
        msgs, end = [], time.time() + seconds
        while time.time() < end:
            msgs.extend(self.client.poll())
            time.sleep(0.01)
        msgs.extend(self.client.poll())
        return msgs


class TestSimulator(SimulatorTestCase):
    def test_info_reports_all_features_and_simulator(self):
        client = self.make_client()
        self.assertTrue(client.is_simulator)
        self.assertIn("SIMULATOR", client.name)
        client.send("ping")
        info = client.wait_for("info", timeout=2.0)
        self.assertIsNotNone(info)
        self.assertIn("SIMULATOR", info["fw"])
        for feature in ("csi", "ble", "led", "temp", "ota", "espnow"):
            self.assertTrue(info[feature], feature)

    def test_nothing_streams_before_start(self):
        client = self.make_client()
        msgs = self.collect(0.3)
        self.assertEqual([m for m in msgs
                          if m["type"] in ("ble", "temp")], [])

    def test_ble_stream_start_stop(self):
        client = self.make_client()
        client.send("ble_scan_start")
        msgs = self.collect(0.5)
        devices = [m for m in msgs if m["type"] == "ble"]
        self.assertGreaterEqual(len(devices), 3)
        for dev in devices:
            self.assertIn("mac", dev)
            self.assertIn("rssi", dev)
            self.assertIn("adv_type", dev)
        client.send("ble_scan_stop")
        self.collect(0.2)
        msgs = self.collect(0.3)
        self.assertEqual([m for m in msgs if m["type"] == "ble"], [])

    def test_wifi_scan_both_names(self):
        client = self.make_client()
        client.send("wifi_scan")
        reply = client.wait_for("wifi_scan", timeout=2.0)
        self.assertTrue(reply["networks"])
        self.assertTrue(all("SIM" in n["ssid"]
                            for n in reply["networks"]))
        client.send("csi_scan")
        reply = client.wait_for("csi_scan", timeout=2.0)
        self.assertTrue(reply["networks"])

    def test_led_and_temp(self):
        client = self.make_client()
        client.send("led", r=128, g=0, b=204, mode="blink")
        ack = client.wait_for("led", timeout=2.0)
        self.assertEqual((ack["r"], ack["mode"]), (128, "blink"))
        client.send("temp")
        reading = client.wait_for("temp", timeout=2.0)
        self.assertGreater(reading["celsius"], 0)
        client.send("temp_stream", action="start")
        msgs = self.collect(0.4)
        self.assertGreaterEqual(
            len([m for m in msgs if m["type"] == "temp"]), 3)
        client.send("temp_stream", action="stop")
        self.collect(0.2)
        msgs = self.collect(0.3)
        self.assertEqual([m for m in msgs if m["type"] == "temp"], [])

    def test_ota_progress_and_info(self):
        client = self.make_client()
        client.send("ota_info")
        info = client.wait_for("ota_info", timeout=2.0)
        self.assertIn("SIMULATOR", info["fw"])
        client.send("ota_start", ssid="SIMULATOR-WIFI",
                    password="secret123",
                    url="https://example.invalid/fw.bin")
        pcts, end = [], time.time() + 5.0
        while time.time() < end and (not pcts or pcts[-1] < 100):
            pcts.extend(m["pct"] for m in client.poll()
                        if m["type"] == "ota")
            time.sleep(0.01)
        self.assertEqual(pcts[-1], 100)
        self.assertEqual(pcts, sorted(pcts))
        self.assertNotIn("secret123", repr(self.transport.commands))

    def test_espnow_needs_start_then_replies(self):
        client = self.make_client()
        client.send("espnow_send", text="too early")
        err = client.wait_for("error", timeout=2.0)
        self.assertEqual(err["cmd"], "espnow_send")
        client.send("espnow_start", channel=6)
        started = client.wait_for("espnow_started", timeout=2.0)
        self.assertEqual(started["channel"], 6)
        client.send("espnow_send", text="hej")
        reply = client.wait_for("espnow", timeout=2.0)
        self.assertIn("SIM peer", reply["text"])
        client.send("espnow_stop")
        self.assertIsNotNone(
            client.wait_for("espnow_stopped", timeout=2.0))


if __name__ == "__main__":
    unittest.main()
