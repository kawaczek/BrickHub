import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickrf import protocol


class TestProtocol(unittest.TestCase):
    def test_encode_ping(self):
        self.assertEqual(json.loads(protocol.encode_command("ping")),
                         {"cmd": "ping"})

    def test_encode_fields(self):
        line = protocol.encode_command("cc_scan", start=433000000,
                                       stop=434000000, step=25000)
        msg = json.loads(line)
        self.assertEqual(msg["cmd"], "cc_scan")
        self.assertEqual(msg["step"], 25000)

    def test_encode_unknown_rejected(self):
        with self.assertRaises(protocol.ProtocolError):
            protocol.encode_command("self_destruct")

    def test_parse_info(self):
        msg = protocol.parse_line(
            '{"type":"info","fw":"BrickRF 0.1.0","cc1101":true}')
        self.assertEqual(msg["type"], "info")
        self.assertTrue(msg["cc1101"])

    def test_parse_bytes_and_whitespace(self):
        msg = protocol.parse_line(b'  {"type":"stopped"}\r\n')
        self.assertEqual(msg["type"], "stopped")

    def test_parse_garbage(self):
        for bad in ("", "hello", "[1,2]", '{"cmd":"ping"}', None):
            with self.assertRaises(protocol.ProtocolError):
                protocol.parse_line(bad)

    def test_error_helpers(self):
        msg = protocol.parse_line(
            '{"type":"error","cmd":"cc_tx","error":"no timings"}')
        self.assertTrue(protocol.is_error(msg))
        self.assertEqual(protocol.error_text(msg), "no timings")


if __name__ == "__main__":
    unittest.main()


class TestFormatInfo(unittest.TestCase):
    def test_healthy_cc1101(self):
        text = protocol.format_info({
            "fw": "BrickRF 0.1.0", "cc1101": True,
            "cc_partnum_hex": "0x00", "cc_version_hex": "0x14",
            "nrf24": True, "nrf_config_hex": "0x0F",
            "nrf_status_hex": "0x0E"})
        self.assertIn("CC1101 OK (PARTNUM 0x00 VERSION 0x14)", text)
        self.assertNotIn("nRF24", text)

    def test_dead_cc1101_no_response(self):
        text = protocol.format_info({
            "fw": "BrickRF 0.1.0", "cc1101": False,
            "cc_partnum": 255, "cc_version": 255,
            "nrf24": False, "nrf_config_hex": "0xFF",
            "nrf_status_hex": "0xFF"})
        self.assertIn("CC1101 NO RESPONSE (PARTNUM 0xFF VERSION 0xFF)",
                      text)
        self.assertNotIn("nRF24", text)
