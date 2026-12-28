"""
BrickDeck Input Manager - Unified Gamepad & Keyboard Input Layer
Normalizes Linux evdev hardware events and PC keyboard into unified tokens.
"""

import os
import sys
import glob
import select
import struct
import queue
import threading
import time
import termios
import tty
from typing import Optional

# Standard Normalized Event Names
EVENT_UP        = "UP"
EVENT_DOWN      = "DOWN"
EVENT_LEFT      = "LEFT"
EVENT_RIGHT     = "RIGHT"
EVENT_A         = "BTN_A"
EVENT_B         = "BTN_B"
EVENT_X         = "BTN_X"
EVENT_Y         = "BTN_Y"
EVENT_L1        = "BTN_L1"
EVENT_R1        = "BTN_R1"
EVENT_L2        = "BTN_L2"
EVENT_R2        = "BTN_R2"
EVENT_L3        = "BTN_L3"
EVENT_R3        = "BTN_R3"
EVENT_SELECT    = "SELECT"
EVENT_START     = "START"
EVENT_MENU      = "MENU"
EVENT_QUIT      = "QUIT"

# Linux evdev keycode mapping (Standard gamepad & TrimUI Brick keys)
EVDEV_KEY_MAP = {
    103: EVENT_UP,
    108: EVENT_DOWN,
    105: EVENT_LEFT,
    106: EVENT_RIGHT,
    28:  EVENT_A,      # KEY_ENTER
    57:  EVENT_A,      # KEY_SPACE
    304: EVENT_B,      # BTN_SOUTH = physical B (bottom)
    1:   EVENT_B,      # KEY_ESC
    14:  EVENT_B,      # KEY_BACKSPACE
    305: EVENT_A,      # BTN_EAST = physical A (right)
    307: EVENT_X,      # BTN_X / BTN_NORTH
    45:  EVENT_X,      # KEY_X
    308: EVENT_Y,      # BTN_Y / BTN_WEST
    21:  EVENT_Y,      # KEY_Y
    310: EVENT_L1,     # BTN_TL (L1 bumper)
    311: EVENT_R1,     # BTN_TR (R1 bumper)
    312: EVENT_L2,     # BTN_TL2
    313: EVENT_R2,     # BTN_TR2
    314: EVENT_MENU,   # BTN_SELECT code, but physical Menu key
    315: EVENT_START,  # BTN_START
    316: EVENT_SELECT, # BTN_MODE code, but physical Select key
    317: EVENT_L3,     # BTN_THUMBL (front fn key, left)
    318: EVENT_R3,     # BTN_THUMBR (front fn key, right)
    139: EVENT_MENU,   # KEY_MENU
}

# Terminal / PC Keyboard mapping
KEYBOARD_MAP = {
    "w": EVENT_UP,
    "s": EVENT_DOWN,
    "a": EVENT_LEFT,
    "d": EVENT_RIGHT,
    "\x1b[A": EVENT_UP,
    "\x1b[B": EVENT_DOWN,
    "\x1b[D": EVENT_LEFT,
    "\x1b[C": EVENT_RIGHT,
    "q": EVENT_L1,
    "e": EVENT_R1,
    " ": EVENT_A,
    "\r": EVENT_A,
    "\n": EVENT_A,
    "b": EVENT_B,
    "\x7f": EVENT_B,
    "\x08": EVENT_B,
    "x": EVENT_X,
    "y": EVENT_Y,
    "m": EVENT_MENU,
    "\x1b": EVENT_MENU,
}


