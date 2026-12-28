import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickrf import rtl433 as rtl
from brickrf.decoder import (analyze_timings, encode_ev1527,
                             timing_stats)
from brickrf.protocol import ProtocolError, encode_command
from brickrf.transport import BrickRfClient, SimulatorTransport


def manchester(bits, te=250):
    cells = []
    for b in bits:
        cells += [1, 0] if b == "1" else [0, 1]
    out, cur, n = [], cells[0], 1
    for c in cells[1:]:
        if c == cur:
            n += 1
        else:
            out.append(te * n if cur else -te * n)
            cur, n = c, 1
    out.append(te * n if cur else -te * n)
    return out


class TestGenericAnalysis(unittest.TestCase):
    def test_ev1527_analysis(self):
        a = analyze_timings(encode_ev1527(0xA5C3F1, 350, 3))
        self.assertEqual(a["encoding"], "Princeton/EV1527")
        self.assertEqual(a["bit_count"], 24)
        self.assertEqual(a["hex"], "A5C3F1")
        self.assertEqual(a["repeats"], 3)

    def test_manchester(self):
        frame = manchester("1011001011010010")
        a = analyze_timings(frame + [-8000] + frame)
        self.assertEqual(a["encoding"], "Manchester")
        self.assertEqual(a["hex"], "B2D2")

    def test_ppm(self):
        frame = []
        for b in "101100101101":
            frame += [300, -(900 if b == "1" else 300)]
        a = analyze_timings(frame + [-9000] + frame)
        self.assertEqual(a["encoding"], "PPM")
        self.assertEqual(a["bit_count"], 12)

    def test_noise_none(self):
        self.assertIsNone(analyze_timings([]))
        self.assertIsNone(analyze_timings([100, -200]))

    def test_timing_stats_ev1527_best(self):
        stats = timing_stats(encode_ev1527(0x123456, 350, 2))
        self.assertEqual(stats["short_us"], 350)
        self.assertEqual(stats["long_us"], 1050)
        self.assertEqual(stats["definitions"][0]["name"],
                         "EV1527/Princeton")
        self.assertGreaterEqual(stats["definitions"][0]["match"], 90)


class TestPresetsProtocol(unittest.TestCase):
    def test_preset_field_ok(self):
        line = encode_command("cc_capture", action="start",
                              freq=433920000, preset="AM270")
        self.assertIn('"preset":"AM270"', line)

    def test_bad_preset_rejected(self):
        with self.assertRaises(ProtocolError):
            encode_command("cc_rssi", preset="BOGUS")

    def test_simulator_preset_echo_and_rssi_stream(self):
        client = BrickRfClient(SimulatorTransport())
        try:
            client.send("cc_capture", action="start",
                        freq=433920000, preset="FM476")
            msg = client.wait_for("capture_started", 2)
            self.assertEqual(msg["preset"], "FM476")
            rssi = client.wait_for("rssi", 2)
            self.assertIsNotNone(rssi)
            client.send("cc_capture", action="stop")
        finally:
            client.close()

    def test_send_never_raises_on_dead_transport(self):
        class Dead:
            is_simulator = False
            name = "dead"

            def write_line(self, line):
                raise OSError("yanked")

            def read_line(self, timeout=0.1):
                return None

            def close(self):
                pass
        client = BrickRfClient(Dead())
        try:
            self.assertFalse(client.send("ping"))
            self.assertTrue(client.disconnected)
        finally:
            client.close()


class TestRtl433Pipeline(unittest.TestCase):
    def test_ook_format(self):
        text = rtl.timings_to_ook([500, -1000, 500, -2000], 433920000)
        self.assertIn(";pulse data", text)
        self.assertIn("500 1000", text)
        self.assertIn("500 2000", text)

    def test_cu8_fallback(self):
        data = rtl.timings_to_cu8([1000, -1000], sample_rate=250000)
        self.assertEqual(len(data), 250 * 2 * 2)

    def test_parse_json(self):
        events = rtl.parse_rtl433_json(
            'noise\n{"model":"Nexus","temperature_C":21.5,'
            '"humidity":45}\n{"no":"model"}\n')
        self.assertEqual(len(events), 1)
        self.assertIn("21.5 C", rtl.format_event(events[0]))

    def test_nexus_synthetic_shape(self):
        t = rtl.nexus_timings(temperature_c=21.5, humidity=45, repeats=3)
        self.assertEqual(len(t), 3 * (2 + 36 * 2))

    def test_decode_with_real_binary_if_present(self):
        binary = rtl.find_rtl433()
        if not binary:
            self.skipTest("rtl_433 binary not on this machine")
        events, err = rtl.decode_timings(
            rtl.nexus_timings(temperature_c=21.5, humidity=45, repeats=4),
            433920000, binary=binary)
        self.assertTrue(events, err)
        self.assertIn("Nexus", events[0]["model"])
        self.assertAlmostEqual(events[0]["temperature_C"], 21.5, places=1)
        self.assertEqual(events[0]["humidity"], 45)


if __name__ == "__main__":
    unittest.main()
