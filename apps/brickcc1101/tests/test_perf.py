# -*- coding: utf-8 -*-
"""0.3.5 hang regression: decode must stay cheap on fixture+noise
and the app must throttle decode passes (live 2026-12-27, 102% CPU
on the Brick when every timings packet re-decoded an 8000 buffer)."""
import os
import random
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("BRICKRF_SELFTEST", "1")

from brickrf.decoder import (analyze_timings, decode_ev1527,
                             decode_static, filter_noise)
from tests.fixture_princeton import TIMINGS

try:
    import pygame  # noqa: F401
    from brickrf import app as appmod
except ImportError:
    appmod = None


def noise_timings(n=8000, seed=1):
    rng = random.Random(seed)
    out = []
    while len(out) < n:
        out += [rng.randint(80, 900), -rng.randint(80, 900)]
        if len(out) % 50 < 2:
            out.append(-6000)
    return out[:n]


def decode_pass(buf):
    """One throttled app decode pass, shared sub-results."""
    buf = filter_noise(buf)[-2000:]
    ev = decode_ev1527(buf)
    analysis = analyze_timings(buf, ev=ev)
    static = decode_static(buf, ev=ev, analysis=analysis,
                           filtered=buf)
    return buf, ev, static


class DecodePerfTest(unittest.TestCase):
    def test_fixture_plus_noise_fast_and_princeton(self):
        # noise first, remote press last: buffer keeps the latest 2000
        buf = noise_timings() + list(TIMINGS)
        start = time.perf_counter()
        kept, ev, static = decode_pass(buf)
        elapsed = time.perf_counter() - start
        # VM budget; A133P is several times slower but the pass
        # runs at most 4x/s on a 2000-timing buffer.
        self.assertLess(elapsed, 0.25,
                        "decode pass %.3fs" % elapsed)
        self.assertLessEqual(len(kept), 2000)
        codes = [e["code"] for e in ev]
        self.assertIn(0xC73201, codes)

    def test_pure_noise_fast(self):
        start = time.perf_counter()
        decode_pass(noise_timings())
        self.assertLess(time.perf_counter() - start, 0.25)


class MockClient:
    is_simulator = False
    disconnected = False
    name = "USB mock"
    info = {"cc1101": True}

    def __init__(self):
        self.sent = []
        self.inbox = []

    def send(self, cmd, **fields):
        self.sent.append((cmd, fields))
        return True

    def poll(self):
        out, self.inbox = self.inbox, []
        return out

    def close(self):
        pass


@unittest.skipIf(appmod is None, "pygame not available")
class ThrottleTest(unittest.TestCase):
    def test_packets_do_not_decode_immediately(self):
        app = appmod.BrickRF(client=MockClient())
        app.live_rssi = -40
        # 200 tiny noise packets: handler only appends
        for _ in range(200):
            app.client.inbox = [{"type": "timings",
                                 "data": noise_timings(20)}]
            app.handle_messages()
        self.assertTrue(app._decode_dirty)
        self.assertEqual(app._decode_seq, 0)
        self.assertLessEqual(len(app.capture_timings),
                             appmod.CAPTURE_RAW_MAX)
        app._maybe_decode()
        self.assertEqual(app._decode_seq, 1)
        self.assertLessEqual(len(app.capture_timings),
                             appmod.CAPTURE_BUFFER_MAX)
        # immediate second pass is throttled / not dirty
        app.client.inbox = [{"type": "timings",
                             "data": noise_timings(20)}]
        app.handle_messages()
        app._maybe_decode()
        self.assertEqual(app._decode_seq, 1)
        # forced pass (capture stop) decodes
        app._maybe_decode(force=True)
        self.assertGreaterEqual(app._decode_seq, 1)


if __name__ == "__main__":
    unittest.main()
