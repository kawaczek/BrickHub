# -*- coding: utf-8 -*-
"""BrickUART: serial monitor for USB-UART adapters / ESP32.

Audit batch 4 (2026-12-24): the old module printed a made-up
ESP32-S3 boot log as if a board were attached, and pressing A
only flipped a "connected" flag - it never opened the port
(pyserial is not even installed on the Brick). Both are gone.

Now the port is opened for real with stdlib termios (8-N-1,
raw), bytes are read non-blocking, partial lines are buffered,
and with no adapter plugged in the app says exactly that and
keeps rescanning /dev/ttyUSB* and /dev/ttyACM* once a second.
"""

import glob
import os
import select
import termios
import time

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_STATUS_ERR, COLOR_STATUS_OK,
    COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_WARNING_YELLOW)
from core.canvas import get_font

BAUD_RATES = [9600, 19200, 38400, 57600, 115200, 230400]
PORT_PATTERNS = ("/dev/ttyUSB*", "/dev/ttyACM*")
MAX_LINES = 500


def scan_ports():
    ports = []
    for pat in PORT_PATTERNS:
        ports += glob.glob(pat)
    return sorted(ports)


def open_serial(path, baud):
    """Open path raw 8-N-1 at baud; returns fd. Raises OSError."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        speed = getattr(termios, "B%d" % baud)
        attrs[0] = 0                       # iflag: raw input
        attrs[1] = 0                       # oflag: raw output
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0                       # lflag: no echo/canon
        attrs[4] = attrs[5] = speed
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        termios.tcflush(fd, termios.TCIOFLUSH)
    except Exception:
        os.close(fd)
        raise
    return fd


class UartModule(BaseModule):
    name = "UART Serial Monitor"
    short_name = "UART"
    icon = "🔌"
    accent_color = COLOR_WARNING_YELLOW

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.baud_idx = BAUD_RATES.index(115200)
        self.ports = scan_ports()
        self.port_idx = 0
        self.fd = None
        self.connected_port = None
        self.log_lines = []
        self.scroll = 0
        self._partial = b""
        self._last_scan = 0.0
        self.error = ""

    # -------------------------------------------------- lifecycle
    def on_activate(self):
        self.is_active = True
        self.ports = scan_ports()

    def on_deactivate(self):
        self.is_active = False
        self._disconnect("zamknięto przy wyjściu do kafelków")

    @property
    def port(self):
        if self.connected_port:
            return self.connected_port
        if self.ports:
            return self.ports[min(self.port_idx, len(self.ports) - 1)]
        return None

    def data_status(self):
        if self.fd is not None:
            return ("Połączono z %s (%d baud) - log poniżej to "
                    "prawdziwe dane z urządzenia."
                    % (self.connected_port, BAUD_RATES[self.baud_idx]),
                    True)
        if self.ports:
            return ("Wykryto port: %s. Naciśnij A, żeby otworzyć."
                    % ", ".join(self.ports), True)
        return ("Brak urządzenia USB-UART (/dev/ttyUSB*, "
                "/dev/ttyACM*). Podłącz ESP32 albo konwerter "
                "kablem USB.", False)

    def get_hotkey_hints(self):
        return [("A", "Rozłącz" if self.fd is not None else "Połącz"),
                ("L/P", "Baudrate"), ("Góra/Dół", "Log"),
                ("X", "Wyczyść")]

    def _log(self, text):
        self.log_lines.append(text)
        del self.log_lines[:-MAX_LINES]

    # -------------------------------------------------- connect
    def _connect(self):
        path = self.port
        if not path:
            self.error = ("Nie ma czego otworzyć - podłącz najpierw "
                          "urządzenie USB-UART.")
            return
        baud = BAUD_RATES[self.baud_idx]
        try:
            self.fd = open_serial(path, baud)
        except OSError as e:
            self.fd = None
            self.error = "Nie udało się otworzyć %s: %s" % (
                path, e.strerror or e)
            self._log("[!] " + self.error)
            return
        self.connected_port = path
        self.error = ""
        self._partial = b""
        self._log("[%s] Otwarto %s, %d baud, 8-N-1. Czekam na dane..."
                  % (time.strftime("%H:%M:%S"), path, baud))

    def _disconnect(self, why=""):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self._log("[%s] Rozłączono %s%s"
                      % (time.strftime("%H:%M:%S"),
                         self.connected_port,
                         " (" + why + ")" if why else ""))
        self.fd = None
        self.connected_port = None

    # -------------------------------------------------- update
    def update(self, dt):
        now = time.time()
        if now - self._last_scan > 1.0:
            self._last_scan = now
            found = scan_ports()
            if found != self.ports:
                self.ports = found
                self.port_idx = min(self.port_idx,
                                    max(0, len(found) - 1))
            if self.fd is not None and \
                    self.connected_port not in found:
                self._disconnect("urządzenie zniknęło z USB")
        if self.fd is None:
            return
        try:
            while True:
                ready, _, _ = select.select([self.fd], [], [], 0)
                if not ready:
                    break
                chunk = os.read(self.fd, 4096)
                if not chunk:
                    self._disconnect("urządzenie zamknęło port")
                    break
                self._feed(chunk)
        except OSError as e:
            self._disconnect("błąd odczytu: %s" % (e.strerror or e))

    def _feed(self, chunk):
        self._partial += chunk
        while b"\n" in self._partial:
            line, self._partial = self._partial.split(b"\n", 1)
            text = line.rstrip(b"\r").decode("utf-8", "replace")
            self._log("[%s] %s" % (time.strftime("%H:%M:%S"), text))
            self.scroll = 0

    # -------------------------------------------------- draw
    def render(self, canvas):
        baud = BAUD_RATES[self.baud_idx]
        if self.fd is not None:
            status = "POŁĄCZONO: %s | %d baud 8-N-1" % (
                self.connected_port, baud)
        elif self.ports:
            status = "Wykryto: %s | %d baud | A: otwórz" % (
                ", ".join(self.ports), baud)
        else:
            status = "Brak urządzenia USB-UART"
        canvas.draw_card(32, 66, 960, 634, title="TERMINAL UART",
                         subtitle=canvas.fit_text(status, get_font(12),
                                                  640),
                         border_color=self.accent_color)
        # baud pills
        pill_font = get_font(11, bold=True)
        canvas.draw.text((60, 120), "BAUDRATE:",
                         fill=COLOR_TEXT_SECONDARY, font=pill_font)
        bx = 196
        for i, b in enumerate(BAUD_RATES):
            label = str(b)
            w = int(canvas.draw.textlength(label, font=pill_font)) + 26
            active = i == self.baud_idx
            canvas.draw.rounded_rectangle(
                [(bx, 113), (bx + w, 149)], radius=6,
                fill=(54, 46, 20) if active else (24, 28, 36),
                outline=COLOR_WARNING_YELLOW if active else None,
                width=2 if active else 1)
            canvas.draw.text(
                (bx + (w - canvas.draw.textlength(label,
                                                  font=pill_font)) / 2,
                 121), label,
                fill=COLOR_WARNING_YELLOW if active
                else COLOR_TEXT_SECONDARY, font=pill_font)
            bx += w + 10
        if len(self.ports) > 1 and self.fd is None:
            canvas.draw.text(
                (60, 156),
                canvas.fit_text(
                    "Port: %s  [L1/R1: zmień]" % self.port,
                    get_font(12), 880),
                fill=COLOR_WARNING_YELLOW, font=get_font(12))
        # console / empty state
        con_x, con_y, con_w, con_h = 60, 186, 904, 494
        canvas.draw.rounded_rectangle(
            [(con_x, con_y), (con_x + con_w, con_y + con_h)],
            radius=8, fill=(10, 14, 18), outline=COLOR_BORDER, width=1)
        if not self.ports and self.fd is None and not self.log_lines:
            y = con_y + 36
            for text, col, bold in (
                    ("Podłącz ESP32 / konwerter USB-UART kablem USB.",
                     COLOR_TEXT_PRIMARY, True),
                    ("Szukam: /dev/ttyUSB* i /dev/ttyACM* "
                     "(FTDI, CH340, CP2102, PL2303, natywne USB "
                     "ESP32-S3/C3).", COLOR_TEXT_SECONDARY, False),
                    ("Skanuję co sekundę - jak tylko urządzenie się "
                     "pojawi, pokażę je tutaj. Nic nie udaję: bez "
                     "sprzętu log jest pusty.",
                     COLOR_TEXT_SECONDARY, False),
                    ("Uwaga: otwarcie portu potrafi zresetować "
                     "ESP32 (linie DTR/RTS) - to normalne.",
                     COLOR_TEXT_MUTED, False)):
                y = canvas.text_box(con_x + 28, y, text,
                                    get_font(14, bold=bold), col,
                                    con_w - 56, line_h=34,
                                    max_lines=3) + 14
            return
        font = get_font(12)
        max_w = con_w - 56
        wrapped = []
        for raw in self.log_lines:
            line = raw.expandtabs(4)
            col = COLOR_WARNING_YELLOW if line.startswith("[") \
                else COLOR_TEXT_PRIMARY
            if not line:
                wrapped.append(("", col))
            while line:
                cut = len(line)
                while cut > 1 and canvas.draw.textlength(
                        line[:cut], font=font) > max_w:
                    cut -= 1
                wrapped.append((line[:cut], col))
                line = "  " + line[cut:] if line[cut:] else ""
        line_h = 25
        page = (con_h - 24) // line_h
        max_scroll = max(0, len(wrapped) - page)
        self.scroll = max(0, min(self.scroll, max_scroll))
        end = len(wrapped) - self.scroll
        y = con_y + 12
        for text, col in wrapped[max(0, end - page):end]:
            canvas.draw.text((con_x + 16, y), text, fill=col, font=font)
            y += line_h
        if self._partial:
            canvas.draw.text(
                (con_x + 16, y),
                canvas.fit_text(
                    self._partial.decode("utf-8", "replace"),
                    font, con_w - 40),
                fill=COLOR_TEXT_MUTED, font=font)
        if self.scroll:
            canvas.draw_badge(con_x + con_w - 300, con_y + con_h - 40,
                              "historia -%d linii [Dół: koniec]"
                              % self.scroll,
                              bg_color=(54, 46, 20),
                              text_color=COLOR_WARNING_YELLOW)
        if self.error:
            canvas.draw.text(
                (60, 672),
                canvas.fit_text(self.error, get_font(12), 904),
                fill=COLOR_STATUS_ERR, font=get_font(12))

    # -------------------------------------------------- input
    def handle_input(self, event):
        if event == "LEFT":
            self.baud_idx = (self.baud_idx - 1) % len(BAUD_RATES)
        elif event == "RIGHT":
            self.baud_idx = (self.baud_idx + 1) % len(BAUD_RATES)
        elif event in ("BTN_L1", "BTN_L2") and self.ports:
            self.port_idx = (self.port_idx - 1) % len(self.ports)
        elif event in ("BTN_R1", "BTN_R2") and self.ports:
            self.port_idx = (self.port_idx + 1) % len(self.ports)
        elif event == "UP":
            self.scroll += 5
        elif event == "DOWN":
            self.scroll = max(0, self.scroll - 5)
        elif event == "BTN_X":
            self.log_lines = []
            self.scroll = 0
            self.error = ""
        elif event == "BTN_B" and self.fd is not None:
            try:
                os.write(self.fd, b"\r\n")
                self._log("[%s] > wysłano Enter"
                          % time.strftime("%H:%M:%S"))
            except OSError as e:
                self.error = "Zapis nie wyszedł: %s" % (e.strerror or e)
        elif event == "BTN_A":
            if self.fd is not None:
                self._disconnect()
            else:
                self._connect()
        else:
            return False
        return True
