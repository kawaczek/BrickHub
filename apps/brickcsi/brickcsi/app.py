# -*- coding: utf-8 -*-
"""BrickCSI — Wi-Fi CSI presence/motion sensing on the Trimui
Brick (Knulli, 1024x768). The ESP32-S3 board (firmware 0.3.0)
joins the chosen Wi-Fi network, pings it and streams CSI sample
summaries {t, rssi, amp_mean, amp_var, motion}; this app charts
motion + amp_var and shows PRESENT/CLEAR against a threshold.

Screens: menu tiles (Start/Stop CSI, Live, Settings, Help),
Live chart, Settings (SSID from csi_scan or typed, password via
on-screen keyboard, channel, ping_ms, threshold), Wi-Fi scan
list, on-screen keyboard, Help.

CSI runs only after an explicit Start; Stop (and leaving the
app) sends csi_stop. Controls: D-pad move/change, A select,
B back (NEVER exits), X/Y context actions, SELECT+START is the
only way out. The password is shown only as **** and never
logged. No board on USB = clearly labeled SIMULATOR; a board
whose info has no csi gets an honest firmware message.
"""
import time
from collections import deque

import pygame

from . import ui
from .config import (APP_NAME, APP_VERSION, GREEN, H, HISTORY_MAX,
                     MUTED, NO_CSI_MESSAGE, ORANGE, RED, SELFTEST,
                     TEXT, THRESHOLD_MAX, THRESHOLD_MIN,
                     THRESHOLD_STEP, W)
from .input import InputReader
from .presence import PresenceDetector
from .protocol import csi_supported, error_text, format_info, \
    mask_password, parse_csi_sample, parse_networks
from .settings import channel_label, load_settings, next_ping_ms, \
    save_settings
from .transport import BrickCsiClient, SimulatorTransport, \
    open_transport, try_real_transport

BTN_A, BTN_B, BTN_X, BTN_Y = 5, 4, 6, 7
BTN_L1, BTN_R1, BTN_MENU, BTN_START, BTN_SELECT = 8, 9, 12, 13, 14

MENU_COLS = 2
SETTINGS_ROWS = 5       # SSID, Password, Channel, Ping, Threshold
SCAN_TIMEOUT = 6.0      # s to wait for a csi_scan reply

KEYBOARD_ROWS = [
    list("1234567890"),
    list("qwertyuiop"),
    list("asdfghjkl-_"),
    list("zxcvbnm.@#!"),
    ["SPACE", "DEL", "Aa", "OK", "BACK"],
]

FOOTERS = {
    "menu": "D-pad move   A select   SELECT+START exit",
    "live": "A Start/Stop CSI   B back   SELECT+START exit",
    "settings": "D-pad choose/change   A edit   X type SSID   B back   SELECT+START exit",
    "scan": "D-pad choose   A use network   X type manually   B back   SELECT+START exit",
    "keyboard": "D-pad move   A type   X delete   Y space   B cancel   SELECT+START exit",
    "help": "B back   SELECT+START exit",
}