class InputManager:
    """Listens for hardware and keyboard inputs in background worker."""

    def __init__(self, enable_terminal: bool = True):
        self.enable_terminal = enable_terminal
        self.events = queue.Queue()
        self.running = False
        self.threads = []
        self._orig_termios = None

    def start(self):
        """Start background input listeners."""
        self.running = True

        # 1. Start evdev listener for /dev/input/event*
        t_evdev = threading.Thread(target=self._evdev_worker, daemon=True)
        t_evdev.start()
        self.threads.append(t_evdev)

        # 2. Start terminal keyboard listener if on PC/TTY
        if self.enable_terminal and sys.stdin.isatty():
            t_term = threading.Thread(target=self._terminal_worker, daemon=True)
            t_term.start()
            self.threads.append(t_term)

    def stop(self):
        """Stop listeners and restore terminal settings."""
        self.running = False
        if self._orig_termios and sys.stdin.isatty():
            try:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._orig_termios)
            except Exception:
                pass

    def poll_event(self) -> Optional[str]:
        """Return next normalized event string, or None."""
        try:
            return self.events.get_nowait()
        except queue.Empty:
            return None

    def _evdev_worker(self):
        """Monitor Linux /dev/input/event* nodes.

        Brick (Knulli) map, verified 2026-12-24: B=304, A=305,
        X=307, Y=308, L1=310, R1=311, L2=312, R2=313, Menu=314,
        Start=315, Select=316, L3=317, R3=318. D-pad is EV_ABS
        ABS_X/ABS_Y at +-32767 (the hat never fires). Exit is
        SELECT+START together, or MENU held for 2 s; a short MENU
        press is EVENT_MENU (back to tile home), B never exits.
        """
        paths = sorted(glob.glob("/dev/input/event*"))
        fds = []
        for p in paths:
            try:
                fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
                fds.append(fd)
            except Exception:
                pass
        if not fds:
            return
        fmt = "llHHi"
        sz = struct.calcsize(fmt)
        axis_dir = {}       # ev_code -> -1/0/1 (ABS_X=0, ABS_Y=1)
        axis_repeat = {}    # ev_code -> next repeat time
        pressed = set()     # evdev codes currently down
        menu_since = None
        menu_fired = False
        while self.running:
            r, _, _ = select.select(fds, [], [], 0.02)
            now = time.monotonic()
            for fd in r:
                try:
                    data = os.read(fd, sz * 32)
                except Exception:
                    continue
                for i in range(0, len(data) - sz + 1, sz):
                    _, _, ev_type, ev_code, ev_value = \
                        struct.unpack_from(fmt, data, i)
                    if ev_type == 1:  # EV_KEY
                        if ev_value == 1:
                            pressed.add(ev_code)
                            if ev_code == 314:  # Menu: wait, short vs hold
                                menu_since, menu_fired = now, False
                            elif ev_code in EVDEV_KEY_MAP:
                                self.events.put(EVDEV_KEY_MAP[ev_code])
                            if 315 in pressed and 316 in pressed:
                                self.events.put(EVENT_QUIT)
                        elif ev_value == 0:
                            pressed.discard(ev_code)
                            if ev_code == 314 and not menu_fired:
                                self.events.put(EVENT_MENU)
                                menu_since = None
                    elif ev_type == 3 and ev_code in (0, 1, 16, 17):
                        # ABS_X/ABS_Y = D-pad; hat codes kept as fallback
                        if ev_code in (16, 17):
                            direction = -1 if ev_value < 0 else \
                                (1 if ev_value > 0 else 0)
                            code = 0 if ev_code == 16 else 1
                        else:
                            direction = -1 if ev_value < -16384 else \
                                (1 if ev_value > 16384 else 0)
                            code = ev_code
                        if direction != axis_dir.get(code, 0):
                            axis_dir[code] = direction
                            if direction:
                                self.events.put(
                                    (EVENT_LEFT if direction < 0
                                     else EVENT_RIGHT) if code == 0 else
                                    (EVENT_UP if direction < 0
                                     else EVENT_DOWN))
                                axis_repeat[code] = now + 0.35
                            else:
                                axis_repeat.pop(code, None)
            # D-pad auto-repeat while held
            for code, direction in list(axis_dir.items()):
                if direction and now >= axis_repeat.get(code, 1e18):
                    self.events.put(
                        (EVENT_LEFT if direction < 0 else EVENT_RIGHT)
                        if code == 0 else
                        (EVENT_UP if direction < 0 else EVENT_DOWN))
                    axis_repeat[code] = now + 0.09
            # MENU held 2 s = emergency exit
            if menu_since is not None and not menu_fired \
                    and now - menu_since >= 2.0:
                menu_fired = True
                self.events.put(EVENT_QUIT)
        for fd in fds:
            try:
                os.close(fd)
            except Exception:
                pass

    def _terminal_worker(self):
        """Read non-blocking keys from terminal on PC."""
        fd = sys.stdin.fileno()
        try:
            self._orig_termios = termios.tcgetattr(fd)
            tty.setraw(fd)
        except Exception:
            return

        while self.running:
            r, _, _ = select.select([sys.stdin], [], [], 0.05)
            if r:
                try:
                    ch = sys.stdin.read(1)
                    if ch == "\x1b":  # Potential escape sequence
                        # Read rest of escape sequence if available
                        r2, _, _ = select.select([sys.stdin], [], [], 0.02)
                        if r2:
                            seq = sys.stdin.read(2)
                            ch += seq
                    if ch in ("\x03",):  # Ctrl+C
                        self.events.put(EVENT_QUIT)
                        break
                    if ch in KEYBOARD_MAP:
                        self.events.put(KEYBOARD_MAP[ch])
                except Exception:
                    break
