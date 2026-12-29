# -*- coding: utf-8 -*-
"""BrickTerm - diagnostic terminal for the TrimUI Brick.

Tiles: Local terminal, SSH leszy, Packages, Help. On-screen
keyboard, command history, quick commands. Only the safe
allowlist in runner.py executes. B goes back, SELECT+START exits.
"""
import json
import os
import time

import pygame

from . import packages, runner, ui
from .config import (APP_VERSION, H, HISTORY_PATH, QUICK_COMMANDS,
                     SSH_HOST, SSH_USER, W)
from .input import InputReader

BTN_B, BTN_A, BTN_X, BTN_Y = 4, 5, 6, 7
BTN_L1, BTN_R1 = 8, 9
BTN_START, BTN_SELECT = 13, 14

KEY_ROWS = [
    list("1234567890-"),
    list("qwertyuiop"),
    list("asdfghjkl/"),
    list("zxcvbnm._"),
    ["SPACE", "DEL", "HIST", "RUN", "BACK"],
]

MENU = [
    ("Local terminal", "Safe diagnostic commands on this Brick",
     "allowlist only"),
    ("SSH leszy", "Safe commands on the home server over LAN",
     "%s@%s" % (SSH_USER, SSH_HOST)),
    ("Packages", "Installed BrickHub apps and catalog size",
     "install via BrickHub"),
    ("Help", "Keys, safe list and package sources", "read me"),
]


