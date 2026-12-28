import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickcsi import protocol


class TestEncode(unittest.TestCase):
    def test_ping(self):
        self.assertEqual(json.loads(protocol.encode_command("ping")),
                         {"cmd": "ping"})

    def test_csi_start_fields(self):
        msg = json.loads(protocol.encode_command(
            "csi_start", ssid="HomeWiFi", password="secret123",
            channel=6, ping_ms=100))
        self.assertEqual(msg, {"cmd": "csi_start", "ssid": "HomeWiFi",
                               "password": "secret123", "channel": 6,
                               "ping_ms": 100})

    def test_csi_start_defaults_auto_channel(self):
        msg = json.loads(protocol.encode_command("csi_start", ssid="X"))
        self.assertEqual(msg["channel"], 0)      # 0 = auto
        self.assertEqual(msg["ping_ms"], 100)
        self.assertEqual(msg["password"], "")

    def test_csi_start_validation(self):
        for kwargs in ({}, {"ssid": ""}, {"ssid": "X", "channel": 14},
                       {"ssid": "X", "channel": -1},
                       {"ssid": "X", "ping_ms": 5},
                       {"ssid": "X", "ping_ms": 99999}):
            with self.assertRaises(protocol.ProtocolError):
                protocol.encode_command("csi_start", **kwargs)

    def test_unknown_command_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.encode_command("self_destruct")


class TestParse(unittest.TestCase):
    def test_parse_info_csi(self):
        msg = protocol.parse_line(
            '{"type":"info","fw":"BrickCSI 0.3.0","csi":true}')
        self.assertTrue(protocol.csi_supported(msg))
        self.assertIn("CSI OK", protocol.format_info(msg))

    def test_info_without_csi(self):
        msg = protocol.parse_line(
            '{"type":"info","fw":"BrickCC1101 0.2.1","cc1101":true}')
        self.assertFalse(protocol.csi_supported(msg))
        self.assertIn("CSI not in this firmware",
                      protocol.format_info(msg))
        self.assertIsNone(protocol.csi_supported(None))

    def test_parse_garbage(self):
        for bad in ("", "hello", "[1,2]", '{"cmd":"ping"}', None):
            with self.assertRaises(protocol.ProtocolError):
                protocol.parse_line(bad)

    def test_error_helpers(self):
        msg = protocol.parse_line(
            '{"type":"error","cmd":"csi_start","error":"bad ssid"}')
        self.assertTrue(protocol.is_error(msg))
        self.assertEqual(protocol.error_text(msg), "bad ssid")


class TestCsiSample(unittest.TestCase):
    def test_sample(self):
        sample = protocol.parse_csi_sample({
            "type": "csi", "t": 1200, "rssi": -54, "amp_mean": 18.5,
            "amp_var": 3.2, "motion": 0.42, "amp": [10, 12.5, 9]})
        self.assertEqual(sample["motion"], 0.42)
        self.assertEqual(sample["rssi"], -54.0)
        self.assertEqual(sample["amp"], [10.0, 12.5, 9.0])

    def test_sample_without_amp_and_clamped(self):
        sample = protocol.parse_csi_sample(
            {"type": "csi", "motion": 1.7, "amp_var": -2})
        self.assertEqual(sample["motion"], 1.0)
        self.assertEqual(sample["amp_var"], 0.0)
        self.assertNotIn("amp", sample)

    def test_non_sample(self):
        self.assertIsNone(protocol.parse_csi_sample({"type": "info"}))
        self.assertIsNone(protocol.parse_csi_sample("csi"))


class TestNetworks(unittest.TestCase):
    def test_scan_reply_sorted(self):
        nets = protocol.parse_networks({"type": "csi_scan", "networks": [
            {"ssid": "Weak", "rssi": -85, "channel": 1},
            {"ssid": "Strong", "rssi": -40, "channel": 6,
             "auth": "WPA2"},
            {"rssi": -30},                      # no ssid: dropped
        ]})
        self.assertEqual([n["ssid"] for n in nets], ["Strong", "Weak"])
        self.assertEqual(nets[0]["channel"], 6)

    def test_streamed_network(self):
        nets = protocol.parse_networks(
            {"type": "csi_network", "ssid": "One", "rssi": -60,
             "channel": 11})
        self.assertEqual(nets[0]["ssid"], "One")
        self.assertEqual(protocol.parse_networks({"type": "info"}), [])


class TestMasking(unittest.TestCase):
    def test_mask_password(self):
        self.assertEqual(protocol.mask_password("hunter2"), "****")
        self.assertEqual(protocol.mask_password(""), "(empty)")

    def test_redact_never_leaks(self):
        msg = {"cmd": "csi_start", "ssid": "HomeWiFi",
               "password": "hunter2", "channel": 6}
        redacted = protocol.redact(msg)
        self.assertNotIn("hunter2", json.dumps(redacted))
        self.assertEqual(redacted["password"], "****")
        self.assertEqual(msg["password"], "hunter2")  # original intact


if __name__ == "__main__":
    unittest.main()
