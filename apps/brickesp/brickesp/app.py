# -*- coding: utf-8 -*-
"""BrickESP — ESP32-S3 board toolbox on the Trimui Brick
(Knulli, 1024x768), firmware 0.4.0 over USB CDC JSON lines.

Screens (tile menu): Scan (BLE device list / Wi-Fi list +
channel chart), LED (colour presets, mode, brightness), Temp
(big value + history chart), OTA (SSID/password/URL + progress),
ESP-NOW Chat, Help. SSID picking and text entry reuse the
BrickCSI scan list + on-screen keyboard.

Everything runs only on explicit Start: entering a screen never
starts a scan/stream, and leaving a screen stops what it started
(ble_scan_stop / temp_stream stop / espnow_stop; OTA has no stop
command and keeps running on the board). Controls: D-pad
move/change, A select/start-stop, B back (NEVER exits), X/Y
context actions, SELECT+START is the only way out. The Wi-Fi
password is shown only as **** and never logged. No board on
USB = clearly labeled SIMULATOR; a board whose info lacks the
0.4.0 feature fields gets an honest "Flash firmware 0.4.0".
"""
import time

import pygame

from . import ui
from .config import (APP_NAME, APP_VERSION, BORDER, CHAT_MAX,
                     CHAT_TEXT_MAX, GREEN, H, LED_MODES, LED_PRESETS,
                     MUTED, NO_FW_MESSAGE, ORANGE, PANEL, PANEL_SEL,
                     RED, SELFTEST, TEXT, W)
from .input import InputReader
from .protocol import (error_text, feature_support, firmware_current,
                       format_info, is_scan_reply, mask_password,
                       parse_ble_device, parse_espnow, parse_networks,
                       parse_ota_pct, parse_temp)
from .scan import BleTable, TempHistory, channel_chart, \
    quietest_channel
from .settings import led_rgb, load_settings, save_settings
from .transport import BrickEspClient, SimulatorTransport, \
    open_transport, try_real_transport

BTN_A, BTN_B, BTN_X, BTN_Y = 5, 4, 6, 7
BTN_L1, BTN_R1, BTN_MENU, BTN_START, BTN_SELECT = 8, 9, 12, 13, 14

MENU_COLS = 2
MENU_ITEMS = ("scan", "led", "temp", "ota", "chat", "help")
OTA_ROWS = 4            # SSID, Password, URL, Start OTA
WIFI_TIMEOUT = 8.0      # s to wait for a wifi_scan reply

KEYBOARD_ROWS = [
    list("1234567890"),
    list("qwertyuiop"),
    list("asdfghjkl-_"),
    list("zxcvbnm.@#!"),
    ["SPACE", "DEL", "Aa", "OK", "BACK"],
]
KB_LIMITS = {"ssid": 64, "password": 128, "ota_url": 256,
             "chat": CHAT_TEXT_MAX}
KB_TITLES = {"ssid": "Type Wi-Fi SSID",
             "password": "Type Wi-Fi password",
             "ota_url": "Type OTA firmware URL",
             "chat": "Type ESP-NOW message"}

FOOTERS = {
    "menu": "D-pad move   A select   SELECT+START exit",
    "scan": "A start/stop scan   Left/right BLE/Wi-Fi   Y clear/rescan   B back   SELECT+START exit",
    "led": "Up/down section   Left/right change   A send to board   X off   B back   SELECT+START exit",
    "temp": "A start/stop stream   X read once   Y clear history   B back   SELECT+START exit",
    "ota": "D-pad choose   A edit/start   X type SSID/info   Y clear password   B back   SELECT+START exit",
    "chat": "A start/stop ESP-NOW   X type message   Left/right channel   B back   SELECT+START exit",
    "wifipick": "D-pad choose   A use network   X type manually   Y rescan   B back   SELECT+START exit",
    "keyboard": "D-pad move   A type   X delete   Y space   B cancel   SELECT+START exit",
    "help": "B back   SELECT+START exit",
}


