# -*- coding: utf-8 -*-
"""BrickESP transports: real board over userspace USB CDC (pyusb,
the BrickMesh/BrickCSI mechanism — Knulli has no cdc_acm kernel
driver) and a clearly labeled simulator for demo/testing without
hardware.

Transport interface: write_line(str), read_line(timeout)->str|None,
close(), plus .name and .is_simulator.

The ota_start line contains the Wi-Fi password: nothing in this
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
from .config import FIRMWARE_REQUIRED, USB_IDS


class TransportError(Exception):
    pass


# ---------------------------------------------------------------- simulator
class SimulatorTransport:
    """Fake BrickESP board (firmware 0.4.0 behaviour). Every status
    text says SIMULATOR so demo data is never mistaken for a real
    measurement: BLE devices, Wi-Fi networks, temperature, OTA
    progress and the ESP-NOW peer are all invented, and labeled.

    Nothing streams until the matching start command arrives —
    exactly like the real board. Intervals are injectable so tests
    and the selftest run fast."""

    is_simulator = True
    name = "SIMULATOR (no board)"

    NETWORKS = [
        {"ssid": "SIMULATOR-WIFI", "rssi": -46, "channel": 6,
         "auth": "WPA2"},
        {"ssid": "SIM-NEIGHBOUR", "rssi": -68, "channel": 6,
         "auth": "WPA2"},
        {"ssid": "SIM-HOME-2G", "rssi": -74, "channel": 1,
         "auth": "WPA3"},
        {"ssid": "SIM-OPEN", "rssi": -82, "channel": 11,
         "auth": "open"},
        {"ssid": "SIM-FAR", "rssi": -88, "channel": 3,
         "auth": "WPA2"},
    ]

    # (mac, name, base rssi, adv_type); name "" = nameless advert,
    # the name arrives later as if in a scan response.
    BLE_DEVICES = [
        ("AA:BB:CC:00:00:01", "SIM-Phone", -52, "ADV_IND"),
        ("AA:BB:CC:00:00:02", "SIM-Watch", -63, "ADV_IND"),
        ("AA:BB:CC:00:00:03", "", -71, "ADV_NONCONN_IND"),
        ("AA:BB:CC:00:00:04", "SIM-Beacon", -79, "ADV_SCAN_IND"),
        ("AA:BB:CC:00:00:05", "SIM-Earbuds", -85, "ADV_IND"),
        ("AA:BB:CC:00:00:06", "", -92, "ADV_NONCONN_IND"),
    ]

    def __init__(self, seed=42, ble_interval=0.18, temp_interval=0.6,
                 ota_interval=0.12):
        self._rng = random.Random(seed)
        self._queue = []
        self._lock = threading.Lock()
        self._closed = False
        self.commands = []  # command names only (tests); no fields
        self.ble_interval = ble_interval
        self.temp_interval = temp_interval
        self.ota_interval = ota_interval
        self._ble_on = False
        self._ble_next = 0.0
        self._ble_idx = 0
        self._temp_on = False
        self._temp_next = 0.0
        self._temp_started = 0.0
        self._ota_pct = None      # None = no OTA running
        self._ota_next = 0.0
        self._espnow_on = False
        self._espnow_channel = 1
        self.led_state = None     # last led command (no secrets)

    # -- helpers ------------------------------------------------------
    def _push(self, msg):
        with self._lock:
            self._queue.append(json.dumps(msg))

    def _error(self, cmd, text):
        self._push({"type": "error", "cmd": cmd or "", "error": text})

    def _temp_celsius(self, now):
        elapsed = now - (self._temp_started or now)
        return round(36.5 + 2.2 * math.sin(elapsed / 9.0)
                     + self._rng.uniform(-0.15, 0.15), 2)

    def _ble_advert(self):
        mac, name, base, adv = \
            self.BLE_DEVICES[self._ble_idx % len(self.BLE_DEVICES)]
        self._ble_idx += 1
        # the nameless device reveals its name every 3rd advert,
        # like a scan response arriving only sometimes
        if not name and self._ble_idx % 3 == 0:
            name = "SIM-Sensor"
        return {"type": "ble", "mac": mac, "name": name,
                "rssi": int(round(base + self._rng.uniform(-4, 4))),
                "adv_type": adv}

    # -- interface ----------------------------------------------------
    def write_line(self, line):
        try:
            msg = json.loads(line)
        except ValueError:
            self._error("", "bad JSON")
            return
        cmd = msg.get("cmd")
        self.commands.append(cmd)
        if cmd in ("ping", "info"):
            self._push({"type": "info",
                        "fw": "BrickESP %s SIMULATOR" % FIRMWARE_REQUIRED,
                        "board": "SIMULATOR", "csi": True, "ble": True,
                        "led": True, "temp": True, "ota": True,
                        "espnow": True})
        elif cmd == "ble_scan_start":
            self._ble_on = True
            self._ble_next = time.time()
            self._push({"type": "ble_scan_started"})
        elif cmd == "ble_scan_stop":
            self._ble_on = False
            self._push({"type": "ble_scan_stopped"})
        elif cmd in ("wifi_scan", "csi_scan"):
            # answer in the shape that was asked for, so both the
            # 0.4.0 and the tolerant csi_scan path get exercised
            kind = "wifi_scan" if cmd == "wifi_scan" else "csi_scan"
            self._push({"type": kind,
                        "networks": list(self.NETWORKS)})
        elif cmd == "led":
            self.led_state = {"r": msg.get("r", 0), "g": msg.get("g", 0),
                              "b": msg.get("b", 0),
                              "mode": msg.get("mode", "on")}
            ack = {"type": "led"}
            ack.update(self.led_state)
            self._push(ack)
        elif cmd == "temp":
            self._push({"type": "temp",
                        "celsius": self._temp_celsius(time.time())})
        elif cmd == "temp_stream" or cmd in ("temp_stream_start",
                                             "temp_stream_stop"):
            start = msg.get("action") == "start" \
                or cmd == "temp_stream_start"
            self._temp_on = bool(start)
            if start:
                self._temp_started = time.time()
                self._temp_next = self._temp_started
            self._push({"type": "temp_stream",
                        "action": "start" if start else "stop"})
        elif cmd == "ota_info":
            self._push({"type": "ota_info",
                        "fw": "BrickESP %s SIMULATOR" % FIRMWARE_REQUIRED,
                        "partition": "app0 (SIMULATOR)",
                        "free_kb": 1536})
        elif cmd == "ota_start":
            if not msg.get("ssid") or not msg.get("url"):
                self._error(cmd, "ota_start needs ssid and url")
                return
            self._ota_pct = 0
            self._ota_next = time.time()
            self._push({"type": "ota", "pct": 0})
        elif cmd == "espnow_start":
            self._espnow_on = True
            self._espnow_channel = int(msg.get("channel", 1))
            self._push({"type": "espnow_started",
                        "channel": self._espnow_channel})
        elif cmd == "espnow_send":
            if not self._espnow_on:
                self._error(cmd, "espnow not started")
                return
            self._push({"type": "espnow_sent",
                        "text": msg.get("text", "")})
            # a clearly labeled simulated peer answers
            self._push({"type": "espnow", "mac": "AA:BB:CC:00:00:99",
                        "text": "SIM peer: got it (%s)"
                                % msg.get("text", "")[:40],
                        "rssi": -58})
        elif cmd == "espnow_stop":
            self._espnow_on = False
            self._push({"type": "espnow_stopped"})
        else:
            self._error(cmd, "unknown cmd")

    def read_line(self, timeout=0.1):
        deadline = time.time() + max(0.0, timeout)
        while True:
            with self._lock:
                if self._queue:
                    return self._queue.pop(0)
            now = time.time()
            if self._ble_on and now >= self._ble_next:
                self._ble_next = now + self.ble_interval
                self._push(self._ble_advert())
                continue
            if self._temp_on and now >= self._temp_next:
                self._temp_next = now + self.temp_interval
                self._push({"type": "temp",
                            "celsius": self._temp_celsius(now)})
                continue
            if self._ota_pct is not None and now >= self._ota_next:
                self._ota_next = now + self.ota_interval
                self._ota_pct = min(100, self._ota_pct
                                    + self._rng.randint(4, 9))
                self._push({"type": "ota", "pct": self._ota_pct})
                if self._ota_pct >= 100:
                    self._ota_pct = None
                continue
            if now >= deadline or self._closed:
                return None
            time.sleep(0.005)

    def close(self):
        self._closed = True
        self._ble_on = self._temp_on = self._espnow_on = False
        self._ota_pct = None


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
                "BrickESP board not found on USB (looked for %s)"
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
class BrickEspClient:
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
        Fields are never logged (ota_start carries the password)."""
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
