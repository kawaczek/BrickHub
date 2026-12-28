# -*- coding: utf-8 -*-
"""BrickLED — LED control for the Trimui Brick (Knulli).

Brightness, effect, zone colors, palettes and presets, applied
through the silkyrgb daemon's own config (led.* in knulli.conf),
so settings survive restarts and never fight the daemon or the
FN silence switch. Exit is SELECT+START only; B goes back.
"""
import time

import pygame

from . import input as brick_input
from . import led, ui
from .config import (BUILTIN_PRESETS, COLOR_MODS, COLORS, GREEN, H,
                     MODES, MUTED, ORANGE, PALETTES, RED, SELFTEST, W)

# Raw button indices on the Brick under Knulli, verified on the
# device 2026-12-24. Full map: PRZYCISKI-BRICK.md. Input comes
# from evdev (brickled/input.py): the D-pad is ABS_X/ABS_Y axes
# at full deflection, NOT a hat -- hat events never fire and
# pygame get_hat(0) stays (0, 0), which is why the D-pad looked
# dead while buttons worked. Semantic SDL GameController mapping
# is shifted +4 on Knulli and wrong; never use it.
BTN_VOL_DOWN, BTN_VOL_UP = 0, 1    # KEY_VOLUMEDOWN / KEY_VOLUMEUP
BTN_0, BTN_1 = 2, 3                # exposed codes, no physical button
BTN_B, BTN_A, BTN_X, BTN_Y = 4, 5, 6, 7
# B=BTN_SOUTH (bottom) A=BTN_EAST (right) X=BTN_NORTH Y=BTN_WEST
BTN_L1, BTN_R1, BTN_L2, BTN_R2 = 8, 9, 10, 11
BTN_MENU, BTN_START, BTN_SELECT = 12, 13, 14
# Menu sends BTN_SELECT, Select sends BTN_MODE; indices are sure.
BTN_L3, BTN_R3 = 15, 16            # illuminated front fn keys (no sticks)

BUTTON_NAMES = {
    BTN_VOL_DOWN: "Vol-", BTN_VOL_UP: "Vol+", BTN_0: "BTN_0",
    BTN_1: "BTN_1", BTN_B: "B", BTN_A: "A", BTN_X: "X", BTN_Y: "Y",
    BTN_L1: "L1", BTN_R1: "R1", BTN_L2: "L2", BTN_R2: "R2",
    BTN_MENU: "Menu", BTN_START: "Start", BTN_SELECT: "Select",
    BTN_L3: "L3", BTN_R3: "R3",
}

COLOR_NAMES = [c[0] for c in COLORS]
COLOR_RGB = dict(COLORS)
MODE_KEYS = [m[0] for m in MODES]


