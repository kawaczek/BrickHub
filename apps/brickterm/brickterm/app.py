# -*- coding: utf-8 -*-
"""BrickTerm - diagnostic terminal for the TrimUI Brick.

Tiles: Local terminal, SSH leszy, Packages, Help. On-screen
keyboard, command history, quick commands. Only the safe
allowlist in runner.py executes. B goes back, SELECT+START exits.
"""
import json
import os
import threading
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
    ("Packages", "Install, update, uninstall: BrickHub + Entware",
     "one-button install"),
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
        self.pkg_mgr = packages.PackageManager()
        self.pkg_tab = 0  # 0 BrickHub, 1 Entware Polecane, 2 Wszystkie
        self.pkg_rows = []
        self.ent_rows = []
        self.pkg_sel = 0
        self.ent_sel = 0
        self.pkg_status = "catalog: %s" % self.pkg_mgr.catalog_source
        self.pkg_busy = False
        self.pkg_progress = None    # 0..1 or None (indeterminate)
        self.pkg_note = ""
        self.pkg_confirm = None     # entry awaiting uninstall
        self.ent_search = ""
        self.ent_search_mode = False
        self._pkg_loaded = False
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
            if not self._pkg_loaded:
                self.reload_packages()
        else:
            self.screen_name = "help"
        self._dirty = True


    # -- packages ------------------------------------------------
    def reload_packages(self, keep_status=None):
        self.pkg_mgr = packages.PackageManager()
        self.pkg_rows = self.pkg_mgr.rows()
        self.ent_rows = self.pkg_mgr.entware_rows(
            self.ent_search,
            recommended_only=(self.pkg_tab == 1))
        self.pkg_sel = min(self.pkg_sel,
                           max(0, len(self.pkg_rows) - 1))
        self.ent_sel = min(self.ent_sel,
                           max(0, len(self.ent_rows) - 1))
        ok, status = self.pkg_mgr.entware_status()
        self.pkg_status = keep_status or (
            "catalog: %s (%d apps)  %s" % (
                self.pkg_mgr.catalog_source,
                len(self.pkg_rows), status))
        self.source_text = "source: BrickHub catalog / Entware opkg"
        self._pkg_loaded = True
        self._dirty = True

    def _pkg_progress(self, frac, note):
        self.pkg_progress = frac
        self.pkg_note = note
        self._dirty = True

    def _pkg_worker(self, fn, done_msg):
        def run():
            try:
                msg = fn(self._pkg_progress)
                self.pkg_status = msg or done_msg
            except Exception as exc:  # shown, never swallowed
                self.pkg_status = "ERROR: %s" % exc
            self.pkg_busy = False
            self.pkg_progress = None
            self.pkg_note = ""
            self.reload_packages(keep_status=self.pkg_status)
            self._dirty = True
        self.pkg_busy = True
        self.pkg_confirm = None
        threading.Thread(target=run, daemon=True).start()
        self._dirty = True

    def pkg_action(self):
        """A button: install / update selected package."""
        if self.pkg_busy:
            return
        if self.pkg_tab == 0 and self.pkg_rows:
            entry = self.pkg_rows[self.pkg_sel]
            if entry["installed"] and \
                    not entry["update_available"]:
                self.pkg_status = "%s %s already installed" % (
                    entry.get("name"), entry["installed_version"])
                return
            self._pkg_worker(
                lambda prog: self.pkg_mgr.install(entry, prog),
                "installed")
        elif self.pkg_tab in (1, 2) and self.ent_rows:
            row = self.ent_rows[self.ent_sel]
            if row["installed"]:
                self.pkg_status = "%s already installed" % row["name"]
                return
            self.pkg_status = "installing %s..." % row["name"]
            self._dirty = True
            self._pkg_worker(
                lambda prog: self.pkg_mgr.entware_install(
                    row["id"], prog),
                "installed")

    def pkg_uninstall(self):
        if self.pkg_busy or self.pkg_tab != 0 or not self.pkg_rows:
            return
        entry = self.pkg_rows[self.pkg_sel]
        if not entry["installed"]:
            self.pkg_status = "%s is not installed" % entry.get("name")
            return
        if self.pkg_confirm is not entry:
            self.pkg_confirm = entry
            self.pkg_status = "Press X again to uninstall %s" % \
                entry.get("name")
            self._dirty = True
            return
        self._pkg_worker(
            lambda prog: self.pkg_mgr.uninstall(entry),
            "uninstalled")

    def pkg_refresh(self):
        if self.pkg_busy:
            return
        def fn(prog):
            ok, msg = self.pkg_mgr.refresh(prog)
            return msg
        self._pkg_worker(fn, "refreshed")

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
        elif self.screen_name == "packages":
            if self.ent_search_mode:
                if idx == BTN_B:
                    self.ent_search_mode = False
                elif idx == BTN_A:
                    label = KEY_ROWS[self.kb_row][self.kb_col]
                    if label == "SPACE":
                        self.ent_search += " "
                    elif label == "DEL":
                        self.ent_search = self.ent_search[:-1]
                    elif label in ("RUN", "BACK"):
                        self.ent_search_mode = False
                    elif label == "HIST":
                        self.ent_search = ""
                    else:
                        self.ent_search += label
                    self.ent_sel = 0
                    self.ent_rows = self.pkg_mgr.entware_rows(
                        self.ent_search,
                        recommended_only=(self.pkg_tab == 1))
                elif idx == BTN_X:
                    self.ent_search = self.ent_search[:-1]
                    self.ent_sel = 0
                    self.ent_rows = self.pkg_mgr.entware_rows(
                        self.ent_search,
                        recommended_only=(self.pkg_tab == 1))
            elif idx == BTN_B:
                self.pkg_confirm = None
                self.screen_name = "menu"
            elif idx == BTN_A:
                self.pkg_action()
            elif idx == BTN_X:
                self.pkg_uninstall()
            elif idx == BTN_Y:
                if self.pkg_tab in (1, 2):
                    self.ent_search_mode = True
                    self.kb_row, self.kb_col = 1, 0
                else:
                    self.pkg_refresh()
            elif idx in (BTN_L1, BTN_R1):
                step = 1 if idx == BTN_R1 else -1
                self.pkg_tab = (self.pkg_tab + step) % 3
                self.pkg_confirm = None
                self.ent_sel = 0
                self.ent_rows = self.pkg_mgr.entware_rows(
                    self.ent_search,
                    recommended_only=(self.pkg_tab == 1))
        else:  # help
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
        elif self.screen_name == "packages":
            if self.ent_search_mode:
                if dy:
                    self.kb_row = max(0, min(
                        len(KEY_ROWS) - 1, self.kb_row + dy))
                    self.kb_col = min(
                        self.kb_col,
                        len(KEY_ROWS[self.kb_row]) - 1)
                if dx:
                    self.kb_col = (self.kb_col + dx) % len(
                        KEY_ROWS[self.kb_row])
            elif dx:
                self.pkg_tab = (self.pkg_tab + dx) % 3
                self.pkg_confirm = None
                self.ent_sel = 0
                self.ent_rows = self.pkg_mgr.entware_rows(
                    self.ent_search,
                    recommended_only=(self.pkg_tab == 1))
            if dy:
                if self.pkg_tab == 0 and self.pkg_rows:
                    self.pkg_sel = (self.pkg_sel + dy) % \
                        len(self.pkg_rows)
                elif self.pkg_tab in (1, 2) and self.ent_rows:
                    self.ent_sel = (self.ent_sel + dy) % \
                        len(self.ent_rows)
                self.pkg_confirm = None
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
            ui.draw_lines(self, [
                ("[BrickHub]  Polecane  Wszystkie"
                 if self.pkg_tab == 0 else
                 " BrickHub  [Polecane]  Wszystkie"
                 if self.pkg_tab == 1 else
                 " BrickHub  Polecane  [Wszystkie]"),
            ], top=76, line_h=30)
            if self.pkg_tab == 0:
                rows = []
                for r in self.pkg_rows:
                    if r["update_available"]:
                        state = "UPDATE %s->%s" % (
                            r["installed_version"], r.get("version"))
                        color = ui.ORANGE
                    elif r["installed"]:
                        state = "installed %s" % r["installed_version"]
                        color = ui.GREEN
                    else:
                        state = "available %s" % r.get("version")
                        color = None
                    rows.append(("%s  %s" % (r.get("name"), state),
                                 packages.human_size(r.get("size")),
                                 color))
                if rows:
                    ui.draw_compact_rows(self, rows, self.pkg_sel,
                                         top=116, row_h=42,
                                         visible=10)
                    sel = self.pkg_rows[self.pkg_sel]
                    ui.draw_lines(self, [sel.get("description", "")],
                                  top=544, line_h=28)
                else:
                    ui.draw_lines(self, [
                        "No catalog cached. Press Y to refresh",
                        "(GitHub, then LAN mirror on leszy)."],
                        top=150, line_h=34)
            else:
                ok, status = self.pkg_mgr.entware_status()
                ui.draw_lines(self, [
                    status,
                    "Search: %s_   (%d packages, Y = search)"
                    % (self.ent_search, len(self.ent_rows)),
                    "A installs Entware first if needed."],
                    top=112, line_h=28)
                rows = []
                for r in self.ent_rows:
                    state = "installed %s" % r["installed_version"] \
                        if r["installed"] else "available"
                    rows.append(("%s - %s" % (r["name"],
                                              r["description"]),
                                 state,
                                 ui.GREEN if r["installed"] else None))
                if self.ent_search_mode:
                    ui.draw_compact_rows(
                        self, rows, self.ent_sel,
                        top=204, row_h=34, visible=2)
                    ui.draw_keyboard(self, KEY_ROWS,
                                     self.kb_row, self.kb_col,
                                     top=284, key_h=52, gap=6)
                else:
                    ui.draw_compact_rows(
                        self, rows, self.ent_sel,
                        top=204, row_h=38, visible=10)
            if self.pkg_busy:
                ui.draw_progress(self, self.pkg_progress,
                                 self.pkg_note or "working...",
                                 top=self.H - 150)
            ui.draw_status(self, self.pkg_status)
            ui.draw_footer(
                self, "L1/R1 tab  D-pad choose  A install  "
                      "Y search/refresh  X uninstall  B back")
        else:
            ui.draw_header(self, "help")
            ui.draw_lines(self, [
                "BrickTerm runs only safe diagnostic commands:",
                "uptime df free ip iw lsusb ls ps ping ss dig",
                "nmap arp-scan iperf3 mtr tcpdump tshark (own LAN)",
                "No shell characters, 15 s timeout, capped output.",
                "SSH goes to leszy on LAN with key auth only;",
                "no password is asked or stored.",
                "Packages: install/update/uninstall here;",
                "Entware tab: defensive tools via opkg.",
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
