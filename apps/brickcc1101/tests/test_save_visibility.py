# -*- coding: utf-8 -*-
"""0.4.3 regression: a signal saved from Read must show up in
Saved and Send.

Bug (<=0.4.2, seen live 2026-12-27): save_signal built the file
name from sig["name"].split()[0].lower(), so "Princeton/EV1527"
saved to captures/princeton/ev1527-C73201-<stamp>.sub -- a subdir
the top-level-only Saved/Send listing never showed. The RAW
capture next to it (capture-<stamp>.sub) was visible, the decoded
remote was not.
"""
import os
import re
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("BRICKRF_SELFTEST", "1")

from brickrf import subfile
from brickrf.decoder import decode_static, encode_ev1527
from tests.fixture_princeton import TIMINGS as PRINCETON_TIMINGS

try:
    import pygame  # noqa: F401
    from brickrf import app as appmod
except ImportError:
    appmod = None


class MockClient:
    is_simulator = False
    disconnected = False
    name = "USB mock"
    info = {"cc1101": True}

    def __init__(self):
        self.sent = []

    def send(self, cmd, **fields):
        self.sent.append((cmd, fields))
        return True

    def poll(self):
        return []

    def close(self):
        pass


class SafeFilenameTest(unittest.TestCase):
    def test_slash_becomes_dash_not_subdir(self):
        self.assertEqual(
            subfile.safe_filename(
                "princeton/ev1527-C73201-20261227-192959.sub"),
            "princeton-ev1527-C73201-20261227-192959.sub")

    def test_other_specials(self):
        # PT2262 tri-state hex can carry "?", names can carry
        # parentheses/backslashes; none may survive into a path.
        for raw in ("pt2262-01F?-20261227-192959.sub",
                    "chamberlain_(rolling)-x.sub",
                    "..\\..\\evil.sub", "a/b\\c.sub"):
            name = subfile.safe_filename(raw)
            self.assertNotIn("/", name)
            self.assertNotIn("\\", name)
            self.assertEqual(os.path.basename(name), name)
            self.assertTrue(name.endswith(".sub"))


class ListAndFlattenTest(unittest.TestCase):
    def _write(self, path, timings=(350, -1050)):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        subfile.save_sub(path, 433920000, list(timings))

    def test_list_recurses_into_subdirs(self):
        with tempfile.TemporaryDirectory() as td:
            self._write(os.path.join(td, "capture-1.sub"))
            self._write(os.path.join(
                td, "princeton", "ev1527-C73201-1.sub"))
            self.assertEqual(
                subfile.list_sub_files(td),
                ["capture-1.sub",
                 os.path.join("princeton", "ev1527-C73201-1.sub")])

    def test_flatten_moves_up_and_removes_empty_subdir(self):
        with tempfile.TemporaryDirectory() as td:
            self._write(os.path.join(td, "capture-1.sub"))
            self._write(os.path.join(
                td, "princeton", "ev1527-C73201-1.sub"))
            moved = subfile.flatten_sub_files(td)
            self.assertEqual(
                moved,
                [(os.path.join("princeton", "ev1527-C73201-1.sub"),
                  "ev1527-C73201-1.sub")])
            self.assertEqual(subfile.list_sub_files(td),
                             ["capture-1.sub", "ev1527-C73201-1.sub"])
            self.assertFalse(os.path.exists(
                os.path.join(td, "princeton")))

    def test_flatten_collision_gets_subdir_prefix_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            self._write(os.path.join(td, "ev1527-C73201-1.sub"),
                        timings=(111, -111))
            self._write(os.path.join(
                td, "princeton", "ev1527-C73201-1.sub"),
                        timings=(222, -222))
            moved = subfile.flatten_sub_files(td)
            self.assertEqual(
                [new for _old, new in moved],
                ["princeton-ev1527-C73201-1.sub"])
            # both contents survive
            self.assertEqual(
                subfile.load_sub(os.path.join(
                    td, "ev1527-C73201-1.sub"))[1], [111, -111])
            self.assertEqual(
                subfile.load_sub(os.path.join(
                    td, "princeton-ev1527-C73201-1.sub"))[1],
                [222, -222])


