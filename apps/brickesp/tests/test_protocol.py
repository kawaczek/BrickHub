import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from brickesp import protocol
from brickesp.protocol import ProtocolError


def enc(cmd, **fields):
    return json.loads(protocol.encode_command(cmd, **fields))


class TestEncode(unittest.TestCase):
    def test_simple_commands(self):
        for cmd in ("ping", "info", "ble_scan_start", "ble_scan_stop",
                    "wifi_scan", "temp", "ota_info", "espnow_stop"):
            self.assertEqual(enc(cmd), {"cmd": cmd})

    def test_led(self):
        self.assertEqual(
            enc("led", r=255, g=0, b=128, mode="blink"),
            {"cmd": "led", "r": 255, "g": 0, "b": 128,
             "mode": "blink"})
        for bad in ({"r": 256}, {"g": -1}, {"b": "x"},
                    {"mode": "strobe"}):
            with self.assertRaises(ProtocolError):
                protocol.encode_command("led", **bad)

    def test_temp_stream_forms(self):
        self.assertEqual(enc("temp_stream", action="start"),
                         {"cmd": "temp_stream", "action": "start"})
        self.assertEqual(enc("temp_stream_stop"),
                         {"cmd": "temp_stream_stop"})
        with self.assertRaises(ProtocolError):
            protocol.encode_command("temp_stream", action="pause")

    def test_ota_start_validation(self):
        msg = enc("ota_start", ssid="Home", password="secret",
                  url="https://example.invalid/fw.bin")
        self.assertEqual(msg["ssid"], "Home")
        for bad in ({"ssid": "", "url": "https://x/fw.bin"},
                    {"ssid": "Home", "url": ""},
                    {"ssid": "Home", "url": "ftp://x/fw.bin"}):
            with self.assertRaises(ProtocolError):
                protocol.encode_command("ota_start", **bad)

    def test_espnow(self):
        self.assertEqual(enc("espnow_start", channel=6),
                         {"cmd": "espnow_start", "channel": 6})
        self.assertEqual(enc("espnow_send", text="hej"),
                         {"cmd": "espnow_send", "text": "hej"})
        for cmd, fields in (("espnow_start", {"channel": 0}),
                            ("espnow_start", {"channel": 14}),
                            ("espnow_send", {"text": ""}),
                            ("espnow_send", {"text": "x" * 201})):
            with self.assertRaises(ProtocolError):
                protocol.encode_command(cmd, **fields)

    def test_unknown_command(self):
        with self.assertRaises(ProtocolError):
            protocol.encode_command("reboot")


class TestParse(unittest.TestCase):
    def test_parse_line(self):
        self.assertEqual(protocol.parse_line('{"type":"temp"}'),
                         {"type": "temp"})
        self.assertEqual(protocol.parse_line(b'{"type":"ota"}\n'),
                         {"type": "ota"})
        for bad in ("", "  ", "not json", '{"cmd":"ping"}', "[1]"):
            with self.assertRaises(ProtocolError):
                protocol.parse_line(bad)

    def test_password_masked_and_redacted(self):
        self.assertEqual(protocol.mask_password("secret"), "****")
        self.assertEqual(protocol.mask_password(""), "(empty)")
        red = protocol.redact({"cmd": "ota_start",
                               "password": "secret"})
        self.assertNotIn("secret", json.dumps(red))

    def test_feature_support(self):
        info = {"type": "info", "fw": "BrickESP 0.4.0", "csi": True,
                "ble": True, "led": True, "temp": True, "ota": True,
                "espnow": True}
        self.assertTrue(all(protocol.feature_support(info).values()))
        self.assertTrue(protocol.firmware_current(info))
        old = {"type": "info", "fw": "BrickCC1101 0.2.1",
               "cc1101": True}
        self.assertFalse(any(protocol.feature_support(old).values()))
        self.assertFalse(protocol.firmware_current(old))
        self.assertIsNone(protocol.feature_support(None))
        self.assertIsNone(protocol.firmware_current(None))
        partial = {"type": "info", "ble": True}
        self.assertTrue(protocol.firmware_current(partial))
        self.assertFalse(protocol.feature_support(partial)["ota"])

    def test_parse_ble(self):
        dev = protocol.parse_ble_device(
            {"type": "ble", "mac": "aa:bb:cc:00:00:01",
             "name": "Phone", "rssi": -52, "adv_type": "ADV_IND"})
        self.assertEqual(dev["mac"], "AA:BB:CC:00:00:01")
        self.assertEqual(dev["rssi"], -52.0)
        self.assertIsNone(protocol.parse_ble_device(
            {"type": "ble", "name": "no mac"}))
        self.assertIsNone(protocol.parse_ble_device(
            {"type": "temp", "celsius": 1}))

    def test_parse_networks_both_formats(self):
        nets = [{"ssid": "B", "rssi": -70, "channel": 1,
                 "auth": "WPA2"},
                {"ssid": "A", "rssi": -40, "channel": 6,
                 "auth": "WPA3"}]
        for kind in ("wifi_scan", "csi_scan", "scan"):
            got = protocol.parse_networks(
                {"type": kind, "networks": nets})
            self.assertEqual([n["ssid"] for n in got], ["A", "B"],
                             kind)
        streamed = protocol.parse_networks(
            {"type": "csi_network", "ssid": "A", "rssi": -40,
             "channel": 6, "auth": "WPA2"})
        self.assertEqual(len(streamed), 1)
        hidden = protocol.parse_networks(
            {"type": "wifi_scan", "networks": [
                {"ssid": "", "rssi": -60, "channel": 11},
                {"ssid": "", "rssi": -60, "channel": 0},
                "garbage"]})
        self.assertEqual([n["ssid"] for n in hidden], ["(hidden)"])
        self.assertEqual(protocol.parse_networks(
            {"type": "temp"}), [])

    def test_parse_temp_ota_espnow(self):
        self.assertEqual(protocol.parse_temp(
            {"type": "temp", "celsius": 36.5}), 36.5)
        self.assertIsNone(protocol.parse_temp({"type": "temp"}))
        self.assertEqual(protocol.parse_ota_pct(
            {"type": "ota", "pct": 42}), 42.0)
        self.assertEqual(protocol.parse_ota_pct(
            {"type": "ota", "pct": 140}), 100.0)
        self.assertIsNone(protocol.parse_ota_pct({"type": "ota"}))
        msg = protocol.parse_espnow(
            {"type": "espnow", "mac": "aa:bb", "text": "hej",
             "rssi": -58})
        self.assertEqual(msg["mac"], "AA:BB")
        self.assertFalse(msg["mine"])
        self.assertIsNone(protocol.parse_espnow(
            {"type": "espnow", "text": ""}))


if __name__ == "__main__":
    unittest.main()
