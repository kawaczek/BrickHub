# -*- coding: utf-8 -*-
"""BrickCSI transports: real board over userspace USB CDC (pyusb,
the BrickMesh/BrickRF mechanism — Knulli has no cdc_acm kernel
driver) and a clearly labeled simulator for demo/testing without
hardware.

Transport interface: write_line(str), read_line(timeout)->str|None,
close(), plus .name and .is_simulator.

The csi_start line contains the Wi-Fi password: nothing in this
module logs lines, and the simulator records command *names*
only, never their fields.
"""
import json
import math
import random
import struct
import threading
import time

from . import protocol
from .config import USB_IDS


class TransportError(Exception):
    pass


# ---------------------------------------------------------------- simulator
class SimulatorTransport:
    """Fake BrickCSI board (firmware 0.3.0 behaviour). Every status
    text says SIMULATOR so demo data is never mistaken for a real
    measurement. CSI samples carry a realistic motion wave:
    quiet stretches, then a burst as if someone walked through."""

    is_simulator = True
    name = "SIMULATOR (no board)"

    NETWORKS = [
        {"ssid": "SIMULATOR-WIFI", "rssi": -48, "channel": 6,
         "auth": "WPA2"},
        {"ssid": "SIM-NEIGHBOUR", "rssi": -71, "channel": 1,
         "auth": "WPA2"},
        {"ssid": "SIM-OPEN", "rssi": -83, "channel": 11, "auth": "open"},
    ]

    def __init__(self, seed=42):
        self._rng = random.Random(seed)
        self._queue = []
        self._lock = threading.Lock()
        self._running = False
        self._ping_ms = 100
        self._next_sample = 0.0
        self._started_at = 0.0
        self._closed = False
        self.commands = []  # command names only (tests); no fields

    # -- helpers ------------------------------------------------------
    def _push(self, msg):
        with self._lock:
            self._queue.append(json.dumps(msg))

    def _motion_at(self, elapsed):
        """0..1 motion: slow presence wave (~16 s period) + noise,
        so PRESENT and CLEAR both occur in a demo/selftest."""
        wave = max(0.0, math.sin(elapsed * 2 * math.pi / 16.0)) ** 2
        burst = 0.25 * max(0.0, math.sin(elapsed * 2.1)) ** 6
        motion = 0.04 + 0.78 * wave + burst \
            + self._rng.uniform(-0.03, 0.03)
        return max(0.0, min(1.0, motion))

    def _sample(self, now):
        elapsed = now - self._started_at
        motion = self._motion_at(elapsed)
        amp_mean = 16.0 + 6.0 * motion + self._rng.uniform(-1, 1)
        amp_var = 0.4 + 9.0 * motion ** 2 + self._rng.uniform(0, 0.6)
        return {
            "type": "csi",
            "t": int(elapsed * 1000),
            "rssi": int(round(-52 + self._rng.uniform(-3, 3)
                              - 4 * motion)),
            "amp_mean": round(amp_mean, 2),
            "amp_var": round(amp_var, 2),
            "motion": round(motion, 3),
            "amp": [round(amp_mean + 5 * math.sin(i / 3.0 + elapsed)
                          * (0.3 + motion), 1) for i in range(16)],
        }

    # -- interface ----------------------------------------------------
    def write_line(self, line):
        try:
            msg = json.loads(line)
        except ValueError:
            self._push({"type": "error", "cmd": "", "error": "bad JSON"})
            return
        cmd = msg.get("cmd")
        self.commands.append(cmd)
        if cmd in ("ping", "info"):
            self._push({"type": "info",
                        "fw": "BrickCSI 0.3.0 SIMULATOR",
                        "board": "SIMULATOR", "csi": True})
        elif cmd == "csi_scan":
            self._push({"type": "csi_scan",
                        "networks": list(self.NETWORKS)})
        elif cmd == "csi_start":
            if not msg.get("ssid"):
                self._push({"type": "error", "cmd": cmd,
                            "error": "csi_start needs an ssid"})
                return
            self._running = True
            self._ping_ms = max(10, int(msg.get("ping_ms", 100)))
            self._started_at = time.time()
            self._next_sample = self._started_at
            self._push({"type": "csi_started",
                        "ssid": msg["ssid"],
                        "channel": int(msg.get("channel", 0)),
                        "ping_ms": self._ping_ms})
        elif cmd == "csi_stop":
            self._running = False
            self._push({"type": "csi_stopped"})
        else:
            self._push({"type": "error", "cmd": cmd or "",
                        "error": "unknown cmd"})

    def read_line(self, timeout=0.1):
        deadline = time.time() + max(0.0, timeout)
        while True:
            with self._lock:
                if self._queue:
                    return self._queue.pop(0)
            now = time.time()
            if self._running and now >= self._next_sample:
                self._next_sample = now + self._ping_ms / 1000.0
                self._push(self._sample(now))
                continue
            if now >= deadline or self._closed:
                return None
            time.sleep(0.005)

    def close(self):
        self._closed = True
        self._running = False


# ---------------------------------------------------------------- USB CDC
class UsbCdcTransport:
    """Userspace USB CDC-ACM over pyusb/libusb, same approach as
    BrickRF: find the CDC data interface bulk endpoints, set line
    coding, raise DTR, then read/write lines."""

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
                "BrickCSI board not found on USB (looked for %s)"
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
        # transfer fails Errno 16 (verified live with BrickRF).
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
class BrickCsiClient:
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
        disconnected and the UI offers reconnect instead of dying.
        Fields are never logged (csi_start carries the password)."""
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
