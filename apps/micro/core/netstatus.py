# -*- coding: utf-8 -*-
"""Visible internet connection indicator (2026-12-24).

Łukasz: when an app connects to the internet he wants to SEE
the connection — connecting, source address, download
progress, success or failure, fetch time. No silence.

The shared runner wraps urllib.request.urlopen once, so every
mini app reports automatically without code changes. The
runner draws a pill under the header: "Łączę z host…",
"Pobrano z host • 15:52:10 • 12 KB" or "Brak połączenia
z host". Plain language, always visible while fresh.
"""
import threading
import time
import urllib.parse
import urllib.request

_lock = threading.Lock()
_state = {
    "phase": "idle",      # idle | connecting | ok | fail
    "host": "",
    "bytes": 0,
    "started": 0.0,
    "finished": 0.0,
    "error": "",
}
_installed = False


def _host_of(url):
    try:
        full = url.full_url if hasattr(url, "full_url") else str(url)
        return urllib.parse.urlparse(full).netloc or full[:40]
    except Exception:
        return "internet"


def _set(**kw):
    with _lock:
        _state.update(kw)


def install():
    """Wrap urlopen once; safe to call repeatedly."""
    global _installed
    if _installed:
        return
    _installed = True
    real_urlopen = urllib.request.urlopen

    def tracked_urlopen(url, *args, **kwargs):
        host = _host_of(url)
        _set(phase="connecting", host=host, bytes=0,
             started=time.time(), error="")
        try:
            resp = real_urlopen(url, *args, **kwargs)
        except Exception as e:
            _set(phase="fail", finished=time.time(),
                 error=type(e).__name__)
            raise
        # Wrap read() to count downloaded bytes live.
        real_read = resp.read

        def counting_read(*a, **kw):
            data = real_read(*a, **kw)
            if data:
                with _lock:
                    _state["bytes"] += len(data)
            # read() without size (or short read) = whole body
            size = a[0] if a else kw.get("amt", -1)
            if not data or size is None or size < 0 or len(data) < size:
                _set(phase="ok", finished=time.time())
            return data

        try:
            resp.read = counting_read
        except Exception:
            _set(phase="ok", finished=time.time())
        return resp

    urllib.request.urlopen = tracked_urlopen


def status():
    """(text, ok_bool, fresh_bool) for the runner pill."""
    with _lock:
        st = dict(_state)
    if st["phase"] == "idle":
        return "", True, False
    host = st["host"]
    if st["phase"] == "connecting":
        dots = "." * (1 + int(time.time() * 2) % 3)
        kb = st["bytes"] / 1024.0
        extra = " • %.0f KB" % kb if kb >= 1 else ""
        return "Łączę z %s%s%s" % (host, extra, dots), True, True
    when = time.strftime("%H:%M:%S", time.localtime(st["finished"]))
    fresh = time.time() - st["finished"] < 20
    if st["phase"] == "ok":
        kb = st["bytes"] / 1024.0
        size = " • %.0f KB" % kb if kb >= 1 else ""
        return ("Pobrano z %s • %s%s" % (host, when, size),
                True, fresh)
    return ("Brak połączenia z %s • %s" % (host, when),
            False, fresh)


def report(host, phase, nbytes=0, error=""):
    """Manual reporting for websocket/raw-socket modules (006).

    phase: connecting | ok | fail. Same pill as urlopen traffic.
    """
    _set(phase=phase, host=host, bytes=nbytes,
         started=time.time() if phase == "connecting" else _state["started"],
         finished=time.time() if phase in ("ok", "fail") else _state["finished"],
         error=error)
