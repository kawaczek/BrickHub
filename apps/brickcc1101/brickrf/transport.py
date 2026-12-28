# -*- coding: utf-8 -*-
"""BrickRF transports: real board over userspace USB CDC (pyusb,
the BrickMesh mechanism — Knulli has no cdc_acm kernel driver) and
a clearly labeled simulator for demo/testing without hardware.

Transport interface: write_line(str), read_line(timeout)->str|None,
close(), plus .name and .is_simulator.
"""
import json
import math
import random
import struct
import threading
import time

from . import protocol
from .config import USB_IDS
from .decoder import encode_ev1527


class TransportError(Exception):
    pass


# ---------------------------------------------------------------- simulator
class SimulatorTransport:
    """Fake BrickRF board. Every status text says SIMULATOR so demo
    data is never mistaken for a real measurement."""

    is_simulator = True
    name = "SIMULATOR (no board)"

    def __init__(self, seed=42):
        self._rng = random.Random(seed)
        self._queue = []
        self._lock = threading.Lock()
        self._capturing = False
        self._capture_freq = 433_920_000
        self._next_burst = 0.0
        self._next_rssi = 0.0
        self._preset = "AM650"
        self._closed = False
        self.sent_tx = []  # timings the app asked to transmit (tests)

    # -- helpers ------------------------------------------------------
    def _push(self, msg):
        with self._lock:
            self._queue.append(json.dumps(msg))

    def _rssi_at(self, freq):
        base = -96 + self._rng.uniform(0, 6)
        for center, peak, width in ((433_920_000, -52, 60_000),
                                    (315_000_000, -68, 40_000),
                                    (868_300_000, -74, 50_000)):
            d = abs(freq - center)
            if d < width * 4:
                base = max(base, peak - 30.0 * (d / (width * 4)) ** 2
                           + self._rng.uniform(-2, 2))
        return int(round(base))

    # -- interface ----------------------------------------------------
    def write_line(self, line):
        try:
            msg = json.loads(line)
        except ValueError:
            self._push({"type": "error", "cmd": "", "error": "bad JSON"})
            return
        cmd = msg.get("cmd")
        if msg.get("preset") in ("AM650", "AM270", "FM476", "FM238"):
            self._preset = msg["preset"]
        elif msg.get("preset") is not None:
            self._push({"type": "error", "cmd": cmd or "",
                        "error": "unknown preset"})
            return
        if cmd in ("ping", "info"):
            self._push({"type": "info", "fw": "BrickCC1101 0.2.0 SIMULATOR",
                        "board": "SIMULATOR", "cc1101": True,
                        "cc_status": "ok", "cc_partnum": 0,
                        "cc_version": 20, "cc_partnum_hex": "0x00",
                        "cc_version_hex": "0x14", "nrf24": True,
                        "nrf_status": "ok", "nrf_config_hex": "0x0F",
                        "nrf_status_hex": "0x0E", "freq": 433920000,
                        "preset": self._preset,
                        "presets": ["AM650", "AM270", "FM476", "FM238"]})
        elif cmd == "cc_rssi":
            freq = int(msg.get("freq", 433920000))
            self._push({"type": "rssi", "freq": freq,
                        "preset": self._preset,
                        "rssi_dbm": self._rssi_at(freq)})
        elif cmd == "cc_scan":
            start = int(msg.get("start", 433050000))
            stop = int(msg.get("stop", 434790000))
            step = max(1000, int(msg.get("step", 25000)))
            points = 0
            f = start
            while f <= stop:
                self._push({"type": "scan_point", "freq": f,
                            "rssi_dbm": self._rssi_at(f)})
                points += 1
                f += step
            self._push({"type": "scan_done", "points": points})
        elif cmd == "cc_capture":
            if msg.get("action") == "start":
                self._capturing = True
                self._capture_freq = int(msg.get("freq", 433920000))
                self._next_burst = time.time() + 0.3
                self._next_rssi = time.time() + 0.2
                self._push({"type": "capture_started",
                            "freq": self._capture_freq,
                            "preset": self._preset})
            else:
                self._capturing = False
                self._push({"type": "capture_stopped", "edges": 0})
        elif cmd == "cc_tx":
            timings = msg.get("timings") or []
            if not timings:
                self._push({"type": "error", "cmd": cmd,
                            "error": "cc_tx needs a non-empty timings array"})
            else:
                self.sent_tx.append(list(timings))
                self._push({"type": "tx_done", "sent": len(timings),
                            "repeat": int(msg.get("repeat", 1))})
        elif cmd == "nrf_scan":
            sweeps = int(msg.get("sweeps", 20))
            channels = []
            for ch in range(126):
                hits = self._rng.randint(0, 2)
                for center, strength in ((12, 0.9), (37, 0.7), (62, 0.85),
                                         (2, 0.4), (26, 0.35), (80, 0.4)):
                    hits += int(sweeps * strength
                                * math.exp(-((ch - center) / 3.0) ** 2)
                                * self._rng.uniform(0.7, 1.0))
                channels.append(min(sweeps, hits))
            self._push({"type": "nrf_scan", "sweeps": sweeps,
                        "channels": channels})
        elif cmd == "stop":
            self._capturing = False
            self._push({"type": "stopped"})
        else:
            self._push({"type": "error", "cmd": cmd or "",
                        "error": "unknown cmd"})

    def read_line(self, timeout=0.1):
        deadline = time.time() + max(0.0, timeout)
        while True:
            with self._lock:
                if self._queue:
                    return self._queue.pop(0)
            if self._capturing and time.time() >= self._next_rssi:
                self._next_rssi = time.time() + 0.5
                burst = time.time() >= self._next_burst - 0.15
                self._push({"type": "rssi", "freq": self._capture_freq,
                            "preset": self._preset,
                            "rssi_dbm": -55 if burst else
                            self._rssi_at(self._capture_freq)})
                continue
            if self._capturing and time.time() >= self._next_burst:
                self._next_burst = time.time() + 1.2
                # a simulated EV1527 remote, code 0xA5C3F1, Te 350 us
                data = encode_ev1527(0xA5C3F1, te_us=350, repeats=3)
                self._push({"type": "timings", "data": data})
                continue
            if time.time() >= deadline or self._closed:
                return None
            time.sleep(0.005)

    def close(self):
        self._closed = True
        self._capturing = False


