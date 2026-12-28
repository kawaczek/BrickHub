# -*- coding: utf-8 -*-
"""BrickCC1101 — app: main loop, screens, input (Flipper Sub-GHz style).

Screens: Read (listen + decode static protocols), Read RAW (timings,
save .sub), Saved (preview / replay own static codes / Sub Decode),
Send (transmit a saved static .sub signal),
Frequency Analyzer, Sensors (rtl_433), Add Manually (own static
EV1527 code), Timing Tuner, Settings (freq/preset/hop), Help.
Display/analysis only for received signals; replay is RAW of saved
static codes. No rolling-code emulation anywhere.

Controls: D-pad move/change, A select/start-stop, B back (NEVER
exits), X/Y context actions, SELECT+START exit (only way out).
"""
import math
import os
import shutil
import threading
import time
from datetime import datetime

import pygame

from . import rtl433 as rtl433mod
from . import ui
from .input import InputReader
from .config import (APP_NAME, BANDS, CAPTURES_DIR, GREEN, OLD_CAPTURES_DIR, H, MUTED,
                     NRF_SWEEPS, ORANGE, PRESETS, PRESET_NAMES, RED,
                     RECEIVER_FREQS, SCAN_STEP_HZ, SELFTEST,
                     SUB_PRESET_NAMES, TEXT, W, fmt_freq)
from .decoder import (analyze_timings, decode_ev1527, encode_ev1527,
                      decode_static, filter_noise, format_static,
                      format_analysis, format_code, guard_time,
                      key_hex, timing_stats, yek_hex)
from .protocol import format_info
from .subfile import (flatten_sub_files, list_sub_files, load_sub,
                      load_sub_full, safe_filename, save_sub)
from .transport import (BrickRfClient, SimulatorTransport,
                        open_transport, try_real_transport)

BTN_A, BTN_B, BTN_X, BTN_Y = 5, 4, 6, 7
BTN_L1, BTN_R1, BTN_MENU, BTN_START, BTN_SELECT = 8, 9, 12, 13, 14

MENU_ITEMS = [
    ("Read", "Listen and decode static remotes/sensors"),
    ("Read RAW", "Capture raw timings, save as .sub"),
    ("Saved", "Saved .sub files: preview, replay, decode"),
    ("Send", "Transmit a saved static signal (.sub)"),
    ("Frequency Analyzer", "CC1101 RSSI sweep 315/433.92/868.3"),
    ("Sensors (rtl_433)", "Weather sensors decoded by rtl_433"),
    ("Add Manually", "Create your own static EV1527 remote"),
    ("Timing Tuner", "Compare timings with protocol definitions"),
    ("Settings", "Frequency, modulation preset, hopping"),
    ("Help", "Button map and wiring reminders"),
]
SCREENS = ["read", "capture", "saved", "send", "analyzer", "sensors",
           "manual", "tuner", "settings", "help"]
MENU_COLS = 3
# Flipper Sub-GHz Read behaviour: entering a receiver screen starts
# listening immediately, B back to menu stops. A = pause/resume.
CAPTURE_SCREENS = ("read", "capture", "sensors", "signal",
                   "signal_raw", "signal_edit")
CAPTURE_START_TIMEOUT = 2.0   # s to wait for capture_started
# Live 2026-12-27 (0.3.5 hang, 102% CPU on A133P): every tiny
# timings packet re-ran filter+4 decoders over an 8000 buffer.
# Packet handler now only appends; decode is throttled and the
# buffer is capped, so noise cannot starve input/render.
CAPTURE_BUFFER_MAX = 2000     # timings kept after noise filter
CAPTURE_RAW_MAX = 4000        # pre-filter append cap
DECODE_INTERVAL = 0.25        # s between decode passes


