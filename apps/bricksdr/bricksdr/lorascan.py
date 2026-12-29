# -*- coding: utf-8 -*-
"""BrickSDR — skaner LoRa/MeshCore (tylko odbiór i analiza energii).

Słucha pasma 868/869 MHz przez istniejący WaterfallStream (RTL-SDR)
i wykrywa paczki energii w kanałach LoRa: MeshCore Gorzów
869,618 MHz BW62,5 SF8, kanały LoRaWAN EU868 868,1/868,3/868,5
BW125 oraz 869,525 BW250. Nie dekoduje treści, nie nadaje.
Wykrycie = energia kanału wyraźnie nad podłogą szumu przez kilka
kolejnych linii widma (chirp LoRa trwa ms–setki ms, więc widać go
w kilku liniach; pojedynczy impuls odrzucamy jako zakłócenie).
"""
import math
import time
from datetime import datetime

CENTER = 869_618_000          # MeshCore Gorzów
CHANNELS = [
    ("MeshCore 869.618 SF8", 869_618_000, 62_500),
    ("LoRa 869.525 BW250", 869_525_000, 250_000),
    ("LoRaWAN 868.100", 868_100_000, 125_000),
    ("LoRaWAN 868.300", 868_300_000, 125_000),
    ("LoRaWAN 868.500", 868_500_000, 125_000),
]
THRESHOLD_DB = 8.0            # nad podłogą szumu
MIN_LINES = 2                 # chirp w >=2 liniach widma


def channel_energy(spec_db, center_hz, sample_rate, chan_hz, bw_hz):
    """Średnia energia (dB) binów kanału z linii widma albo None."""
    if not spec_db:
        return None
    n = len(spec_db)
    bin_hz = sample_rate / n
    lo = int((chan_hz - bw_hz / 2 - center_hz) / bin_hz + n / 2)
    hi = int((chan_hz + bw_hz / 2 - center_hz) / bin_hz + n / 2)
    lo, hi = max(0, lo), min(n, hi)
    if hi <= lo:
        return None
    vals = [10 ** (v / 10.0) for v in spec_db[lo:hi]]
    return 10 * math.log10(sum(vals) / len(vals))


def noise_floor(spec_db):
    if not spec_db:
        return None
    s = sorted(spec_db)
    return s[len(s) // 4]     # dolny kwartyl = podłoga


class LoRaScanner:
    def __init__(self):
        self.events = []      # dict: time, channel, freq, rssi, snr, lines
        self.levels = {}      # nazwa -> (energia dB, snr dB)
        self.noise = None
        self._streak = {}
        self._peak = {}
        self.lines_seen = 0
        self.started = None

    def reset(self):
        self.__init__()
        self.started = time.time()

    def feed(self, spec_db, center_hz=CENTER, sample_rate=1_024_000,
             now=None):
        """Jedna linia widma -> lista nowych wykryć."""
        now = now or time.time()
        self.lines_seen += 1
        self.noise = noise_floor(spec_db)
        if self.noise is None:
            return []
        found = []
        hot = []
        for name, freq, bw in sorted(CHANNELS, key=lambda c: c[2]):
            if any(abs(freq - hf) < bw / 2 for hf in hot):
                continue  # węższy kanał w środku już wykryty

            e = channel_energy(spec_db, center_hz, sample_rate, freq, bw)
            if e is None:
                continue
            snr = e - self.noise
            self.levels[name] = (e, snr)
            if snr >= THRESHOLD_DB:
                hot.append(freq)
                self._streak[name] = self._streak.get(name, 0) + 1
                self._peak[name] = max(self._peak.get(name, e), e)
            else:
                if self._streak.get(name, 0) >= MIN_LINES:
                    ev = {"time": datetime.fromtimestamp(now)
                          .strftime("%H:%M:%S"),
                          "channel": name, "freq": freq,
                          "rssi": round(self._peak[name], 1),
                          "snr": round(self._peak[name] - self.noise, 1),
                          "lines": self._streak[name]}
                    self.events.append(ev)
                    found.append(ev)
                self._streak[name] = 0
                self._peak.pop(name, None)
        self.events = self.events[-50:]
        return found

    @property
    def elapsed(self):
        return int(time.time() - self.started) if self.started else 0
