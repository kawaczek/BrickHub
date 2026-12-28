# -*- coding: utf-8 -*-
"""BrickHub — physical input read straight from evdev.

Why not pygame joystick: the D-pad never arrived through
pygame on the Brick under Knulli. It sends EV_ABS on
/dev/input/event3, but in two modes depending on the day:
verified live 2026-12-24 as ABS_X/ABS_Y at full deflection
(-32767/32767, hat never firing), and live 2026-12-27 as a
hat, ABS_HAT0X/Y with values -1/0/1. Both are handled below
with separate thresholds. Buttons did arrive through pygame,
the D-pad never did. So we read evdev ourselves: EV_KEY codes
for every button, EV_ABS axes/hat for the D-pad, EV_SW for
the FN switch. Full map: PRZYCISKI-BRICK.md.

No grabbing: plain read-only opens, other readers (ES, the FN
triggerhappy handler) keep working.
"""
import glob
import os
import select
import struct


# evdev event types
EV_SYN, EV_KEY, EV_ABS, EV_SW = 0, 1, 3, 5
# EV_ABS codes
ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y = 0, 1, 16, 17
# EV_SW codes
SW_TABLET_MODE = 1  # FN side switch

# Button identity = raw pygame index from PRZYCISKI-BRICK.md, so
# the rest of the app keeps one numbering. evdev code -> index.
EVDEV_TO_BUTTON = {
    114: 0,    # KEY_VOLUMEDOWN -> Vol-
    115: 1,    # KEY_VOLUMEUP   -> Vol+
    256: 2,    # BTN_0          -> no physical button (never fires)
    257: 3,    # BTN_1          -> no physical button (never fires)
    304: 4,    # BTN_SOUTH      -> B (bottom)
    305: 5,    # BTN_EAST       -> A (right)
    307: 6,    # BTN_NORTH      -> X (top)
    308: 7,    # BTN_WEST       -> Y (left)
    310: 8,    # BTN_TL         -> L1
    311: 9,    # BTN_TR         -> R1
    312: 10,   # BTN_TL2        -> L2
    313: 11,   # BTN_TR2        -> R2
    314: 12,   # BTN_SELECT     -> Menu (code name lies)
    315: 13,   # BTN_START      -> Start
    316: 14,   # BTN_MODE       -> Select (code name lies)
    317: 15,   # BTN_THUMBL     -> L3 (illuminated front fn key, left)
    318: 16,   # BTN_THUMBR     -> R3 (illuminated front fn key, right)
    116: 17,   # KEY_POWER      -> Power (event1)
}
BUTTON_TO_EVDEV = dict((v, k) for k, v in EVDEV_TO_BUTTON.items())

BUTTON_NAMES = {
    0: "Vol-", 1: "Vol+", 2: "BTN_0", 3: "BTN_1", 4: "B", 5: "A",
    6: "X", 7: "Y", 8: "L1", 9: "R1", 10: "L2", 11: "R2",
    12: "Menu", 13: "Start", 14: "Select", 15: "L3", 16: "R3",
    17: "Power",
}

AXIS_THRESHOLD = 16000  # ABS_X/Y slam to +-32767; half is safe
# ABS_HAT0X/Y only ever report -1/0/1, so any nonzero is a press.

_EVENT = struct.Struct("llHHi")  # struct input_event, aarch64


class InputReader:
    """Non-blocking evdev reader for /dev/input/event*.

    poll() returns a list of events:
      ("button", index, down_bool, raw_text)
      ("dpad", dx, dy, raw_text)   dy +1 = down, on change only
      ("fn", value, raw_text)      FN switch position
    State (pressed buttons, dpad direction) is kept for the
    Buttons screen and exit-combo polling.
    """

    def __init__(self):
        self.fds = {}          # fd -> path
        self.pressed = set()   # button indices currently down
        self.dpad = (0, 0)     # dx, dy (+1 dy = down)
        self._axis = {ABS_X: 0, ABS_Y: 0, ABS_HAT0X: 0, ABS_HAT0Y: 0}
        self.fn = None         # None until first SW event
        self._tail = {}        # fd -> partial event bytes
        for path in sorted(glob.glob("/dev/input/event*")):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            self.fds[fd] = path
        self.available = bool(self.fds)
        if self.available:
            print("BrickHub evdev: %s" % sorted(self.fds.values()),
                  flush=True)

    def close(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds = {}

    def _dpad_from_axes(self):
        def axis_sign(v):
            return 1 if v > AXIS_THRESHOLD else \
                -1 if v < -AXIS_THRESHOLD else 0

        def hat_sign(v):
            return 1 if v > 0 else -1 if v < 0 else 0
        dx = axis_sign(self._axis[ABS_X]) or \
            hat_sign(self._axis[ABS_HAT0X])
        # ABS_Y up is -32767; hat up is -1 in evdev too.
        dy = axis_sign(self._axis[ABS_Y]) or \
            hat_sign(self._axis[ABS_HAT0Y])
        return dx, dy

    def poll(self, timeout=0):
        events = []
        if not self.fds:
            return events
        try:
            ready, _, _ = select.select(list(self.fds), [], [],
                                        timeout)
        except (OSError, ValueError):
            return events
        for fd in ready:
            path = self.fds[fd]
            # drain fully; keep a per-fd tail so a partial
            # struct can never desync the stream
            data = self._tail.pop(fd, b"")
            while True:
                try:
                    chunk = os.read(fd, _EVENT.size * 64)
                except BlockingIOError:
                    break
                except OSError:
                    chunk = b""
                    break
                if not chunk:
                    break
                data += chunk
                if len(chunk) < _EVENT.size * 64:
                    break
            whole = len(data) - len(data) % _EVENT.size
            if whole < len(data):
                self._tail[fd] = data[whole:]
            for off in range(0, whole, _EVENT.size):
                _sec, _usec, typ, code, value = \
                    _EVENT.unpack_from(data, off)
                ev = self._handle(path, typ, code, value)
                if ev:
                    events.append(ev)
        return events

    def _handle(self, path, typ, code, value):
        if typ == EV_KEY and code in EVDEV_TO_BUTTON:
            # Volume is duplicated on event0 (sunxi-keyboard) and
            # event3 (pad); keep one source so it fires once.
            if code in (114, 115) and not path.endswith("event3"):
                return None
            idx = EVDEV_TO_BUTTON[code]
            down = value != 0  # 1 press, 2 autorepeat, 0 release
            if value == 2:
                return None
            if down:
                self.pressed.add(idx)
            else:
                self.pressed.discard(idx)
            raw = "%s code %d %s" % (
                BUTTON_NAMES[idx], code,
                "down" if down else "up")
            return ("button", idx, down, raw)
        if typ == EV_ABS and code in self._axis:
            self._axis[code] = value
            direction = self._dpad_from_axes()
            if direction != self.dpad:
                self.dpad = direction
                names = {(0, -1): "Up", (0, 1): "Down",
                         (-1, 0): "Left", (1, 0): "Right"}
                label = names.get(direction, "center")
                axis = "ABS_X" if code in (ABS_X, ABS_HAT0X) \
                    else "ABS_Y"
                raw = "D-pad %s (%s %d)" % (label, axis, value)
                return ("dpad", direction[0], direction[1], raw)
            return None
        if typ == EV_SW and code == SW_TABLET_MODE:
            self.fn = value
            return ("fn", value,
                    "FN switch %s" % ("silence" if value else "normal"))
        return None