# ---------------------------------------------------------------- USB CDC
class UsbCdcTransport:
    """Userspace USB CDC-ACM over pyusb/libusb, same approach as
    BrickMesh's UsbCdcSerial: find the CDC data interface bulk
    endpoints, set line coding, raise DTR, then read/write lines."""

    is_simulator = False

    def __init__(self, vid=None, pid=None):
        try:
            import usb.core
            import usb.util
        except ImportError as exc:
            raise TransportError("pyusb not available: %s" % exc)
        self._usb_core = usb.core
        self._usb_util = usb.util
        dev = None
        candidates = [(vid, pid)] if vid else USB_IDS
        for v, p in candidates:
            dev = usb.core.find(idVendor=v, idProduct=p)
            if dev is not None:
                vid, pid = v, p
                break
        if dev is None:
            raise TransportError(
                "BrickRF board not found on USB (looked for %s)"
                % ", ".join("%04x:%04x" % t for t in candidates))
        self.vid, self.pid = vid, pid
        self.name = "USB %04x:%04x" % (vid, pid)
        self.dev = dev
        self._rx = bytearray()
        self._claimed = []
        self._closed = False
        try:
            self._open()
        except Exception:
            self.close()
            raise

    def _open(self):
        usb = self._usb_core
        util = self._usb_util
        dev = self.dev
        for cfg in dev:
            for intf in cfg:
                try:
                    if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                        dev.detach_kernel_driver(intf.bInterfaceNumber)
                except usb.USBError:
                    pass
        # set_configuration() is REQUIRED here: on this kernel it is
        # what claims the CDC interfaces for usbfs; without it every
        # transfer fails Errno 16 (verified live 2026-12-27). It
        # only fights when a previous transport still holds the
        # device, so reconnect closes the old client first.
        dev.set_configuration()
        cfg = dev.get_active_configuration()
        self.ep_out = self.ep_in = None
        self.comm_intf = 0
        for intf in cfg:
            if intf.bInterfaceClass == 0x02:      # CDC communications
                self.comm_intf = intf.bInterfaceNumber
            if intf.bInterfaceClass == 0x0A:      # CDC data
                for ep in intf:
                    if util.endpoint_direction(ep.bEndpointAddress) \
                            == util.ENDPOINT_OUT:
                        self.ep_out = ep
                    else:
                        self.ep_in = ep
        if self.ep_out is None or self.ep_in is None:
            raise TransportError("CDC data endpoints not found on %s"
                                 % self.name)
        try:  # SET_LINE_CODING 115200 8N1, then DTR on
            dev.ctrl_transfer(0x21, 0x20, 0, self.comm_intf,
                              struct.pack("<IBBB", 115200, 0, 0, 8),
                              timeout=500)
            dev.ctrl_transfer(0x21, 0x22, 1, self.comm_intf, None,
                              timeout=500)
        except usb.USBError:
            pass
        time.sleep(0.2)  # let TinyUSB CDC settle after DTR

    def write_line(self, line):
        if self._closed:
            raise TransportError("USB write failed: transport closed")
        data = (line + "\n").encode("utf-8")
        try:
            for i in range(0, len(data), 4096):
                self.ep_out.write(data[i:i + 4096], timeout=2000)
        except Exception as exc:
            raise TransportError("USB write failed: %s" % exc)

    def read_line(self, timeout=0.1):
        deadline = time.time() + max(0.0, timeout)
        while True:
            if self._closed:
                return None
            idx = self._rx.find(b"\n")
            if idx >= 0:
                line = bytes(self._rx[:idx])
                del self._rx[:idx + 1]
                return line.decode("utf-8", "replace").strip()
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            try:
                chunk = self.ep_in.read(512,
                                        timeout=max(1, int(remaining * 1000)))
                if chunk:
                    self._rx.extend(chunk)
            except self._usb_core.USBTimeoutError:
                return None
            except Exception as exc:
                raise TransportError("USB read failed: %s" % exc)

    def close(self):
        if self._closed:
            return
        self._closed = True
        for num in self._claimed:
            try:
                self._usb_util.release_interface(self.dev, num)
            except Exception:
                pass
        self._claimed = []
        try:
            self._usb_util.dispose_resources(self.dev)
        except Exception:
            pass