class BrickRF:
    def __init__(self, client=None):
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
        self._menu_since = None
        self._tile_scroll = (None, 0)

        self._migrate_captures()
        self.client = client or BrickRfClient(open_transport())
        self.fw_text = "board: waiting for info..."
        self.client.send("ping")
        self._reconnect_at = time.time() + 3.0

        # settings (Flipper-style)
        self.freq_idx = 1                    # 433.92 MHz
        self.preset_idx = 1                  # AM270: narrower, less noise
        self.hop = False
        self._hop_at = 0.0
        self.settings_sel = 0

        # analyzer
        self.band_idx = 1
        self.scan_values = []
        self.scan_peak = []
        self.scan_busy = False
        self._next_scan_at = 0.0
        self.scan_history = []       # waterfall rows (past sweeps)
        self.tx_started_at = 0.0     # Send animation clock
        self.tx_repeat = 3
        self.sound_on = False        # beeps off by default (Settings)
        self._beep = None
        self._trans_at = 0.0         # screen transition fade clock
        self._prev_screen = "menu"
        # receiver / capture (shared buffer, Flipper Read + Read RAW)
        self.capturing = False
        self._capture_wanted = False     # auto-start / resume intent
        self._capture_pending_since = None
        self._capture_retried = False
        self.capture_timings = []
        self.decoded = []
        self.static_decoded = []
        self.analysis = None
        self.live_rssi = None
        self._decode_dirty = False
        self._decode_at = 0.0
        self._decode_sig = None
        self._decode_seq = 0
        self._radar_t0 = time.time()
        # saved / sub decode
        self.saved_files = []
        self.saved_sel = 0
        self.saved_info = ""
        self.sub_name = ""
        self.sub_freq = 0
        self.sub_preset = ""
        self.sub_timings = []
        # send (transmit saved static .sub)
        self.send_files = []
        self.send_sel = 0
        self.send_info = ""
        self.tx_busy = False
        self.tx_status = "Ready - A transmits the selected signal x3"
        self.tx_status_color = MUTED
        # tuner source
        self.tuner_timings = []
        self.tuner_label = "last capture"
        # sensors rtl_433
        self.sensor_events = []
        # Read signal list: one row per decoded signal, selection
        # stable while listening appends new rows (0.4.0)
        self.signals = []
        self.signal_sel = 0
        self.signal_action_sel = 0
        self.edit_code = []
        self.edit_pos = 0
        self.sensor_busy = False
        self.sensor_note = "Listening starts automatically, A pause/resume, X decode"
        # manual add
        self.manual_code = [0xA, 0x5, 0xC, 0x3, 0xF, 0x1]
        self.manual_pos = 0
        # nrf
        self.nrf_channels = []
        self.nrf_sweeps = 0
        self.nrf_busy = False

    # ------------------------------------------------------------ helpers
    @property
    def freq(self):
        return RECEIVER_FREQS[self.freq_idx]

    @property
    def preset(self):
        return PRESET_NAMES[self.preset_idx]

    def status_text(self):
        if self.client.disconnected:
            return "USB LOST - reconnecting..."
        if self.client.is_simulator:
            return "SIMULATOR - no board"
        return self.client.name

    def _beep_confirm(self):
        """Short confirmation beep, only if enabled in Settings.
        Any audio failure is silent - never break the app for sound."""
        if not self.sound_on or SELFTEST:
            return
        try:
            if self._beep is None:
                import array
                pygame.mixer.init(22050, -16, 1, 256)
                frames = array.array("h", [
                    int(9000 * math.sin(2 * math.pi * 880 * i / 22050))
                    for i in range(2205)])
                self._beep = pygame.mixer.Sound(buffer=frames.tobytes())
            self._beep.play()
        except Exception:
            self.sound_on = False

    def say(self, text, color=MUTED):
        self.message = text
        self.message_color = color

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
            # A dead real transport still claims the CDC interfaces.
            # Opening a second one first made both fight over the
            # device (Errno 16/5, kernel usbfs claim spam, live
            # 2026-12-27). Close and join the old client BEFORE
            # opening the new transport; fall back to the labeled
            # simulator until the board answers again.
            try:
                old.close()
            except Exception:
                pass
            self.client = BrickRfClient(SimulatorTransport())
            self.capturing = False
            self.scan_busy = False
        transport = try_real_transport()
        if transport is None:
            if getattr(self, "_capture_wanted", False) and \
                    getattr(self, "screen_name", "") in CAPTURE_SCREENS:
                self.start_capture()
            return
        self.client = BrickRfClient(transport)
        self.capturing = False
        self.scan_busy = False
        self.client.send("ping")
        self.say("Board connected on USB", GREEN)
        if getattr(self, "_capture_wanted", False) and \
                getattr(self, "screen_name", "") in CAPTURE_SCREENS:
            self.start_capture()
        if old.is_simulator:
            try:
                old.close()
            except Exception:
                pass

    def _maybe_decode(self, force=False):
        """Throttled noise-filter + decode pass (max 4/s, only on
        new timings, cached on unchanged buffer)."""
        if not self._decode_dirty:
            return
        now = time.time()
        if not force and now < self._decode_at:
            return
        self._decode_at = now + DECODE_INTERVAL
        self._decode_dirty = False
        buf = filter_noise(self.capture_timings)
        if self.live_rssi is not None and self.live_rssi < -85:
            cut = max((i for i, t in enumerate(buf) if t < -4000),
                      default=-1)
            buf = buf[:cut + 1]
        if len(buf) > CAPTURE_BUFFER_MAX:
            buf = buf[-CAPTURE_BUFFER_MAX:]
        self.capture_timings = buf
        sig = hash(tuple(buf))
        if sig == self._decode_sig:
            return
        self._decode_sig = sig
        self._decode_seq += 1
        self.decoded = decode_ev1527(buf)
        self.analysis = analyze_timings(buf, ev=self.decoded)
        self.static_decoded = decode_static(
            buf, ev=self.decoded, analysis=self.analysis,
            filtered=buf)
        self._merge_signals(buf)


    # ------------------------------------------------------------ signals
    def _merge_signals(self, buf):
        """Fold fresh decodes into the selectable Read list.
        Existing rows keep position (selection never jumps);
        repeats/RSSI/last-seen refresh in place."""
        now = time.time()
        for e in self.static_decoded:
            gap_us, gt_ratio = guard_time(buf, e["te_us"])
            if not gt_ratio and e["name"] == "Princeton/EV1527":
                gt_ratio = 31     # protocol sync gap, Flipper GT
                gap_us = 31 * e["te_us"]
            e = dict(e, gap_us=gap_us, gt_ratio=gt_ratio)
            key = (e["name"], e["code"], e["bits"])
            row = next((r for r in self.signals
                        if r["key"] == key), None)
            if row is None:
                row = dict(e)
                row.update(key=key, first_seen=now, last_seen=now,
                           rssi=self.live_rssi, freq=self.freq,
                           preset=self.preset, timings=list(buf))
                self.signals.append(row)
            else:
                row["repeats"] = max(row["repeats"], e["repeats"])
                row["te_us"] = e["te_us"]
                row["gap_us"] = e["gap_us"]
                row["gt_ratio"] = e["gt_ratio"]
                row["last_seen"] = now
                if self.live_rssi is not None:
                    row["rssi"] = self.live_rssi
                if buf:
                    row["timings"] = list(buf)
        if self.signals:
            self.signal_sel = max(0, min(self.signal_sel,
                                         len(self.signals) - 1))

    def current_signal(self):
        if 0 <= self.signal_sel < len(self.signals):
            return self.signals[self.signal_sel]
        return None

    def signal_timings(self, sig, code=None):
        """RAW timings to transmit/save for a static signal.
        Princeton re-encodes cleanly from the (possibly edited)
        code; other static protocols replay captured timings."""
        if sig["name"] == "Princeton/EV1527":
            return encode_ev1527(
                sig["code"] if code is None else code,
                te_us=sig["te_us"] or 300, repeats=4)
        return list(sig.get("timings") or self.capture_timings)

    def send_signal(self, sig, code=None):
        if sig["rolling"]:
            self.say("Rolling code: display only - Send disabled",
                     ORANGE)
            return False
        if self.tx_busy:
            self.say("Already transmitting - wait", ORANGE)
            return False
        timings = self.signal_timings(sig, code)
        if not timings:
            self.say("No timings captured for this signal", ORANGE)
            return False
        self.tx_busy = True
        self.tx_started_at = time.time()
        self.tx_repeat = 3
        self.say("Transmitting %s 0x%s x3%s..." % (
            sig["name"], sig["hex"],
            " (SIMULATOR)" if self.client.is_simulator else ""))
        if not self.client.send("cc_tx", freq=sig["freq"],
                                timings=timings[:4096], repeat=3,
                                preset=sig["preset"]):
            self.tx_busy = False
            self.say("Transmit failed: USB link lost", RED)
            return False
        return True

    def _migrate_captures(self):
        """Rescue saved .sub files at startup. Never overwrites.

        1. Flatten CAPTURES_DIR subdirs (0.4.3): <=0.4.2 built the
           save name from the protocol name, so "Princeton/EV1527"
           landed in captures/princeton/ where Saved/Send (then
           top-level only) never showed it.
        2. Copy .sub files from the old in-app captures/ dir to the
           update-proof CAPTURES_DIR (0.4.2), recursing into its
           subdirs the same way; collisions get the subdir chain
           as a name prefix, identical names already migrated are
           left alone."""
        try:
            os.makedirs(CAPTURES_DIR, exist_ok=True)
        except OSError:
            return
        flatten_sub_files(CAPTURES_DIR)
        if ".brickhub" not in CAPTURES_DIR.split(os.sep):
            return  # dev tree / tests / env override: no old-dir copy
        if os.path.normpath(OLD_CAPTURES_DIR) == \
                os.path.normpath(CAPTURES_DIR):
            return
        if not os.path.isdir(OLD_CAPTURES_DIR):
            return
        for rel in list_sub_files(OLD_CAPTURES_DIR):
            src = os.path.join(OLD_CAPTURES_DIR, rel)
            parts = rel.split(os.sep)
            candidates = [parts[-1]]
            if len(parts) > 1:
                candidates.append("-".join(parts))
            stem, ext = os.path.splitext(candidates[-1])
            candidates += ["%s-%d%s" % (stem, n, ext)
                           for n in range(2, 100)]
            for cand in candidates:
                cand = safe_filename(cand)
                dst = os.path.join(CAPTURES_DIR, cand)
                if os.path.exists(dst):
                    if self._same_file(src, dst):
                        break  # migrated on an earlier start
                    continue   # name collision: try prefixed name
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass
                break

    @staticmethod
    def _same_file(a, b):
        try:
            if os.path.getsize(a) != os.path.getsize(b):
                return False
            with open(a, "rb") as fa, open(b, "rb") as fb:
                return fa.read() == fb.read()
        except OSError:
            return False

    def save_signal(self, sig, code=None):
        if sig["rolling"]:
            self.say("Rolling code: display only - Save disabled",
                     ORANGE)
            return None
        timings = self.signal_timings(sig, code)
        if not timings:
            self.say("No timings captured for this signal", ORANGE)
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        # safe_filename is load-bearing: "Princeton/EV1527" used to
        # put a slash in the name, saving into captures/princeton/
        # where Saved/Send never listed it (fixed 0.4.3). It also
        # tames e.g. the "?" in a PT2262 tri-state hex.
        name = safe_filename("%s-%s-%s.sub" % (
            (sig["name"].split() or ["signal"])[0].lower(),
            ("%06X" % code) if code is not None else sig["hex"],
            stamp))
        path = os.path.join(CAPTURES_DIR, name)
        try:
            os.makedirs(CAPTURES_DIR, exist_ok=True)
            save_sub(path, sig["freq"], timings,
                     preset=SUB_PRESET_NAMES[sig["preset"]])
        except OSError as exc:
            self.say("Save failed: %s" % exc, RED)
            return None
        self.say("Saved %s" % path, GREEN)
        return name

    def open_signal(self):
        sig = self.current_signal()
        if sig is None:
            self.say("No signal yet - press a remote", MUTED)
            return
        self.signal_action_sel = 0
        self.screen_name = "signal"

    def open_signal_edit(self):
        sig = self.current_signal()
        if sig is None or sig["rolling"]:
            self.say("Rolling code: display only - Edit disabled",
                     ORANGE)
            return
        ndigits = max(1, (sig["bits"] + 3) // 4)
        self.edit_code = [(sig["code"] >> (4 * (ndigits - 1 - i))) & 0xF
                          for i in range(ndigits)]
        self.edit_pos = 0
        self.screen_name = "signal_edit"

    def edited_code_value(self):
        code = 0
        for d in self.edit_code:
            code = (code << 4) | d
        return code

    SIGNAL_ACTIONS = ("Send", "Save .sub", "Edit code",
                      "RAW timings", "Delete")

    def signal_action(self):
        sig = self.current_signal()
        if sig is None:
            self.screen_name = "read"
            return
        action = self.SIGNAL_ACTIONS[self.signal_action_sel]
        if action == "Send":
            self.send_signal(sig)
        elif action == "Save .sub":
            self.save_signal(sig)
        elif action == "Edit code":
            self.open_signal_edit()
        elif action == "RAW timings":
            self.screen_name = "signal_raw"
        elif action == "Delete":
            self.delete_signal()

    def delete_signal(self):
        sig = self.current_signal()
        if sig is None:
            return
        self.signals.pop(self.signal_sel)
        self.signal_sel = max(0, min(self.signal_sel,
                                     len(self.signals) - 1))
        self.say("Signal removed from list")
        self.screen_name = "read"

    # ------------------------------------------------------------ messages
    def handle_messages(self):
        for msg in self.client.poll():
            kind = msg.get("type")
            if kind == "info":
                self.fw_text = format_info(msg)
                if not msg.get("cc1101"):
                    self.say(self.fw_text, ORANGE)
            elif kind == "scan_point":
                label, center, span = BANDS[self.band_idx]
                start = center - span // 2
                idx = int(round((msg["freq"] - start) / SCAN_STEP_HZ))
                n = span // SCAN_STEP_HZ + 1
                if len(self.scan_values) != n:
                    self.scan_values = [None] * n
                    self.scan_peak = [None] * n
                if 0 <= idx < n:
                    self.scan_values[idx] = msg["rssi_dbm"]
                    peak = self.scan_peak[idx]
                    if peak is None or msg["rssi_dbm"] > peak:
                        self.scan_peak[idx] = msg["rssi_dbm"]
            elif kind == "scan_done":
                self.scan_busy = False
                self._next_scan_at = time.time() + 0.35
                if any(v is not None for v in self.scan_values):
                    self.scan_history.append(list(self.scan_values))
                    self.scan_history = self.scan_history[-48:]
            elif kind == "timings":
                data = msg.get("data") or []
                if data:
                    self.capture_timings.extend(int(t) for t in data)
                    if len(self.capture_timings) > CAPTURE_RAW_MAX:
                        self.capture_timings = \
                            self.capture_timings[-CAPTURE_RAW_MAX:]
                    self._decode_dirty = True
            elif kind == "capture_started":
                self.capturing = True
                self._capture_pending_since = None
                self._capture_retried = False
                self.say("Listening at %s %s - press a remote / wait "
                         "for a sensor" % (fmt_freq(msg.get("freq", self.freq)),
                                            msg.get("preset", self.preset)),
                         GREEN)
            elif kind == "capture_stopped":
                self.capturing = False
                self._capture_pending_since = None
                self._maybe_decode(force=True)
                self.say("Stopped: %d timings, %d decoded"
                         % (len(self.capture_timings), len(self.decoded)))
            elif kind == "tx_done":
                self.tx_busy = False
                self._beep_confirm()
                self.tx_status = "Sent OK: %d timings x%d%s" % (
                    msg.get("sent", 0), msg.get("repeat", 1),
                    " (SIMULATOR - nothing was transmitted)"
                    if self.client.is_simulator else "")
                self.tx_status_color = GREEN
                self.say("Transmitted %d timings x%d"
                         % (msg.get("sent", 0), msg.get("repeat", 1)), GREEN)
            elif kind == "nrf_scan":
                self.nrf_busy = False
                self.nrf_channels = msg.get("channels") or []
                self.nrf_sweeps = msg.get("sweeps", 0)
                self.say("nRF24 scan done: %d sweeps" % self.nrf_sweeps, GREEN)
            elif kind == "rssi":
                self.live_rssi = msg.get("rssi_dbm")
            elif kind == "error":
                if self.tx_busy:
                    self.tx_status = "Transmit failed: %s" % msg.get("error", "?")
                    self.tx_status_color = RED
                self.tx_busy = False
                self.scan_busy = False
                self.nrf_busy = False
                self.capturing = False
                self._capture_pending_since = None
                self.say("Board error: %s" % msg.get("error", "?"), RED)

    # ------------------------------------------------------------ actions
    def enter_screen(self, name):
        self.screen_name = name
        if name == "analyzer":
            self.scan_values, self.scan_peak = [], []
            self.scan_history = []
            self._next_scan_at = 0.0
        elif name == "saved":
            self.refresh_saved()
        elif name == "send":
            self.refresh_send()
        elif name == "nrf":
            self.request_nrf_scan()
        elif name == "tuner" and not self.tuner_timings:
            self.tuner_timings = list(self.capture_timings)
            self.tuner_label = "last capture"
        if name in CAPTURE_SCREENS:
            self.start_capture()

    def leave_screen(self):
        if self.screen_name in CAPTURE_SCREENS and \
                (self.capturing or self._capture_wanted):
            self.stop_capture()
        if self.screen_name == "analyzer":
            self.client.send("stop")
            self.scan_busy = False
        self.screen_name = "menu"

    def request_scan(self):
        label, center, span = BANDS[self.band_idx]
        self.scan_busy = True
        self.client.send("cc_scan", start=center - span // 2,
                         stop=center + span // 2, step=SCAN_STEP_HZ,
                         preset=self.preset)

    def request_nrf_scan(self):
        self.nrf_busy = True
        self.say("Scanning 2.4 GHz channels...")
        self.client.send("nrf_scan", sweeps=NRF_SWEEPS)

    def start_capture(self):
        """Start (or restart) listening now; capture_started confirms.
        Until it lands the screen shows STARTING and tick() retries
        once after CAPTURE_START_TIMEOUT (a lost start used to leave
        Read on 'stopped' forever, live 2026-12-27)."""
        self._capture_wanted = True
        self._capture_pending_since = time.time()
        self._capture_retried = False
        self.say("Starting receiver at %s %s..."
                 % (fmt_freq(self.freq), self.preset))
        self.client.send("cc_capture", action="start",
                         freq=self.freq, preset=self.preset)

    def stop_capture(self):
        self._capture_wanted = False
        self._capture_pending_since = None
        self.capturing = False
        self.client.send("cc_capture", action="stop")

    def toggle_capture(self):
        # A = pause/resume. Pause also cancels a pending auto-start.
        if self.capturing or self._capture_wanted:
            self.stop_capture()
            self.say("Paused - A resumes listening")
        else:
            self.start_capture()

    def _capture_watchdog(self):
        if not self._capture_wanted or self.capturing:
            return
        if self.screen_name not in CAPTURE_SCREENS:
            return
        since = self._capture_pending_since
        if since is None or time.time() - since < CAPTURE_START_TIMEOUT:
            return
        if not self._capture_retried:
            self._capture_retried = True
            self._capture_pending_since = time.time()
            self.say("No answer from receiver - retrying start...",
                     ORANGE)
            self.client.send("cc_capture", action="start",
                             freq=self.freq, preset=self.preset)
        else:
            self._capture_wanted = False
            self._capture_pending_since = None
            self.say("Receiver did not start - check USB, A retries",
                     RED)

    def clear_capture(self):
        self.capture_timings = []
        self.decoded = []
        self.static_decoded = []
        self._decode_dirty = False
        self._decode_sig = None
        self.analysis = None
        self.sensor_events = []
        # Read signal list: one row per decoded signal, selection
        # stable while listening appends new rows (0.4.0)
        self.signals = []
        self.signal_sel = 0
        self.signal_action_sel = 0
        self.edit_code = []
        self.edit_pos = 0
        self.say("Capture cleared")

    def save_capture(self):
        if not self.capture_timings:
            self.say("Nothing to save - capture something first", ORANGE)
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = safe_filename("capture-%s.sub" % stamp)
        path = os.path.join(CAPTURES_DIR, name)
        try:
            os.makedirs(CAPTURES_DIR, exist_ok=True)
            save_sub(path, self.freq, self.capture_timings,
                     preset=SUB_PRESET_NAMES[self.preset])
        except OSError as exc:
            self.say("Save failed: %s" % exc, RED)
            return None
        self.say("Saved %s (%d timings)"
                 % (path, len(self.capture_timings)), GREEN)
        return name

    def decode_sensors(self):
        if self.sensor_busy:
            return
        if not self.capture_timings:
            self.say("No capture yet - wait for signals, then X decodes", ORANGE)
            return
        self.sensor_busy = True
        self.sensor_note = "rtl_433 decoding %d timings..." \
            % len(self.capture_timings)
        timings = list(self.capture_timings)
        freq = self.freq

        def work():
            events, err = rtl433mod.decode_timings(timings, freq)
            self.sensor_events = events
            self.sensor_note = err or ("%d rtl_433 event(s)" % len(events))
            self.sensor_busy = False

        threading.Thread(target=work, daemon=True).start()

    def refresh_saved(self):
        self.saved_files = list_sub_files(CAPTURES_DIR)
        self.saved_sel = min(self.saved_sel,
                             max(0, len(self.saved_files) - 1))
        self.update_saved_info()

    def update_saved_info(self):
        if not self.saved_files:
            self.saved_info = "No .sub files in captures/ yet"
            return
        name = self.saved_files[self.saved_sel]
        try:
            freq, timings, preset = load_sub_full(
                os.path.join(CAPTURES_DIR, name))
            a = analyze_timings(timings)
            extra = (" | " + format_analysis(a)) if a else ""
            self.saved_info = "%s | %d timings%s" % (
                fmt_freq(freq), len(timings), extra)
        except Exception as exc:
            self.saved_info = "Cannot read file: %s" % exc

    def transmit_saved(self):
        if not self.saved_files:
            self.say("No .sub file selected", ORANGE)
            return
        name = self.saved_files[self.saved_sel]
        try:
            freq, timings, preset = load_sub_full(
                os.path.join(CAPTURES_DIR, name))
        except Exception as exc:
            self.say("Cannot read %s: %s" % (name, exc), RED)
            return
        self.tx_busy = True
        self.tx_started_at = time.time()
        self.tx_repeat = 3
        self.say("Transmitting %s at %s..." % (name, fmt_freq(freq)))
        self.client.send("cc_tx", freq=freq, timings=timings[:4096],
                         repeat=3,
                         preset=self.preset_for_sub(preset) or self.preset)

    @staticmethod
    def preset_for_sub(preset_str):
        """Flipper .sub preset string -> firmware preset name or None."""
        for name, sub_name in SUB_PRESET_NAMES.items():
            if preset_str == sub_name:
                return name
        return None

    def refresh_send(self):
        self.send_files = list_sub_files(CAPTURES_DIR)
        self.send_sel = min(self.send_sel,
                            max(0, len(self.send_files) - 1))
        self.update_send_info()

    def update_send_info(self):
        if not self.send_files:
            self.send_info = "No .sub files in captures/ yet"
            return
        name = self.send_files[self.send_sel]
        try:
            freq, timings, preset = load_sub_full(
                os.path.join(CAPTURES_DIR, name))
            preset_name = self.preset_for_sub(preset) or self.preset
            self.send_info = "%s | %s | %d timings | repeat x3" % (
                fmt_freq(freq), preset_name, len(timings))
        except Exception as exc:
            self.send_info = "Cannot read file: %s" % exc

    def transmit_send(self):
        """Replay one saved static .sub signal (own codes only)."""
        if self.tx_busy:
            self.say("Already transmitting - wait for the result", ORANGE)
            return
        if not self.send_files:
            self.tx_status = "Nothing to send - save a signal first"
            self.tx_status_color = ORANGE
            self.say(self.tx_status, ORANGE)
            return
        name = self.send_files[self.send_sel]
        try:
            freq, timings, preset = load_sub_full(
                os.path.join(CAPTURES_DIR, name))
        except Exception as exc:
            self.tx_status = "Cannot read %s: %s" % (name, exc)
            self.tx_status_color = RED
            self.say(self.tx_status, RED)
            return
        preset_name = self.preset_for_sub(preset) or self.preset
        self.tx_busy = True
        self.tx_started_at = time.time()
        self.tx_repeat = 3
        self.tx_status = "Transmitting %s at %s %s x3%s..." % (
            name, fmt_freq(freq), preset_name,
            " (SIMULATOR)" if self.client.is_simulator else "")
        self.tx_status_color = TEXT
        self.say(self.tx_status)
        if not self.client.send("cc_tx", freq=freq,
                                timings=timings[:4096], repeat=3,
                                preset=preset_name):
            self.tx_busy = False
            self.tx_status = "Transmit failed: USB link lost"
            self.tx_status_color = RED

    def open_sub_decode(self):
        if not self.saved_files:
            self.say("No .sub file selected", ORANGE)
            return
        name = self.saved_files[self.saved_sel]
        try:
            freq, timings, preset = load_sub_full(
                os.path.join(CAPTURES_DIR, name))
        except Exception as exc:
            self.say("Cannot read %s: %s" % (name, exc), RED)
            return
        self.sub_name, self.sub_freq = name, freq
        self.sub_preset, self.sub_timings = preset or "", timings
        self.screen_name = "subdecode"

    def save_manual(self):
        code = 0
        for d in self.manual_code:
            code = (code << 4) | d
        timings = encode_ev1527(code, te_us=350, repeats=4)
        name = safe_filename("manual-ev1527-%06X.sub" % code)
        path = os.path.join(CAPTURES_DIR, name)
        try:
            os.makedirs(CAPTURES_DIR, exist_ok=True)
            save_sub(path, self.freq, timings,
                     preset=SUB_PRESET_NAMES["AM650"])
        except OSError as exc:
            self.say("Save failed: %s" % exc, RED)
            return None
        self.say("Saved %s at %s (own static code)"
                 % (path, fmt_freq(self.freq)), GREEN)
        return name

    # ------------------------------------------------------------ input
    def on_button(self, btn):
        if btn == BTN_B:
            if self.screen_name == "subdecode":
                self.screen_name = "saved"
            elif self.screen_name in ("signal", "signal_raw",
                                      "signal_edit"):
                self.screen_name = "read"
            elif self.screen_name != "menu":
                self.leave_screen()
            return
        name = self.screen_name
        if name == "menu":
            if btn == BTN_A:
                self.enter_screen(SCREENS[self.menu_sel])
        elif name == "read":
            if btn in (BTN_L1, BTN_R1):
                step = 1 if btn == BTN_R1 else -1
                self.preset_idx = (self.preset_idx + step) % len(PRESET_NAMES)
                self.say("Preset: %s - %s" % PRESETS[self.preset_idx])
                if self._capture_wanted:
                    self.start_capture()
            elif btn == BTN_A:
                self.open_signal()
            elif btn == BTN_X:
                self.toggle_capture()
            elif btn == BTN_Y:
                sig = self.current_signal()
                if sig is not None:
                    self.save_signal(sig)
                else:
                    self.save_capture()
        elif name == "signal":
            if btn == BTN_A:
                self.signal_action()
        elif name == "signal_edit":
            sig = self.current_signal()
            if btn == BTN_A and sig is not None:
                self.save_signal(sig, code=self.edited_code_value())
            elif btn == BTN_Y and sig is not None:
                self.send_signal(sig, code=self.edited_code_value())
        elif name == "capture":
            if btn == BTN_A:
                self.toggle_capture()
            elif btn == BTN_X:
                self.clear_capture()
            elif btn == BTN_Y:
                self.save_capture()
        elif name == "sensors":
            if btn == BTN_A:
                self.toggle_capture()
            elif btn == BTN_X:
                self.decode_sensors()
            elif btn == BTN_Y:
                self.clear_capture()
        elif name == "send":
            if btn == BTN_A:
                self.transmit_send()
            elif btn == BTN_Y:
                self.refresh_send()
                self.say("File list refreshed")
        elif name == "saved":
            if btn == BTN_A:
                self.transmit_saved()
            elif btn == BTN_X:
                self.open_sub_decode()
            elif btn == BTN_Y:
                self.refresh_saved()
                self.say("File list refreshed")
        elif name == "subdecode":
            if btn == BTN_A:
                self.tuner_timings = list(self.sub_timings)
                self.tuner_label = self.sub_name
                self.screen_name = "tuner"
            elif btn == BTN_X:
                self.capture_timings = list(self.sub_timings)
                self.decode_sensors()
                self.enter_screen("sensors")
        elif name == "manual":
            if btn == BTN_A:
                self.save_manual()
        elif name == "settings":
            if btn == BTN_A:
                self.on_dpad(1, 0)
        elif name == "nrf":
            if btn == BTN_A and not self.nrf_busy:
                self.request_nrf_scan()

    def on_dpad(self, dx, dy):
        name = self.screen_name
        if name == "menu" and (dx or dy):
            row, col = divmod(self.menu_sel, MENU_COLS)
            rows = (len(MENU_ITEMS) + MENU_COLS - 1) // MENU_COLS
            row = max(0, min(rows - 1, row + dy))
            col = max(0, min(MENU_COLS - 1, col + dx))
            self.menu_sel = min(len(MENU_ITEMS) - 1, row * MENU_COLS + col)
        elif name == "analyzer" and dx:
            self.band_idx = (self.band_idx + dx) % len(BANDS)
            self.scan_values, self.scan_peak = [], []
            self.scan_history = []
            self.client.send("stop")
            self.scan_busy = False
            self._next_scan_at = 0.0
            self.say("Band: %s" % BANDS[self.band_idx][0])
        elif name == "read":
            if dy and self.signals:
                self.signal_sel = max(0, min(
                    len(self.signals) - 1, self.signal_sel + dy))
            if dx:
                self.freq_idx = (self.freq_idx + dx) % len(RECEIVER_FREQS)
                self.say("Frequency: %s" % fmt_freq(self.freq))
                if self._capture_wanted:
                    self.start_capture()
        elif name == "signal":
            sel = self.signal_action_sel + dx + 3 * dy
            self.signal_action_sel = max(
                0, min(len(self.SIGNAL_ACTIONS) - 1, sel))
        elif name == "signal_edit":
            if dx and self.edit_code:
                self.edit_pos = (self.edit_pos + dx) % len(self.edit_code)
            if dy and self.edit_code:
                self.edit_code[self.edit_pos] = \
                    (self.edit_code[self.edit_pos] - dy) % 16
        elif name in ("capture", "sensors"):
            if dx:
                self.freq_idx = (self.freq_idx + dx) % len(RECEIVER_FREQS)
                self.say("Frequency: %s" % fmt_freq(self.freq))
                if self._capture_wanted:
                    self.start_capture()
            if dy:
                self.preset_idx = (self.preset_idx + dy) % len(PRESET_NAMES)
                self.say("Preset: %s - %s" % PRESETS[self.preset_idx])
                if self._capture_wanted:
                    self.start_capture()
        elif name == "saved" and dy and self.saved_files:
            self.saved_sel = (self.saved_sel + dy) % len(self.saved_files)
            self.update_saved_info()
        elif name == "send" and dy and self.send_files:
            self.send_sel = (self.send_sel + dy) % len(self.send_files)
            self.update_send_info()
        elif name == "manual":
            if dx:
                self.manual_pos = (self.manual_pos + dx) % 6
            if dy:
                self.manual_code[self.manual_pos] = \
                    (self.manual_code[self.manual_pos] - dy) % 16
        elif name == "settings":
            if dy:
                self.settings_sel = (self.settings_sel + dy) % 4
            if dx:
                if self.settings_sel == 0:
                    self.freq_idx = (self.freq_idx + dx) % len(RECEIVER_FREQS)
                elif self.settings_sel == 1:
                    self.preset_idx = (self.preset_idx + dx) % len(PRESET_NAMES)
                elif self.settings_sel == 2:
                    self.hop = not self.hop
                else:
                    self.sound_on = not self.sound_on
                    if self.sound_on:
                        self._beep_confirm()

    def poll_evdev(self):
        if not self.reader or not self.reader.available:
            return
        for kind, *rest in self.reader.poll():
            if kind == "button" and rest[1]:
                self._buttons_down.add(rest[0])
                if rest[0] == BTN_MENU:
                    self._menu_since = time.time()
                if BTN_SELECT in self._buttons_down and \
                        BTN_START in self._buttons_down:
                    self.running = False
                    return
                self.on_button(rest[0])
            elif kind == "button":
                self._buttons_down.discard(rest[0])
                if rest[0] == BTN_MENU:
                    self._menu_since = None
            elif kind == "dpad" and (rest[0] or rest[1]):
                self.on_dpad(rest[0], rest[1])
        if self._menu_since and time.time() - self._menu_since >= 2.0:
            self.running = False

    def handle_event(self, event):
        if self.reader and self.reader.available and event.type in (
                pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP,
                pygame.JOYHATMOTION):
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
            self.on_dpad(dx, -dy)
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
    def _draw_radar(self, cx, cy, radius):
        s = self.screen
        for frac in (1.0, 0.66, 0.33):
            pygame.draw.circle(s, ui.GRID if hasattr(ui, "GRID") else MUTED,
                               (cx, cy), int(radius * frac), 1)
        if self.capturing or self._capture_wanted:
            ang = (time.time() - self._radar_t0) * 2.2
            x = cx + int(radius * math.cos(ang))
            y = cy + int(radius * math.sin(ang))
            pygame.draw.line(s, GREEN, (cx, cy), (x, y), 3)
            if self.live_rssi is not None and self.live_rssi > -75:
                pygame.draw.circle(s, GREEN, (cx, cy), 10)
        else:
            pygame.draw.circle(s, MUTED, (cx, cy), 6)

    def _receiver_lines(self):
        lines = []
        state = ("LISTENING" if self.capturing else
                 "STARTING..." if self._capture_wanted else "paused")
        rssi = ("%d dBm" % self.live_rssi) if self.live_rssi is not None \
            else "-- dBm"
        n_frames = sum(e["repeats"] for e in self.decoded)
        lines.append(("%s  %s  %s  RSSI %s  frames %d"
                      % (state, fmt_freq(self.freq), self.preset, rssi,
                         n_frames),
                      GREEN if (self.capturing or self._capture_wanted)
                      else TEXT))
        for entry in self.decoded[:3]:
            lines.append((format_code(entry), GREEN))
        for entry in getattr(self, "static_decoded", []):
            if entry["name"] == "Princeton/EV1527":
                continue
            lines.append((format_static(entry),
                          ORANGE if entry["rolling"] else GREEN))
            if len(lines) >= 7:
                break
        if self.analysis and not self.decoded:
            lines.append((format_analysis(self.analysis), TEXT))
            bits = self.analysis["bits"]
            lines.append(("bits: " + bits[:64], MUTED))
        elif not self.decoded:
            lines.append(("No frame decoded yet", MUTED))
        lines.append((self.message, self.message_color))
        return lines


    def _signal_ago(self, sig):
        ago = max(0, int(time.time() - sig["last_seen"]))
        return "just now" if ago < 2 else "%ds ago" % ago

    def _signal_row_text(self, sig):
        rssi = ("%d dBm" % sig["rssi"]) if sig.get("rssi") is not None \
            else "-- dBm"
        btn = ""
        if sig["name"] == "Princeton/EV1527":
            btn = "  Sn 0x%05X Btn %X" % (sig["code"] >> 4,
                                          sig["code"] & 0xF)
        gt = ("  GT Te*%d" % sig["gt_ratio"]) if sig.get("gt_ratio") \
            else ""
        return ("%s %dbit  Key %s%s" % (
                    sig["name"], sig["bits"],
                    key_hex(sig["code"], sig["bits"]), btn),
                "Te %d us%s  x%d  %s  %s" % (
                    sig["te_us"], gt, sig["repeats"], rssi,
                    self._signal_ago(sig)))

    def _draw_read(self):
        ui.draw_header(self, "Read - %s %s" % (fmt_freq(self.freq),
                                               self.preset))
        state = ("LISTENING" if self.capturing else
                 "STARTING..." if self._capture_wanted else "paused")
        rssi = ("%d dBm" % self.live_rssi) if self.live_rssi is not None \
            else "-- dBm"
        n_frames = sum(r["repeats"] for r in self.signals)
        col = GREEN if (self.capturing or self._capture_wanted) else TEXT
        ui.draw_lines(self, [("%s  RSSI %s  frames %d  signals %d"
                              % (state, rssi, n_frames,
                                 len(self.signals)), col)], top=84)
        self._draw_radar(940, 130, 42)
        ui.draw_rssi_bar(self, self.live_rssi, 40, 116, 620)
        if not self.signals:
            ui.draw_lines(self, [
                ("No signal yet - press a remote", MUTED),
                ("Decoded signals will appear here as a list", MUTED),
                (self.message, self.message_color)], top=180, line_h=42)
        else:
            visible = 5
            start = max(0, min(self.signal_sel - 2,
                               len(self.signals) - visible))
            y = 146
            for i in range(start, min(len(self.signals),
                                      start + visible)):
                sig = self.signals[i]
                title, desc = self._signal_row_text(sig)
                sel = i == self.signal_sel
                pygame.draw.rect(
                    self.screen, ui.PANEL_SEL if sel else ui.PANEL,
                    (40, y, self.W - 80, 82), border_radius=12)
                if not sel:
                    pygame.draw.rect(self.screen, ui.BORDER,
                                     (40, y, self.W - 80, 82), 1,
                                     border_radius=12)
                fresh = time.time() - sig["last_seen"] < 0.7
                if fresh:  # frame just received: green flash border
                    pygame.draw.rect(self.screen, GREEN,
                                     (40, y, self.W - 80, 82), 4,
                                     border_radius=12)
                tcol = ORANGE if sig["rolling"] else TEXT
                tsurf, _ = ui.fit_text(
                    [self.fonts.lg, self.fonts.md], title,
                    self.W - 170, tcol)
                self.screen.blit(tsurf, (64, y + 10))
                self.screen.blit(self.fonts.sm.render(
                    desc, True, (210, 225, 245) if sel else MUTED),
                    (64, y + 48))
                if sel:
                    self.screen.blit(self.fonts.lg.render(
                        ">", True, GREEN), (self.W - 80, y + 22))
                y += 94
            ui.draw_lines(self, [(self.message, self.message_color)],
                          top=622)
        ui.draw_footer(self, "D-pad choose  A open  X pause  Y save  "
                             "L1/R1 preset  B back  SELECT+START")

    def _draw_signal(self):
        sig = self.current_signal()
        ui.draw_header(self, "Signal")
        if sig is None:
            ui.draw_lines(self, [("No signal selected", MUTED)], top=140)
            ui.draw_footer(self, "B back  SELECT+START exit")
            return
        # Flipper-style rich info panel (live request 2026-12-27):
        # protocol/bits/freq/preset, Key, Yek, Sn+Btn, Te, GT,
        # repeats, RSSI, last seen -- large and readable.
        s, f = self.screen, self.fonts
        pygame.draw.rect(s, ui.PANEL, (40, 84, self.W - 80, 330),
                         border_radius=14)
        pygame.draw.rect(s, ui.BORDER, (40, 84, self.W - 80, 330),
                         1, border_radius=14)
        head = "%s %dbit" % (sig["name"], sig["bits"])
        s.blit(f.title.render(head, True,
                              ORANGE if sig["rolling"] else GREEN),
               (64, 100))
        right = "%s  %s" % (fmt_freq(sig["freq"]), sig["preset"])
        surf = f.lg.render(right, True, TEXT)
        s.blit(surf, (self.W - 64 - surf.get_width(), 104))
        rssi = ("%d dBm" % sig["rssi"]) if sig.get("rssi") is not None \
            else "-- dBm"
        gt = ("Te*%d (%d us)" % (sig["gt_ratio"], sig["gap_us"])
              if sig.get("gt_ratio") else "--")
        rows = [("Key", key_hex(sig["code"], sig["bits"])),
                ("Yek", yek_hex(sig["code"], sig["bits"]))]
        if sig["name"] == "Princeton/EV1527":
            rows.append(("Sn / Btn", "0x%05X  Btn %X (4b)" % (
                sig["code"] >> 4, sig["code"] & 0xF)))
        rows += [("Te / GT", "%d us   GT %s" % (sig["te_us"], gt)),
                 ("Repeats", "x%d    RSSI %s    %s" % (
                     sig["repeats"], rssi, self._signal_ago(sig)))]
        y = 152
        for label, value in rows:
            s.blit(f.md.render(label, True, MUTED), (64, y + 4))
            s.blit(f.title.render(value, True, TEXT), (220, y))
            y += 52
        if sig["rolling"]:
            s.blit(f.md.render("Rolling code: display only - "
                               "Send/Edit disabled", True, ORANGE),
                   (64, y + 2))
        ui.draw_lines(self, [(self.message, self.message_color)],
                      top=424)
        descs = {
            "Send": "Transmit x3 (static only)",
            "Save .sub": "Save to Saved list",
            "Edit code": "Change hex, save/send",
            "RAW timings": "View captured timings",
            "Delete": "Remove from this list",
        }
        items = [(a, descs[a], None) for a in self.SIGNAL_ACTIONS]
        ui.draw_tiles(self, items, self.signal_action_sel, cols=3,
                      top=462, tile_h=112)
        ui.draw_footer(self, "D-pad choose  A do it  B back to list  "
                             "SELECT+START exit")

    def _draw_signal_raw(self):
        sig = self.current_signal()
        ui.draw_header(self, "RAW timings")
        if sig is None:
            ui.draw_lines(self, [("No signal selected", MUTED)], top=140)
        else:
            title, _desc = self._signal_row_text(sig)
            timings = sig.get("timings") or []
            lines = [(title, GREEN),
                     ("%d timings (us, + carrier on)" % len(timings),
                      TEXT)]
            for i in range(0, min(len(timings), 96), 8):
                lines.append((" ".join(str(t) for t in
                                       timings[i:i + 8]), MUTED))
            ui.draw_lines(self, lines, top=96, line_h=32, mono=True)
        ui.draw_footer(self, "B back  SELECT+START exit")

    def _draw_signal_edit(self):
        sig = self.current_signal()
        ui.draw_header(self, "Edit code")
        if sig is None:
            ui.draw_lines(self, [("No signal selected", MUTED)], top=140)
            ui.draw_footer(self, "B back  SELECT+START exit")
            return
        code = "".join("%X" % d for d in self.edit_code)
        lines = [("%s  original 0x%s" % (sig["name"], sig["hex"]), TEXT),
                 ("Edited code: 0x%s" % code, GREEN),
                 ("D-pad left/right pick digit, up/down change", MUTED),
                 ("A save edited .sub   Y send edited x3", GREEN),
                 (self.message, self.message_color)]
        ui.draw_lines(self, lines, top=110, line_h=44)
        n = max(1, len(self.edit_code))
        bw = min(90, (self.W - 160) // n - 12)
        x0 = (self.W - n * (bw + 12)) // 2
        for i, d in enumerate(self.edit_code):
            x = x0 + i * (bw + 12)
            col = ui.PANEL_SEL if i == self.edit_pos else ui.PANEL
            pygame.draw.rect(self.screen, col, (x, 400, bw, 110),
                             border_radius=12)
            surf = self.fonts.title.render("%X" % d, True, TEXT)
            self.screen.blit(surf, (x + bw // 2 - surf.get_width() // 2,
                                    435))
        ui.draw_footer(self, "D-pad edit  A save .sub  Y send x3  "
                             "B back  SELECT+START exit")

    def draw(self):
        name = self.screen_name
        if name == "menu":
            ui.draw_header(self, "Sub-GHz CC1101 board")
            ui.draw_tiles(self, [(a, b, None, SCREENS[i])
                                 for i, (a, b) in enumerate(MENU_ITEMS)],
                          self.menu_sel, cols=MENU_COLS, top=84, tile_h=118)
            ui.draw_lines(self, [(self.fw_text, MUTED),
                                 (self.message, self.message_color)], top=632)
            ui.draw_footer(self, "D-pad move   A select   "
                                 "SELECT+START exit")
        elif name == "read":
            self._draw_read()
        elif name == "signal":
            self._draw_signal()
        elif name == "signal_raw":
            self._draw_signal_raw()
        elif name == "signal_edit":
            self._draw_signal_edit()
        elif name == "capture":
            ui.draw_header(self, "Read RAW - %s %s"
                           % (fmt_freq(self.freq), self.preset))
            self._draw_radar(880, 250, 105)
            ui.draw_lines(self, self._receiver_lines(), top=140, line_h=38)
            tail = self.capture_timings[-12:]
            if tail:
                ui.draw_lines(self, [("Last: " + " ".join(
                    str(t) for t in tail), MUTED)], top=560)
            ui.draw_footer(self, "A pause/resume  D-pad freq/preset  X clear  "
                                 "Y save .sub  B back  SELECT+START exit")
        elif name == "sensors":
            ui.draw_header(self, "Sensors (rtl_433) - %s" % fmt_freq(self.freq))
            self._draw_radar(880, 250, 105)
            lines = self._receiver_lines()[:1]
            lines.append((self.sensor_note, ORANGE if self.sensor_busy
                          else TEXT))
            for ev in self.sensor_events[:6]:
                lines.append((rtl433mod.format_event(ev), GREEN))
            if not self.sensor_events and not self.sensor_busy:
                lines.append(("No sensor decoded yet - listen, then X",
                              MUTED))
            lines.append((self.message, self.message_color))
            ui.draw_lines(self, lines, top=140, line_h=38)
            ui.draw_footer(self, "A pause/resume  X decode  Y clear  "
                                 "D-pad freq/preset  B back  SELECT+START")
        elif name == "analyzer":
            label, center, span = BANDS[self.band_idx]
            ui.draw_header(self, "Frequency Analyzer - %s %s"
                           % (label, self.preset))
            ui.draw_bars(
                self, self.scan_values, -110, -40,
                (40, 104, self.W - 80, 330), peak_values=self.scan_peak,
                y_labels=("-40 dBm", "-75", "-110"),
                x_labels=[(0.0, fmt_freq(center - span // 2)),
                          (0.5, fmt_freq(center)),
                          (1.0, fmt_freq(center + span // 2))])
            vals = [(i, v) for i, v in enumerate(self.scan_values)
                    if v is not None]
            if vals:  # marker on the strongest signal
                bi, bv = max(vals, key=lambda t: t[1])
                n = max(1, len(self.scan_values))
                mx = 40 + int((self.W - 80) * (bi + 0.5) / n)
                pulse = 0.5 + 0.5 * math.sin(time.time() * 6)
                pygame.draw.line(self.screen, ui.PEAK, (mx, 104),
                                 (mx, 434), 2)
                pygame.draw.circle(self.screen, ui.PEAK, (mx, 104),
                                   int(6 + 4 * pulse))
                bf = center - span // 2 + bi * SCAN_STEP_HZ
                peak_txt = ("Strongest: %d dBm at %s  (yellow = peak hold)"
                            % (bv, fmt_freq(bf)))
            else:
                peak_txt = "Peak hold shown in yellow"
            ui.draw_waterfall(self, self.scan_history,
                              (40, 462, self.W - 80, 128))
            ui.draw_lines(self, [(peak_txt, TEXT),
                                 (self.message, self.message_color)], top=600)
            ui.draw_footer(self, "D-pad left/right band   B back   "
                                 "SELECT+START exit")
        elif name == "saved":
            ui.draw_header(self, "Saved")
            if self.saved_files:
                start = max(0, min(self.saved_sel - 3,
                                   len(self.saved_files) - 7))
                items = [(n, "") for n in self.saved_files[start:start + 7]]
                ui.draw_menu(self, items, self.saved_sel - start, top=110)
            else:
                ui.draw_lines(self, [("No .sub files yet - record one in "
                                      "Read RAW and press Y", MUTED)], top=120)
            ui.draw_lines(self, [(self.saved_info, TEXT),
                                 (self.message, self.message_color)], top=640)
            ui.draw_footer(self, "D-pad choose  A replay x3  X decode  "
                                 "Y refresh  B back  SELECT+START exit")
        elif name == "send":
            ui.draw_header(self, "Send - transmit saved signal")
            if self.send_files:
                start = max(0, min(self.send_sel - 3,
                                   len(self.send_files) - 7))
                items = [(n, "") for n in self.send_files[start:start + 7]]
                ui.draw_menu(self, items, self.send_sel - start, top=110)
            else:
                ui.draw_lines(self, [("No .sub files yet - record one in "
                                      "Read RAW or Add Manually", MUTED)],
                              top=120)
            board = ("SIMULATOR - no board, nothing will be transmitted"
                     if self.client.is_simulator else self.status_text())
            ui.draw_lines(self, [(self.send_info, TEXT),
                                 (self.tx_status, self.tx_status_color),
                                 (board, ORANGE if self.client.is_simulator
                                  else MUTED)], top=600, line_h=34)
            ui.draw_footer(self, "D-pad choose  A transmit x3  Y refresh  "
                                 "B back  SELECT+START exit")
        elif name == "subdecode":
            ui.draw_header(self, "Sub Decode - %s" % self.sub_name)
            a = analyze_timings(self.sub_timings)
            lines = [("%s  %d timings  %s" % (fmt_freq(self.sub_freq),
                                              len(self.sub_timings),
                                              self.sub_preset), TEXT)]
            if a:
                lines.append((format_analysis(a), GREEN))
                lines.append(("bits: " + a["bits"][:72], MUTED))
                if a.get("ev1527"):
                    lines.append((format_code(a["ev1527"]), GREEN))
            else:
                lines.append(("No frame structure detected", ORANGE))
            lines.append((self.message, self.message_color))
            ui.draw_lines(self, lines, top=130, line_h=40)
            ui.draw_footer(self, "A timing tuner  X rtl_433 decode  "
                                 "B back  SELECT+START exit")
        elif name == "tuner":
            ui.draw_header(self, "Timing Tuner - %s" % self.tuner_label)
            stats = timing_stats(self.tuner_timings)
            if not stats:
                ui.draw_lines(self, [("No timings yet - capture in Read "
                                      "RAW first", ORANGE),
                                     (self.message, self.message_color)],
                              top=130)
            else:
                lines = [("short %d us  long %d us  gap %d us  Te %d us  "
                          "n=%d  tolerance +/-%d%%"
                          % (stats["short_us"], stats["long_us"],
                             stats["gap_us"], stats["te_us"],
                             stats["count"], stats["tolerance_pct"]), TEXT)]
                for d in stats["definitions"]:
                    lines.append(("%-20s match %3d%%  exp short %d long %d%s"
                                  % (d["name"], d["match"], d["exp_short"],
                                     d["exp_long"],
                                     (" gap %d" % d["exp_gap"])
                                     if d["exp_gap"] else ""),
                                  GREEN if d["match"] >= 80 else MUTED))
                ui.draw_lines(self, lines, top=120, line_h=36, mono=True)
                # histogram 100 us buckets
                buckets = stats["buckets"]
                peak = max(buckets) or 1
                x0, y0, bw = 60, 560, 42
                for i, count in enumerate(buckets):
                    bh = int(110 * count / peak)
                    if bh:
                        pygame.draw.rect(self.screen, ui.ACCENT,
                                         (x0 + i * bw, y0 - bh, bw - 6, bh))
                ui.draw_lines(self, [("histogram: 100 us buckets, "
                                      "0..2000+ us", MUTED)], top=575)
            ui.draw_footer(self, "B back   SELECT+START exit")
        elif name == "manual":
            ui.draw_header(self, "Add Manually - EV1527 static code")
            code = "".join("%X" % d for d in self.manual_code)
            lines = [("Code (24-bit hex): %s" % code, TEXT),
                     ("Address %s  data %s  Te 350 us  %s"
                      % (code[:5], code[5], fmt_freq(self.freq)), MUTED),
                     ("D-pad left/right pick digit, up/down change it",
                      MUTED),
                     ("A saves manual-ev1527-%s.sub to Saved" % code, GREEN),
                     ("Own static codes only.", ORANGE),
                     (self.message, self.message_color)]
            ui.draw_lines(self, lines, top=140, line_h=44)
            # digit boxes
            for i, d in enumerate(self.manual_code):
                x = 120 + i * 110
                col = ui.PANEL_SEL if i == self.manual_pos else ui.PANEL
                pygame.draw.rect(self.screen, col, (x, 430, 90, 110),
                                 border_radius=12)
                surf = self.fonts.title.render("%X" % d, True, TEXT)
                self.screen.blit(surf, (x + 45 - surf.get_width() // 2, 465))
            ui.draw_footer(self, "D-pad edit code  A save .sub  B back  "
                                 "SELECT+START exit")
        elif name == "settings":
            ui.draw_header(self, "Settings")
            rows = [
                ("Frequency", fmt_freq(self.freq)),
                ("Modulation preset", "%s - %s" % PRESETS[self.preset_idx]),
                ("Frequency hopping (Read)", "ON" if self.hop else "OFF"),
                ("Confirmation beep", "ON" if self.sound_on else "OFF"),
            ]
            items = [(a, b) for a, b in rows]
            ui.draw_menu(self, items, self.settings_sel, top=130)
            ui.draw_lines(self, [("Hopping cycles 315 / 433.92 / 868.35 "
                                  "every 2 s while listening", MUTED),
                                 (self.fw_text, MUTED),
                                 (self.message, self.message_color)], top=420)
            ui.draw_footer(self, "D-pad up/down choose  left/right change  "
                                 "B back  SELECT+START exit")
        elif name == "nrf":
            ui.draw_header(self, "nRF24 Scanner - 2.4 GHz")
            ui.draw_bars(
                self, self.nrf_channels, 0, max(1, self.nrf_sweeps),
                (40, 120, self.W - 80, 460),
                y_labels=(str(self.nrf_sweeps), str(self.nrf_sweeps // 2), "0"),
                x_labels=[(0.0, "2400 MHz"), (0.5, "2462"),
                          (1.0, "2525 MHz")])
            ui.draw_lines(self, [
                ("Bars: hits per channel (Wi-Fi 1/6/11 near ch 12/37/62)",
                 TEXT),
                (self.message, self.message_color)], top=620)
            ui.draw_footer(self, "A rescan   B back   SELECT+START exit")
        elif name == "help":
            ui.draw_header(self, "Help")
            ui.draw_lines(self, [
                "D-pad        move / freq / preset / edit",
                "A            select, pause/resume, replay, save",
                "B            back (never exits the app)",
                "X / Y        clear/decode, save .sub/refresh",
                "SELECT+START exit BrickCC1101",
                "",
                "Board: ESP32-S3 + CC1101, USB-C.",
                "Both radio modules are 3.3 V ONLY - never 5 V.",
                "Read/RAW/Saved/Send work like Flipper Sub-GHz for",
                "static codes and sensors; analysis display only.",
                "Sensors screen decodes captures with rtl_433.",
                (self.message, self.message_color),
            ], top=120, mono=True, line_h=34)
            ui.draw_footer(self, "B back   SELECT+START exit")
        self._draw_tx_animation()
        self._draw_transition()

    def _draw_tx_animation(self):
        """Expanding radio waves + repeat counter while transmitting."""
        if not self.tx_busy:
            return
        s, f = self.screen, self.fonts
        cx, cy = self.W // 2, 300
        t = time.time() - self.tx_started_at
        for k in range(3):
            frac = (t * 1.4 + k / 3.0) % 1.0
            r = int(30 + frac * 150)
            col = tuple(int(c * (1 - frac * 0.8)) for c in ui.ACCENT)
            pygame.draw.circle(s, col, (cx, cy), r, 4)
        pygame.draw.circle(s, ui.ACCENT, (cx, cy), 16)
        rep_now = min(self.tx_repeat, 1 + int(t / 0.45))
        surf = f.title.render("TRANSMITTING  %d/%d" % (rep_now,
                                                       self.tx_repeat),
                              True, ui.ACCENT)
        s.blit(surf, (cx - surf.get_width() // 2, cy + 190))

    def _draw_transition(self):
        """Cheap fade-in after a screen change (~180 ms)."""
        age = time.time() - self._trans_at
        if age >= 0.18 or SELFTEST:
            return
        overlay = pygame.Surface((self.W, self.H))
        overlay.fill(ui.BG)
        overlay.set_alpha(int(200 * (1 - age / 0.18)))
        self.screen.blit(overlay, (0, 0))

    # ------------------------------------------------------------ loop
    def tick(self):
        if self.screen_name != self._prev_screen:
            self._prev_screen = self.screen_name
            self._trans_at = time.time()
        self.maybe_reconnect()
        # First ping right after USB open can be lost while the
        # board settles (live 2026-12-27); retry until info lands.
        if not self.client.is_simulator and not self.client.disconnected \
                and self.client.info is None \
                and time.time() >= getattr(self, "_ping_at", 0):
            self._ping_at = time.time() + 2.0
            self.client.send("ping")
        self.handle_messages()
        self._maybe_decode()
        self._capture_watchdog()
        if self.hop and self._capture_wanted and \
                self.screen_name in ("read", "capture", "sensors") and \
                time.time() >= self._hop_at:
            self._hop_at = time.time() + 2.0
            self.freq_idx = (self.freq_idx + 1) % len(RECEIVER_FREQS)
            self.start_capture()
        if self.screen_name == "analyzer" and not self.scan_busy \
                and time.time() >= self._next_scan_at:
            self.request_scan()
        self._draw_if_changed()

    def _state_signature(self):
        return (self.screen_name, self.menu_sel, self.message,
                self.fw_text, self.capturing, self._capture_wanted,
                self.message_color, len(self.decoded), self.scan_busy,
                self.freq_idx, self.preset_idx, self.band_idx,
                self._decode_seq,
                tuple(self.scan_values), tuple(self.scan_peak),
                self.saved_sel if hasattr(self, "saved_sel") else 0,
                self.signal_sel, self.signal_action_sel,
                len(self.signals), tuple(self.edit_code), self.edit_pos,
                tuple((r["key"], r["repeats"]) for r in self.signals),
                self.send_sel if hasattr(self, "send_sel") else 0,
                tuple(self.manual_code), self.manual_pos,
                tuple(self.nrf_channels), self.live_rssi,
                self.client.disconnected,
                self.client.is_simulator,
                self.sound_on, len(self.scan_history),
                int(time.time() * 10)
                if (self.screen_name in ("menu", "read", "analyzer",
                                         "send", "signal")
                    or self.capturing or self._capture_wanted
                    or self.tx_busy
                    or time.time() - self._trans_at < 0.2) else 0)

    def _draw_if_changed(self):
        sig = self._state_signature()
        now = time.time()
        if sig == getattr(self, "_last_sig", None) and \
                now - getattr(self, "_last_draw_at", 0) < 1.0:
            return
        self._last_sig = sig
        self._last_draw_at = now
        self.draw()

    def run(self):
        clock = pygame.time.Clock()
        try:
            while self.running:
                for event in pygame.event.get():
                    self.handle_event(event)
                self.poll_evdev()
                self.tick()
                pygame.display.flip()
                clock.tick(30)
        finally:
            try:
                self.client.send("stop")
            except Exception:
                pass
            self.client.close()
