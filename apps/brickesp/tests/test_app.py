import json
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ["BRICKESP_SELFTEST"] = "1"   # surface screen, no evdev

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from brickesp.app import (BTN_A, BTN_B, BTN_SELECT, BTN_START,
                          BTN_X, BrickESP)
from brickesp.settings import load_settings, save_settings
from brickesp.transport import BrickEspClient, SimulatorTransport


def pump(app, seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.handle_messages()
        time.sleep(0.02)


class FakeTransport:
    """Scripted board. info/features and per-command replies are
    set by subclasses; every command dict is recorded."""
    is_simulator = False
    name = "USB 303a:1001"
    INFO = {"type": "info", "fw": "BrickESP 0.4.0", "csi": True,
            "ble": True, "led": True, "temp": True, "ota": True,
            "espnow": True}

    def __init__(self):
        self._queue = []
        self.lines = []

    @property
    def commands(self):
        return [line["cmd"] for line in self.lines]

    def reply(self, msg):
        self._queue.append(json.dumps(msg))

    def write_line(self, line):
        msg = json.loads(line)
        self.lines.append(msg)
        self.on_command(msg)

    def on_command(self, msg):
        if msg["cmd"] in ("ping", "info"):
            self.reply(self.INFO)

    def read_line(self, timeout=0.1):
        if self._queue:
            return self._queue.pop(0)
        time.sleep(min(timeout, 0.05))
        return None

    def close(self):
        pass


class OldFirmwareTransport(FakeTransport):
    """Board without 0.4.0: info has none of the feature fields."""
    INFO = {"type": "info", "fw": "BrickCC1101 0.2.1",
            "cc1101": True}

    def on_command(self, msg):
        if msg["cmd"] in ("ping", "info"):
            self.reply(self.INFO)
        else:
            self.reply({"type": "error", "cmd": msg["cmd"],
                        "error": "unknown cmd"})


class FallbackTransport(FakeTransport):
    """Board that only knows csi_scan and temp_stream_start."""
    def on_command(self, msg):
        cmd = msg["cmd"]
        if cmd in ("ping", "info"):
            self.reply(self.INFO)
        elif cmd == "wifi_scan":
            self.reply({"type": "error", "cmd": cmd,
                        "error": "unknown cmd"})
        elif cmd == "csi_scan":
            self.reply({"type": "csi_scan", "networks": [
                {"ssid": "Home", "rssi": -50, "channel": 6,
                 "auth": "WPA2"}]})
        elif cmd == "temp_stream":
            self.reply({"type": "error", "cmd": cmd,
                        "error": "unknown cmd"})
        elif cmd == "temp_stream_start":
            self.reply({"type": "temp", "celsius": 36.5})


class AppTestCase(unittest.TestCase):
    def make_app(self, transport=None, settings=None):
        tmp = tempfile.mkdtemp(prefix="brickesp-app-test-")
        self.settings_path = os.path.join(tmp, "settings.json")
        save_settings(settings or {
            "ssid": "SIMULATOR-WIFI", "password": "secret123",
            "ota_url": "https://example.invalid/fw.bin",
            "espnow_channel": 6, "led_preset": 0, "led_mode": "on",
            "led_brightness": 50, "scan_mode": "ble"},
            self.settings_path)
        self.transport = transport or SimulatorTransport(
            ble_interval=0.02, temp_interval=0.02, ota_interval=0.01)
        app = BrickESP(client=BrickEspClient(self.transport),
                       settings_path=self.settings_path)
        self.addCleanup(app.shutdown)
        pump(app, 0.4)
        return app


class TestNavigation(AppTestCase):
    def test_b_never_exits(self):
        app = self.make_app()
        for screen in ("menu", "scan", "led", "temp", "ota", "chat",
                       "help", "wifipick"):
            app.screen_name = screen
            app.on_button(BTN_B)
            self.assertTrue(app.running, "B exited from %s" % screen)
        app.open_keyboard("password", "ota")
        app.on_button(BTN_B)
        self.assertTrue(app.running)
        self.assertEqual(app.screen_name, "ota")

    def test_select_start_is_the_exit(self):
        app = self.make_app()
        import pygame
        for btn in (BTN_SELECT, BTN_START):
            app.handle_event(pygame.event.Event(
                pygame.JOYBUTTONDOWN, button=btn))
        self.assertFalse(app.running)

    def test_entering_screens_starts_nothing(self):
        app = self.make_app()
        for screen in ("scan", "led", "temp", "chat", "help",
                       "menu"):
            app.go_to(screen)
        pump(app, 0.3)
        for cmd in ("ble_scan_start", "temp_stream", "espnow_start",
                    "ota_start", "wifi_scan"):
            self.assertNotIn(cmd, self.transport.commands)

    def test_leaving_screen_stops_stream(self):
        app = self.make_app()
        app.go_to("scan")
        self.assertTrue(app.start_ble())
        pump(app, 0.3)
        self.assertGreater(len(app.ble), 0)
        app.go_to("menu")
        self.assertIn("ble_scan_stop", self.transport.commands)

        app.go_to("temp")
        self.assertTrue(app.start_temp())
        pump(app, 0.3)
        app.go_to("menu")
        self.assertFalse(app.temp_wanted)

        app.go_to("chat")
        self.assertTrue(app.start_chat())
        # typing a message is a sub-screen: ESP-NOW keeps running
        app.open_keyboard("chat", "chat")
        self.assertTrue(app.chat_wanted)
        app.keyboard_key("BACK")
        app.go_to("menu")
        self.assertIn("espnow_stop", self.transport.commands)

    def test_shutdown_stops_everything(self):
        app = self.make_app()
        app.go_to("scan")
        app.start_ble()
        app.shutdown()
        self.assertIn("ble_scan_stop", self.transport.commands)


class TestOldFirmware(AppTestCase):
    def test_flash_message_and_nothing_sent(self):
        app = self.make_app(transport=OldFirmwareTransport())
        self.assertIsNotNone(app.support)
        self.assertIn("Flash firmware 0.4.0", app.message)
        app.go_to("scan")
        self.assertFalse(app.start_ble())
        self.assertIn("Flash firmware 0.4.0", app.message)
        self.assertFalse(app.start_wifi_scan())
        self.assertFalse(app.send_led())
        self.assertFalse(app.start_temp())
        self.assertFalse(app.start_chat())
        app.ota_sel = 3
        self.assertFalse(app.start_ota())
        for cmd in ("ble_scan_start", "wifi_scan", "led",
                    "temp_stream", "espnow_start", "ota_start"):
            self.assertNotIn(cmd, self.transport.commands)


class TestOtaAndChat(AppTestCase):
    def test_ota_two_step(self):
        app = self.make_app()
        app.go_to("ota")
        app.ota_sel = 3
        self.assertFalse(app.start_ota())       # first press arms
        self.assertTrue(app.ota_armed)
        self.assertNotIn("ota_start", self.transport.commands)
        self.assertTrue(app.start_ota())        # second press sends
        self.assertIn("ota_start", self.transport.commands)
        pump(app, 1.5)
        self.assertEqual(app.ota_pct, 100)
        self.assertFalse(app.ota_running)

    def test_ota_validation(self):
        app = self.make_app(settings={"ssid": "", "password": "",
                                      "ota_url": "not-a-url"})
        app.go_to("ota")
        self.assertFalse(app.start_ota())
        self.assertFalse(app.ota_armed)
        app.settings["ssid"] = "Home"
        self.assertFalse(app.start_ota())       # bad URL
        self.assertNotIn("ota_start", self.transport.commands)

    def test_chat_send_requires_running_draft_kept(self):
        app = self.make_app()
        app.go_to("chat")
        self.assertFalse(app.send_chat("hej"))
        self.assertEqual(app.chat_draft, "hej")
        self.assertTrue(app.start_chat())
        pump(app, 0.2)
        self.assertTrue(app.send_chat(app.chat_draft))
        pump(app, 0.4)
        self.assertEqual(len(app.chat), 2)      # mine + SIM peer
        self.assertTrue(app.chat[0]["mine"])

    def test_chat_channel_locked_while_running(self):
        app = self.make_app()
        app.go_to("chat")
        app.set_chat_channel(1)
        self.assertEqual(app.settings["espnow_channel"], 7)
        app.start_chat()
        app.set_chat_channel(1)
        self.assertEqual(app.settings["espnow_channel"], 7)
        app.stop_chat()
        app.set_chat_channel(-1)
        self.assertEqual(app.settings["espnow_channel"], 6)


class TestLedAndKeyboard(AppTestCase):
    def test_led_brightness_scaling_sent(self):
        app = self.make_app()                   # Red, 50%
        app.go_to("led")
        self.assertTrue(app.send_led())
        pump(app, 0.2)
        self.assertEqual(self.transport.led_state,
                         {"r": 128, "g": 0, "b": 0, "mode": "on"})
        app.on_button(BTN_X)                    # quick off
        pump(app, 0.2)
        self.assertEqual(self.transport.led_state["mode"], "off")

    def test_keyboard_password_masked_and_saved(self):
        app = self.make_app()
        app.go_to("ota")
        app.open_keyboard("password", "ota")
        app.kb_text = "newsecret"
        self.assertNotIn("newsecret", repr(app._state_signature()))
        app.keyboard_key("OK")
        self.assertEqual(app.screen_name, "ota")
        self.assertEqual(load_settings(self.settings_path)
                         ["password"], "newsecret")
        self.assertNotIn("newsecret", app.message)


class TestFallbacks(AppTestCase):
    def test_wifi_scan_falls_back_to_csi_scan(self):
        app = self.make_app(transport=FallbackTransport())
        app.go_to("scan")
        app.set_scan_mode("wifi")
        self.assertTrue(app.start_wifi_scan())
        pump(app, 0.5)
        self.assertIn("csi_scan", self.transport.commands)
        self.assertEqual([n["ssid"] for n in app.networks], ["Home"])
        self.assertFalse(app.wifi_busy)

    def test_temp_stream_suffix_fallback(self):
        app = self.make_app(transport=FallbackTransport())
        app.go_to("temp")
        self.assertTrue(app.start_temp())
        pump(app, 0.5)
        self.assertIn("temp_stream_start", self.transport.commands)
        self.assertEqual(app.temp.last, 36.5)
        app.go_to("menu")                       # stop uses suffix too
        self.assertIn("temp_stream_stop", self.transport.commands)


if __name__ == "__main__":
    unittest.main()
