# -*- coding: utf-8 -*-
"""BrickHub — one app to launch, install, update and uninstall
our Trimui Brick apps from the public GitHub catalog.

Controls: D-pad moves between tiles; D-pad up from the top
row puts focus on the tab bar (Ulubione / Zainstalowane /
Sklep), left/right there switches tabs, D-pad down or A
returns to the tiles. L3/R3 also switch tabs (L1/R1 kept as
a second way). A opens/launches, X tap installs or updates,
X held marks a favorite, Y uninstalls (with confirmation),
R2 refreshes the catalog, L2 help, B goes back,
exit is SELECT+START only (emergency: MENU 2 s).
Input is read from evdev, see input.py / PRZYCISKI-BRICK.md.
"""
import os
import subprocess
import threading
import time

import pygame

from . import netstatus, ui

netstatus.install()  # visible connection pill
from .config import H, SELFTEST, VERSION, W
from .input import InputReader
from .store import Store

# raw button indices (PRZYCISKI-BRICK.md)
B_BTN, A_BTN, X_BTN, Y_BTN = 4, 5, 6, 7
L1, R1, L2, R2 = 8, 9, 10, 11
MENU, START, SELECT = 12, 13, 14
L3, R3 = 15, 16

TABS = [("favorites", "Ulubione"),
        ("installed", "Zainstalowane"),
        ("store", "Sklep")]

FOOTER_MAIN = ("Gora/L3/R3 zakladki  A uruchom  X instaluj  "
               "trzymaj X ulubione  Y odinstaluj  R2 odswiez")
FOOTER_TABS = ("Zakladki: lewo/prawo lub L3/R3  "
               "A albo dol: wroc do aplikacji")
FOOTER_DETAIL = ("A launch  X install/update (hold: favorite)  "
                 "Y uninstall  B back")
X_HOLD_SECONDS = 0.6   # X tap = install, X held = favorite
FOOTER_CONFIRM = "A keep my data  X delete everything  B cancel"