class BrickCSI:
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
        self._axis_state = {}

        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        self.settings_sel = 0

        self.client = client or BrickCsiClient(open_transport())
        self.fw_text = "board: waiting for info..."
        self.csi_ok = None          # None unknown, True/False known
        self.client.send("ping")
        self._reconnect_at = time.time() + 3.0
        self._ping_at = time.time() + 2.0

        # CSI state: nothing runs until the user presses Start
        self.csi_wanted = False     # Start pressed, not yet stopped
        self.csi_running = False    # board confirmed / samples flow
        self.samples = deque(maxlen=HISTORY_MAX)
        self.last_sample = None
        self.detector = PresenceDetector(self.settings["threshold"])

        # scan + keyboard state
        self.networks = []
        self.scan_sel = 0
        self.scan_busy = False
        self._scan_deadline = 0.0
        self.kb_field = None        # "ssid" | "password"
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
            # Close the dead transport BEFORE opening a new one so
            # both never fight over the CDC interfaces (BrickRF).
            try:
                old.close()
            except Exception:
                pass
            self.client = BrickCsiClient(SimulatorTransport())
            self._reset_csi_state()
        transport = try_real_transport()
        if transport is None:
            return
        self.client = BrickCsiClient(transport)
        self._reset_csi_state()
        self.client.send("ping")
        self.say("Board connected on USB", GREEN)
        if old.is_simulator:
            try:
                old.close()
            except Exception:
                pass

    def _reset_csi_state(self):
        self.csi_wanted = False
        self.csi_running = False
        self.csi_ok = None
        self.fw_text = "board: waiting for info..."
        self.scan_busy = False

    # ------------------------------------------------------------ CSI control
    def start_csi(self):
        if self.csi_wanted:
            return True
        if self.csi_ok is False:
            self.say(NO_CSI_MESSAGE, ORANGE)
            return False
        if not self.settings["ssid"]:
            self.say("Set a Wi-Fi SSID in Settings first", ORANGE)
            self.screen_name = "settings"
            self.settings_sel = 0
            return False
        self.samples.clear()
        self.last_sample = None
        self.detector.reset()
        self.detector.set_threshold(self.settings["threshold"])
        ok = self.client.send(
            "csi_start",
            ssid=self.settings["ssid"],
            password=self.settings["password"],
            channel=self.settings["channel"],
            ping_ms=self.settings["ping_ms"])
        if not ok:
            self.say("Could not send csi_start (USB link?)", RED)
            return False
        self.csi_wanted = True
        self.say("Starting CSI on %s (%s)..."
                 % (self.settings["ssid"],
                    channel_label(self.settings["channel"])), MUTED)
        return True

    def stop_csi(self, quiet=False):
        if not self.csi_wanted and not self.csi_running:
            return
        self.client.send("csi_stop")
        self.csi_wanted = False
        self.csi_running = False
        if not quiet:
            self.say("CSI stopped", MUTED)

    def toggle_csi(self):
        if self.csi_wanted or self.csi_running:
            self.stop_csi()
        else:
            self.start_csi()

    # ------------------------------------------------------------ messages
    def handle_messages(self):
        for msg in self.client.poll():
            kind = msg.get("type")
            if kind == "info":
                self.fw_text = format_info(msg)
                self.csi_ok = csi_supported(msg)
                if self.csi_ok is False:
                    self.say(NO_CSI_MESSAGE, ORANGE)
            elif kind == "csi":
                sample = parse_csi_sample(msg)
                if sample is not None:
                    self.csi_running = True
                    self.samples.append(sample)
                    self.last_sample = sample
                    self.detector.feed(sample["motion"])
            elif kind == "csi_started":
                self.csi_running = True
                self.say("CSI running on %s" % msg.get("ssid", "?"),
                         GREEN)
            elif kind == "csi_stopped":
                self.csi_running = False
                self.csi_wanted = False
            elif kind in ("csi_scan", "scan", "csi_network",
                          "csi_scan_done"):
                found = parse_networks(msg)
                if kind == "csi_network":
                    known = {n["ssid"] for n in self.networks}
                    self.networks.extend(
                        n for n in found if n["ssid"] not in known)
                    self.networks.sort(key=lambda n: -n["rssi"])
                else:
                    if found or kind != "csi_scan_done":
                        self.networks = found
                    self.scan_busy = False
                self.scan_sel = max(
                    0, min(self.scan_sel, max(0, len(self.networks) - 1)))
                if self.screen_name == "scan" and not self.scan_busy:
                    self.say("%d network(s) found" % len(self.networks)
                             if self.networks else
                             "No networks found - X types SSID manually",
                             MUTED)
            elif kind == "error":
                cmd = msg.get("cmd") or ""
                if cmd == "csi_scan":
                    # firmware without scan: fall back to typing
                    self.scan_busy = False
                    self.say("Scan not supported - type the SSID (X)",
                             ORANGE)
                elif cmd == "csi_start":
                    self.csi_wanted = False
                    self.csi_running = False
                    self.say("Board refused csi_start: %s"
                             % error_text(msg), RED)
                elif self.client.disconnected:
                    self.csi_running = False
                    self.say("USB link lost - reconnecting...", RED)
                else:
                    self.say("Board error: %s" % error_text(msg), RED)

    # ------------------------------------------------------------ screens
    def menu_items(self):
        running = self.csi_wanted or self.csi_running
        ssid = self.settings["ssid"] or "no SSID set"
        return [
            ("Stop CSI" if running else "Start CSI",
             "Stop sensing and release the radio" if running else
             "Join Wi-Fi and start CSI motion sensing",
             ssid if running else channel_label(self.settings["channel"]),
             "stop" if running else "start"),
            ("Live", "Motion chart, PRESENT/CLEAR, RSSI",
             self.detector.label if running else "not running", "live"),
            ("Settings", "Wi-Fi SSID/password, channel, ping, threshold",
             ssid, "settings"),
            ("Help", "What CSI sensing does, button map",
             "v%s" % APP_VERSION, "help"),
        ]

    def enter_menu_item(self, index):
        if index == 0:
            self.toggle_csi()
        elif index == 1:
            self.screen_name = "live"
        elif index == 2:
            self.screen_name = "settings"
        elif index == 3:
            self.screen_name = "help"

    def start_scan(self):
        """SSID picker: ask the board to scan; if the firmware has
        no csi_scan (error/timeout) the scan screen still offers
        manual typing, and X goes straight to the keyboard."""
        self.networks = []
        self.scan_sel = 0
        self.scan_busy = True
        self._scan_deadline = time.time() + SCAN_TIMEOUT
        self.screen_name = "scan"
        if self.csi_ok is False:
            self.scan_busy = False
            self.say(NO_CSI_MESSAGE + " - X types SSID manually", ORANGE)
            return
        self.say("Scanning Wi-Fi networks...", MUTED)
        if not self.client.send("csi_scan"):
            self.scan_busy = False
            self.say("Scan failed - X types SSID manually", ORANGE)

    def open_keyboard(self, field):
        self.kb_field = field
        self.kb_text = self.settings[field]
        self.kb_row, self.kb_col, self.kb_shift = 1, 0, False
        self.screen_name = "keyboard"

    def keyboard_rows(self):
        rows = []
        for row in KEYBOARD_ROWS[:-1]:
            if self.kb_shift:
                rows.append([c.upper() if c.isalpha() else c for c in row])
            else:
                rows.append(list(row))
        rows.append(list(KEYBOARD_ROWS[-1]))
        return rows

    def keyboard_key(self, label):
        if label == "SPACE":
            self.kb_text += " "
        elif label == "DEL":
            self.kb_text = self.kb_text[:-1]
        elif label == "Aa":
            self.kb_shift = not self.kb_shift
        elif label == "OK":
            self.settings[self.kb_field] = self.kb_text.strip() \
                if self.kb_field == "ssid" else self.kb_text
            self._save()
            self.say("%s saved" % ("SSID" if self.kb_field == "ssid"
                                   else "Password"), GREEN)
            self.kb_field = None
            self.kb_text = ""
            self.screen_name = "settings"
        elif label == "BACK":
            self.kb_field = None
            self.kb_text = ""
            self.screen_name = "settings"
        else:
            limit = 64 if self.kb_field == "ssid" else 128
            if len(self.kb_text) < limit:
                self.kb_text += label

    # ------------------------------------------------------------ input
    def on_button(self, btn):
        name = self.screen_name
        if btn == BTN_B:
            # B = back, NEVER exits the app
            if name == "keyboard":
                self.keyboard_key("BACK")
            elif name in ("live", "settings", "help"):
                self.screen_name = "menu"
            elif name == "scan":
                self.screen_name = "settings"
            return
        if name == "menu":
            if btn == BTN_A:
                self.enter_menu_item(self.menu_sel)
        elif name == "live":
            if btn == BTN_A:
                self.toggle_csi()
        elif name == "settings":
            if btn == BTN_A:
                self.settings_action()
            elif btn == BTN_X:
                self.open_keyboard("ssid")
            elif btn == BTN_Y and self.settings_sel == 1:
                self.settings["password"] = ""
                self._save()
                self.say("Password cleared", MUTED)
        elif name == "scan":
            if btn == BTN_A and self.networks:
                net = self.networks[self.scan_sel]
                self.settings["ssid"] = net["ssid"]
                if net["channel"]:
                    self.settings["channel"] = net["channel"]
                self._save()
                self.say("SSID set to %s" % net["ssid"], GREEN)
                self.screen_name = "settings"
            elif btn == BTN_X:
                self.open_keyboard("ssid")
            elif btn == BTN_Y:
                self.start_scan()
        elif name == "keyboard":
            if btn == BTN_A:
                rows = self.keyboard_rows()
                self.keyboard_key(rows[self.kb_row][self.kb_col])
            elif btn == BTN_X:
                self.keyboard_key("DEL")
            elif btn == BTN_Y:
                self.keyboard_key("SPACE")

    def settings_action(self):
        row = self.settings_sel
        if row == 0:
            self.start_scan()
        elif row == 1:
            self.open_keyboard("password")
        elif row == 2:
            self.adjust_setting(1)
        elif row == 3:
            self.adjust_setting(1)
        elif row == 4:
            self.adjust_setting(1)

    def adjust_setting(self, step):
        row = self.settings_sel
        if row == 2:
            self.settings["channel"] = \
                (self.settings["channel"] + step) % 14
        elif row == 3:
            self.settings["ping_ms"] = next_ping_ms(
                self.settings["ping_ms"], step)
        elif row == 4:
            value = self.settings["threshold"] + step * THRESHOLD_STEP
            value = max(THRESHOLD_MIN, min(THRESHOLD_MAX,
                                           round(value, 2)))
            self.settings["threshold"] = value
            self.detector.set_threshold(value)
        else:
            return
        self._save()

    def on_dpad(self, dx, dy):
        name = self.screen_name
        if name == "menu":
            if dx:
                self.menu_sel = (self.menu_sel + dx) % 4
            if dy:
                self.menu_sel = (self.menu_sel + dy * MENU_COLS) % 4
        elif name == "settings":
            if dy:
                self.settings_sel = (self.settings_sel + dy) % SETTINGS_ROWS
            if dx:
                self.adjust_setting(dx)
        elif name == "scan":
            if dy and self.networks:
                self.scan_sel = (self.scan_sel + dy) % len(self.networks)
        elif name == "keyboard":
            rows = self.keyboard_rows()
            if dy:
                self.kb_row = (self.kb_row + dy) % len(rows)
                self.kb_col = min(self.kb_col, len(rows[self.kb_row]) - 1)
            if dx:
                self.kb_col = (self.kb_col + dx) % len(rows[self.kb_row])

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
            # fallback D-pad axes (evdev is the primary path)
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

    def draw(self):
        name = self.screen_name
        if name == "menu":
            ui.draw_header(self, "Wi-Fi CSI presence sensing")
            ui.draw_tiles(self, self.menu_items(), self.menu_sel,
                          cols=MENU_COLS, top=96, tile_h=250)
            self._draw_message(self.H - 92)
        elif name == "live":
            self._draw_live()
        elif name == "settings":
            self._draw_settings()
        elif name == "scan":
            self._draw_scan()
        elif name == "keyboard":
            self._draw_keyboard()
        elif name == "help":
            self._draw_help()
        ui.draw_footer(self, FOOTERS[name])

    def _draw_live(self):
        ui.draw_header(self, "Live CSI motion")
        s, f = self.screen, self.fonts
        running = self.csi_wanted or self.csi_running
        present = self.detector.present
        badge = self.detector.label if running else "STOPPED"
        col = GREEN if (running and present) else \
            MUTED if not running else ORANGE
        surf = f.big.render(badge, True, col)
        s.blit(surf, (40, 80))
        last = self.last_sample or {}
        rate = self.detector.samples_per_second()
        if self.csi_ok is False:
            warn = f.lg.render(NO_CSI_MESSAGE, True, ORANGE)
            s.blit(warn, (430, 96))
        elif self.client.is_simulator:
            warn = f.md.render("SIMULATOR data - not a real measurement",
                               True, ORANGE)
            s.blit(warn, (430, 102))
        # two stat columns under the badge, measured to fit
        left = [
            "SSID: %s (%s)" % (self.settings["ssid"] or "-",
                                channel_label(self.settings["channel"])),
            "RSSI: %s dBm   Samples: %.1f/s"
            % (("%.0f" % last["rssi"]) if last else "-", rate),
        ]
        right = [
            "motion: %.2f (threshold %.2f)"
            % (last.get("motion", 0.0), self.settings["threshold"]),
            "amp_mean: %.1f   amp_var: %.1f   ping: %d ms"
            % (last.get("amp_mean", 0.0), last.get("amp_var", 0.0),
               self.settings["ping_ms"]),
        ]
        for i, line in enumerate(left):
            surf2, _ = ui.fit_text([f.md, f.sm], line, 460, TEXT)
            s.blit(surf2, (40, 156 + i * 34))
        for i, line in enumerate(right):
            surf2, _ = ui.fit_text([f.md, f.sm], line, 460, MUTED)
            s.blit(surf2, (self.W - 40 - surf2.get_width(),
                           156 + i * 34))
        ui.draw_chart(self, list(self.samples),
                      self.settings["threshold"],
                      (40, 240, self.W - 80, 404))
        self._draw_message(self.H - 92)

    def _draw_settings(self):
        ui.draw_header(self, "Settings")
        st = self.settings
        rows = [
            ("Wi-Fi SSID", st["ssid"] or "(not set)",
             "A: scan networks   X: type manually"),
            ("Wi-Fi password", mask_password(st["password"]),
             "A: type on keyboard   Y: clear (shown only as ****)"),
            ("Channel", channel_label(st["channel"]),
             "Left/right: Auto or 1-13"),
            ("Ping interval", "%d ms" % st["ping_ms"],
             "Left/right: how often the board pings"),
            ("Motion threshold", "%.2f" % st["threshold"],
             "Left/right: lower = more sensitive (PRESENT sooner)"),
        ]
        ui.draw_rows(self, rows, self.settings_sel, top=104, row_h=88)
        note = "Saved to settings.json next to the app (chmod 600)."
        self.screen.blit(self.fonts.sm.render(note, True, MUTED),
                         (40, 104 + SETTINGS_ROWS * 88 + 6))
        self._draw_message(self.H - 92)

    def _draw_scan(self):
        ui.draw_header(self, "Wi-Fi networks")
        if self.scan_busy:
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
                     "%d dBm  ch %s" % (net["rssi"],
                                        net["channel"] or "?"),
                     net["auth"] or " ") for net in self.networks[:7]]
            ui.draw_rows(self, rows, self.scan_sel, top=104, row_h=76)
        self._draw_message(self.H - 92)

    def _draw_keyboard(self):
        title = "Type Wi-Fi SSID" if self.kb_field == "ssid" \
            else "Type Wi-Fi password"
        ui.draw_header(self, title)
        shown = self.kb_text if self.kb_field == "ssid" \
            else mask_password(self.kb_text)
        if self.kb_field == "password" and self.kb_text:
            shown = "****  (%d characters)" % len(self.kb_text)
        surf, _ = ui.fit_text([self.fonts.lg, self.fonts.md],
                              shown or "(empty)", self.W - 80, TEXT)
        self.screen.blit(surf, (40, 110))
        hint = "OK saves, BACK cancels. Password is never shown." \
            if self.kb_field == "password" else "OK saves, BACK cancels."
        self.screen.blit(self.fonts.sm.render(hint, True, MUTED),
                         (40, 156))
        ui.draw_keyboard(self, self.keyboard_rows(),
                         self.kb_row, self.kb_col, top=210)
        self._draw_message(self.H - 92)

    def _draw_help(self):
        ui.draw_header(self, "Help")
        ui.draw_lines(self, [
            "BrickCSI senses movement through Wi-Fi CSI (Channel",
            "State Information): the ESP32-S3 board joins your Wi-Fi,",
            "pings it, and watches how the radio channel changes.",
            "A person moving nearby makes motion/amp_var jump.",
            "",
            ("PRESENT = smoothed motion at/above the threshold,", TEXT),
            ("CLEAR = below 70% of it (hysteresis, no flapping).", TEXT),
            "",
            "1. Settings: pick SSID (scan or type), type password,",
            "   channel Auto/1-13, ping interval, threshold.",
            "2. Start CSI, then watch the Live chart.",
            "3. Stop CSI releases the radio; leaving the app stops too.",
            "",
            ("Board without CSI: " + NO_CSI_MESSAGE + ".", ORANGE),
            ("No board on USB: SIMULATOR demo data, labeled as such.", ORANGE),
            "",
            "D-pad move/change   A select   B back (never exits)",
            "X/Y context actions   SELECT+START exit (only way out)",
            "Password lives in settings.json (chmod 600), shown ****.",
        ], top=96, line_h=31)

    # ------------------------------------------------------------ loop
    def tick(self):
        """One loop step. Returns True when a frame was drawn.
        Rendering is economical: draw only when the visible state
        changed, plus a ~10 fps animation tick on the Live chart
        while CSI is running."""
        self.maybe_reconnect()
        if not self.client.is_simulator and not self.client.disconnected \
                and self.client.info is None \
                and time.time() >= self._ping_at:
            self._ping_at = time.time() + 2.0
            self.client.send("ping")
        self.handle_messages()
        if self.scan_busy and time.time() > self._scan_deadline:
            self.scan_busy = False
            if self.screen_name == "scan" and not self.networks:
                self.say("Scan timed out - X types SSID manually",
                         ORANGE)
        return self._draw_if_changed()

    def _state_signature(self):
        live_tick = int(time.time() * 10) \
            if self.screen_name == "live" and \
            (self.csi_wanted or self.csi_running) else 0
        return (self.screen_name, self.menu_sel, self.settings_sel,
                self.scan_sel, self.scan_busy, len(self.networks),
                self.message, self.message_color, self.fw_text,
                self.csi_wanted, self.csi_running, self.csi_ok,
                self.detector.present, self.detector.samples,
                tuple(sorted((k, v if k != "password"
                              else mask_password(v))
                             for k, v in self.settings.items())),
                self.kb_field, len(self.kb_text), self.kb_row,
                self.kb_col, self.kb_shift,
                self.kb_text if self.kb_field == "ssid" else "",
                self.client.disconnected, self.client.is_simulator,
                live_tick)

    def _draw_if_changed(self):
        sig = self._state_signature()
        now = time.time()
        if sig == self._last_sig and now - self._last_draw_at < 1.0:
            return False
        self._last_sig = sig
        self._last_draw_at = now
        self.draw()
        return True

    def shutdown(self):
        """Leaving the app always stops CSI on the board."""
        try:
            self.stop_csi(quiet=True)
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