class App:
    def __init__(self, screen=None):
        pygame.init()
        pygame.font.init()
        self.screen = screen or pygame.display.set_mode((W, H))
        self.W, self.H = W, H
        self.fonts = ui.Fonts()
        self.input = InputReader()
        self.screen_name = "menu"
        self.sel = 0
        self.mode = "local"          # local | ssh
        self.command = ""
        self.output = ["BrickTerm %s - safe diagnostics only."
                       % APP_VERSION,
                       "Pick a quick command with Y, or type and RUN."]
        self.kb_row, self.kb_col = 1, 0
        self.quick_sel = 0
        self.show_quick = False
        self.history = self._load_history()
        self.hist_idx = None
        self.source_text = "source: local Brick / LAN leszy"
        self._dirty = True
        self._last_draw = 0.0

    # -- state -------------------------------------------------
    def status_text(self):
        return "BrickTerm %s" % APP_VERSION

    def _load_history(self):
        try:
            with open(HISTORY_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            return [str(x) for x in data][-50:]
        except (OSError, ValueError):
            return []

    def _save_history(self):
        try:
            with open(HISTORY_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.history[-50:], fh)
        except OSError:
            pass

    # -- actions -----------------------------------------------
    def run_command(self, command):
        command = command.strip()
        if not command:
            return
        if command not in self.history:
            self.history.append(command)
            self._save_history()
        self.hist_idx = None
        self.output = ["$ %s" % command]
        if self.mode == "ssh":
            self.output += runner.run_ssh(command, SSH_HOST, SSH_USER)
        else:
            self.output += runner.run_local(command)
        self._dirty = True

    def open_tile(self, idx):
        if idx == 0:
            self.mode, self.screen_name = "local", "term"
        elif idx == 1:
            self.mode, self.screen_name = "ssh", "term"
            self.output = ["SSH %s@%s (key auth, LAN only)"
                           % (SSH_USER, SSH_HOST),
                           "Type a safe command and RUN, Y = quick list."]
        elif idx == 2:
            self.screen_name = "packages"
        else:
            self.screen_name = "help"
        self._dirty = True

    # -- input ---------------------------------------------------
    def handle_button(self, idx):
        if self.screen_name == "menu":
            if idx == BTN_A:
                self.open_tile(self.sel)
        elif self.screen_name == "term":
            if idx == BTN_B:
                if self.show_quick:
                    self.show_quick = False
                else:
                    self.screen_name = "menu"
            elif idx == BTN_Y:
                self.show_quick = not self.show_quick
            elif idx == BTN_A:
                if self.show_quick:
                    cmd = QUICK_COMMANDS[self.quick_sel][0]
                    self.show_quick = False
                    self.command = cmd
                    self.run_command(cmd)
                else:
                    self.press_key()
            elif idx == BTN_X:
                self.command = self.command[:-1]
        else:  # packages / help
            if idx == BTN_B:
                self.screen_name = "menu"
        self._dirty = True

    def handle_dpad(self, dx, dy):
        if self.screen_name == "menu":
            if dy:
                self.sel = (self.sel + dy * 2) % len(MENU)
            if dx:
                self.sel = (self.sel + dx) % len(MENU)
        elif self.screen_name == "term" and self.show_quick:
            if dy:
                self.quick_sel = (self.quick_sel + dy) % \
                    len(QUICK_COMMANDS)
        elif self.screen_name == "term":
            if dy:
                self.kb_row = max(0, min(len(KEY_ROWS) - 1,
                                         self.kb_row + dy))
                self.kb_col = min(self.kb_col,
                                  len(KEY_ROWS[self.kb_row]) - 1)
            if dx:
                self.kb_col = (self.kb_col + dx) % \
                    len(KEY_ROWS[self.kb_row])
        self._dirty = True

    def press_key(self):
        label = KEY_ROWS[self.kb_row][self.kb_col]
        if label == "SPACE":
            self.command += " "
        elif label == "DEL":
            self.command = self.command[:-1]
        elif label == "HIST":
            if self.history:
                if self.hist_idx is None:
                    self.hist_idx = len(self.history) - 1
                else:
                    self.hist_idx = max(0, self.hist_idx - 1)
                self.command = self.history[self.hist_idx]
        elif label == "RUN":
            self.run_command(self.command)
        elif label == "BACK":
            self.screen_name = "menu"
        else:
            self.command += label

    # -- drawing -------------------------------------------------
    def draw(self):
        if self.screen_name == "menu":
            ui.draw_header(self, "diagnostic terminal")
            ui.draw_tiles(self, MENU, self.sel, cols=2, top=96,
                          tile_h=240)
            ui.draw_footer(
                self, "D-pad choose  A open  SELECT+START exit  "
                      "safe commands only, own device/LAN")
        elif self.screen_name == "term":
            title = "SSH leszy" if self.mode == "ssh" else "Local"
            ui.draw_header(self, title)
            lines = self.output[-9:]
            ui.draw_lines(self, lines, top=84, mono=True, line_h=26)
            ui.draw_lines(self, ["$ " + self.command + "_"],
                          top=84 + 9 * 26 + 6, mono=True, line_h=26)
            if self.show_quick:
                rows = [(c, d, None) for c, d in QUICK_COMMANDS]
                ui.draw_compact_rows(self, rows, self.quick_sel,
                                     top=120, row_h=46, visible=10)
            else:
                ui.draw_keyboard(self, KEY_ROWS, self.kb_row,
                                 self.kb_col, top=372)
            ui.draw_footer(
                self, "D-pad keys  A press  X delete  Y quick list  "
                      "B back  SELECT+START exit")
        elif self.screen_name == "packages":
            ui.draw_header(self, "packages")
            rows = packages.installed_apps()
            ui.draw_lines(self, [
                "Installed BrickHub apps: %d   catalog entries: %d"
                % (len(rows), packages.catalog_count()),
                "Install / update / uninstall: BrickHub Store tab,",
                "or tools/brickpkg.py over SSH (see docs).",
                "External tools: Entware in /userdata/entware",
                "(opkg install nmap tcpdump iperf3 ...).",
            ], top=84, line_h=32)
            compact = [("%s  %s" % (name, ver), app_id, None)
                       for app_id, name, ver in rows]
            if compact:
                ui.draw_compact_rows(self, compact, -1, top=280,
                                     row_h=40, visible=9)
            else:
                ui.draw_lines(self, ["No installed registry found "
                                     "(.brickhub/installed.json)."],
                              top=280)
            ui.draw_footer(self, "B back  SELECT+START exit  "
                                 "source: .brickhub registry")
        else:
            ui.draw_header(self, "help")
            ui.draw_lines(self, [
                "BrickTerm runs only safe diagnostic commands:",
                "uptime df free ip iw lsusb ls ps ping ss dig",
                "nmap arp-scan iperf3 mtr tcpdump tshark (own LAN)",
                "No shell characters, 15 s timeout, capped output.",
                "SSH goes to leszy on LAN with key auth only;",
                "no password is asked or stored.",
                "Packages: BrickHub catalog is the manager;",
                "Entware/opkg for nmap/tcpdump/iperf3 etc.",
                "Excluded: bettercap, deauth, password cracking,",
                "handshake capture of other people's networks.",
            ], top=96, line_h=36)
            ui.draw_footer(self, "B back  SELECT+START exit")
        pygame.display.flip()
        self._dirty = False
        self._last_draw = time.time()

    # -- main loop ------------------------------------------------
    def run(self):
        clock = pygame.time.Clock()
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return 0
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return 0
                    self._keyboard(event)
            for kind, *rest in self.input.poll():
                if kind == "button" and rest[1]:
                    self.handle_button(rest[0])
                elif kind == "dpad" and (rest[0] or rest[1]):
                    self.handle_dpad(rest[0], rest[1])
            if BTN_SELECT in self.input.pressed and \
                    BTN_START in self.input.pressed:
                return 0
            if self._dirty:
                self.draw()
            clock.tick(20)

    def _keyboard(self, event):
        """Desktop/selftest convenience, same actions as buttons."""
        if event.key == pygame.K_RETURN:
            self.handle_button(BTN_A)
        elif event.key == pygame.K_BACKSPACE:
            self.handle_button(BTN_X)
        elif event.key == pygame.K_UP:
            self.handle_dpad(0, -1)
        elif event.key == pygame.K_DOWN:
            self.handle_dpad(0, 1)
        elif event.key == pygame.K_LEFT:
            self.handle_dpad(-1, 0)
        elif event.key == pygame.K_RIGHT:
            self.handle_dpad(1, 0)
        elif event.unicode and self.screen_name == "term" and \
                event.unicode.isprintable():
            self.command += event.unicode
            self._dirty = True