class BrickESP:
    def __init__(self, client=None, settings_path=None):
        if SELFTEST:
            pygame.font.init()
            self.joysticks = []
            self.W, self.H = W, H
            self.screen = pygame.Surface((W, H))
        else:
            pygame.font.init()
            pygame.joystick.init()
            self.joysticks = [pygame.joystick.Joystick(i)
                              for i in range(pygame.joystick.get_count())]
            for js in self.joysticks:
                js.init()
            try:
                pygame.display.init()
                info = pygame.display.Info()
                w = info.current_w if info.current_w > 0 else W
                h = info.current_h if info.current_h > 0 else H
            except pygame.error:
                w, h = W, H
            self.screen = pygame.display.set_mode((w, h))
            pygame.display.set_caption(APP_NAME)
            pygame.mouse.set_visible(False)
            self.W, self.H = w, h
        self.fonts = ui.Fonts()
        self.running = True
        self.screen_name = "menu"
        self.menu_sel = 0
        self.message = ""
        self.message_color = MUTED
        self._buttons_down = set()
        self.reader = InputReader() if not SELFTEST else None
        self._tile_scroll = (None, 0)
        self._last_sig = None
        self._last_draw_at = 0.0
        self._last_draw_screen = None
        self._axis_state = {}

        self.settings_path = settings_path
        self.settings = load_settings(settings_path)

        self.client = client or BrickEspClient(open_transport())
        self.fw_text = "board: waiting for info..."
        self.support = None     # None unknown, else {feature: bool}
        self.client.send("ping")
        self._reconnect_at = time.time() + 3.0
        self._ping_at = time.time() + 2.0

        # Scan state: nothing scans until the user presses A
        self.ble = BleTable()
        self.ble_wanted = False
        self.ble_running = False
        self.scan_sel = 0
        self.networks = []
        self.wifi_busy = False
        self._wifi_deadline = 0.0
        self._wifi_fallback = False   # csi_scan retry already used

        # LED state
        self.led_sel = 0        # 0 presets, 1 mode, 2 brightness
        self.led_dirty = True   # settings not sent to board yet
        self.led_sent = ""

        # Temp state
        self.temp = TempHistory()
        self.temp_wanted = False
        self.temp_running = False
        self._temp_fallback = False

        # OTA state
        self.ota_sel = 0
        self.ota_pct = None
        self.ota_running = False
        self.ota_armed = False
        self.ota_info = {}
        self.ota_error = ""

        # ESP-NOW chat state
        self.chat = []          # {mac, text, rssi, mine}
        self.chat_wanted = False
        self.chat_running = False
        self.chat_scroll = 0    # rows scrolled up from the bottom
        self.chat_draft = ""

        # keyboard state
        self.kb_field = None    # ssid | password | ota_url | chat
        self.kb_return = "ota"
        self.kb_text = ""
        self.kb_row = 1
        self.kb_col = 0
        self.kb_shift = False

    # ------------------------------------------------------------ helpers
    def status_text(self):
        if self.client.disconnected:
            return "USB LOST - reconnecting..."
        if self.client.is_simulator:
            return "SIMULATOR - no board"
        return self.client.name

    def say(self, text, color=MUTED):
        self.message = text
        self.message_color = color

    def _save(self):
        try:
            save_settings(self.settings, self.settings_path)
        except OSError as exc:
            self.say("Could not save settings: %s" % exc, RED)

    def require(self, feature):
        """Gate a start action on the board's info. Unknown info:
        try anyway (the board will answer). Known-missing feature
        (old firmware): honest message, nothing sent."""
        if self.support is not None and not self.support.get(feature):
            self.say("%s to enable %s on this board"
                     % (NO_FW_MESSAGE, feature), ORANGE)
            return False
        return True

    def maybe_reconnect(self):
        """Board plugged in after app start (or replugged): swap the
        simulator/dead client for the real USB board automatically."""
        if SELFTEST:
            return
        if not (self.client.is_simulator or self.client.disconnected):
            return
        if time.time() < self._reconnect_at:
            return
        self._reconnect_at = time.time() + 3.0
        old = self.client
        if not old.is_simulator:
            try:
                old.close()
            except Exception:
                pass
            self.client = BrickEspClient(SimulatorTransport())
            self._reset_board_state()
        transport = try_real_transport()
        if transport is None:
            return
        self.client = BrickEspClient(transport)
        self._reset_board_state()
        self.client.send("ping")
        self.say("Board connected on USB", GREEN)
        if old.is_simulator:
            try:
                old.close()
            except Exception:
                pass

    def _reset_board_state(self):
        self.support = None
        self.fw_text = "board: waiting for info..."
        self.ble_wanted = self.ble_running = False
        self.temp_wanted = self.temp_running = False
        self.chat_wanted = self.chat_running = False
        self.wifi_busy = False
        self.ota_running = False
        self.ota_armed = False

    # ------------------------------------------------------------ navigation
    def go_to(self, screen):
        """Switch screens, stopping whatever the screen being left
        started. Keyboard/wifipick are sub-screens: going there
        (to type a chat message / pick an SSID) stops nothing."""
        cur = self.screen_name
        if screen not in ("keyboard", "wifipick"):
            if cur == "scan" and screen != "scan":
                self.stop_ble()
            if cur == "temp" and screen != "temp":
                self.stop_temp()
            if cur == "chat" and screen != "chat":
                self.stop_chat()
            if cur == "ota" and screen != "ota":
                self.ota_armed = False
        self.screen_name = screen
        if screen == "ota" and cur != "ota":
            self.request_ota_info()

    # ------------------------------------------------------------ scan control
    @property
    def scan_mode(self):
        return self.settings["scan_mode"]

    def set_scan_mode(self, mode):
        if mode == self.scan_mode:
            return
        if mode == "wifi":
            self.stop_ble()
        self.settings["scan_mode"] = mode
        self._save()
        self.scan_sel = 0

    def start_ble(self):
        if self.ble_wanted:
            return True
        if not self.require("ble"):
            return False
        self.ble.clear()
        self.scan_sel = 0
        if not self.client.send("ble_scan_start"):
            self.say("Could not send ble_scan_start (USB link?)", RED)
            return False
        self.ble_wanted = True
        self.say("BLE scanning... A stops", MUTED)
        return True

    def stop_ble(self, quiet=False):
        if not (self.ble_wanted or self.ble_running):
            return
        self.client.send("ble_scan_stop")
        self.ble_wanted = False
        self.ble_running = False
        if not quiet:
            self.say("BLE scan stopped (%d device(s) seen)"
                     % len(self.ble), MUTED)

    def start_wifi_scan(self):
        # info has no separate "wifi" flag: wifi_scan belongs to
        # the 0.4.0 feature set, so refuse only a board whose info
        # shows none of those features (older firmware).
        if self.support is not None and not any(self.support.values()):
            self.say("%s to enable wifi_scan on this board"
                     % NO_FW_MESSAGE, ORANGE)
            return False
        self.wifi_busy = True
        self._wifi_fallback = False
        self._wifi_deadline = time.time() + WIFI_TIMEOUT
        self.say("Scanning Wi-Fi networks...", MUTED)
        if not self.client.send("wifi_scan"):
            self.wifi_busy = False
            self.say("Wi-Fi scan failed (USB link?)", RED)
            return False
        return True

    # ------------------------------------------------------------ LED control
    def send_led(self):
        if not self.require("led"):
            return False
        r, g, b = led_rgb(self.settings)
        mode = self.settings["led_mode"]
        if not self.client.send("led", r=r, g=g, b=b, mode=mode):
            self.say("Could not send led (USB link?)", RED)
            return False
        label = LED_PRESETS[self.settings["led_preset"]][0]
        self.led_dirty = False
        self.led_sent = "%s %s %d%% (r%d g%d b%d)" % (
            label, mode, self.settings["led_brightness"], r, g, b)
        self.say("LED sent: %s" % self.led_sent, GREEN)
        return True

    # ------------------------------------------------------------ temp control
    def start_temp(self):
        if self.temp_wanted:
            return True
        if not self.require("temp"):
            return False
        self._temp_fallback = False
        if not self.client.send("temp_stream", action="start"):
            self.say("Could not send temp_stream (USB link?)", RED)
            return False
        self.temp_wanted = True
        self.say("Temperature stream starting... A stops", MUTED)
        return True

    def stop_temp(self, quiet=False):
        if not (self.temp_wanted or self.temp_running):
            return
        if self._temp_fallback:
            self.client.send("temp_stream_stop")
        else:
            self.client.send("temp_stream", action="stop")
        self.temp_wanted = False
        self.temp_running = False
        if not quiet:
            self.say("Temperature stream stopped", MUTED)

    def read_temp_once(self):
        if not self.require("temp"):
            return False
        return self.client.send("temp")

    # ------------------------------------------------------------ OTA control
    def request_ota_info(self):
        if self.support is not None and not self.support.get("ota"):
            return False
        return self.client.send("ota_info")

    def start_ota(self):
        """Two-step: first A arms (with the restart warning on
        screen), second A actually sends ota_start."""
        if self.ota_running:
            self.say("OTA already running (%d%%)" % (self.ota_pct or 0),
                     ORANGE)
            return False
        if not self.require("ota"):
            return False
        if not self.settings["ssid"]:
            self.say("Pick a Wi-Fi SSID first (row 1)", ORANGE)
            self.ota_sel = 0
            return False
        url = self.settings["ota_url"]
        if not url.startswith(("http://", "https://")):
            self.say("Set an http(s) firmware URL first (row 3)",
                     ORANGE)
            self.ota_sel = 2
            return False
        if not self.ota_armed:
            self.ota_armed = True
            self.say("Board will download, flash and RESTART. "
                     "Press A again to start OTA.", ORANGE)
            return False
        self.ota_armed = False
        self.ota_error = ""
        self.ota_pct = 0
        ok = self.client.send("ota_start",
                              ssid=self.settings["ssid"],
                              password=self.settings["password"],
                              url=url)
        if not ok:
            self.ota_pct = None
            self.say("Could not send ota_start (USB link?)", RED)
            return False
        self.ota_running = True
        self.say("OTA started on %s..." % self.settings["ssid"], MUTED)
        return True

    # ------------------------------------------------------------ chat control
    def start_chat(self):
        if self.chat_wanted:
            return True
        if not self.require("espnow"):
            return False
        channel = self.settings["espnow_channel"]
        if not self.client.send("espnow_start", channel=channel):
            self.say("Could not send espnow_start (USB link?)", RED)
            return False
        self.chat_wanted = True
        self.say("ESP-NOW starting on channel %d... A stops" % channel,
                 MUTED)
        return True

    def stop_chat(self, quiet=False):
        if not (self.chat_wanted or self.chat_running):
            return
        self.client.send("espnow_stop")
        self.chat_wanted = False
        self.chat_running = False
        if not quiet:
            self.say("ESP-NOW stopped", MUTED)

    def send_chat(self, text):
        text = (text or "").strip()
        if not text:
            return False
        if not (self.chat_wanted or self.chat_running):
            self.chat_draft = text
            self.say("ESP-NOW is stopped - press A to start, "
                     "draft kept", ORANGE)
            return False
        if not self.client.send("espnow_send", text=text):
            self.chat_draft = text
            self.say("Could not send espnow_send (USB link?)", RED)
            return False
        self.chat.append({"mac": "me", "text": text, "rssi": 0.0,
                          "mine": True})
        self.chat = self.chat[-CHAT_MAX:]
        self.chat_scroll = 0
        self.chat_draft = ""
        return True

    def set_chat_channel(self, step):
        if self.chat_wanted or self.chat_running:
            self.say("Stop ESP-NOW (A) before changing channel",
                     ORANGE)
            return
        channel = self.settings["espnow_channel"] + step
        self.settings["espnow_channel"] = max(1, min(13, channel))
        self._save()

    # ------------------------------------------------------------ messages
    def handle_messages(self):
        for msg in self.client.poll():
            kind = msg.get("type")
            if kind == "info":
                self.fw_text = format_info(msg)
                self.support = feature_support(msg)
                if firmware_current(msg) is False:
                    self.say("%s - this board has no 0.4.0 features"
                             % NO_FW_MESSAGE, ORANGE)
            elif kind in ("ble", "ble_device"):
                device = parse_ble_device(msg)
                if device is not None and self.ble_wanted:
                    self.ble.feed(device)
            elif kind == "ble_scan_started":
                self.ble_running = True
            elif kind == "ble_scan_stopped":
                self.ble_running = False
                self.ble_wanted = False
            elif is_scan_reply(msg):
                found = parse_networks(msg)
                if kind in ("csi_network", "wifi_network"):
                    known = {(n["ssid"], n["channel"])
                             for n in self.networks}
                    self.networks.extend(
                        n for n in found
                        if (n["ssid"], n["channel"]) not in known)
                    self.networks.sort(key=lambda n: -n["rssi"])
                else:
                    if found or not kind.endswith("_done"):
                        self.networks = found
                    self.wifi_busy = False
                self.scan_sel = max(
                    0, min(self.scan_sel,
                           max(0, len(self.networks) - 1)))
                if self.screen_name in ("scan", "wifipick") \
                        and not self.wifi_busy:
                    self.say("%d network(s) found" % len(self.networks)
                             if self.networks else
                             "No networks found", MUTED)
            elif kind == "led":
                self.led_dirty = False
            elif kind == "temp":
                celsius = parse_temp(msg)
                if celsius is not None:
                    self.temp.feed(celsius)
            elif kind == "temp_stream":
                self.temp_running = msg.get("action") == "start" \
                    and self.temp_wanted
            elif kind == "ota":
                pct = parse_ota_pct(msg)
                if pct is not None:
                    self.ota_pct = pct
                    self.ota_running = pct < 100
                    if pct >= 100:
                        self.say("OTA complete - board restarts with "
                                 "the new firmware", GREEN)
            elif kind == "ota_info":
                self.ota_info = dict(
                    (k, v) for k, v in msg.items() if k != "type")
            elif kind == "espnow":
                entry = parse_espnow(msg)
                if entry is not None:
                    self.chat.append(entry)
                    self.chat = self.chat[-CHAT_MAX:]
                    if self.chat_scroll:
                        self.chat_scroll += 1
            elif kind == "espnow_started":
                self.chat_running = True
                self.say("ESP-NOW running on channel %s"
                         % msg.get("channel",
                                   self.settings["espnow_channel"]),
                         GREEN)
            elif kind == "espnow_stopped":
                self.chat_running = False
                self.chat_wanted = False
            elif kind == "espnow_sent":
                pass            # own message already shown on send
            elif kind == "error":
                self._handle_error(msg)

    def _handle_error(self, msg):
        cmd = msg.get("cmd") or ""
        text = error_text(msg)
        if cmd == "wifi_scan" and self.wifi_busy \
                and not self._wifi_fallback:
            # older naming: retry once as csi_scan (BrickCSI era)
            self._wifi_fallback = True
            self._wifi_deadline = time.time() + WIFI_TIMEOUT
            if self.client.send("csi_scan"):
                self.say("wifi_scan refused, retrying as csi_scan...",
                         ORANGE)
                return
            self.wifi_busy = False
        elif cmd in ("wifi_scan", "csi_scan"):
            self.wifi_busy = False
            self.say("Wi-Fi scan refused: %s" % text, RED)
        elif cmd == "temp_stream" and not self._temp_fallback:
            # try the suffix form temp_stream_start/stop once
            self._temp_fallback = True
            alt = "temp_stream_start" if self.temp_wanted \
                else "temp_stream_stop"
            if self.client.send(alt):
                return
            self.temp_wanted = False
            self.say("Temperature stream refused: %s" % text, RED)
        elif cmd in ("temp_stream_start", "temp_stream_stop", "temp"):
            self.temp_wanted = False
            self.temp_running = False
            self.say("Temperature refused: %s" % text, RED)
        elif cmd == "ble_scan_start":
            self.ble_wanted = False
            self.ble_running = False
            self.say("BLE scan refused: %s" % text, RED)
        elif cmd == "ota_start":
            self.ota_running = False
            self.ota_armed = False
            self.ota_error = text
            self.say("OTA failed: %s" % text, RED)
        elif cmd == "ota_info":
            self.ota_info = {}
            self.say("ota_info refused: %s" % text, ORANGE)
        elif cmd == "espnow_start":
            self.chat_wanted = False
            self.chat_running = False
            self.say("ESP-NOW refused: %s" % text, RED)
        elif cmd == "espnow_send":
            self.say("ESP-NOW send failed: %s" % text, RED)
        elif cmd == "led":
            self.led_dirty = True
            self.say("LED refused: %s" % text, RED)
        elif self.client.disconnected:
            self._reset_board_state()
            self.say("USB link lost - reconnecting...", RED)
        else:
            self.say("Board error: %s" % text, RED)

    # ------------------------------------------------------------ menu
    def menu_items(self):
        st = self.settings
        led_label = LED_PRESETS[st["led_preset"]][0]
        last_temp = self.temp.last
        return [
            ("Scan", "BLE devices and Wi-Fi networks + channel chart",
             "BLE scanning, %d seen" % len(self.ble)
             if self.ble_wanted else
             "%s mode, stopped" % self.scan_mode.upper(), "scan"),
            ("LED", "Board LED colour presets, mode, brightness",
             "%s %s %d%%" % (led_label, st["led_mode"],
                             st["led_brightness"]), "led"),
            ("Temp", "Board temperature, big value + history chart",
             "%.1f C, streaming" % last_temp
             if self.temp_wanted and last_temp is not None else
             "%.1f C" % last_temp if last_temp is not None
             else "no reading yet", "temp"),
            ("OTA", "Update board firmware over Wi-Fi",
             "OTA %d%%" % self.ota_pct if self.ota_running
             else st["ssid"] or "no SSID set", "ota"),
            ("ESP-NOW Chat", "Chat with other ESP-NOW boards",
             "channel %d, %s" % (st["espnow_channel"],
                                 "running" if self.chat_wanted
                                 else "stopped"), "chat"),
            ("Help", "What each screen does, button map",
             "v%s" % APP_VERSION, "help"),
        ]

    def enter_menu_item(self, index):
        self.go_to(MENU_ITEMS[index])

    # ------------------------------------------------------------ keyboard
    def open_keyboard(self, field, return_to):
        self.kb_field = field
        self.kb_return = return_to
        if field == "chat":
            self.kb_text = self.chat_draft
        else:
            self.kb_text = self.settings[field]
        self.kb_row, self.kb_col, self.kb_shift = 1, 0, False
        self.go_to("keyboard")

    def open_wifi_pick(self):
        self.scan_sel = 0
        self.go_to("wifipick")
        self.start_wifi_scan()

    def keyboard_rows(self):
        rows = []
        for row in KEYBOARD_ROWS[:-1]:
            if self.kb_shift:
                rows.append([c.upper() if c.isalpha() else c
                             for c in row])
            else:
                rows.append(list(row))
        rows.append(list(KEYBOARD_ROWS[-1]))
        return rows

    def keyboard_key(self, label):
        if label == "SPACE":
            self._kb_append(" ")
        elif label == "DEL":
            self.kb_text = self.kb_text[:-1]
        elif label == "Aa":
            self.kb_shift = not self.kb_shift
        elif label == "OK":
            field, text = self.kb_field, self.kb_text
            self.kb_field = None
            self.kb_text = ""
            if field == "chat":
                self.go_to("chat")
                self.send_chat(text)
            else:
                self.settings[field] = text.strip() \
                    if field in ("ssid", "ota_url") else text
                self._save()
                self.say("%s saved" % {"ssid": "SSID",
                                       "password": "Password",
                                       "ota_url": "OTA URL"}[field],
                         GREEN)
                self.go_to(self.kb_return)
        elif label == "BACK":
            self.kb_field = None
            self.kb_text = ""
            self.go_to(self.kb_return)
        else:
            self._kb_append(label)

    def _kb_append(self, text):
        limit = KB_LIMITS.get(self.kb_field, 128)
        if len(self.kb_text) < limit:
            self.kb_text += text

    # ------------------------------------------------------------ input
    def on_button(self, btn):
        name = self.screen_name
        if btn == BTN_B:
            # B = back, NEVER exits the app
            if name == "keyboard":
                self.keyboard_key("BACK")
            elif name == "wifipick":
                self.go_to("ota")
            elif name in ("scan", "led", "temp", "ota", "chat",
                          "help"):
                self.go_to("menu")
            return
        if name == "menu":
            if btn == BTN_A:
                self.enter_menu_item(self.menu_sel)
        elif name == "scan":
            if btn == BTN_A:
                if self.scan_mode == "ble":
                    if self.ble_wanted:
                        self.stop_ble()
                    else:
                        self.start_ble()
                else:
                    self.start_wifi_scan()
            elif btn == BTN_X:
                self.set_scan_mode(
                    "wifi" if self.scan_mode == "ble" else "ble")
            elif btn == BTN_Y:
                if self.scan_mode == "ble":
                    self.ble.clear()
                    self.scan_sel = 0
                else:
                    self.start_wifi_scan()
            elif btn in (BTN_L1, BTN_R1):
                self.set_scan_mode(
                    "wifi" if self.scan_mode == "ble" else "ble")
        elif name == "led":
            if btn == BTN_A:
                self.send_led()
            elif btn == BTN_X:
                self.settings["led_mode"] = "off"
                self._save()
                self.send_led()
        elif name == "temp":
            if btn == BTN_A:
                if self.temp_wanted:
                    self.stop_temp()
                else:
                    self.start_temp()
            elif btn == BTN_X:
                self.read_temp_once()
            elif btn == BTN_Y:
                self.temp.clear()
        elif name == "ota":
            if btn == BTN_A:
                self.ota_action()
            elif btn == BTN_X:
                if self.ota_sel == 0:
                    self.open_keyboard("ssid", "ota")
                else:
                    self.request_ota_info()
            elif btn == BTN_Y and self.ota_sel == 1:
                self.settings["password"] = ""
                self._save()
                self.say("Password cleared", MUTED)
        elif name == "chat":
            if btn == BTN_A:
                if self.chat_wanted:
                    self.stop_chat()
                else:
                    self.start_chat()
            elif btn == BTN_X:
                self.open_keyboard("chat", "chat")
            elif btn == BTN_Y:
                self.chat = []
                self.chat_scroll = 0
            elif btn == BTN_L1:
                self.set_chat_channel(-1)
            elif btn == BTN_R1:
                self.set_chat_channel(1)
        elif name == "wifipick":
            if btn == BTN_A and self.networks:
                net = self.networks[self.scan_sel]
                if net["ssid"] != "(hidden)":
                    self.settings["ssid"] = net["ssid"]
                    self._save()
                    self.say("SSID set to %s" % net["ssid"], GREEN)
                    self.go_to("ota")
            elif btn == BTN_X:
                self.open_keyboard("ssid", "ota")
            elif btn == BTN_Y:
                self.start_wifi_scan()
        elif name == "keyboard":
            if btn == BTN_A:
                rows = self.keyboard_rows()
                self.keyboard_key(rows[self.kb_row][self.kb_col])
            elif btn == BTN_X:
                self.keyboard_key("DEL")
            elif btn == BTN_Y:
                self.keyboard_key("SPACE")

    def ota_action(self):
        row = self.ota_sel
        self.ota_armed = self.ota_armed and row == 3
        if row == 0:
            self.open_wifi_pick()
        elif row == 1:
            self.open_keyboard("password", "ota")
        elif row == 2:
            self.open_keyboard("ota_url", "ota")
        elif row == 3:
            self.start_ota()

    def adjust_led(self, step):
        st = self.settings
        if self.led_sel == 0:
            st["led_preset"] = (st["led_preset"] + step) \
                % len(LED_PRESETS)
        elif self.led_sel == 1:
            idx = LED_MODES.index(st["led_mode"])
            st["led_mode"] = LED_MODES[(idx + step) % len(LED_MODES)]
        else:
            st["led_brightness"] = max(
                0, min(100, st["led_brightness"] + step * 5))
        self.led_dirty = True
        self._save()

    def on_dpad(self, dx, dy):
        name = self.screen_name
        if name == "menu":
            if dx:
                self.menu_sel = (self.menu_sel + dx) % len(MENU_ITEMS)
            if dy:
                self.menu_sel = (self.menu_sel + dy * MENU_COLS) \
                    % len(MENU_ITEMS)
        elif name == "scan":
            if dx:
                self.set_scan_mode(
                    "wifi" if self.scan_mode == "ble" else "ble")
            if dy:
                count = len(self.ble) if self.scan_mode == "ble" \
                    else len(self.networks)
                if count:
                    self.scan_sel = (self.scan_sel + dy) % count
        elif name == "led":
            if dy:
                self.led_sel = (self.led_sel + dy) % 3
            if dx:
                self.adjust_led(dx)
        elif name == "ota":
            if dy:
                self.ota_sel = (self.ota_sel + dy) % OTA_ROWS
                if self.ota_sel != 3:
                    self.ota_armed = False
        elif name == "chat":
            if dx:
                self.set_chat_channel(dx)
            if dy:
                max_scroll = max(0, len(self.chat) - 1)
                self.chat_scroll = max(
                    0, min(max_scroll, self.chat_scroll - dy))
        elif name == "wifipick":
            if dy and self.networks:
                self.scan_sel = (self.scan_sel + dy) \
                    % len(self.networks)
        elif name == "keyboard":
            rows = self.keyboard_rows()
            if dy:
                self.kb_row = (self.kb_row + dy) % len(rows)
                self.kb_col = min(self.kb_col,
                                  len(rows[self.kb_row]) - 1)
            if dx:
                self.kb_col = (self.kb_col + dx) \
                    % len(rows[self.kb_row])

    def poll_evdev(self):
        if not self.reader or not self.reader.available:
            return
        for kind, *rest in self.reader.poll():
            if kind == "button" and rest[1]:
                self._buttons_down.add(rest[0])
                if BTN_SELECT in self._buttons_down and \
                        BTN_START in self._buttons_down:
                    self.running = False
                    return
                self.on_button(rest[0])
            elif kind == "button":
                self._buttons_down.discard(rest[0])
            elif kind == "dpad" and (rest[0] or rest[1]):
                self.on_dpad(rest[0], rest[1])

    def handle_event(self, event):
        if self.reader and self.reader.available and event.type in (
                pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP,
                pygame.JOYHATMOTION, pygame.JOYAXISMOTION):
            return
        if event.type == pygame.JOYBUTTONDOWN:
            self._buttons_down.add(event.button)
            if BTN_SELECT in self._buttons_down \
                    and BTN_START in self._buttons_down:
                self.running = False
                return
            self.on_button(event.button)
        elif event.type == pygame.JOYBUTTONUP:
            self._buttons_down.discard(event.button)
        elif event.type == pygame.JOYHATMOTION:
            dx, dy = event.value
            if dx or dy:
                self.on_dpad(dx, -dy)
        elif event.type == pygame.JOYAXISMOTION and event.axis in (0, 1):
            direction = 1 if event.value > 0.5 else \
                -1 if event.value < -0.5 else 0
            if direction and self._axis_state.get(event.axis) != direction:
                if event.axis == 0:
                    self.on_dpad(direction, 0)
                else:
                    self.on_dpad(0, direction)
            self._axis_state[event.axis] = direction
        elif event.type == pygame.KEYDOWN:
            keymap = {pygame.K_RETURN: BTN_A, pygame.K_z: BTN_A,
                      pygame.K_ESCAPE: BTN_B, pygame.K_b: BTN_B,
                      pygame.K_x: BTN_X, pygame.K_y: BTN_Y}
            if event.key == pygame.K_UP:
                self.on_dpad(0, -1)
            elif event.key == pygame.K_DOWN:
                self.on_dpad(0, 1)
            elif event.key == pygame.K_LEFT:
                self.on_dpad(-1, 0)
            elif event.key == pygame.K_RIGHT:
                self.on_dpad(1, 0)
            elif event.key in keymap:
                self.on_button(keymap[event.key])
        elif event.type == pygame.QUIT:
            self.running = False

    # ------------------------------------------------------------ drawing
    def _draw_message(self, y=None):
        if not self.message:
            return
        surf, _ = ui.fit_text([self.fonts.md, self.fonts.sm],
                              self.message, self.W - 80,
                              self.message_color)
        self.screen.blit(surf, (40, self.H - 92 if y is None else y))

    def _sim_note(self, x, y):
        if self.client.is_simulator:
            surf = self.fonts.sm.render(
                "SIMULATOR data - not a real measurement", True, ORANGE)
            self.screen.blit(surf, (x, y))

    def _fw_warning(self, x, y):
        if self.support is not None and not any(self.support.values()):
            surf = self.fonts.lg.render(NO_FW_MESSAGE, True, ORANGE)
            self.screen.blit(surf, (x, y))
            return True
        return False

    def draw(self):
        name = self.screen_name
        if name == "menu":
            ui.draw_header(self, "ESP32-S3 board toolbox")
            ui.draw_tiles(self, self.menu_items(), self.menu_sel,
                          cols=MENU_COLS, top=92, tile_h=176)
            self._draw_message(self.H - 92)
        elif name == "scan":
            self._draw_scan()
        elif name == "led":
            self._draw_led()
        elif name == "temp":
            self._draw_temp()
        elif name == "ota":
            self._draw_ota()
        elif name == "chat":
            self._draw_chat()
        elif name == "wifipick":
            self._draw_wifipick()
        elif name == "keyboard":
            self._draw_keyboard()
        elif name == "help":
            self._draw_help()
        ui.draw_footer(self, FOOTERS[name])

    def _draw_tabs(self, labels, active, top=84):
        s, f = self.screen, self.fonts
        x = 40
        for i, label in enumerate(labels):
            surf = f.lg.render(label, True, TEXT)
            w = surf.get_width() + 44
            pygame.draw.rect(s, PANEL_SEL if i == active else PANEL,
                             (x, top, w, 44), border_radius=10)
            if i != active:
                pygame.draw.rect(s, BORDER, (x, top, w, 44), 1,
                                 border_radius=10)
            s.blit(surf, (x + 22, top + 7))
            x += w + 16
        return x

    def _draw_scan(self):
        ui.draw_header(self, "Scan")
        s, f = self.screen, self.fonts
        mode = self.scan_mode
        x = self._draw_tabs(["BLE", "Wi-Fi"],
                            0 if mode == "ble" else 1)
        if self.ble_wanted:
            status, col = "BLE SCANNING - %d device(s)" % len(self.ble), GREEN
        elif mode == "ble":
            status, col = "BLE stopped - A starts", MUTED
        elif self.wifi_busy:
            status, col = "Wi-Fi scanning...", ORANGE
        else:
            status, col = "%d network(s) - A rescans" % len(self.networks), MUTED
        s.blit(f.md.render(status, True, col), (x + 8, 94))
        if not self._fw_warning(40, 138):
            self._sim_note(40, 140)
        if mode == "ble":
            devices = self.ble.sorted()
            if not devices:
                ui.draw_lines(self, [
                    "No BLE devices yet.",
                    "",
                    "Press A to start the BLE scan;",
                    "devices appear here, strongest first.",
                    "Leaving this screen stops the scan.",
                ], top=200)
            else:
                rows = [("%s  %s" % (d["name"] or "(no name)", d["mac"]),
                         "%.0f dBm  %s  x%d" % (d["rssi"],
                                                d["adv_type"] or "-",
                                                d["seen"]), TEXT)
                        for d in devices]
                sel = max(0, min(self.scan_sel, len(rows) - 1))
                ui.draw_compact_rows(self, rows, sel, top=176,
                                     row_h=44, visible=9)
                chosen = devices[sel]
                y = 176 + 9 * 44 + 14
                label = f.md.render(
                    "Selected: %s  %.0f dBm"
                    % (chosen["name"] or chosen["mac"],
                       chosen["rssi"]), True, MUTED)
                s.blit(label, (40, y))
                ui.draw_rssi_bar(self, 40 + label.get_width() + 24,
                                 y + 8, chosen["rssi"], w=160, h=16)
        else:
            if self.wifi_busy and not self.networks:
                ui.draw_lines(self, ["Scanning Wi-Fi networks..."],
                              top=200)
            elif not self.networks:
                ui.draw_lines(self, [
                    "No Wi-Fi networks yet.",
                    "",
                    "Press A to scan; the list and the",
                    "channel 1-13 load chart appear here.",
                ], top=200)
            else:
                rows = [("%s  ch %s" % (n["ssid"],
                                        n["channel"] or "?"),
                         "%.0f dBm  %s" % (n["rssi"],
                                           n["auth"] or "-"), TEXT)
                        for n in self.networks]
                sel = max(0, min(self.scan_sel, len(rows) - 1))
                ui.draw_compact_rows(self, rows, sel, top=176,
                                     row_h=40, visible=5)
                ui.draw_channel_chart(
                    self, channel_chart(self.networks),
                    (40, 392, self.W - 80, 222))
                quiet = quietest_channel(self.networks)
                if quiet:
                    s.blit(f.sm.render(
                        "Quietest of 1/6/11: channel %d" % quiet,
                        True, GREEN), (40, 622))
        self._draw_message(self.H - 92)

    def _draw_led(self):
        ui.draw_header(self, "LED")
        s, f = self.screen, self.fonts
        st = self.settings
        if not self._fw_warning(40, 80):
            self._sim_note(40, 82)
        # preset swatches, 4 x 2
        s.blit(f.md.render("Colour preset", True,
                           TEXT if self.led_sel == 0 else MUTED),
               (40, 112))
        sw_w, sw_h, gap = 218, 74, 16
        for i, (label, r, g, b) in enumerate(LED_PRESETS):
            x = 40 + (i % 4) * (sw_w + gap)
            y = 146 + (i // 4) * (sw_h + 12)
            pygame.draw.rect(s, (r, g, b), (x, y, sw_w, sw_h),
                             border_radius=10)
            if i == st["led_preset"]:
                pygame.draw.rect(s, (255, 255, 255),
                                 (x - 3, y - 3, sw_w + 6, sw_h + 6),
                                 4 if self.led_sel == 0 else 2,
                                 border_radius=12)
            dark = (r * 0.3 + g * 0.59 + b * 0.11) > 140
            surf = f.md.render(label, True,
                               (20, 20, 20) if dark else TEXT)
            s.blit(surf, (x + (sw_w - surf.get_width()) // 2,
                          y + (sw_h - surf.get_height()) // 2))
        # mode pills
        mode_y = 146 + 2 * (sw_h + 12) + 16
        s.blit(f.md.render("Mode", True,
                           TEXT if self.led_sel == 1 else MUTED),
               (40, mode_y))
        x = 40
        for mode in LED_MODES:
            surf = f.lg.render(mode, True, TEXT)
            w = surf.get_width() + 52
            active = mode == st["led_mode"]
            pygame.draw.rect(s, PANEL_SEL if active else PANEL,
                             (x, mode_y + 36, w, 48), border_radius=10)
            if not active:
                pygame.draw.rect(s, BORDER,
                                 (x, mode_y + 36, w, 48), 1,
                                 border_radius=10)
            s.blit(surf, (x + 26, mode_y + 45))
            x += w + 16
        # brightness + preview
        bright_y = mode_y + 108
        s.blit(f.md.render("Brightness %d%%" % st["led_brightness"],
                           True, TEXT if self.led_sel == 2 else MUTED),
               (40, bright_y))
        ui.draw_progress(self, (40, bright_y + 36, 560, 34),
                         st["led_brightness"],
                         "%d%%" % st["led_brightness"])
        r, g, b = led_rgb(st)
        preview = (12, 12, 16) if st["led_mode"] == "off" else (r, g, b)
        pygame.draw.circle(s, preview, (760, bright_y + 52), 52)
        pygame.draw.circle(s, BORDER, (760, bright_y + 52), 52, 2)
        info = "r%d g%d b%d  %s" % (r, g, b, st["led_mode"])
        surf = f.mono.render(info, True, MUTED)
        s.blit(surf, (760 - surf.get_width() // 2, bright_y + 116))
        state = "changed - press A to send" if self.led_dirty \
            else "sent: %s" % self.led_sent
        s.blit(f.sm.render(state, True,
                           ORANGE if self.led_dirty else GREEN),
               (40, bright_y + 84))
        self._draw_message(self.H - 92)

    def _draw_temp(self):
        ui.draw_header(self, "Temperature")
        s, f = self.screen, self.fonts
        last = self.temp.last
        big = "%.1f C" % last if last is not None else "--.- C"
        col = TEXT if last is not None else MUTED
        s.blit(f.big.render(big, True, col), (40, 84))
        state = "STREAMING - A stops" if self.temp_wanted \
            else "stopped - A streams, X reads once"
        s.blit(f.md.render(state, True,
                           GREEN if self.temp_wanted else MUTED),
               (430, 100))
        if not self._fw_warning(430, 134):
            self._sim_note(430, 136)
        stats = self.temp.stats()
        if stats:
            line = "min %.1f   avg %.1f   max %.1f   (%d samples)" % (
                stats["min"], stats["avg"], stats["max"], stats["n"])
            s.blit(f.md.render(line, True, MUTED), (40, 162))
        ui.draw_temp_chart(self, list(self.temp.values),
                           (40, 212, self.W - 80, 402))
        self._draw_message(self.H - 92)

    def _draw_ota(self):
        ui.draw_header(self, "OTA firmware update")
        s, f = self.screen, self.fonts
        st = self.settings
        rows = [
            ("Wi-Fi SSID", st["ssid"] or "(not set)",
             "A: scan networks   X: type manually"),
            ("Wi-Fi password", mask_password(st["password"]),
             "A: type on keyboard   Y: clear (shown only as ****)"),
            ("Firmware URL", st["ota_url"] or "(not set)",
             "A: type http(s) URL of the .bin file"),
            ("Start OTA",
             "OTA %d%%" % self.ota_pct if self.ota_running
             else "press A again!" if self.ota_armed else "A: start",
             "Board downloads, flashes and RESTARTS"),
        ]
        ui.draw_rows(self, rows, self.ota_sel, top=96, row_h=78)
        warn_y = 96 + OTA_ROWS * 78 + 8
        if not self._fw_warning(40, warn_y):
            s.blit(f.sm.render(
                "Warning: during OTA the board is busy and then "
                "restarts. Do not unplug it.", True, ORANGE),
                (40, warn_y))
            self._sim_note(40, warn_y + 26)
        bar_y = warn_y + 56
        if self.ota_pct is not None:
            label = "OTA %d%%" % self.ota_pct
            if self.ota_pct >= 100:
                label = "OTA complete - board restarting"
            ui.draw_progress(self, (40, bar_y, self.W - 80, 52),
                             self.ota_pct, label)
        elif self.ota_error:
            surf, _ = ui.fit_text([f.md, f.sm],
                                  "Last OTA error: %s" % self.ota_error,
                                  self.W - 80, RED)
            s.blit(surf, (40, bar_y + 10))
        else:
            s.blit(f.md.render("No OTA running.", True, MUTED),
                   (40, bar_y + 10))
        if self.ota_info:
            info = "   ".join("%s: %s" % (k, v) for k, v
                               in sorted(self.ota_info.items()))
            surf, _ = ui.fit_text([f.mono, f.mono_sm],
                                  "ota_info  " + info, self.W - 80,
                                  MUTED)
            s.blit(surf, (40, bar_y + 66))
        self._draw_message(self.H - 92)

    def _draw_chat(self):
        ui.draw_header(self, "ESP-NOW Chat")
        s, f = self.screen, self.fonts
        st = self.settings
        state = "RUNNING" if self.chat_wanted else "stopped"
        col = GREEN if self.chat_wanted else MUTED
        s.blit(f.lg.render("Channel %d   %s" % (st["espnow_channel"],
                                                state),
                           True, col), (40, 84))
        hint = "A start/stop   X type   left/right channel (stopped)"
        s.blit(f.sm.render(hint, True, MUTED), (40, 122))
        if not self._fw_warning(560, 92):
            self._sim_note(560, 94)
        if not self.chat:
            ui.draw_lines(self, [
                "No messages yet.",
                "",
                "1. Pick a channel (left/right, all boards alike).",
                "2. Press A to start ESP-NOW.",
                "3. Press X and type a message.",
                "Leaving this screen stops ESP-NOW.",
            ], top=190)
        else:
            visible = 10
            end = len(self.chat) - self.chat_scroll
            end = max(1, min(len(self.chat), end))
            start = max(0, end - visible)
            rows = []
            for entry in self.chat[start:end]:
                who = "me" if entry["mine"] else entry["mac"]
                right = "" if entry["mine"] else \
                    "%.0f dBm" % entry["rssi"]
                rows.append(("%s: %s" % (who, entry["text"]), right,
                             GREEN if entry["mine"] else TEXT))
            ui.draw_compact_rows(self, rows, -1, top=162,
                                 row_h=44, visible=visible)
            if self.chat_scroll:
                s.blit(f.sm.render(
                    "scrolled up %d (down = newer)"
                    % self.chat_scroll, True, ORANGE), (40, 162 - 28))
        if self.chat_draft:
            surf, _ = ui.fit_text([f.md, f.sm],
                                  "Draft: %s" % self.chat_draft,
                                  self.W - 80, ORANGE)
            s.blit(surf, (40, self.H - 126))
        self._draw_message(self.H - 92)

    def _draw_wifipick(self):
        ui.draw_header(self, "Wi-Fi networks for OTA")
        if self.wifi_busy and not self.networks:
            ui.draw_lines(self, ["Scanning...", "",
                                 "X types the SSID manually instead."],
                          top=140)
        elif not self.networks:
            ui.draw_lines(self, [
                "No networks found (or scan not supported).", "",
                "Press X to type the SSID manually,",
                "Y to scan again, B to go back."], top=140)
        else:
            rows = [(net["ssid"],
                     "%.0f dBm  ch %s" % (net["rssi"],
                                          net["channel"] or "?"),
                     net["auth"] or " ") for net in self.networks[:7]]
            ui.draw_rows(self, rows, self.scan_sel, top=104, row_h=76)
        self._draw_message(self.H - 92)

    def _draw_keyboard(self):
        title = KB_TITLES.get(self.kb_field, "Type")
        ui.draw_header(self, title)
        if self.kb_field == "password":
            shown = "****  (%d characters)" % len(self.kb_text) \
                if self.kb_text else "(empty)"
        else:
            shown = self.kb_text or "(empty)"
        surf, _ = ui.fit_text([self.fonts.lg, self.fonts.md],
                              shown, self.W - 80, TEXT)
        self.screen.blit(surf, (40, 110))
        hint = "OK saves, BACK cancels. Password is never shown." \
            if self.kb_field == "password" else \
            "OK sends, BACK cancels." if self.kb_field == "chat" \
            else "OK saves, BACK cancels."
        self.screen.blit(self.fonts.sm.render(hint, True, MUTED),
                         (40, 156))
        ui.draw_keyboard(self, self.keyboard_rows(),
                         self.kb_row, self.kb_col, top=210)
        self._draw_message(self.H - 92)

    def _draw_help(self):
        ui.draw_header(self, "Help")
        ui.draw_lines(self, [
            "BrickESP is a toolbox for the ESP32-S3 board",
            "(firmware 0.4.0) over USB. Nothing runs on its own:",
            "every scan/stream starts with A and stops when you",
            "leave its screen (or press A again).",
            "",
            ("Scan: BLE devices strongest-first, or Wi-Fi list", TEXT),
            ("  with the channel 1-13 load chart (dots = 1/6/11).", TEXT),
            ("LED: colour preset + off/on/blink/auto + brightness,", TEXT),
            ("  A sends it to the board.", TEXT),
            ("Temp: board temperature stream + history chart.", TEXT),
            ("OTA: SSID/password/URL, then Start. The board", TEXT),
            ("  downloads, flashes and RESTARTS - do not unplug.", TEXT),
            ("ESP-NOW Chat: same channel on all boards, A starts,", TEXT),
            ("  X types a message.", TEXT),
            "",
            (NO_FW_MESSAGE + " if the board is older.", ORANGE),
            ("No board on USB: SIMULATOR demo data, labeled.", ORANGE),
            "",
            "D-pad move/change   A select/start-stop   B back",
            "(B never exits)   X/Y context   SELECT+START exit",
            "Password in settings.json (chmod 600), shown ****.",
        ], top=88, line_h=27)

    # ------------------------------------------------------------ loop
    def tick(self):
        """One loop step. Returns True when a frame was drawn.
        Rendering is economical: draw only when the visible state
        changed (streaming screens throttled to ~10 fps), plus a
        1 s refresh so clocks/staleness never look frozen."""
        self.maybe_reconnect()
        if not self.client.is_simulator and not self.client.disconnected \
                and self.support is None \
                and time.time() >= self._ping_at:
            self._ping_at = time.time() + 2.0
            self.client.send("ping")
        self.handle_messages()
        if self.wifi_busy and time.time() > self._wifi_deadline:
            self.wifi_busy = False
            if self.screen_name in ("scan", "wifipick") \
                    and not self.networks:
                self.say("Wi-Fi scan timed out", ORANGE)
        if self.ble_wanted:
            self.ble.prune()
            self.scan_sel = max(
                0, min(self.scan_sel, max(0, len(self.ble) - 1)))
        return self._draw_if_changed()

    def _state_signature(self):
        streaming = (self.screen_name == "scan" and self.ble_wanted) \
            or (self.screen_name == "temp" and self.temp_wanted) \
            or self.ota_running
        live_tick = int(time.time() * 10) if streaming else 0
        devices = self.ble.sorted()
        return (self.screen_name, self.menu_sel, self.scan_sel,
                self.scan_mode, self.ble_wanted, len(devices),
                tuple((d["mac"], int(d["rssi"]), d["name"])
                      for d in devices[:12]),
                self.wifi_busy, len(self.networks),
                tuple(n["ssid"] for n in self.networks[:8]),
                self.led_sel, self.led_dirty, self.led_sent,
                self.temp_wanted, len(self.temp.values),
                self.temp.last,
                self.ota_sel, self.ota_pct, self.ota_running,
                self.ota_armed, self.ota_error,
                tuple(sorted(self.ota_info.items())),
                self.chat_wanted, len(self.chat), self.chat_scroll,
                self.chat[-1]["text"] if self.chat else "",
                self.chat_draft,
                self.message, self.message_color, self.fw_text,
                tuple(sorted(self.support.items()))
                if self.support else None,
                tuple(sorted((k, v if k != "password"
                              else mask_password(v))
                             for k, v in self.settings.items())),
                self.kb_field, len(self.kb_text), self.kb_row,
                self.kb_col, self.kb_shift,
                self.kb_text if self.kb_field != "password" else "",
                self.client.disconnected, self.client.is_simulator,
                live_tick)

    def _draw_if_changed(self):
        sig = self._state_signature()
        now = time.time()
        if sig == self._last_sig and now - self._last_draw_at < 1.0:
            return False
        # throttle pure data updates on the same screen to ~10 fps;
        # navigation/selection changes draw immediately
        if self.screen_name == self._last_draw_screen \
                and now - self._last_draw_at < 0.1 \
                and sig != self._last_sig:
            return False
        self._last_sig = sig
        self._last_draw_at = now
        self._last_draw_screen = self.screen_name
        self.draw()
        return True

    def shutdown(self):
        """Leaving the app stops every stream it started."""
        for stop in (self.stop_ble, self.stop_temp, self.stop_chat):
            try:
                stop(quiet=True)
            except Exception:
                pass
        try:
            self.client.close()
        except Exception:
            pass
        if self.reader:
            self.reader.close()

    def run(self):
        clock = pygame.time.Clock()
        try:
            while self.running:
                for event in pygame.event.get():
                    self.handle_event(event)
                self.poll_evdev()
                if self.tick():
                    pygame.display.flip()
                clock.tick(30)
        finally:
            self.shutdown()