class App:
    def __init__(self):
        self.W, self.H = W, H
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("BrickHub")
        pygame.mouse.set_visible(False)
        self.fonts = ui.Fonts()
        self.reader = InputReader()
        self.store = Store()
        self.screen_name = "main"
        self.tab = "store"
        self.focus_tabs = False   # True: D-pad drives the tab bar
        self.sel = 0
        self._sel_by_tab = {}
        self.message = ""
        self.message_until = 0
        self.busy = None          # (title, done, total, note)
        self._menu_held_since = None
        self._x_held_since = None
        self._x_hold_done = False
        self._dpad_repeat = (0, 0, 0.0)
        self._wait_release = False
        self._wait_release_until = 0
        if SELFTEST:
            self._seed_selftest()

    # ----------------------------------------------------- helpers
    def _seed_selftest(self):
        if not self.store.catalog.get("apps"):
            self.store.catalog = {"apps": [
                {"id": "brickled", "name": "BrickLED",
                 "description": "LED colors, brightness and effects",
                 "version": "1.0.0", "install_dir": "brickled",
                 "launcher_name": "BrickLED.sh"},
                {"id": "bricksdr", "name": "BrickSDR",
                 "description": "RTL-SDR receiver, waterfall, "
                                "decoders, MeshCore",
                 "version": "1.0.0", "install_dir": "rtlsdr",
                 "launcher_name": "BrickSDR.sh"},
                {"id": "brickmesh", "name": "BrickMesh",
                 "description": "MeshCore off-grid chat, radar, "
                                "offline map, flasher",
                 "version": "1.0.0", "install_dir": "BrickMesh",
                 "launcher_name": "BrickMesh.sh"},
                {"id": "brickrf", "name": "BrickRF",
                 "description": "CC1101 + nRF24 radio board",
                 "version": "0.2.1", "install_dir": "brickrf",
                 "launcher_name": "BrickRF.sh"},
                {"id": "brickarchive", "name": "BrickArchive",
                 "description": "Browse and download games from "
                                "Archive.org and Homebrew Hub",
                 "version": "2.1.0", "install_dir": "brickarchive",
                 "launcher_name": "BrickArchive.sh"},
                {"id": "brickdeck", "name": "BrickDeck",
                 "description": "Clock, MZK departures, radars, "
                                "survival tools",
                 "version": "2.4.0", "install_dir": "brickdeck",
                 "launcher_name": "BrickDeck.sh"},
                {"id": "brickgps", "name": "BrickGPS",
                 "description": "USB GPS dashboard, track logger, "
                                "almanac",
                 "version": "1.1.0", "install_dir": "brickgps",
                 "launcher_name": "BrickGPS.sh"},
                {"id": "brickhub", "name": "BrickHub",
                 "description": "This hub: launch, install, update "
                                "and uninstall our apps",
                 "version": "1.0.1", "install_dir": "brickhub",
                 "launcher_name": "BrickHub.sh"},
            ]}

    def apps(self):
        """Apps visible on the current tab."""
        all_apps = self.store.apps()
        if self.tab == "favorites":
            return [a for a in all_apps if a.get("favorite")]
        if self.tab == "installed":
            return [a for a in all_apps if a.get("installed")]
        return all_apps

    def set_tab(self, tab):
        self._sel_by_tab[self.tab] = self.sel
        self.tab = tab
        self.sel = self._sel_by_tab.get(tab, 0)
        self._tile_scroll = (None, 0)

    def cycle_tab(self, delta):
        ids = [t[0] for t in TABS]
        self.set_tab(ids[(ids.index(self.tab) + delta) % len(ids)])

    def current(self):
        apps = self.apps()
        if not apps:
            return None
        self.sel = max(0, min(self.sel, len(apps) - 1))
        return apps[self.sel]

    def say(self, text, seconds=6):
        self.message = text
        self.message_until = time.time() + seconds
        print("BrickHub:", text, flush=True)

    def _draw_message(self, x):
        """Transient message in the bottom status band, left
        of the net pill so the two never overlap."""
        if not self.message or time.time() >= self.message_until:
            return
        rect = ui.net_pill_rect(self)
        max_w = (rect[0] - x - 16) if rect else self.W - x - 32
        if max_w < 120:
            return
        self.screen.blit(
            ui.fit_text(self.fonts.sm, self.message, max_w,
                        ui.ORANGE),
            (x, self.H + ui.STATUS_BAND_TOP + 9))

    # -------------------------------------------------------- draw
    def draw(self):
        if self.busy:
            title, done, total, note = self.busy
            ui.draw_progress(self, title, done, total, note)
            return
        if self.screen_name == "detail":
            self._draw_detail()
        elif self.screen_name == "confirm":
            self._draw_confirm()
        elif self.screen_name == "help":
            self._draw_help()
        else:
            self._draw_main()

    def _draw_tabs(self):
        s, f = self.screen, self.fonts
        counts = {}
        all_apps = self.store.apps()
        counts["favorites"] = sum(
            1 for a in all_apps if a.get("favorite"))
        counts["installed"] = sum(
            1 for a in all_apps if a.get("installed"))
        counts["store"] = len(all_apps)
        x = 32
        for tab_id, label in TABS:
            text = "%s (%d)" % (label, counts[tab_id])
            surf = f.lg.render(text, True, ui.TEXT)
            w = surf.get_width() + 44
            active = tab_id == self.tab
            pygame.draw.rect(
                s, ui.PANEL_SEL if active else ui.PANEL,
                (x, 76, w, 46), border_radius=10)
            if active and self.focus_tabs:
                # focus on the tab bar: thick accent frame plus
                # an underline, so it is obvious the D-pad now
                # drives the tabs, not the tiles
                pygame.draw.rect(s, ui.ACCENT, (x, 76, w, 46), 4,
                                 border_radius=10)
                pygame.draw.rect(s, ui.ACCENT,
                                 (x + 14, 126, w - 28, 5),
                                 border_radius=2)
            elif not active:
                pygame.draw.rect(s, ui.BORDER, (x, 76, w, 46), 1,
                                 border_radius=10)
            s.blit(surf, (x + 22, 84))
            x += w + 14

    def _draw_main(self):
        s, f = self.screen, self.fonts
        source = self.store.catalog_source
        if source == "cache":
            source = "katalog z pamieci (offline ok)"
        elif source == "none":
            source = "brak katalogu - nacisnij R2"
        else:
            source = "katalog: %s" % source
        ui.draw_header(self, "v%s  %s" % (VERSION, source))
        self._draw_tabs()
        apps = self.apps()
        if not apps:
            empty = {
                "favorites": ("Brak ulubionych",
                              "Oznacz aplikacje: przytrzymaj X "
                              "w Sklepie."),
                "installed": ("Nic nie jest zainstalowane",
                              "Zainstaluj cos z zakladki Sklep "
                              "przyciskiem X."),
                "store": ("Brak aplikacji w katalogu",
                          "Polacz WiFi i nacisnij R2, zeby "
                          "pobrac katalog."),
            }[self.tab]
            s.blit(f.lg.render(empty[0], True, ui.TEXT), (48, 220))
            s.blit(f.md.render(empty[1], True, ui.MUTED), (48, 268))
        items = []
        for entry in apps:
            if entry.get("update_available"):
                value = "update %s" % entry.get("version")
            elif entry.get("installed"):
                value = str(entry.get("installed_version")
                            or "installed")
            else:
                value = "get %s" % entry.get("version")
            if entry.get("favorite"):
                value = "* " + value
            items.append((entry.get("name", "?"),
                          entry.get("description", ""), value,
                          entry.get("id")))
        # no tile highlighted while the tab bar has focus
        # tiles end above the status band (net pill + message)
        ui.draw_tiles(self, items,
                      None if self.focus_tabs else self.sel,
                      cols=2, top=136, tile_h=168,
                      bottom=self.H + ui.STATUS_BAND_TOP - 6)
        self._draw_message(32)
        ui.draw_footer(self, FOOTER_TABS if self.focus_tabs
                       else FOOTER_MAIN)

    def _draw_detail(self):
        s, f = self.screen, self.fonts
        entry = self.current()
        ui.draw_header(self, "app details")
        if entry is None:
            ui.draw_footer(self, FOOTER_DETAIL)
            return
        y = 96
        from .icons import draw_icon
        draw_icon(s, entry.get("id"), 48, y, 96)
        s.blit(f.title.render(entry.get("name", "?"), True, ui.TEXT),
               (168, y + 28))
        y += 128
        lines = [
            entry.get("description", ""),
            "",
            "Catalog version: %s" % entry.get("version"),
            "Installed: %s" % (
                entry.get("installed_version") or
                ("yes (version unknown)" if entry.get("installed")
                 else "no")),
            "Package size: %.1f MB" % (
                (entry.get("size") or 0) / 1048576.0),
            "Ulubiona: %s (przytrzymaj X, zeby przelaczyc)" % (
                "tak" if entry.get("favorite") else "nie"),
        ]
        if entry.get("update_available"):
            lines.append("An update is available - press X.")
        if entry.get("notes"):
            lines += ["", entry["notes"]]
        for line in lines:
            s.blit(ui.fit_text(f.md, line, self.W - 96, ui.MUTED),
                   (48, y))
            y += 38
        self._draw_message(48)
        ui.draw_footer(self, FOOTER_DETAIL)

    def _draw_confirm(self):
        s, f = self.screen, self.fonts
        entry = self.current()
        ui.draw_header(self, "uninstall")
        name = entry.get("name", "?") if entry else "?"
        s.blit(f.lg.render("Uninstall %s?" % name, True, ui.TEXT),
               (48, 180))
        lines = [
            "A - uninstall, keep my data",
            "    (settings, contacts, logs stay for reinstall)",
            "",
            "X - uninstall and delete everything",
            "",
            "B - cancel, keep the app",
        ]
        y = 250
        for line in lines:
            s.blit(f.md.render(line, True, ui.MUTED), (48, y))
            y += 40
        ui.draw_footer(self, FOOTER_CONFIRM)

    def _draw_help(self):
        s, f = self.screen, self.fonts
        ui.draw_header(self, "help")
        lines = [
            "BrickHub installs our apps from GitHub",
            "(github.com/kawaczek/BrickHub) over WiFi,",
            "with the home LAN mirror as fallback.",
            "",
            "Tabs: Ulubione (favorites), Zainstalowane",
            "(installed), Sklep (store). Switch with L3/R3,",
            "L1/R1, or D-pad up to the tab bar + left/right;",
            "D-pad down or A returns to the tiles.",
            "A launches; leaving the app returns here.",
            "X tap installs or updates, X held marks a",
            "favorite, Y uninstalls,",
            "R2 refreshes the catalog. Offline, the",
            "last catalog and installed apps still work.",
            "",
            "Only BrickHub shows in Ports; the other",
            "apps live here and launch from this hub.",
            "",
            "Exit BrickHub with SELECT+START.",
            "Emergency exit: hold MENU for 2 seconds.",
        ]
        y = 88
        for line in lines:
            s.blit(f.md.render(line, True, ui.MUTED), (48, y))
            y += 30
        ui.draw_footer(self, "B back")

    # ------------------------------------------------------ actions
    def refresh(self):
        if self.busy:
            return
        self.busy = ("Odswiezam katalog", 0, 0,
                     "Lacze sie ze zrodlem katalogu...")
        self.say("Odswiezam katalog...", seconds=20)

        def progress(note):
            self.busy = ("Odswiezam katalog", 0, 0, note)

        def work():
            ok, message = self.store.refresh_catalog(
                progress=progress)
            self.busy = None
            self.sel = 0
            self.focus_tabs = False
            self.say(message, seconds=10 if ok else 14)
        threading.Thread(target=work, daemon=True).start()

    def install_current(self):
        entry = self.current()
        if entry is None:
            return
        verb = "Updating" if entry.get("installed") else "Installing"
        self.busy = ("%s %s" % (verb, entry["name"]), 0,
                     int(entry.get("size") or 0),
                     "Downloading from GitHub")

        def progress(done, total):
            self.busy = ("%s %s" % (verb, entry["name"]), done,
                         total or int(entry.get("size") or 0),
                         "Downloading from GitHub")

        def work():
            try:
                self.store.install(entry, progress=progress)
                self.say("%s %s done - press A to launch" %
                         (entry["name"], entry.get("version")))
            except Exception as exc:
                self.say("Install failed: %s" % exc, seconds=10)
            self.busy = None
        threading.Thread(target=work, daemon=True).start()

    def uninstall_current(self, keep_data):
        entry = self.current()
        if entry is None:
            return
        try:
            self.store.uninstall(entry, keep_data=keep_data)
            self.say("%s uninstalled%s" % (
                entry["name"],
                ", data kept" if keep_data else ", data deleted"))
        except Exception as exc:
            self.say("Uninstall failed: %s" % exc, seconds=10)
        self.screen_name = "main"

    def launch_current(self):
        entry = self.current()
        if entry is None:
            return
        if not entry.get("installed"):
            self.screen_name = "detail"
            self.say("Not installed yet - press X to install")
            return
        launcher = self.store.launcher_path(entry)
        if not launcher:
            self.say("Launcher missing - press X to reinstall",
                     seconds=10)
            return
        print("BrickHub launching", launcher, flush=True)
        self.reader.close()
        pygame.display.quit()
        try:
            subprocess.call(["/bin/bash", launcher])
        except Exception as exc:
            print("BrickHub launch failed:", exc, flush=True)
        pygame.display.init()
        self.screen = pygame.display.set_mode((W, H))
        pygame.mouse.set_visible(False)
        self.fonts = ui.Fonts()
        self.reader = InputReader()
        self._x_held_since = None
        self._wait_release = True
        self._wait_release_until = time.time() + 2.0
        self.say("Back in BrickHub")

    # -------------------------------------------------------- input
    def _exit_requested(self):
        pressed = self.reader.pressed
        if SELECT in pressed and START in pressed:
            return True
        if MENU in pressed:
            if self._menu_held_since is None:
                self._menu_held_since = time.time()
            elif time.time() - self._menu_held_since >= 2.0:
                return True
        else:
            self._menu_held_since = None
        return False

    def _move(self, dx, dy):
        apps = self.apps()
        if not apps:
            return
        cols = 2
        row, col = divmod(self.sel, cols)
        row = max(0, min((len(apps) - 1) // cols, row + dy))
        col = max(0, min(cols - 1, col + dx))
        self.sel = min(len(apps) - 1, row * cols + col)

    def handle_dpad(self, dx, dy, repeat=False):
        """D-pad on the main screen. Up from the top tile row
        (or from an empty tab) moves focus to the tab bar;
        there left/right switches tabs and down returns."""
        if self.busy or self.screen_name != "main":
            return
        if self.focus_tabs:
            if dy > 0:
                self.focus_tabs = False
            elif dx and not repeat:
                # no auto-repeat here: holding left/right would
                # spin through the three tabs too fast to land
                self.cycle_tab(1 if dx > 0 else -1)
            return
        if dy < 0 and self.sel < 2:
            self.focus_tabs = True
            return
        self._move(dx, dy)

    def toggle_favorite_current(self):
        entry = self.current()
        if entry:
            now = self.store.toggle_favorite(entry["id"])
            self.say("%s: %s ulubionych" % (
                entry["name"],
                "dodana do" if now else "usunieta z"))

    def handle_button(self, index, down=True):
        if self.busy:
            self._x_held_since = None
            return
        if self.screen_name == "confirm":
            if not down:
                return
            if index == A_BTN:
                self.uninstall_current(keep_data=True)
            elif index == X_BTN:
                self.uninstall_current(keep_data=False)
            elif index == B_BTN:
                self.screen_name = "main"
            return
        if self.screen_name == "help":
            if down and index == B_BTN:
                self.screen_name = "main"
            return
        # X: tap installs/updates, held marks a favorite.
        # The install fires on release, the favorite once the
        # hold threshold passes (polled in run()).
        if index == X_BTN and not self.focus_tabs:
            if down:
                self._x_held_since = time.time()
                self._x_hold_done = False
            else:
                held = self._x_held_since is not None
                self._x_held_since = None
                if held and not self._x_hold_done:
                    self.install_current()
            return
        if not down:
            return
        # tab bar focused: A/B return to the tiles, tab keys
        # still switch, app actions stay off
        if self.focus_tabs and self.screen_name == "main":
            if index in (A_BTN, B_BTN):
                self.focus_tabs = False
            elif index in (R1, R3):
                self.cycle_tab(1)
            elif index in (L1, L3):
                self.cycle_tab(-1)
            elif index == R2:
                self.refresh()
            elif index == L2:
                self.screen_name = "help"
            return
        # main + detail share actions
        if index == A_BTN:
            if self.screen_name == "main" and \
                    self.current() and \
                    not self.current().get("installed"):
                self.screen_name = "detail"
            else:
                self.launch_current()
        elif index == Y_BTN:
            entry = self.current()
            if entry and entry.get("installed"):
                self.screen_name = "confirm"
            else:
                self.say("Nothing to uninstall")
        elif index in (R1, R3) and self.screen_name == "main":
            self.cycle_tab(1)
        elif index in (L1, L3) and self.screen_name == "main":
            self.cycle_tab(-1)
        elif index == R2:
            self.refresh()
        elif index == L2:
            self.screen_name = "help"
        elif index == B_BTN:
            if self.screen_name == "detail":
                self.screen_name = "main"

    def run(self):
        clock = pygame.time.Clock()
        # First catalog fetch in the background; cached catalog
        # is shown immediately and works offline.
        if not SELFTEST:
            def first_refresh():
                ok, message = self.store.refresh_catalog()
                if ok:
                    self.focus_tabs = False
                    self.sel = max(0, min(
                        self.sel, len(self.apps()) - 1)) \
                        if self.apps() else 0
                    self.say(message, seconds=8)
            threading.Thread(target=first_refresh,
                             daemon=True).start()
        last_sig = None
        last_draw = 0.0
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return 0
            # block briefly for input instead of spinning at
            # 30 fps; redraw only when something changed.
            # The old loop saturated a core (98% CPU) and the
            # D-pad felt dead (2026-12-27).
            events = self.reader.poll(timeout=0.05)
            if self._wait_release:
                # never let a missed button release eat input
                # forever (D-pad looked dead, 2026-12-27)
                if not self.reader.pressed or \
                        time.time() > self._wait_release_until:
                    self._wait_release = False
                else:
                    events = []
            if self._exit_requested():
                print("BrickHub exit combo", flush=True)
                return 0
            now = time.time()
            for kind, *rest in events:
                if kind == "button":
                    self.handle_button(rest[0], rest[1])
                elif kind == "dpad" and self.screen_name == "main":
                    dx, dy = rest[0], rest[1]
                    if dx or dy:
                        self.handle_dpad(dx, dy)
                        self._dpad_repeat = (dx, dy, now + 0.38)
                    else:
                        self._dpad_repeat = (0, 0, 0.0)
            dx, dy, when = self._dpad_repeat
            if (dx or dy) and self.screen_name == "main" \
                    and now >= when:
                if self.reader.dpad == (dx, dy):
                    self.handle_dpad(dx, dy, repeat=True)
                    self._dpad_repeat = (dx, dy, now + 0.12)
                else:
                    self._dpad_repeat = (0, 0, 0.0)
            if self._x_held_since is not None \
                    and not self._x_hold_done \
                    and now - self._x_held_since >= X_HOLD_SECONDS:
                self._x_hold_done = True
                self.toggle_favorite_current()
            now = time.time()
            sig = (self.screen_name, self.tab, self.sel,
                   self.focus_tabs, self.busy,
                   self.message if now < self.message_until
                   else "",
                   self.store.catalog_source,
                   len(self.store.catalog.get("apps", [])),
                   tuple(self.store.favorites),
                   netstatus.status()[0])
            if sig != last_sig or now - last_draw >= 1.0:
                self.draw()
                ui.draw_net_pill(self)
                pygame.display.flip()
                last_sig = sig
                last_draw = now
            clock.tick(30)
