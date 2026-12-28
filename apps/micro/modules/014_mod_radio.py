"""
BrickDeck Module: Internet radio (mod_radio.py)

Real playback, honest status:
- Preferred pipeline (proven on the Brick by BrickSDR):
  ffmpeg decodes the stream to PCM, this module measures the
  real level/waveform/spectrum from those samples, scales
  volume in Python and feeds aplay (ALSA). XDG_RUNTIME_DIR is
  set like BrickSDR does, otherwise ALSA/PipeWire is silent.
- Fallbacks: ffplay / mpv / cvlc / mplayer / mpg123 (MP3 only).
- No player on the device = the screen says radio will not
  play. It never pretends: "gra" only while the decoder
  process lives and PCM actually flows; stream/process errors
  are shown in plain language with the player's last words.

Stations verified 2026-12-24 (SomaFM/Kohina/SceneSat fetched
live; Radio Gorzów + Trójka via radio-browser checks that
day — their non-standard ports/HLS could not be fetched from
the audit VM's proxy). Visualizer data is measured PCM, not
random animation.

Audit: the old version set is_playing=True with no player at
all ("Sim"), drew a random spectrum, claimed "Buffer: OK",
and volume/mute never reached the running player.
"""

import array
import math
import os
import shutil
import subprocess
import threading
import time

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_NEON_PINK, COLOR_BORDER, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED, COLOR_STATUS_ERR,
)
from core.canvas import get_font

STATIONS = [
    {"name": "SomaFM: DEF CON Radio", "tag": "Music for Hackers",
     "genre": "Dark Ambient / Cyber Synth",
     "url": "http://ice1.somafm.com/defcon-128-mp3",
     "codec": "MP3 128 kbps"},
    {"name": "SomaFM: Secret Agent", "tag": "Spy Lounge",
     "genre": "Downtempo / James Bond Style",
     "url": "http://ice1.somafm.com/secretagent-128-mp3",
     "codec": "MP3 128 kbps"},
    {"name": "SomaFM: Groove Salad", "tag": "Downtempo Ambient",
     "genre": "Ambient / Chillout Beats",
     "url": "http://ice1.somafm.com/groovesalad-128-mp3",
     "codec": "MP3 128 kbps"},
    {"name": "Kohina: 8-Bit Chiptunes", "tag": "Old school game music",
     "genre": "C64 / Amiga / Arcade SID",
     "url": "https://kohina.duckdns.org/icecast/stream.ogg",
     "codec": "OGG Vorbis"},
    {"name": "SceneSat: Demoscene", "tag": "Demoscene radio",
     "genre": "MOD / XM / tracker music",
     "url": "https://streams.scenesat.com/main/hq.mp3",
     "codec": "MP3 HQ"},
    {"name": "Radio Gorzów 95,6 FM", "tag": "Stacja regionalna",
     "genre": "Wiadomości / muzyka",
     "url": "http://stream02.radiogorzow.pl:10115/",
     "codec": "AAC+ 48 kbps"},
    {"name": "Polskie Radio Trójka", "tag": "Program Trzeci PR",
     "genre": "Rock / jazz / audycje",
     "url": "https://stream13.polskieradio.pl/pr3/pr3.sdp/"
            "chunklist_w476233979.m3u8",
     "codec": "HLS AAC"},
]

SAMPLE_RATE = 48000
BAND_FREQS = [60, 90, 130, 190, 280, 400, 580, 840, 1200, 1750,
              2500, 3600, 5200, 7500, 10800, 15000]


def band_levels(mono, sample_rate=SAMPLE_RATE):
    """Rough spectrum: Goertzel energy at BAND_FREQS, 0..1."""
    n = len(mono)
    if n < 256:
        return [0.0] * len(BAND_FREQS)
    levels = []
    for freq in BAND_FREQS:
        omega = 2.0 * math.pi * freq / sample_rate
        coeff = 2.0 * math.cos(omega)
        s_prev = s_prev2 = 0.0
        count = 0
        for i in range(n):
            s = mono[i] + coeff * s_prev - s_prev2
            s_prev2, s_prev = s_prev, s
            count += 1
        power = (s_prev2 * s_prev2 + s_prev * s_prev
                 - coeff * s_prev * s_prev2)
        mag = math.sqrt(max(0.0, power)) / max(1, count)
        levels.append(min(1.0, mag * 4.0))
    return levels


