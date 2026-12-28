"""
BrickDeck Module: Flipper Zero companion (mod_flipper.py)

Self-contained USB client, stdlib only (no pyserial, no
external flipper_proto — the old version imported a helper
from a sibling app that is NOT in the BrickFlipper package,
so on the Brick it could never connect at all).

How it works:
- scans /dev/ttyACM* + /dev/ttyUSB*, identifies a Flipper by
  USB VID:PID 0483:5740 in /sys when available;
- opens the port with termios, reads device info from the
  text CLI (device_info), then start_rpc_session;
- speaks the real protobuf RPC (flipperzero-protobuf):
  varint-framed PB.Main, gui_start_screen_stream_request=20,
  gui_screen_frame=22, gui_send_input_event_request=23,
  gui_stop_screen_stream_request=21, stop_session=19;
- renders the real 128x64 frame, forwards D-pad/A/B as
  PRESS+SHORT+RELEASE input events.

USB only. Bluetooth is not implemented and the screen says so.
"""

import glob
import os
import select
import threading
import time

try:
    import termios
except ImportError:                      # non-Linux dev box
    termios = None

from core.module_base import BaseModule
from core.theme import (
    COLOR_FLIPPER_AMBER, COLOR_BORDER, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY, COLOR_TEXT_MUTED, COLOR_STATUS_OK,
    COLOR_STATUS_ERR,
)
from PIL import Image
from core.canvas import get_font

FLIPPER_VID, FLIPPER_PID = "0483", "5740"
# PB_Gui.InputKey / InputType (gui.proto)
KEY = {"UP": 0, "DOWN": 1, "RIGHT": 2, "LEFT": 3,
       "BTN_A": 4, "BTN_B": 5}
TYPE_PRESS, TYPE_RELEASE, TYPE_SHORT = 0, 1, 2


# ------------------------------------------------------------ protobuf
def encode_varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_varint(buf, pos):
    result, shift = 0, 0
    while pos < len(buf):
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            break
    return None, pos


def pb_field_varint(number, value):
    return encode_varint((number << 3) | 0) + encode_varint(value)


def pb_field_bytes(number, payload):
    return (encode_varint((number << 3) | 2)
            + encode_varint(len(payload)) + payload)


def pb_main(command_id, content_field, content_payload=b""):
    body = pb_field_varint(1, command_id)
    body += pb_field_bytes(content_field, content_payload)
    return encode_varint(len(body)) + body


def parse_pb_fields(buf):
    """-> list of (field_number, wire_type, value)."""
    fields, pos = [], 0
    while pos < len(buf):
        tag, pos = decode_varint(buf, pos)
        if tag is None:
            break
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, pos = decode_varint(buf, pos)
            if value is None:
                break
        elif wire == 2:
            length, pos = decode_varint(buf, pos)
            if length is None or pos + length > len(buf):
                break
            value = buf[pos:pos + length]
            pos += length
        elif wire == 5:
            value, pos = buf[pos:pos + 4], pos + 4
        elif wire == 1:
            value, pos = buf[pos:pos + 8], pos + 8
        else:
            break
        fields.append((number, wire, value))
    return fields


def screen_frame_from_main(buf):
    """PB.Main bytes -> (frame_bytes, orientation) or None."""
    for number, wire, value in parse_pb_fields(buf):
        if number == 22 and wire == 2:      # gui_screen_frame
            data, orientation = None, 0
            for n2, w2, v2 in parse_pb_fields(value):
                if n2 == 1 and w2 == 2:
                    data = v2
                elif n2 == 2 and w2 == 0:
                    orientation = v2
            if data:
                return data, orientation
    return None


# ------------------------------------------------------------ serial
def usb_ids_for_tty(path):
    """(vid, pid, product) from sysfs, or (None, None, '')."""
    name = os.path.basename(path)
    base = "/sys/class/tty/%s/device" % name
    for _ in range(4):
        try:
            with open(os.path.join(base, "idVendor")) as f:
                vid = f.read().strip().lower()
            with open(os.path.join(base, "idProduct")) as f:
                pid = f.read().strip().lower()
            product = ""
            try:
                with open(os.path.join(base, "product")) as f:
                    product = f.read().strip()
            except OSError:
                pass
            return vid, pid, product
        except OSError:
            base = os.path.join(base, "..")
    return None, None, ""