def try_real_transport():
    """UsbCdcTransport or None (board not plugged in yet)."""
    try:
        return UsbCdcTransport()
    except TransportError:
        return None


def open_transport(prefer_simulator=False):
    """Real board if present, else the simulator (labeled as such)."""
    if not prefer_simulator:
        try:
            return UsbCdcTransport()
        except TransportError:
            pass
    return SimulatorTransport()


# ---------------------------------------------------------------- client
class BrickRfClient:
    """Line-protocol client: a reader thread parses board messages
    into a queue; the UI polls it, tests can wait for a type."""

    def __init__(self, transport):
        self.transport = transport
        self.info = None
        self.disconnected = False
        self.last_error = ""
        self._queue = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    @property
    def is_simulator(self):
        return self.transport.is_simulator

    @property
    def name(self):
        return self.transport.name

    def _reader(self):
        while not self._stop.is_set():
            try:
                line = self.transport.read_line(timeout=0.1)
            except TransportError as exc:
                self.disconnected = True
                self.last_error = str(exc)
                self._deliver({"type": "error", "cmd": "",
                               "error": str(exc)})
                return
            if not line:
                continue
            try:
                msg = protocol.parse_line(line)
            except protocol.ProtocolError:
                continue  # boot noise etc.: not a protocol message
            if msg.get("type") == "info":
                self.info = msg
            self._deliver(msg)

    def _deliver(self, msg):
        with self._lock:
            self._queue.append(msg)

    def send(self, cmd, **fields):
        """Never raises: a yanked USB cable marks the client
        disconnected and the UI offers reconnect instead of dying."""
        try:
            self.transport.write_line(
                protocol.encode_command(cmd, **fields))
            return True
        except Exception as exc:
            self.disconnected = True
            self.last_error = str(exc)
            self._deliver({"type": "error", "cmd": cmd,
                           "error": "USB link lost: %s" % exc})
            return False

    def poll(self):
        """All messages received since the last poll (list of dicts)."""
        with self._lock:
            out, self._queue = self._queue, []
        return out

    def wait_for(self, msg_type, timeout=3.0):
        """Block until a message of the given type arrives (tests/CLI)."""
        deadline = time.time() + timeout
        stash = []
        try:
            while time.time() < deadline:
                for msg in self.poll():
                    if msg.get("type") == msg_type:
                        return msg
                    stash.append(msg)
                time.sleep(0.01)
            return None
        finally:
            with self._lock:
                self._queue = stash + self._queue

    def close(self):
        self._stop.set()
        self.transport.close()
        # Reader polls with a 0.1 s timeout, so it exits promptly;
        # join so no thread touches the USB device after close()
        # returns (reconnect opens a fresh transport right after).
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