@unittest.skipIf(appmod is None, "pygame not available")
class SaveVisibilityTest(unittest.TestCase):
    def setUp(self):
        self.app = appmod.BrickRF(client=MockClient())
        self.app.live_rssi = -40
        self.app.static_decoded = decode_static(
            list(PRINCETON_TIMINGS))
        self.app._merge_signals(list(PRINCETON_TIMINGS))
        self._old_captures = appmod.CAPTURES_DIR
        self._old_old = appmod.OLD_CAPTURES_DIR

    def tearDown(self):
        appmod.CAPTURES_DIR = self._old_captures
        appmod.OLD_CAPTURES_DIR = self._old_old

    def test_princeton_save_visible_in_saved_and_send(self):
        with tempfile.TemporaryDirectory() as td:
            appmod.CAPTURES_DIR = td
            sig = self.app.current_signal()
            self.assertEqual(sig["name"], "Princeton/EV1527")
            name = self.app.save_signal(sig)
            self.assertIsNotNone(name)
            self.assertRegex(
                name,
                r"^princeton-ev1527-C73201-\d{8}-\d{6}\.sub$")
            self.assertNotIn(os.sep, name)
            self.assertTrue(os.path.isfile(os.path.join(td, name)))
            self.assertFalse(os.path.exists(
                os.path.join(td, "princeton")))
            self.app.refresh_saved()
            self.app.refresh_send()
            self.assertIn(name, self.app.saved_files)
            self.assertIn(name, self.app.send_files)

    def test_edited_princeton_save_also_flat(self):
        with tempfile.TemporaryDirectory() as td:
            appmod.CAPTURES_DIR = td
            name = self.app.save_signal(
                self.app.current_signal(), code=0xC73202)
            self.assertRegex(
                name,
                r"^princeton-ev1527-C73202-\d{8}-\d{6}\.sub$")
            self.app.refresh_saved()
            self.assertIn(name, self.app.saved_files)

    def test_capture_and_manual_saves_visible(self):
        with tempfile.TemporaryDirectory() as td:
            appmod.CAPTURES_DIR = td
            self.app.capture_timings = list(PRINCETON_TIMINGS)
            raw = self.app.save_capture()
            manual = self.app.save_manual()
            self.assertRegex(raw, r"^capture-\d{8}-\d{6}\.sub$")
            self.assertEqual(manual, "manual-ev1527-A5C3F1.sub")
            self.app.refresh_saved()
            self.app.refresh_send()
            for name in (raw, manual):
                self.assertIn(name, self.app.saved_files)
                self.assertIn(name, self.app.send_files)

    def test_startup_migration_flattens_and_rescues_old_dir(self):
        with tempfile.TemporaryDirectory() as td:
            captures = os.path.join(
                td, ".brickhub", "data", "brickrf", "captures")
            old = os.path.join(td, "app", "captures")
            # <=0.4.2 orphans, exactly as found on the device
            for base, stamp in ((captures, "20261227-192959"),
                                (old, "20261227-192651")):
                path = os.path.join(
                    base, "princeton",
                    "ev1527-C73201-%s.sub" % stamp)
                os.makedirs(os.path.dirname(path))
                subfile.save_sub(path, 433920000,
                                 encode_ev1527(0xC73201))
            raw = os.path.join(captures, "capture-20261227-192731.sub")
            subfile.save_sub(raw, 433920000, [350, -1050])
            appmod.CAPTURES_DIR = captures
            appmod.OLD_CAPTURES_DIR = old
            self.app._migrate_captures()
            self.app.refresh_saved()
            self.app.refresh_send()
            for name in ("capture-20261227-192731.sub",
                         "ev1527-C73201-20261227-192959.sub",
                         "ev1527-C73201-20261227-192651.sub"):
                self.assertIn(name, self.app.saved_files)
                self.assertIn(name, self.app.send_files)
            self.assertFalse(os.path.exists(
                os.path.join(captures, "princeton")))
            # second start: old-dir copy must not duplicate
            self.app._migrate_captures()
            self.assertEqual(
                len(subfile.list_sub_files(captures)), 3)


if __name__ == "__main__":
    unittest.main()