def scan_serial_ports():
    ports = []
    for path in sorted(glob.glob("/dev/ttyACM*")
                       + glob.glob("/dev/ttyUSB*")):
        vid, pid, product = usb_ids_for_tty(path)
        ports.append({"path": path, "vid": vid, "pid": pid,
                      "product": product,
                      "is_flipper": (vid, pid)
                      == (FLIPPER_VID, FLIPPER_PID)})
    # Flippers first, then the rest.
    ports.sort(key=lambda p: not p["is_flipper"])
    return ports


class FlipperLink:
    """One USB connection: CLI device_info, then RPC stream."""

    def __init__(self, path, on_frame, on_status):
        self.path = path
        self.on_frame = on_frame
        self.on_status = on_status
        self.fd = None
        self.info = {}
        self.command_id = 0
        self._stop = False
        self._thread = None
        self._write_lock = threading.Lock()

    def _open(self):
        self.fd = os.open(self.path,
                          os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        if termios is not None:
            attrs = termios.tcgetattr(self.fd)
            # raw 8N1; USB CDC ignores baud, set 230400 anyway
            attrs[0] = 0
            attrs[1] = 0
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[3] = 0
            attrs[4] = attrs[5] = termios.B230400
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 1
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)

    def _read_until(self, marker, timeout):
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline and not self._stop:
            ready, _, _ = select.select([self.fd], [], [], 0.2)
            if not ready:
                continue
            try:
                chunk = os.read(self.fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if marker in buf:
                break
        return buf

    def _cli(self, command, timeout=2.5):
        os.write(self.fd, command.encode() + b"\r\n")
        return self._read_until(b">:", timeout)

    def connect(self):
        """Blocking; run in a thread. Returns True on RPC start."""
        try:
            self._open()
        except OSError as e:
            self.on_status("Nie mogę otworzyć %s: %s"
                           % (self.path, e), False)
            return False
        # Wake the CLI and ask who it is.
        os.write(self.fd, b"\r\n")
        banner = self._read_until(b">:", 2.0)
        info_text = self._cli("device_info")
        if b"unknown" in info_text.lower() or b":" not in info_text:
            info_text = self._cli("!")     # newer firmware alias
        for line in (banner + info_text).decode(
                "utf-8", "replace").splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                key, value = key.strip(), value.strip()
                if key.replace("_", "").isalnum() \
                        and key.islower() and value.isprintable():
                    self.info[key] = value
        name = (self.info.get("hardware_name")
                or self.info.get("device_name") or "")
        # Start protobuf RPC session.
        os.write(self.fd, b"start_rpc_session\r\n")
        time.sleep(0.3)
        # CLI echo of the command may still arrive; the reader
        # resynchronises on protobuf framing, skipping text.
        self._send_rpc(20)                 # start screen stream
        self._thread = threading.Thread(target=self._reader,
                                        daemon=True)
        self._thread.start()
        self.on_status("Połączono po USB%s — podgląd ekranu na żywo"
                       % ((" (%s)" % name) if name else ""), True)
        return True

    def _send_rpc(self, content_field, payload=b""):
        with self._write_lock:
            self.command_id += 1
            frame = pb_main(self.command_id, content_field, payload)
            try:
                os.write(self.fd, frame)
            except OSError:
                pass

    def send_key(self, event):
        key = KEY.get(event)
        if key is None:
            return
        for typ in (TYPE_PRESS, TYPE_SHORT, TYPE_RELEASE):
            payload = (pb_field_varint(1, key)
                       + pb_field_varint(2, typ))
            self._send_rpc(23, payload)    # gui_send_input_event

    def _reader(self):
        fd = self.fd
        buf = b""
        while not self._stop and fd is not None:
            try:
                ready, _, _ = select.select([fd], [], [], 0.5)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                chunk = os.read(fd, 8192)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while buf:
                length, pos = decode_varint(buf, 0)
                if length is None or length > 8192:
                    buf = buf[1:]      # resync past CLI echo
                    continue
                if len(buf) < pos + length:
                    break
                message = buf[pos:pos + length]
                fields = parse_pb_fields(message)
                if not fields or fields[0][0] not in (1, 2, 3):
                    buf = buf[1:]      # not PB.Main, resync
                    continue
                buf = buf[pos + length:]
                frame = screen_frame_from_main(message)
                if frame:
                    self.on_frame(frame[0], frame[1])
        if not self._stop:
            self.on_status("Połączenie z Flipperem przerwane. "
                           "[A] łączy ponownie.", False)

    def close(self):
        self._stop = True
        if self.fd is not None:
            try:
                self._send_rpc(21)         # stop screen stream
                self._send_rpc(19)         # stop session
            except Exception:
                pass
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


class FlipperModule(BaseModule):
    name = "Flipper Zero"
    short_name = "Flipper"
    icon = "F"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.link = None
        self.connected = False
        self.connecting = False
        self.last_frame = None
        self.frame_at = 0.0
        self.ports = []
        self.status_msg = "Nie wykryto Flippera po USB"
        self._scan()
        if any(p["is_flipper"] for p in self.ports):
            self.status_msg = "Wykryto Flippera po USB — [A] łączy"

    # ---------------------------------------------------------- state
    def _scan(self):
        self.ports = scan_serial_ports()

    def _on_frame(self, data, orientation):
        if len(data) >= 1024:
            self.last_frame = data[:1024]
            self.frame_at = time.time()
            self.connected = True

    def _on_status(self, text, ok):
        self.status_msg = text
        self.connecting = False
        if not ok:
            self.connected = False

    def _try_connect(self):
        if self.connecting or self.connected:
            return
        self._scan()
        candidates = [p for p in self.ports if p["is_flipper"]] \
            or [p for p in self.ports
                if p["path"].startswith("/dev/ttyACM")]
        if not candidates:
            self.status_msg = ("Nie wykryto Flippera po USB. "
                               "Podłącz kabel USB-C i naciśnij [A].")
            return
        port = candidates[0]
        self.connecting = True
        self.status_msg = "Łączę z %s..." % port["path"]
        self.link = FlipperLink(port["path"], self._on_frame,
                                self._on_status)

        def work():
            if not self.link.connect():
                self.connecting = False
            else:
                self.connecting = False
                self.connected = True
        threading.Thread(target=work, daemon=True).start()

    def _disconnect(self):
        if self.link:
            self.link.close()
            self.link = None
        self.connected = False
        self.last_frame = None
        self.status_msg = "Rozłączono. [A] łączy ponownie."

    def on_activate(self):
        super().on_activate()
        self._scan()
        if not self.connected:
            self._try_connect()

    def on_deactivate(self):
        super().on_deactivate()
        self._disconnect()

    def data_status(self):
        if self.connected:
            return ("Flipper podłączony po USB, ekran na żywo "
                    "(RPC). Bluetooth: nieobsługiwany.", True)
        flippers = [p for p in self.ports if p["is_flipper"]]
        if flippers:
            return ("Wykryto Flippera: %s. [A] łączy."
                    % flippers[0]["path"], True)
        return ("Brak Flippera po USB (szukam 0483:5740 na "
                "/dev/ttyACM*). Bluetooth: nieobsługiwany.", False)

    def get_hotkey_hints(self):
        if self.connected:
            return [("D-Pad", "Krzyżak F0"), ("A", "OK"),
                    ("B", "Wstecz"), ("X", "Rozłącz")]
        return [("A", "Skanuj i połącz")]

    def update(self, dt):
        pass

    def handle_input(self, event):
        if not self.connected:
            if event == "BTN_A":
                self._try_connect()
                return True
            return False
        if event == "BTN_X":
            self._disconnect()
            return True
        if event in KEY and self.link:
            self.link.send_key(event)
            return True
        return False

    # ---------------------------------------------------------- render
    def render(self, canvas):
        canvas.draw_card(x=24, y=60, w=976, h=652,
                         title="FLIPPER ZERO",
                         subtitle=self.status_msg,
                         border_color=COLOR_FLIPPER_AMBER)
        cx = 512
        if self.connected and self.last_frame:
            scale = 6
            disp_w, disp_h = 128 * scale, 64 * scale
            disp_x, disp_y = cx - disp_w // 2, 128
            canvas.draw.rounded_rectangle(
                [(disp_x - 12, disp_y - 12),
                 (disp_x + disp_w + 12, disp_y + disp_h + 12)],
                radius=14, fill=(24, 18, 12),
                outline=COLOR_FLIPPER_AMBER, width=3)
            img = Image.new("RGBA", (128, 64), (255, 138, 0, 255))
            px = img.load()
            frame = self.last_frame
            for fy in range(64):
                page_off = (fy >> 3) * 128
                bit = fy & 7
                for fx in range(128):
                    on = (frame[page_off + fx] >> bit) & 1
                    px[fx, fy] = ((30, 20, 10, 255) if on
                                  else (255, 138, 0, 255))
            canvas.image.paste(
                img.resize((disp_w, disp_h), Image.NEAREST),
                (disp_x, disp_y))
            info = ""
            if self.link and self.link.info:
                info = "  •  ".join(
                    "%s: %s" % (k, self.link.info[k])
                    for k in ("hardware_name", "firmware_version",
                              "hardware_model")
                    if k in self.link.info)
            canvas.draw.text(
                (cx, disp_y + disp_h + 52),
                canvas.fit_text(
                    info or "Ekran Flippera na żywo (USB RPC)",
                    get_font(13), 900),
                fill=COLOR_TEXT_SECONDARY, font=get_font(13),
                anchor="mm")
            canvas.draw.text(
                (cx, disp_y + disp_h + 90),
                "[D-Pad] Nawigacja  •  [A] OK  •  [B] Wstecz  "
                "•  [X] Rozłącz",
                fill=COLOR_TEXT_SECONDARY, font=get_font(12),
                anchor="mm")
            return

        # Not connected: honest detector screen
        canvas.draw.rounded_rectangle(
            [(212, 160), (812, 590)], radius=14,
            fill=(20, 24, 32), outline=COLOR_FLIPPER_AMBER, width=2)
        canvas.draw.text((cx, 205), "FLIPPER ZERO: BRAK POŁĄCZENIA",
                         fill=COLOR_FLIPPER_AMBER,
                         font=get_font(19, bold=True), anchor="mm")
        lines = canvas.wrap_text(
            "Podłącz Flippera kablem USB-C do cegły (włączonego, "
            "odblokowanego), a potem naciśnij [A]. Po połączeniu "
            "zobaczysz tu jego ekran i będziesz sterować "
            "krzyżakiem. Bluetooth nie jest obsługiwany.",
            get_font(13), 540, max_lines=5)
        ly = 245
        for line in lines:
            canvas.draw.text((cx, ly), line,
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(13), anchor="mm")
            ly += 30
        ly += 10
        canvas.draw.text((cx, ly), "Wykryte porty szeregowe:",
                         fill=COLOR_TEXT_PRIMARY,
                         font=get_font(12, bold=True), anchor="mm")
        ly += 32
        if self.ports:
            for port in self.ports[:5]:
                label = port["path"]
                if port["vid"]:
                    label += "  %s:%s" % (port["vid"], port["pid"])
                if port["product"]:
                    label += "  " + port["product"]
                if port["is_flipper"]:
                    label += "  <- Flipper"
                canvas.draw.text(
                    (cx, ly),
                    canvas.fit_text(label, get_font(12), 560),
                    fill=(COLOR_STATUS_OK if port["is_flipper"]
                          else COLOR_TEXT_MUTED),
                    font=get_font(12), anchor="mm")
                ly += 28
        else:
            canvas.draw.text((cx, ly), "(żadnych — nic nie jest "
                             "podłączone po USB)",
                             fill=COLOR_TEXT_MUTED, font=get_font(12),
                             anchor="mm")
            ly += 28
        badge = "[A] Skanuj i połącz"
        bw = int(canvas.draw.textlength(
            badge, font=get_font(11, bold=True))) + 14
        canvas.draw_badge(cx - bw // 2, ly + 14, badge,
                          bg_color=(48, 56, 72),
                          text_color=COLOR_FLIPPER_AMBER)
        canvas.draw.text((cx, 560),
                         canvas.fit_text("Status: " + self.status_msg,
                                         get_font(12), 560),
                         fill=COLOR_TEXT_SECONDARY, font=get_font(12),
                         anchor="mm")
