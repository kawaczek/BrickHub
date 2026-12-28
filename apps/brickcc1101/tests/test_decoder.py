import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickrf.decoder import decode_ev1527, encode_ev1527, format_code


class TestEv1527(unittest.TestCase):
    def test_roundtrip(self):
        timings = encode_ev1527(0xA5C3F1, te_us=350, repeats=4)
        found = decode_ev1527(timings)
        self.assertEqual(len(found), 1)
        entry = found[0]
        self.assertEqual(entry["code"], 0xA5C3F1)
        self.assertEqual(entry["address"], 0xA5C3F)
        self.assertEqual(entry["data"], 0x1)
        self.assertEqual(entry["te_us"], 350)
        self.assertEqual(entry["repeats"], 4)

    def test_other_te_and_code(self):
        timings = encode_ev1527(0x00000F, te_us=280, repeats=2)
        found = decode_ev1527(timings)
        self.assertEqual(found[0]["code"], 0x00000F)
        self.assertEqual(found[0]["repeats"], 2)

    def test_jitter_tolerated(self):
        timings = encode_ev1527(0x123456, te_us=320, repeats=3)
        jittered = [int(t * (1.12 if i % 3 else 0.9))
                    for i, t in enumerate(timings)]
        found = decode_ev1527(jittered)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["code"], 0x123456)

    def test_noise_decodes_nothing(self):
        noise = [120, -400, 900, -150, 300, -3000] * 20
        self.assertEqual(decode_ev1527(noise), [])
        self.assertEqual(decode_ev1527([]), [])

    def test_two_remotes(self):
        timings = (encode_ev1527(0x111111, 350, 2)
                   + [350, -50000]
                   + encode_ev1527(0x222222, 350, 2))
        codes = [e["code"] for e in decode_ev1527(timings)]
        self.assertEqual(codes, [0x111111, 0x222222])

    def test_format(self):
        entry = decode_ev1527(encode_ev1527(0xA5C3F1, 350, 1))[0]
        self.assertIn("A5C3F1", format_code(entry))


if __name__ == "__main__":
    unittest.main()


class TestRealPrincetonFixture(unittest.TestCase):
    """Real capture 2026-12-27, Flipper: Princeton 24bit
    Key 0x00C73201 Te 297us GT Te*31 (sync AFTER the bits)."""

    def test_fixture_decodes_flipper_key(self):
        from fixture_princeton import TIMINGS
        found = decode_ev1527(TIMINGS)
        self.assertTrue(found)
        self.assertEqual(found[0]["code"], 0xC73201)
        self.assertEqual(found[0]["address"], 0xC7320)
        self.assertEqual(found[0]["data"], 0x1)
        self.assertTrue(280 <= found[0]["te_us"] <= 320)
        self.assertIn("0xC73201", format_code(found[0]))
        self.assertIn("Princeton/EV1527 24bit", format_code(found[0]))


class TestNoiseFilter(unittest.TestCase):
    def test_noise_only_filters_to_nothing_valid(self):
        import random
        from brickrf.decoder import filter_noise
        random.seed(7)
        noise = []
        for _ in range(3000):
            noise += [random.randint(30, 900),
                      -random.randint(30, 900)]
        filtered = filter_noise(noise)
        # only bounded trailing partial may remain; no valid frame
        self.assertEqual(decode_ev1527(filtered), [])
        self.assertLessEqual(len(filtered), 400)

    def test_fixture_survives_filter(self):
        from fixture_princeton import TIMINGS
        from brickrf.decoder import filter_noise
        found = decode_ev1527(filter_noise(TIMINGS))
        self.assertEqual(found[0]["code"], 0xC73201)

    def test_glitches_merged(self):
        from brickrf.decoder import filter_noise
        timings = encode_ev1527(0xC73201, te_us=300, repeats=3)
        glitched = []
        for t in timings:
            glitched += [t, 40, -40] if t > 0 else [t]
        found = decode_ev1527(filter_noise(glitched))
        self.assertEqual(found[0]["code"], 0xC73201)


class TestStaticLibrary(unittest.TestCase):
    def _enc(self, code, bits, te, period, repeats=3):
        t = []
        for _ in range(repeats):
            for s in range(bits - 1, -1, -1):
                t += ([(period - 1) * te, -te] if (code >> s) & 1
                      else [te, -(period - 1) * te])
            t += [te, -31 * te]
        return t

    def test_came12(self):
        from brickrf.decoder import decode_static
        found = decode_static(self._enc(0xABC, 12, 320, 3))
        self.assertTrue(any(e["name"] == "CAME 12bit"
                            and e["code"] == 0xABC
                            and e["repeats"] >= 2 for e in found))

    def test_princeton_first_on_fixture(self):
        from fixture_princeton import TIMINGS
        from brickrf.decoder import decode_static
        found = decode_static(TIMINGS)
        self.assertEqual(found[0]["name"], "Princeton/EV1527")
        self.assertEqual(found[0]["code"], 0xC73201)

    def test_noise_no_static(self):
        import random
        from brickrf.decoder import decode_static
        random.seed(3)
        noise = []
        for _ in range(3000):
            noise += [random.randint(30, 900),
                      -random.randint(30, 900)]
        self.assertEqual(decode_static(noise), [])
