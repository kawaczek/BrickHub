#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single-tool Brick app runner.

BrickDeck was split into small apps (2026-12-24): every former
BrickDeck module is now its own BrickHub app. Each package
carries this runner as <app>.py, an app.json naming the module,
the shared BrickDeck core/ and exactly one modules/ file.

Screen flow, common Brick style: tile menu first (the tool and
Help), A opens, short MENU goes back to the tiles, B stays
inside the tool, exit is SELECT+START only (emergency: MENU
held 2 s). Input is evdev via core.input_manager (D-pad is
ABS_X/ABS_Y axes, verified map in PRZYCISKI-BRICK.md).
"""
import importlib
import inspect
import json
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
os.chdir(BASE_DIR)

with open(os.path.join(BASE_DIR, "app.json"),
          encoding="utf-8") as f:
    APP = json.load(f)
os.environ.setdefault("BRICK_APP_NAME", APP["name"].upper())

from core.canvas import Canvas, get_font          # noqa: E402
from core.display_driver import DisplayDriver     # noqa: E402
from core.input_manager import (                  # noqa: E402
    EVENT_A, EVENT_B, EVENT_DOWN, EVENT_LEFT, EVENT_MENU,
    EVENT_QUIT, EVENT_RIGHT, EVENT_UP, InputManager)
from core.module_base import BaseModule           # noqa: E402
from core.datasource import source_info           # noqa: E402
from core import netstatus                        # noqa: E402

netstatus.install()  # visible connection pill, all apps
from core.theme import (                          # noqa: E402
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_PANEL_ALT,
    COLOR_PANEL_BG, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    SCREEN_HEIGHT, SCREEN_WIDTH)


def load_module():
    pkg = importlib.import_module("modules." + APP["module"])
    for attr_name in dir(pkg):
        attr = getattr(pkg, attr_name)
        if (inspect.isclass(attr)
                and issubclass(attr, BaseModule)
                and attr is not BaseModule
                and attr.__module__ == pkg.__name__):
            return attr(None)
    raise RuntimeError("No BaseModule in " + APP["module"])


class MiniApp:
    def __init__(self):
        self.running = True
        self.canvas = Canvas(SCREEN_WIDTH, SCREEN_HEIGHT)
        self.display = DisplayDriver(mode="auto")
        self.input_mgr = InputManager(enable_terminal=False)
        self.module = load_module()
        self.view = "home"       # home | module | help
        self.home_sel = 0
        self.sys_info = self._read_sys_info()
        self._sys_info_at = time.time()


    @staticmethod
    def _read_sys_info():
        """Real battery/WiFi from /sys; None/False when unknown."""
        battery = None
        try:
            import glob
            for cap in glob.glob("/sys/class/power_supply/*/capacity"):
                battery = int(open(cap).read().strip()); break
        except Exception:
            battery = None
        wifi = False
        try:
            import glob
            for st in glob.glob("/sys/class/net/wl*/operstate"):
                if open(st).read().strip() == "up":
                    wifi = True; break
        except Exception:
            pass
        return {"battery": battery, "wifi": wifi, "bluetooth": False}

    # ---------------------------------------------------- tiles
    def _tiles(self):
        return [
            (APP["name"], APP["description"]),
            ("Help", "Controls: MENU tiles, SELECT+START exit"),
        ]

    def _render_home(self):
        d = self.canvas.draw
        cols, left, top, gap, tile_h = 2, 32, 110, 16, 210
        tile_w = (SCREEN_WIDTH - left * 2 - gap) // cols
        label_font = get_font(20, bold=True)  # 29 px readable
        desc_font = get_font(13)  # 19 px readable
        for i, (label, desc) in enumerate(self._tiles()):
            x = left + (i % cols) * (tile_w + gap)
            y = top + (i // cols) * (tile_h + gap)
            sel = i == self.home_sel
            d.rounded_rectangle(
                [(x, y), (x + tile_w, y + tile_h)], radius=12,
                fill=COLOR_PANEL_ALT if sel else COLOR_PANEL_BG,
                outline=None if sel else COLOR_BORDER, width=1)
            d.text((x + 20, y + 18), label,
                   fill=COLOR_TEXT_PRIMARY, font=label_font)
            # description wrapped to at most three measured lines
            words, lines, cur = desc.split(), [], ""
            for word in words:
                trial = (cur + " " + word).strip()
                if d.textlength(trial, font=desc_font) \
                        <= tile_w - 32 or not cur:
                    cur = trial
                else:
                    lines.append(cur)
                    cur = word
                    if len(lines) == 3:
                        break
            if cur and len(lines) < 3:
                lines.append(cur)
            ly = y + 78
            for line in lines[:3]:
                d.text((x + 16, ly), line,
                       fill=(210, 225, 245) if sel
                       else COLOR_TEXT_SECONDARY, font=desc_font)
                ly += 30

    def _render_source_bar(self):
        """Plain-language data source under the tiles."""
        kind, detail, needs = source_info(APP["module"])
        live = None
        if hasattr(self.module, "data_status"):
            try:
                live = self.module.data_status()
            except Exception:
                live = None
        d = self.canvas.draw
        d.rounded_rectangle([(32, 356), (992, 700)], radius=12,
                            fill=COLOR_PANEL_BG,
                            outline=COLOR_BORDER, width=1)
        d.text((56, 380), kind, fill=COLOR_CYBER_CYAN,
               font=get_font(16, bold=True))
        y = self.canvas.text_box(56, 430, detail, get_font(14),
                                 COLOR_TEXT_PRIMARY, 912,
                                 line_h=34, max_lines=3)
        if needs:
            y = self.canvas.text_box(56, y + 8, needs,
                                     get_font(14),
                                     COLOR_TEXT_SECONDARY, 912,
                                     line_h=34, max_lines=3)
        if live:
            text, ok = live
            d.ellipse([(56, y + 16), (72, y + 32)],
                      fill=(63, 200, 90) if ok else (255, 150, 40))
            self.canvas.text_box(88, y + 10, text, get_font(14),
                                 COLOR_TEXT_PRIMARY, 880,
                                 line_h=34, max_lines=2)

    def _render_help(self):
        d = self.canvas.draw
        kind, detail, needs = source_info(APP["module"])
        lines = [
            APP["name"] + " - " + APP["description"],
            "",
            "Tile menu: D-pad moves, A opens.",
            "Inside the tool D-pad and ABXY work as",
            "the footer hints say. L1/R1 go to the tool.",
            "",
            "Short MENU: back to the tile menu.",
            "B: back inside the tool, never exits.",
            "Exit: SELECT+START together.",
            "Emergency exit: hold MENU for 2 seconds.",
            "",
            "Installed and updated from BrickHub.",
            "",
            kind + ":",
        ] + self.canvas.wrap_text(detail, get_font(14), 900) + \
            self.canvas.wrap_text(needs, get_font(14), 900)
        y = 76
        for line in lines:
            d.text((48, y), line, fill=COLOR_TEXT_SECONDARY,
                   font=get_font(14))  # 20 px readable
            y += 33

    def _render_net_pill(self):
        """Connection indicator: connecting / downloaded / no
        connection, with source host and fetch time."""
        text, ok, fresh = netstatus.status()
        if not text or not fresh:
            return
        d = self.canvas.draw
        font = get_font(12, bold=True)
        text = self.canvas.fit_text(text, font, 700)
        w = int(d.textlength(text, font=font)) + 52
        x = SCREEN_WIDTH - 16 - w
        y = 60
        d.rounded_rectangle([(x, y), (x + w, y + 38)], radius=19,
                            fill=(18, 24, 34),
                            outline=COLOR_CYBER_CYAN if ok
                            else (255, 150, 40), width=2)
        d.ellipse([(x + 14, y + 12), (x + 28, y + 26)],
                  fill=(63, 200, 90) if ok else (255, 150, 40))
        d.text((x + 38, y + 9), text, fill=COLOR_TEXT_PRIMARY,
               font=font)

    def _footer_hints(self):
        hints = [(k, v) for k, v in
                 self.module.get_hotkey_hints()
                 if "Modul" not in v and "Module" not in v]
        hints.append(("MENU", "Kafelki"))
        return hints[:5]

    # ------------------------------------------------------ run
    def run(self):
        mode = self.display.initialize()
        print("[%s] display %s, module %s"
              % (APP["name"], mode, APP["module"]), flush=True)
        self.module.on_load()
        self.input_mgr.start()
        frame_delay = 1.0 / 30.0
        last = time.time()
        try:
            while self.running:
                now = time.time()
                dt, last = now - last, now
                while True:
                    ev = self.input_mgr.poll_event()
                    if not ev:
                        break
                    self._handle(ev)
                    if not self.running:
                        break
                if not self.running:
                    break
                if self.view == "module":
                    self.module.update(dt)
                if time.time() - self._sys_info_at > 5:
                    self.sys_info = self._read_sys_info()
                    self._sys_info_at = time.time()
                self.canvas.clear()
                self.canvas.draw_header(0, [self.module],
                                        self.sys_info)
                if self.view == "home":
                    self._render_home()
                    self._render_source_bar()
                    self.canvas.draw_footer(
                        [("D-Pad", "Move"), ("A", "Open"),
                         ("SELECT+START", "Exit")])
                elif self.view == "help":
                    self._render_help()
                    self.canvas.draw_footer(
                        [("MENU/B", "Kafelki"),
                         ("SELECT+START", "Exit")])
                else:
                    self.module.render(self.canvas)
                    self.canvas.draw_footer(self._footer_hints())
                self._render_net_pill()
                self.display.render(self.canvas)
                elapsed = time.time() - now
                time.sleep(max(0.001, frame_delay - elapsed))
        except KeyboardInterrupt:
            pass
        finally:
            self.input_mgr.stop()
            try:
                self.module.on_deactivate()
            except Exception:
                pass
            self.display.close()
        return 0

    def _handle(self, ev):
        if ev == EVENT_QUIT:
            self.running = False
        elif ev == EVENT_MENU:
            if self.view == "module":
                self.module.on_deactivate()
            self.view = "home"
        elif self.view == "home":
            if ev in (EVENT_LEFT, EVENT_RIGHT, EVENT_UP,
                      EVENT_DOWN):
                self.home_sel = 1 - self.home_sel
            elif ev == EVENT_A:
                if self.home_sel == 0:
                    self.view = "module"
                    self.module.on_activate()
                else:
                    self.view = "help"
        elif self.view == "help":
            if ev == EVENT_B:
                self.view = "home"
        else:
            self.module.handle_input(ev)


def main():
    return MiniApp().run()


if __name__ == "__main__":
    sys.exit(main())
