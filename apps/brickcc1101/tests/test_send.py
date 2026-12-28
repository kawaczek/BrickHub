import importlib.util
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("BRICKRF_SELFTEST", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@unittest.skipUnless(importlib.util.find_spec("pygame"),
                     "pygame not available")
class TestSendScreen(unittest.TestCase):
    def setUp(self):
        from brickrf import app as appmod
        from brickrf.subfile import save_sub
        from brickrf.transport import BrickRfClient, SimulatorTransport

        self.appmod = appmod
        self.tmp = tempfile.TemporaryDirectory()
        save_sub(os.path.join(self.tmp.name, "own-remote.sub"),
                 433920000, [350, -1050, 1050, -350] * 4,
                 preset="FuriHalSubGhzPreset2FSKDev476Async")
        appmod.CAPTURES_DIR = self.tmp.name
        self.transport = SimulatorTransport()
        self.app = appmod.BrickRF(client=BrickRfClient(self.transport))

    def tearDown(self):
        self.app.client.close()
        self.tmp.cleanup()

    def test_send_tile_in_menu(self):
        labels = [a for a, _b in self.appmod.MENU_ITEMS]
        self.assertIn("Send", labels)
        self.assertEqual(len(labels), len(self.appmod.SCREENS))
        self.assertEqual(self.appmod.SCREENS[labels.index("Send")], "send")

    def test_preset_from_sub_file(self):
        self.assertEqual(
            self.app.preset_for_sub("FuriHalSubGhzPresetOok650Async"),
            "AM650")
        self.assertEqual(
            self.app.preset_for_sub("FuriHalSubGhzPreset2FSKDev476Async"),
            "FM476")
        self.assertIsNone(self.app.preset_for_sub("SomethingElse"))
        self.assertIsNone(self.app.preset_for_sub(None))

    def test_transmit_send_status_flow(self):
        self.app.enter_screen("send")
        self.assertEqual(self.app.send_files, ["own-remote.sub"])
        self.assertIn("FM476", self.app.send_info)
        self.app.on_button(self.appmod.BTN_A)
        self.assertTrue(self.app.tx_busy)
        self.assertIn("Transmitting", self.app.tx_status)
        self.assertIn("SIMULATOR", self.app.tx_status)
        deadline = time.time() + 2
        while self.app.tx_busy and time.time() < deadline:
            self.app.handle_messages()
            time.sleep(0.02)
        self.assertFalse(self.app.tx_busy)
        self.assertIn("Sent OK", self.app.tx_status)
        self.assertEqual(len(self.transport.sent_tx), 1)

    def test_send_no_files_and_back(self):
        os.remove(os.path.join(self.tmp.name, "own-remote.sub"))
        self.app.enter_screen("send")
        self.app.on_button(self.appmod.BTN_A)
        self.assertFalse(self.app.tx_busy)
        self.assertIn("Nothing to send", self.app.tx_status)
        self.app.on_button(self.appmod.BTN_B)
        self.assertEqual(self.app.screen_name, "menu")
        self.assertTrue(self.app.running)


if __name__ == "__main__":
    unittest.main()
