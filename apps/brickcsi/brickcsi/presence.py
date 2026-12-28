# -*- coding: utf-8 -*-
"""Presence detection from CSI motion samples.

The firmware reports motion 0..1 per sample. We smooth it (EMA)
and apply hysteresis around the user's threshold so the
PRESENT/CLEAR indicator does not flap on the boundary:
PRESENT once the smoothed motion reaches the threshold, CLEAR
again only below 70% of it.
"""
import time
from collections import deque


class PresenceDetector:
    def __init__(self, threshold=0.35, alpha=0.35):
        self.threshold = threshold
        self.alpha = alpha
        self.smoothed = 0.0
        self.present = False
        self.samples = 0
        self._times = deque(maxlen=200)

    def set_threshold(self, threshold):
        self.threshold = threshold
        self._reevaluate()

    def reset(self):
        self.smoothed = 0.0
        self.present = False
        self.samples = 0
        self._times.clear()

    def _reevaluate(self):
        if self.smoothed >= self.threshold:
            self.present = True
        elif self.smoothed < self.threshold * 0.7:
            self.present = False

    def feed(self, motion, now=None):
        """One sample; returns the current PRESENT (True) / CLEAR."""
        motion = max(0.0, min(1.0, float(motion)))
        if self.samples == 0:
            self.smoothed = motion
        else:
            self.smoothed += self.alpha * (motion - self.smoothed)
        self.samples += 1
        self._times.append(time.time() if now is None else now)
        self._reevaluate()
        return self.present

    def samples_per_second(self, now=None, window=2.0):
        """Measured sample rate over the last `window` seconds."""
        now = time.time() if now is None else now
        while self._times and now - self._times[0] > window:
            self._times.popleft()
        if len(self._times) < 2:
            return 0.0
        span = self._times[-1] - self._times[0]
        if span <= 0:
            return 0.0
        return (len(self._times) - 1) / span

    @property
    def label(self):
        return "PRESENT" if self.present else "CLEAR"