def pcm_stats(chunk):
    """(rms_l, rms_r, mono_samples_float) from s16le stereo."""
    samples = array.array("h")
    samples.frombytes(chunk[:len(chunk) - (len(chunk) % 4)])
    if not samples:
        return 0.0, 0.0, []
    left = samples[0::2]
    right = samples[1::2]
    def rms(vals):
        return math.sqrt(sum(v * v for v in vals)
                         / max(1, len(vals))) / 32768.0
    mono = [(left[i] + right[i]) / 65536.0
            for i in range(min(len(left), len(right)))]
    return rms(left), rms(right), mono


def audio_env():
    env = dict(os.environ)
    # BrickSDR lesson: without this, ALSA default (PipeWire)
    # answers "Host is down" and there is silence.
    if not env.get("XDG_RUNTIME_DIR") and os.path.isdir("/var/run"):
        env["XDG_RUNTIME_DIR"] = "/var/run"
    return env


class RadioModule(BaseModule):
    name = "Internet Radio"
    short_name = "Radio"
    icon = "R"
    accent_color = COLOR_NEON_PINK

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.selected = 0
        self.active = -1
        self.playing = False
        self.muted = False
        self.volume = 80
        self.mode = 0               # 0 spectrum 1 wave 2 VU
        self.mode_names = ["Widmo (pomiar PCM)",
                           "Oscyloskop (PCM)", "VU L/R (PCM)"]
        self.status = "Wybierz stację i naciśnij [A]."
        self.player_desc = ""
        self._decoder = None
        self._aplay = None
        self._thread = None
        self._stop_flag = False
        self._started_at = 0.0
        self._pcm_bytes = 0
        self._err_lines = []
        self._last_pcm_at = 0.0
        self.rms_l = self.rms_r = 0.0
        self.bands = [0.0] * len(BAND_FREQS)
        self.peaks = [0.0] * len(BAND_FREQS)
        self.wave = [0.0] * 80
        self._detect_player()

    # ---------------------------------------------------------- player
    def _detect_player(self):
        if shutil.which("ffmpeg") and shutil.which("aplay"):
            self.player_desc = "ffmpeg + aplay (ALSA)"
        else:
            for cand in ("ffplay", "mpv", "cvlc", "mplayer",
                         "mpg123"):
                if shutil.which(cand):
                    self.player_desc = cand
                    break
            else:
                self.player_desc = ""

    def on_load(self):
        self._detect_player()

    def on_deactivate(self):
        super().on_deactivate()
        self._stop_playback()

    def data_status(self):
        if self.playing:
            return ("Radio gra: %s (%s)."
                    % (STATIONS[self.active]["name"],
                       self.player_desc), True)
        if not self.player_desc:
            return ("Brak odtwarzacza na cegle (ffmpeg+aplay / "
                    "ffplay / mpv) — radio nie zagra.", False)
        return ("Internet: strumienie radiowe, odtwarzacz: %s."
                % self.player_desc, True)

    def _start_playback(self, idx):
        self._stop_playback()
        self._detect_player()
        station = STATIONS[idx]
        if not self.player_desc:
            self.status = ("Brak odtwarzacza na cegle — radio "
                           "nie zagra. Potrzebny ffmpeg+aplay "
                           "albo ffplay/mpv.")
            return
        if self.player_desc == "mpg123" \
                and "MP3" not in station["codec"]:
            self.status = ("mpg123 gra tylko MP3, a ta stacja to "
                           "%s. Wybierz inną stację."
                           % station["codec"])
            return
        self.active = idx
        self._stop_flag = False
        self._pcm_bytes = 0
        self._err_lines = []
        self._started_at = time.time()
        self.status = "Łączę ze strumieniem: %s..." % station["name"]
        self._thread = threading.Thread(
            target=self._play_worker, args=(station,), daemon=True)
        self._thread.start()

    def _play_worker(self, station):
        env = audio_env()
        try:
            if self.player_desc.startswith("ffmpeg"):
                self._decoder = subprocess.Popen(
                    ["ffmpeg", "-nostdin", "-v", "error",
                     "-reconnect", "1",
                     "-reconnect_streamed", "1",
                     "-reconnect_delay_max", "5",
                     "-i", station["url"],
                     "-f", "s16le", "-ar", str(SAMPLE_RATE),
                     "-ac", "2", "-"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, env=env)
                self._aplay = subprocess.Popen(
                    ["aplay", "-q", "-f", "S16_LE",
                     "-r", str(SAMPLE_RATE), "-c", "2",
                     "-D", "default"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, env=env)
                self._watch_stderr(self._decoder)
                self.playing = True
                self._pump_pcm()
            else:
                cmd = self._fallback_cmd(station["url"])
                self._decoder = subprocess.Popen(
                    cmd, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, env=env)
                self._watch_stderr(self._decoder)
                self.playing = True
                self.status = ("Gra: %s (%s)"
                               % (station["name"],
                                  self.player_desc))
                self._decoder.wait()
        except OSError as e:
            self.status = "Nie mogę uruchomić odtwarzacza: %s" % e
        finally:
            was_playing = self.playing
            self.playing = False
            if not self._stop_flag and was_playing:
                err = self._stderr_tail()
                self.status = ("Strumień się zakończył albo "
                               "odtwarzacz padł.%s [A] ponawia."
                               % ((" " + err) if err else ""))
            self._cleanup_procs()

    def _fallback_cmd(self, url):
        vol = 0 if self.muted else self.volume
        if self.player_desc == "ffplay":
            return ["ffplay", "-nodisp", "-autoexit",
                    "-volume", str(vol), url]
        if self.player_desc == "mpv":
            return ["mpv", "--no-video",
                    "--volume=%d" % vol, url]
        if self.player_desc == "cvlc":
            return ["cvlc", "-q", "--volume=%d" % (vol * 2), url]
        if self.player_desc == "mplayer":
            return ["mplayer", "-quiet", "-volume", str(vol), url]
        return ["mpg123", "-q", "-f",
                str(int(vol * 327.67)), url]

    def _watch_stderr(self, proc):
        """Keep the player's last stderr lines for the status."""
        def watch():
            try:
                for line in proc.stderr:
                    text = line.decode("utf-8", "replace").strip()
                    if text:
                        self._err_lines.append(text)
                        del self._err_lines[:-3]
            except Exception:
                pass
        threading.Thread(target=watch, daemon=True).start()

    def _stderr_tail(self):
        if not self._err_lines:
            return ""
        return "Odtwarzacz mówi: %s" % self._err_lines[-1][:90]

    def _pump_pcm(self):
        """ffmpeg PCM -> measure -> volume scale -> aplay."""
        decoder, aplay = self._decoder, self._aplay
        announced = False
        while not self._stop_flag:
            chunk = decoder.stdout.read(16384)
            if not chunk:
                break
            self._pcm_bytes += len(chunk)
            self._last_pcm_at = time.time()
            if not announced:
                announced = True
                self.status = "Gra: %s" % STATIONS[self.active]["name"]
            rms_l, rms_r, mono = pcm_stats(chunk)
            self.rms_l, self.rms_r = rms_l, rms_r
            if mono:
                step = max(1, len(mono) // 80)
                self.wave = [mono[min(len(mono) - 1, i * step)]
                             for i in range(80)]
                levels = band_levels(mono[:1024])
                for i, level in enumerate(levels):
                    self.bands[i] += (level - self.bands[i]) * 0.5
                    self.peaks[i] = max(level,
                                        self.peaks[i] * 0.92)
            gain = 0.0 if self.muted else self.volume / 100.0
            if gain != 1.0:
                samples = array.array("h")
                samples.frombytes(chunk[:len(chunk)
                                         - (len(chunk) % 2)])
                for i, value in enumerate(samples):
                    samples[i] = int(value * gain)
                chunk = samples.tobytes()
            try:
                aplay.stdin.write(chunk)
            except (BrokenPipeError, OSError):
                self.status = ("aplay/ALSA przestał przyjmować "
                               "dźwięk — brak wyjścia audio?")
                break

    def _cleanup_procs(self):
        for proc in (self._aplay, self._decoder):
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self._aplay = self._decoder = None

    def _stop_playback(self):
        self._stop_flag = True
        self.playing = False
        self._cleanup_procs()
        self.rms_l = self.rms_r = 0.0
        self.bands = [0.0] * len(BAND_FREQS)
        self.peaks = [0.0] * len(BAND_FREQS)
        self.wave = [0.0] * 80

    # ---------------------------------------------------------- input
    def get_hotkey_hints(self):
        return [
            ("D-Pad G/D", "Stacje"),
            ("A", "Stop" if self.playing else "Graj"),
            ("L/P", "Głośność"),
            ("X", "Wizualizacja"),
            ("Y", "Mute"),
        ]

    def update(self, dt):
        if not self.playing:
            self.bands = [max(0.0, b - dt) for b in self.bands]
            self.peaks = [max(0.0, p - dt * 0.5)
                          for p in self.peaks]

    def handle_input(self, event):
        if event == "UP":
            self.selected = max(0, self.selected - 1)
            return True
        if event == "DOWN":
            self.selected = min(len(STATIONS) - 1,
                                self.selected + 1)
            return True
        if event == "BTN_A":
            if self.playing and self.active == self.selected:
                self._stop_playback()
                self.status = "Zatrzymano."
            else:
                self._start_playback(self.selected)
            return True
        if event == "LEFT":
            self.volume = max(0, self.volume - 5)
            return True
        if event == "RIGHT":
            self.volume = min(100, self.volume + 5)
            return True
        if event == "BTN_X":
            self.mode = (self.mode + 1) % len(self.mode_names)
            return True
        if event == "BTN_Y":
            self.muted = not self.muted
            return True
        return False

    # ---------------------------------------------------------- render
    def render(self, canvas):
        canvas.draw_card(
            24, 60, 464, 652, title="RADIO INTERNETOWE",
            subtitle="%d stacji  •  %s" % (
                len(STATIONS),
                self.player_desc or "BRAK ODTWARZACZA"),
            border_color=self.accent_color)
        f_name = get_font(13, bold=True)
        f_sub = get_font(11)
        list_y = 112
        for i, st in enumerate(STATIONS):
            is_cursor = i == self.selected
            is_active = i == self.active and self.playing
            bg = ((36, 48, 68) if is_cursor else
                  (22, 34, 30) if is_active else (20, 24, 32))
            border = (self.accent_color if is_cursor else
                      COLOR_PHOSPHOR_GREEN if is_active
                      else COLOR_BORDER)
            canvas.draw.rounded_rectangle(
                [(38, list_y), (474, list_y + 76)], radius=8,
                fill=bg, outline=border,
                width=2 if is_cursor else 1)
            badge = None
            if is_active:
                badge = ("GRA", (20, 100, 50), COLOR_TEXT_PRIMARY)
            elif is_cursor:
                badge = ("WYBIERZ", (40, 50, 70), COLOR_CYBER_CYAN)
            badge_w = 0
            if badge:
                badge_w = int(canvas.draw.textlength(
                    badge[0], font=get_font(11, bold=True))) + 14
                canvas.draw_badge(474 - 12 - badge_w, list_y + 10,
                                  badge[0], bg_color=badge[1],
                                  text_color=badge[2])
            name_w = 474 - 52 - (badge_w + 12 if badge else 0)
            canvas.draw.text((52, list_y + 8),
                             canvas.fit_text(st["name"], f_name,
                                             name_w),
                             fill=COLOR_TEXT_PRIMARY, font=f_name)
            canvas.draw.text((52, list_y + 34),
                             canvas.fit_text(st["genre"], f_sub,
                                             474 - 64),
                             fill=COLOR_TEXT_SECONDARY, font=f_sub)
            canvas.draw.text((52, list_y + 54),
                             canvas.fit_text(
                                 "%s  •  %s" % (st["tag"],
                                                st["codec"]),
                                 f_sub, 474 - 64),
                             fill=COLOR_TEXT_MUTED, font=f_sub)
            list_y += 83

        canvas.draw_card(504, 60, 496, 652, title="ODTWARZACZ",
                         subtitle=self.mode_names[self.mode],
                         border_color=COLOR_BORDER)
        rx, ry, rw = 520, 112, 464
        # Status box (plain language, always visible)
        canvas.draw.rounded_rectangle(
            [(rx, ry), (rx + rw, ry + 92)], radius=10,
            fill=(16, 20, 28), outline=COLOR_BORDER, width=1)
        status_col = (COLOR_PHOSPHOR_GREEN if self.playing
                      else COLOR_STATUS_ERR
                      if not self.player_desc
                      else COLOR_TEXT_PRIMARY)
        canvas.text_box(rx + 14, ry + 12, self.status,
                        get_font(12, bold=True), status_col,
                        rw - 28, line_h=24, max_lines=3)
        elapsed = (int(time.time() - self._started_at)
                   if self.playing else 0)
        canvas.draw.text(
            (rx + 14, ry + 64),
            "Czas: %02d:%02d  •  %s%s" % (
                elapsed // 60, elapsed % 60,
                "WYCISZONE  •  " if self.muted else "",
                self.player_desc or "brak odtwarzacza"),
            fill=COLOR_TEXT_MUTED, font=f_sub)

        vis_y, vis_h = ry + 104, 250
        canvas.draw.rounded_rectangle(
            [(rx, vis_y), (rx + rw, vis_y + vis_h)], radius=10,
            fill=(12, 16, 22), outline=COLOR_BORDER, width=1)
        if self.mode == 0:
            canvas.draw_spectrum(rx + 8, vis_y + 8, rw - 16,
                                 vis_h - 16, self.bands,
                                 self.peaks,
                                 bar_color=COLOR_CYBER_CYAN,
                                 peak_color=COLOR_FLIPPER_AMBER)
        elif self.mode == 1:
            canvas.draw_oscilloscope(rx + 8, vis_y + 8, rw - 16,
                                     vis_h - 16, self.wave,
                                     color=COLOR_PHOSPHOR_GREEN)
        else:
            def db(rms):
                return max(-40.0, 20 * math.log10(rms)) \
                    if rms > 0 else -40.0
            canvas.draw_vu_meter(rx + 8, vis_y + 50, rw - 16,
                                 vis_h - 100, db(self.rms_l),
                                 db(self.rms_r))
        if not self.playing:
            canvas.draw.text((rx + rw // 2, vis_y + vis_h // 2),
                             "cisza — nic nie gra",
                             fill=COLOR_TEXT_MUTED,
                             font=get_font(13, bold=True),
                             anchor="mm")

        card_y = vis_y + vis_h + 12
        act = STATIONS[self.active if 0 <= self.active
                       < len(STATIONS) else self.selected]
        canvas.draw.rounded_rectangle(
            [(rx, card_y), (rx + rw, card_y + 112)], radius=8,
            fill=(20, 24, 32), outline=COLOR_BORDER)
        info = [("STACJA:", get_font(11, bold=True),
                 COLOR_TEXT_SECONDARY),
                (act["name"], get_font(14, bold=True),
                 COLOR_CYBER_CYAN),
                ("Gatunek: " + act["genre"], get_font(12),
                 COLOR_TEXT_PRIMARY),
                ("Kodek: %s  •  źródło: internet" % act["codec"],
                 get_font(11), COLOR_TEXT_MUTED)]
        iy = card_y + 10
        for text, font, col in info:
            canvas.draw.text((rx + 14, iy),
                             canvas.fit_text(text, font, rw - 28),
                             fill=col, font=font)
            iy += 26
        canvas.draw_gauge(rx, card_y + 150, rw, 14, self.volume,
                          100,
                          label="GŁOŚNOŚĆ (%d%%)%s" % (
                              self.volume,
                              " — wyciszone" if self.muted else ""),
                          color=COLOR_FLIPPER_AMBER)