class App:
    def __init__(self):
        pygame.init()
        pygame.joystick.init()
        # Keep references: a temporary Joystick object is garbage
        # collected and SDL closes the device (no input at all).
        self.joysticks = []
        self._init_joysticks()
        flags = 0 if SELFTEST else pygame.FULLSCREEN
        self.screen = pygame.display.set_mode((W, H), flags)
        pygame.display.set_caption("BrickLED")
        pygame.mouse.set_visible(False)
        self.fonts = ui.Fonts()
        self.W, self.H = W, H
        self.running = True
        self._buttons_down = set()
        self._menu_since = None
        self._hat_dir = (0, 0)
        self._hat_repeat_next = 0.0
        self.reader = brick_input.InputReader()
        self.assignments = brick_input.load_assignments()
        self.assign_mode = False
        self.assign_sel = 0
        self.last_input = "Press any button"
        self.fn_switch = None
        self._status_cache = ("", GREEN, 0.0)
        self.screen_name = "menu"
        self.menu_sel = 0
        self.list_sel = 0
        self.message = ""
        self.fn_silence = led.fn_silence_active()
        self.user_presets = led.load_user_presets()
        self.settings = self._load_settings()

    # ---------------------------------------------------------- state
    def _load_settings(self):
        raw = led.read_settings()
        def color(name, fallback):
            return name if name in COLOR_NAMES else fallback
        try:
            bright = int(raw.get("brightness") or 100)
        except ValueError:
            bright = 100
        mode = raw.get("mode") if raw.get("mode") in MODE_KEYS else "shimmer"
        mod = raw.get("color.mod")
        if mod not in [m[0] for m in COLOR_MODS]:
            mod = "none"
        return {
            "brightness": max(0, min(100, bright)),
            "brightness.adaptive": raw.get("brightness.adaptive") == "1",
            "mode": mode,
            "color.primary": color(raw.get("color.primary"),
                                   "Knulli Light Green"),
            "color.secondary": color(raw.get("color.secondary"),
                                     "Knulli Golden Moss"),
            "color.mod": mod,
            "color.invert.secondary":
                raw.get("color.invert.secondary") == "1",
        }

    def color_rgb(self, name):
        return COLOR_RGB.get(name, (255, 255, 255))

    def _init_joysticks(self):
        # Re-creating Joystick objects lets the old ones be GC'd,
        # which closes the SDL device and kills all input.
        if self.joysticks and \
                len(self.joysticks) == pygame.joystick.get_count():
            return
        self.joysticks = [pygame.joystick.Joystick(i)
                          for i in range(pygame.joystick.get_count())]
        for js in self.joysticks:
            js.init()
        print("BrickLED joysticks: %s" % [
            (js.get_name(), js.get_numbuttons())
            for js in self.joysticks], flush=True)

    def status_text(self):
        # Cached: daemon_running() spawns pgrep, not every frame.
        text, color, when = self._status_cache
        if time.time() - when < 2.0 and text:
            return text, color
        if self.fn_silence:
            text, color = "FN silence ON", ORANGE
        elif led.daemon_running():
            text, color = "LED daemon running", GREEN
        else:
            text, color = "LED daemon stopped", RED
        self._status_cache = (text, color, time.time())
        return text, color

    def apply(self):
        st = self.settings
        vals = {
            "brightness": st["brightness"],
            "brightness.adaptive": 1 if st["brightness.adaptive"] else 0,
            "mode": st["mode"],
            "color.palette": "Custom",
            "color.primary": st["color.primary"],
            "color.secondary": st["color.secondary"],
            "color.mod": st["color.mod"],
            "color.invert.secondary":
                1 if st["color.invert.secondary"] else 0,
        }
        self.message = led.apply_settings(vals)
        self.fn_silence = led.fn_silence_active()

    # ---------------------------------------------------------- menus
    def menu_items(self):
        st = self.settings
        mode_label = dict((m[0], m[1]) for m in MODES)[st["mode"]]
        return [
            ("Brightness", "How bright all LEDs shine",
             "%d%%" % st["brightness"]),
            ("Effect", "Static, breathing, rainbow, wave and more",
             mode_label),
            ("Top bar color", "Top bar and Select button",
             st["color.primary"]),
            ("Trigger color", "L1 L2 R1 R2 and Start button",
             st["color.secondary"]),
            ("Palettes", "Ready-made color pairs", ""),
            ("Presets", "Whole looks in one tap, yours included", ""),
            ("Extras", "Adaptive brightness, color mods, swap zones", ""),
            ("Buttons", "See every button live, assign functions", ""),
            ("Help", "Buttons and how FN silence interacts", ""),
        ]

    def list_items(self):
        name = self.screen_name
        if name == "effect":
            return [(m[1], m[2],
                     "current" if m[0] == self.settings["mode"]
                     else "") for m in MODES]
        if name in ("primary", "secondary"):
            key = "color." + name
            zone = "Top bar and Select" if name == "primary" \
                else "Triggers and Start"
            return [(c, zone,
                     "current" if c == self.settings[key] else "",
                     (self.color_rgb(c),)) for c in COLOR_NAMES]
        if name == "palettes":
            return [(p[0], "%s + %s" % (p[1], p[2]), "",
                     (self.color_rgb(p[1]), self.color_rgb(p[2])))
                    for p in PALETTES]
        if name == "presets":
            items = [(p[0], p[5], "built-in") for p in BUILTIN_PRESETS]
            items += [(p["name"], "Your saved look", "yours")
                      for p in self.user_presets]
            items.append(("Save current as preset",
                          "Keep this look for later (Y)", ""))
            return items
        if name == "extras":
            st = self.settings
            mod_label = dict((m[0], m[1]) for m in COLOR_MODS)[st["color.mod"]]
            return [
                ("Adaptive brightness",
                 "LEDs follow screen brightness",
                 "on" if st["brightness.adaptive"] else "off"),
                ("Color mod", "Twilight, sparkle or haze over colors",
                 mod_label),
                ("Swap zone colors",
                 "Triggers get the top bar color and back",
                 "on" if st["color.invert.secondary"] else "off"),
            ]
        return []

    SCREENS = ["brightness", "effect", "primary", "secondary",
               "palettes", "presets", "extras", "buttons", "help"]

    def enter(self):
        self.screen_name = self.SCREENS[self.menu_sel]
        self.assign_mode = False
        self.list_sel = 0
        if self.screen_name == "effect":
            self.list_sel = MODE_KEYS.index(self.settings["mode"])
        elif self.screen_name in ("primary", "secondary"):
            key = "color." + self.screen_name
            self.list_sel = COLOR_NAMES.index(self.settings[key])

    def choose(self):
        name, sel = self.screen_name, self.list_sel
        st = self.settings
        if name == "effect":
            st["mode"] = MODE_KEYS[sel]
        elif name in ("primary", "secondary"):
            st["color." + name] = COLOR_NAMES[sel]
        elif name == "palettes":
            _, prim, sec = PALETTES[sel]
            st["color.primary"], st["color.secondary"] = prim, sec
        elif name == "presets":
            if sel < len(BUILTIN_PRESETS):
                _, bright, mode, prim, sec, _ = BUILTIN_PRESETS[sel]
                st.update(brightness=bright, mode=mode,
                          **{"color.primary": prim,
                             "color.secondary": sec})
            elif sel < len(BUILTIN_PRESETS) + len(self.user_presets):
                p = self.user_presets[sel - len(BUILTIN_PRESETS)]
                st.update(brightness=p["brightness"], mode=p["mode"],
                          **{"color.primary": p["primary"],
                             "color.secondary": p["secondary"]})
            else:
                self.save_preset()
                return
        elif name == "extras":
            if sel == 0:
                st["brightness.adaptive"] = not st["brightness.adaptive"]
            elif sel == 1:
                mods = [m[0] for m in COLOR_MODS]
                st["color.mod"] = mods[(mods.index(st["color.mod"]) + 1)
                                       % len(mods)]
            else:
                st["color.invert.secondary"] = \
                    not st["color.invert.secondary"]
        else:
            return
        self.apply()

    def save_preset(self):
        st = self.settings
        name = "My preset %d" % (len(self.user_presets) + 1)
        self.user_presets.append({
            "name": name, "brightness": st["brightness"],
            "mode": st["mode"], "primary": st["color.primary"],
            "secondary": st["color.secondary"]})
        if led.save_user_presets(self.user_presets):
            self.message = "Saved as %s." % name
        else:
            self.message = "Could not save the preset."

    def delete_preset(self):
        sel = self.list_sel - len(BUILTIN_PRESETS)
        if 0 <= sel < len(self.user_presets):
            gone = self.user_presets.pop(sel)
            led.save_user_presets(self.user_presets)
            self.message = "Deleted %s." % gone["name"]
            self.list_sel = max(0, self.list_sel - 1)

    # ---------------------------------------------------------- input
    def run_function(self, fn):
        if fn == "brightness-":
            self.change_brightness(-5)
        elif fn == "brightness+":
            self.change_brightness(5)
        elif fn in ("effect-", "effect+"):
            step = -1 if fn == "effect-" else 1
            idx = (MODE_KEYS.index(self.settings["mode"]) + step) \
                % len(MODE_KEYS)
            self.settings["mode"] = MODE_KEYS[idx]
            self.apply()
        elif fn == "item-":
            self.on_dpad(0, -1)
        elif fn == "item+":
            self.on_dpad(0, 1)

    def on_button(self, btn):
        # Every physical button has a job (map: PRZYCISKI-BRICK.md).
        # Volume/power stay with the system; Select/Start/Menu are
        # exit handling in the loop, never actions here.
        if self.screen_name == "buttons":
            # Test screen: presses only light up (drawn from the
            # reader state). X opens assignment, B goes back.
            if self.assign_mode:
                if btn == BTN_B:
                    self.assign_mode = False
                elif btn == BTN_Y:
                    self.assignments = dict(
                        brick_input.DEFAULT_ASSIGNMENTS)
                    brick_input.save_assignments(self.assignments)
                    self.message = "Assignments reset to defaults."
            elif btn == BTN_X:
                self.assign_mode = True
            elif btn == BTN_B:
                self.screen_name = "menu"
            return
        if btn == BTN_B:
            if self.screen_name != "menu":
                self.screen_name = "menu"
            return
        if btn in brick_input.ASSIGNABLE:
            fn = self.assignments.get(btn, "none")
            if fn != "none":
                self.run_function(fn)
                return
            # Unassigned X/Y keep their preset jobs.
            if self.screen_name == "presets" and btn == BTN_Y:
                self.save_preset()
            elif self.screen_name == "presets" and btn == BTN_X:
                self.delete_preset()
            return
        if self.screen_name == "menu":
            if btn == BTN_A:
                self.enter()
            return
        if btn == BTN_A:
            self.choose()

    def on_dpad(self, dx, dy):
        # dy: +1 = down, -1 = up.
        if self.screen_name == "buttons":
            if self.assign_mode:
                if dy:
                    self.assign_sel = (self.assign_sel + dy) \
                        % len(brick_input.ASSIGNABLE)
                elif dx:
                    btn = brick_input.ASSIGNABLE[self.assign_sel]
                    fns = [f[0] for f in brick_input.FUNCTIONS]
                    cur = fns.index(self.assignments.get(btn, "none"))
                    self.assignments[btn] = fns[(cur + dx) % len(fns)]
                    brick_input.save_assignments(self.assignments)
                    self.message = "Saved to buttons.json."
            return
        if self.screen_name == "menu":
            # tile grid 3 columns, same as BrickHub/BrickSDR
            count = len(self.menu_items())
            row, col = divmod(self.menu_sel, 3)
            row = max(0, min((count - 1) // 3, row + dy))
            col = max(0, min(2, col + dx))
            self.menu_sel = min(count - 1, row * 3 + col)
            return
        if self.screen_name == "brightness":
            if dx:
                self.change_brightness(dx * 5)
            elif dy:
                self.change_brightness(-dy * 1)
            return
        items = self.list_items()
        if not items:
            return
        if dy:
            self.list_sel = (self.list_sel + dy) % len(items)
        elif dx:
            self.list_sel = (self.list_sel + dx) % len(items)
            if self.screen_name in ("effect", "primary", "secondary"):
                # live preview while browsing colors/effects
                self.choose()

    def change_brightness(self, delta):
        st = self.settings
        st["brightness"] = max(0, min(100, st["brightness"] + delta))
        self.apply()

    def handle_event(self, event):
        if event.type == pygame.JOYDEVICEADDED:
            self._init_joysticks()
        elif event.type == pygame.JOYBUTTONDOWN:
            if self.reader.available:
                return  # evdev is authoritative; avoid doubles
            print("BrickLED input: button %d (%s) down" % (
                event.button,
                BUTTON_NAMES.get(event.button, "?")), flush=True)
            self._buttons_down.add(event.button)
            if event.button == BTN_MENU:
                self._menu_since = time.time()
            if BTN_SELECT in self._buttons_down and \
                    BTN_START in self._buttons_down:
                self.running = False  # SELECT+START exit
                return
            self.on_button(event.button)
        elif event.type == pygame.JOYBUTTONUP:
            if self.reader.available:
                return
            self._buttons_down.discard(event.button)
            if event.button == BTN_MENU:
                self._menu_since = None
        elif event.type == pygame.JOYHATMOTION:
            # Never fires on the Brick (D-pad is ABS_X/ABS_Y);
            # logged only if some other pad ever sends it.
            print("BrickLED input: hat event %s" % (event.value,),
                  flush=True)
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

    # ---------------------------------------------------------- draw
    def draw(self):
        name = self.screen_name
        titles = {"menu": "LED control", "brightness": "Brightness",
                  "effect": "Effect", "primary": "Top bar color",
                  "secondary": "Trigger color", "palettes": "Palettes",
                  "presets": "Presets", "extras": "Extras",
                  "buttons": "Buttons / Input test", "help": "Help"}
        ui.draw_header(self, titles.get(name, ""))
        if name == "menu":
            ui.draw_tiles(self, self.menu_items(), self.menu_sel,
                          cols=3, top=80, tile_h=140)
            if self.message:
                self.screen.blit(self.fonts.sm.render(
                    self.message, True, MUTED), (32, 552))
            ui.draw_preview(self, top=584)
            ui.draw_footer(self, "D-pad move   L1/R1 brightness   "
                                 "A open   SELECT+START exit")
        elif name == "brightness":
            st = self.settings
            big = self.fonts.title.render("%d%%" % st["brightness"],
                                          True, (235, 240, 248))
            self.screen.blit(big, (64, 120))
            pygame.draw.rect(self.screen, (60, 68, 84),
                             (64, 190, self.W - 128, 34), border_radius=8)
            pygame.draw.rect(self.screen, (64, 170, 255),
                             (64, 190, int((self.W - 128)
                                           * st["brightness"] / 100), 34),
                             border_radius=8)
            lines = ["Left/Right changes by 5, Up/Down by 1.",
                     "Applies at once and is saved for restarts."]
            if st["brightness.adaptive"]:
                lines.append("Adaptive brightness is on: LEDs also "
                             "follow the screen.")
            y = 260
            for line in lines:
                self.screen.blit(self.fonts.md.render(line, True, MUTED),
                                 (64, y))
                y += 34
            ui.draw_preview(self, top=470)
            ui.draw_footer(self, "D-pad brightness   B back   "
                                 "SELECT+START exit")
        elif name == "buttons":
            ui.draw_buttons(self)
            if self.assign_mode:
                ui.draw_footer(self, "D-pad pick button   Left/Right "
                                     "function   Y defaults   B done")
            else:
                ui.draw_footer(self, "Press buttons to test   X assign "
                                     "functions   B back   SELECT+START exit")
        elif name == "help":
            lines = [
                "D-pad moves, A chooses, B goes back.",
                "Left/Right in menu: brightness. Hold to repeat.",
                "L1/R1 brightness, L2/R2 previous/next item,",
                "L3/R3 previous/next effect (all reassignable",
                "in Buttons). Volume and Power stay system.",
                "SELECT+START exits. Emergency: hold MENU 2 s.",
                "",
                "Zones: the daemon has two color zones.",
                "Top bar color covers the 8 top LEDs and Select.",
                "Trigger color covers L1 L2 R1 R2 and Start.",
                "",
                "FN switch: silence position turns LEDs and sound",
                "off no matter what is set here. Settings made",
                "while FN is on are saved and light up when FN",
                "comes back. Nothing here fights the FN switch.",
                "",
                "Settings live in knulli.conf (led.*), the same",
                "place Knulli itself uses, so they survive restarts.",
            ]
            y = 100
            for line in lines:
                self.screen.blit(self.fonts.md.render(line, True, MUTED),
                                 (64, y))
                y += 32
            ui.draw_footer(self, "B back   SELECT+START exit")
        else:
            items = self.list_items()
            # window of 7 rows around the selection
            start = max(0, min(self.list_sel - 3, len(items) - 7))
            window = items[start:start + 7]
            ui.draw_menu(self, window, self.list_sel - start, top=78, row_h=62)
            if self.message:
                self.screen.blit(self.fonts.sm.render(
                    self.message, True, MUTED), (64, 524))
            ui.draw_preview(self, top=566)
            extra = "   Y save preset   X delete" \
                if name == "presets" else ""
            ui.draw_footer(self, "D-pad move   A apply   B back%s   "
                                 "SELECT+START exit" % extra)
        pygame.display.flip()

    def _poll_exit(self):
        """Exit checks that do not rely on button events alone:
        SELECT+START polled directly, MENU held 2 s as emergency."""
        pressed = self.reader.pressed
        if BTN_SELECT in pressed and BTN_START in pressed:
            self.running = False
            return
        if BTN_MENU in pressed:
            if self._menu_since is None:
                self._menu_since = time.time()
        elif self._menu_since is not None and \
                BTN_MENU not in self._buttons_down:
            self._menu_since = None
        for js in self.joysticks:
            try:
                if js.get_numbuttons() > BTN_SELECT and \
                        js.get_button(BTN_SELECT) and \
                        js.get_button(BTN_START):
                    self.running = False
                    return
                if js.get_numbuttons() > BTN_MENU and \
                        js.get_button(BTN_MENU):
                    if self._menu_since is None:
                        self._menu_since = time.time()
                elif self._menu_since is not None and \
                        BTN_MENU not in self._buttons_down:
                    self._menu_since = None
            except pygame.error:
                pass
        if self._menu_since is not None and \
                time.time() - self._menu_since >= 2.0:
            self.running = False  # emergency exit: hold MENU

    def _poll_input(self):
        """All physical input from evdev (see brickled/input.py):
        buttons, D-pad axes, FN switch. D-pad hold-to-repeat with
        BrickSDR timings. pygame axes are only a fallback for
        machines without evdev."""
        for ev in self.reader.poll():
            kind = ev[0]
            if kind == "button":
                _, btn, down, raw = ev
                self.last_input = raw
                print("BrickLED input: %s" % raw, flush=True)
                if down:
                    self._buttons_down.add(btn)
                    if btn == BTN_MENU:
                        self._menu_since = time.time()
                    if BTN_SELECT in self._buttons_down and \
                            BTN_START in self._buttons_down:
                        self.running = False  # SELECT+START exit
                        return
                    self.on_button(btn)
                else:
                    self._buttons_down.discard(btn)
                    if btn == BTN_MENU:
                        self._menu_since = None
            elif kind == "dpad":
                _, dx, dy, raw = ev
                self.last_input = raw
                print("BrickLED input: %s" % raw, flush=True)
                self._hat_dir = (dx, dy)
                if (dx, dy) != (0, 0):
                    self.on_dpad(dx, dy)
                    self._hat_repeat_next = time.time() + 0.38
            elif kind == "fn":
                _, value, raw = ev
                self.fn_switch = value
                self.last_input = raw
                print("BrickLED input: %s" % raw, flush=True)
        # hold-to-repeat from current direction
        direction = self.reader.dpad if self.reader.available \
            else self._pygame_dpad()
        if not self.reader.available and direction != self._hat_dir:
            self._hat_dir = direction
            if direction != (0, 0):
                print("BrickLED input: dpad %s" % (direction,),
                      flush=True)
                self.on_dpad(*direction)
                self._hat_repeat_next = time.time() + 0.38
        elif direction != (0, 0) and \
                time.time() >= self._hat_repeat_next:
            self._hat_repeat_next = time.time() + 0.12
            self.on_dpad(*direction)

    def _pygame_dpad(self):
        """Fallback only: D-pad as joystick axes 0/1 (that is how
        SDL sees ABS_X/ABS_Y), hat if a pad ever provides one."""
        for js in self.joysticks:
            try:
                if js.get_numaxes() >= 2:
                    ax, ay = js.get_axis(0), js.get_axis(1)
                    dx = 1 if ax > 0.5 else -1 if ax < -0.5 else 0
                    dy = 1 if ay > 0.5 else -1 if ay < -0.5 else 0
                    if dx or dy:
                        return dx, dy
                if js.get_numhats() > 0:
                    hx, hy = js.get_hat(0)
                    if hx or hy:
                        return hx, -hy
            except pygame.error:
                pass
        return (0, 0)

    def run(self):
        clock = pygame.time.Clock()
        while self.running:
            for event in pygame.event.get():
                self.handle_event(event)
            self._poll_input()
            self._poll_exit()
            self.fn_silence = led.fn_silence_active()
            self.draw()
            clock.tick(30)
        self.reader.close()
        pygame.quit()
        return 0
