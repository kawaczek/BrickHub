import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brickrf import subfile


class TestSubFile(unittest.TestCase):
    def test_roundtrip(self):
        timings = [350, -1050, 1050, -350] * 10
        text = subfile.dumps_sub(433920000, timings)
        freq, parsed = subfile.loads_sub(text)
        self.assertEqual(freq, 433920000)
        self.assertEqual(parsed, timings)

    def test_header_is_flipper_style(self):
        text = subfile.dumps_sub(315000000, [100, -100])
        self.assertIn("Filetype: Flipper SubGhz RAW File", text)
        self.assertIn("Protocol: RAW", text)
        self.assertIn("Frequency: 315000000", text)

    def test_long_timings_wrap(self):
        timings = [100, -100] * 600
        text = subfile.dumps_sub(433920000, timings)
        raw_lines = [l for l in text.splitlines()
                     if l.startswith("RAW_Data:")]
        self.assertGreater(len(raw_lines), 1)
        for line in raw_lines:
            self.assertLessEqual(len(line.split()) - 1, 512)
        self.assertEqual(subfile.loads_sub(text)[1], timings)

    def test_parse_flipper_file(self):
        text = ("Filetype: Flipper SubGhz RAW File\nVersion: 1\n"
                "Frequency: 433920000\n"
                "Preset: FuriHalSubGhzPresetOok650Async\n"
                "Protocol: RAW\nRAW_Data: 350 -10850 1050 -350\n")
        freq, timings = subfile.loads_sub(text)
        self.assertEqual((freq, timings),
                         (433920000, [350, -10850, 1050, -350]))

    def test_rejects_non_raw(self):
        text = ("Frequency: 433920000\nProtocol: Princeton\n"
                "RAW_Data: 1 -1\n")
        with self.assertRaises(subfile.SubFileError):
            subfile.loads_sub(text)

    def test_rejects_missing_data(self):
        with self.assertRaises(subfile.SubFileError):
            subfile.loads_sub("Frequency: 433920000\nProtocol: RAW\n")

    def test_save_load_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.sub")
            subfile.save_sub(path, 868300000, [200, -200])
            self.assertEqual(subfile.load_sub(path), (868300000, [200, -200]))
            self.assertEqual(subfile.list_sub_files(tmp), ["a.sub"])
            self.assertEqual(subfile.list_sub_files(tmp + "/nope"), [])

    def test_safe_filename(self):
        self.assertEqual(subfile.safe_filename("my capture!"), "my_capture.sub")
        self.assertEqual(subfile.safe_filename("x.sub"), "x.sub")


if __name__ == "__main__":
    unittest.main()
