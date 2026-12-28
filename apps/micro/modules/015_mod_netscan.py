"""
BrickDeck Module: Skan sieci LAN (NetScan) - prawdziwe dane.

Audyt 2026-12-24 (partia 3): poprzednia wersja przy pustej
tablicy ARP pokazywała wymyśloną sieć (UniFi, Pwngotchi,
MacBook...) i udawała ping losowym jitterem. Teraz:
- lista startowa = tylko tablica ARP systemu (/proc/net/arp),
- [X] = prawdziwy skan podsieci: ICMP echo (socket RAW,
  na cegle jako root działa; zweryfikowane 2026-12-24),
  a gdy ICMP niedostępny - sondy TCP + odczyt ARP,
- ping monitora = prawdziwe pomiary, brak odpowiedzi
  rysowany jako luka, nie wymyślona wartość,
- porty przed audytem mają stan "nie sprawdzono",
  a nie "zamknięty".
"""

import ipaddress
import os
import re
import socket
import struct
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from core.module_base import BaseModule
from core.theme import (
    COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER, COLOR_PHOSPHOR_GREEN,
    COLOR_BORDER, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY,
    COLOR_TEXT_MUTED, COLOR_STATUS_OK, COLOR_STATUS_WARN,
    COLOR_STATUS_ERR,
)
from core.canvas import get_font

OUI_DATABASE = {
    "80:E1:26": "Flipper Devices",
    "B8:27:EB": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "24:6F:28": "Espressif (ESP32)",
    "30:AE:A4": "Espressif (ESP32)",
    "84:CC:A8": "Espressif (ESP8266)",
    "3C:71:BF": "Espressif",
    "AC:BC:32": "Apple",
    "F0:18:98": "Apple",
    "BC:D0:74": "Apple",
    "F4:F5:DB": "Google",
    "00:1A:79": "Ubiquiti",
    "50:D4:F7": "TP-Link",
    "70:4F:57": "Xiaomi",
    "00:50:56": "VMware (wirtualny)",
    "52:54:00": "QEMU (wirtualny)",
}

COMMON_PORTS = [
    (22, "SSH", "powłoka"),
    (53, "DNS", "nazwy (TCP)"),
    (80, "HTTP", "WWW"),
    (443, "HTTPS", "WWW TLS"),
    (1883, "MQTT", "broker IoT"),
    (5000, "MeshCore", "companion TCP"),
    (8080, "HTTP-alt", "proxy / panel"),
    (8123, "HASS", "Home Assistant"),
]


def lookup_vendor(mac: str) -> str:
    mac = (mac or "").upper()
    if len(mac) >= 2 and mac[1] in "26AE":
        return "MAC losowy (prywatny)"
    return OUI_DATABASE.get(":".join(mac.split(":")[:3]),
                            "producent nieznany")


def parse_arp(text: str) -> List[Dict]:
    """Parse /proc/net/arp content into complete entries."""
    out = []
    for line in text.splitlines()[1:]:
        p = line.split()
        if len(p) >= 6 and p[3] != "00:00:00:00:00:00" \
                and int(p[2], 16) & 0x2:  # ATF_COM
            out.append({"ip": p[0], "mac": p[3].upper(),
                        "iface": p[5]})
    return out


def parse_ip_addr(text: str):
    """(ip, prefixlen, iface) of first global IPv4, or None."""
    for m in re.finditer(
            r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)",
            text, re.M):
        if not m.group(2).startswith("127."):
            return m.group(2), int(m.group(3)), m.group(1)
    return None


def parse_gateway(text: str) -> Optional[str]:
    """Default gateway from /proc/net/route content."""
    for line in text.splitlines()[1:]:
        p = line.split()
        if len(p) >= 3 and p[1] == "00000000":
            return socket.inet_ntoa(struct.pack("<I", int(p[2], 16)))
    return None


def _icmp_checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    x = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    x = (x >> 16) + (x & 0xFFFF)
    x += x >> 16
    return (~x) & 0xFFFF


def icmp_ping(ip: str, timeout: float = 1.0) -> Optional[float]:
    """One ICMP echo; ms or None. Needs RAW (root on Brick)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_RAW,
                          socket.IPPROTO_ICMP)
    except OSError:
        return None
    try:
        s.settimeout(timeout)
        ident = os.getpid() & 0xFFFF
        pkt = struct.pack("!BBHHH", 8, 0, 0, ident, 1) + b"brickdeck"
        pkt = struct.pack("!BBHHH", 8, 0, _icmp_checksum(pkt),
                          ident, 1) + b"brickdeck"
        t0 = time.time()
        s.sendto(pkt, (ip, 0))
        while time.time() - t0 < timeout:
            data, addr = s.recvfrom(1024)
            if addr[0] == ip and len(data) > 20 and data[20] == 0:
                return (time.time() - t0) * 1000.0
    except OSError:
        return None
    finally:
        s.close()
    return None


class NetScanModule(BaseModule):
    name = "Skan sieci LAN"
    short_name = "NetScan"
    icon = "🌐"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.devices: List[Dict] = []
        self.selected_idx = 0
        self.local_ip = None
        self.prefix = 24
        self.iface = "?"
        self.gateway_ip = None
        self.is_scanning = False
        self.scan_progress = 0
        self.scan_total = 0
        self.ping_monitor_active = True
        self.ping_history: List[Optional[float]] = []
        self.port_scan_results: Dict[int, bool] = {}
        self.port_scan_for = None
        self.status_msg = "Ładuję tablicę ARP…"
        self.last_scan_at = None
        self._ping_thread = None
        self._stop = threading.Event()

    # -------------------------------------------------- info
    def data_status(self):
        if self.local_ip:
            return ("Sieć %s (%s, %s), hostów na liście: %d"
                    % (self._subnet_label(), self.iface,
                       self.local_ip, len(self.devices)), True)
        return ("Brak adresu IP - połącz cegłę z Wi-Fi.", False)

    def _subnet_label(self):
        if not self.local_ip:
            return "brak sieci"
        net = ipaddress.ip_network(
            "%s/%d" % (self.local_ip, self.prefix), strict=False)
        return str(net)

    def get_hotkey_hints(self):
        return [("D-Pad G/D", "Wybór hosta"),
                ("A", "Audyt portów"),
                ("X", "Skanuj podsieć"),
                ("Y", "Ping wł/wył")]

    def on_load(self):
        self._detect_network_info()
        self._load_arp_only()

    def on_activate(self):
        super().on_activate()
        self._stop.clear()
        self._detect_network_info()
        if not self.devices:
            self._load_arp_only()

    def on_deactivate(self):
        super().on_deactivate()
        self._stop.set()

    def _detect_network_info(self):
        try:
            out = subprocess.run(
                ["ip", "-o", "-f", "inet", "addr", "show"],
                capture_output=True, text=True, timeout=3).stdout
            got = parse_ip_addr(out)
        except Exception:
            got = None
        if got:
            self.local_ip, self.prefix, self.iface = got
        else:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect(("8.8.8.8", 80))
                self.local_ip = s.getsockname()[0]
                s.close()
                self.prefix, self.iface = 24, "?"
            except Exception:
                self.local_ip = None
        try:
            with open("/proc/net/route") as f:
                self.gateway_ip = parse_gateway(f.read())
        except Exception:
            self.gateway_ip = None

    def _read_arp(self):
        try:
            with open("/proc/net/arp") as f:
                return parse_arp(f.read())
        except Exception:
            return []

    def _name_for(self, ip, mac):
        if ip == self.local_ip:
            return "Ta cegła"
        if ip == self.gateway_ip:
            return "Brama (router)"
        return lookup_vendor(mac) if mac else "Host (bez MAC)"

    def _load_arp_only(self):
        devs = []
        for e in self._read_arp():
            devs.append({"ip": e["ip"], "mac": e["mac"],
                         "vendor": lookup_vendor(e["mac"]),
                         "name": self._name_for(e["ip"], e["mac"]),
                         "latency_ms": None, "source": "ARP"})
        if self.local_ip and all(d["ip"] != self.local_ip
                                 for d in devs):
            devs.append({"ip": self.local_ip, "mac": "",
                         "vendor": "TrimUI Brick",
                         "name": "Ta cegła", "latency_ms": 0.0,
                         "source": "system"})
        devs.sort(key=lambda d: ipaddress.ip_address(d["ip"]))
        self.devices = devs
        self.selected_idx = min(self.selected_idx,
                                max(0, len(devs) - 1))
        if self.local_ip:
            self.status_msg = ("Z tablicy ARP: %d hostów. "
                               "[X] pełny skan podsieci."
                               % len(devs))
        else:
            self.status_msg = "Brak sieci. Połącz cegłę z Wi-Fi."

    # -------------------------------------------------- scan
    def _trigger_subnet_scan(self):
        if self.is_scanning or not self.local_ip:
            if not self.local_ip:
                self.status_msg = "Brak sieci - nie ma czego skanować."
            return
        self.is_scanning = True
        self.scan_progress = 0
        threading.Thread(target=self._scan_worker,
                         daemon=True).start()

    def _scan_worker(self):
        net = ipaddress.ip_network(
            "%s/%d" % (self.local_ip, self.prefix), strict=False)
        capped = ""
        if net.num_addresses > 256:
            net = ipaddress.ip_network(
                "%s/24" % self.local_ip, strict=False)
            capped = " (skanuję tylko najbliższe /24)"
        targets = [str(h) for h in net.hosts()]
        self.scan_total = len(targets)
        self.status_msg = "Skanuję %s%s…" % (net, capped)
        found = {}

        # 1) ICMP sweep (fast, gives real latency)
        icmp_ok = self._icmp_sweep(targets, found)
        # 2) TCP probes: find hosts ignoring ICMP + trigger ARP
        self._tcp_sweep(targets, found)
        # 3) ARP table after probing
        for e in self._read_arp():
            d = found.setdefault(e["ip"], {"ip": e["ip"],
                                           "latency_ms": None,
                                           "source": "ARP"})
            d["mac"] = e["mac"]
        devs = []
        for ip, d in found.items():
            mac = d.get("mac", "")
            devs.append({
                "ip": ip, "mac": mac,
                "vendor": lookup_vendor(mac) if mac
                else "MAC nieznany",
                "name": self._name_for(ip, mac),
                "latency_ms": d.get("latency_ms"),
                "source": d.get("source", "ARP")})
        if all(d["ip"] != self.local_ip for d in devs):
            devs.append({"ip": self.local_ip, "mac": "",
                         "vendor": "TrimUI Brick",
                         "name": "Ta cegła", "latency_ms": 0.0,
                         "source": "system"})
        devs.sort(key=lambda d: ipaddress.ip_address(d["ip"]))
        self.devices = devs
        self.selected_idx = min(self.selected_idx,
                                max(0, len(devs) - 1))
        self.port_scan_results = {}
        self.port_scan_for = None
        self.last_scan_at = time.strftime("%H:%M:%S")
        self.is_scanning = False
        self.scan_progress = self.scan_total
        self.status_msg = (
            "Skan %s: %d hostów (%s). Źródło: %s."
            % (self.last_scan_at, len(devs), net,
               "ICMP+TCP+ARP" if icmp_ok else "TCP+ARP, ICMP niedostępny"))

    def _icmp_sweep(self, targets, found) -> bool:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_RAW,
                              socket.IPPROTO_ICMP)
        except OSError:
            return False
        ident = os.getpid() & 0xFFFF
        sent_at = {}
        try:
            for i, ip in enumerate(targets):
                pkt = struct.pack("!BBHHH", 8, 0, 0, ident, i)
                pkt += b"brickdeck"
                pkt = struct.pack("!BBHHH", 8, 0,
                                  _icmp_checksum(pkt), ident, i) \
                    + b"brickdeck"
                try:
                    s.sendto(pkt, (ip, 0))
                    sent_at[ip] = time.time()
                except OSError:
                    pass
                self.scan_progress = i + 1
            s.settimeout(0.2)
            deadline = time.time() + 1.5
            while time.time() < deadline:
                try:
                    data, addr = s.recvfrom(1024)
                except OSError:
                    continue
                if len(data) > 20 and data[20] == 0 \
                        and addr[0] in sent_at:
                    ms = (time.time() - sent_at[addr[0]]) * 1000.0
                    found[addr[0]] = {"ip": addr[0],
                                      "latency_ms": ms,
                                      "source": "ICMP"}
            return True
        except OSError:
            return False
        finally:
            s.close()

    def _tcp_sweep(self, targets, found):
        def probe(ip):
            t0 = time.time()
            for port in (80, 443, 22):
                s = socket.socket(socket.AF_INET,
                                  socket.SOCK_STREAM)
                s.settimeout(0.35)
                try:
                    if s.connect_ex((ip, port)) == 0:
                        return ip, (time.time() - t0) * 1000.0
                except OSError:
                    pass
                finally:
                    s.close()
            # UDP datagram forces ARP resolution even when
            # every TCP port is closed/filtered.
            try:
                u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                u.sendto(b"\0", (ip, 9))
                u.close()
            except OSError:
                pass
            return ip, None

        done = [0]
        with ThreadPoolExecutor(max_workers=32) as ex:
            for ip, ms in ex.map(probe, targets):
                done[0] += 1
                self.scan_progress = done[0]
                if ms is not None and ip not in found:
                    found[ip] = {"ip": ip, "latency_ms": ms,
                                 "source": "TCP"}

    def _trigger_port_audit(self, target_ip):
        self.status_msg = "Audyt portów %s…" % target_ip
        self.port_scan_results = {}
        self.port_scan_for = target_ip

        def worker():
            results = {}
            for port, _name, _desc in COMMON_PORTS:
                s = socket.socket(socket.AF_INET,
                                  socket.SOCK_STREAM)
                s.settimeout(0.4)
                try:
                    results[port] = \
                        s.connect_ex((target_ip, port)) == 0
                except OSError:
                    results[port] = False
                finally:
                    s.close()
            if self.port_scan_for == target_ip:
                self.port_scan_results = results
                self.status_msg = (
                    "Audyt %s: %d/%d portów otwartych "
                    "(TCP connect)." % (
                        target_ip,
                        sum(1 for v in results.values() if v),
                        len(results)))
        threading.Thread(target=worker, daemon=True).start()

    # -------------------------------------------------- ping
    def update(self, dt):
        if not self.ping_monitor_active or self.is_scanning:
            return
        if self._ping_thread and self._ping_thread.is_alive():
            return
        if not (0 <= self.selected_idx < len(self.devices)):
            return
        ip = self.devices[self.selected_idx]["ip"]
        if ip == self.local_ip:
            return

        def worker():
            ms = icmp_ping(ip, timeout=0.9)
            if ms is None:  # TCP connect timing fallback
                t0 = time.time()
                s = socket.socket(socket.AF_INET,
                                  socket.SOCK_STREAM)
                s.settimeout(0.9)
                try:
                    if s.connect_ex((ip, 80)) == 0:
                        ms = (time.time() - t0) * 1000.0
                except OSError:
                    ms = None
                finally:
                    s.close()
            if not self._stop.is_set():
                self.ping_history.append(ms)
                self.ping_history = self.ping_history[-24:]
                time.sleep(0.4)
        self._ping_thread = threading.Thread(target=worker,
                                             daemon=True)
        self._ping_thread.start()

    # -------------------------------------------------- view
    def render(self, canvas):
        left_w, right_x, right_w = 512, 556, 436
        canvas.draw_card(32, 66, left_w, 634,
                         title="SKAN SIECI LAN",
                         subtitle="Podsieć: %s" % self._subnet_label(),
                         border_color=self.accent_color)
        lx, lw = 48, left_w - 32
        font_th = get_font(11, bold=True)
        font_td = get_font(12)
        font_b = get_font(12, bold=True)
        font_sub = get_font(11)
        ly = 118
        canvas.draw.rectangle([(lx, ly), (lx + lw, ly + 32)],
                              fill=(28, 36, 48))
        canvas.draw.text((lx + 36, ly + 7), "HOST",
                         fill=COLOR_TEXT_SECONDARY, font=font_th)
        lbl = "PING"
        canvas.draw.text(
            (lx + lw - 14 - canvas.draw.textlength(lbl, font=font_th),
             ly + 7), lbl, fill=COLOR_TEXT_SECONDARY, font=font_th)
        visible = 7
        start = max(0, min(self.selected_idx - visible // 2,
                           max(0, len(self.devices) - visible)))
        row_y = ly + 40
        if not self.devices:
            canvas.text_box(lx + 8, row_y + 8,
                            "Brak hostów w tablicy ARP. "
                            "Wciśnij [X], żeby przeskanować "
                            "podsieć, albo połącz Wi-Fi.",
                            font_td, COLOR_TEXT_SECONDARY, lw - 16,
                            line_h=26, max_lines=4)
        for i in range(start, min(len(self.devices),
                                  start + visible)):
            dev = self.devices[i]
            sel = i == self.selected_idx
            canvas.draw.rounded_rectangle(
                [(lx, row_y), (lx + lw, row_y + 62)], radius=6,
                fill=(36, 48, 66) if sel else (22, 28, 36),
                outline=COLOR_CYBER_CYAN if sel else COLOR_BORDER,
                width=2 if sel else 1)
            canvas.draw.ellipse([(lx + 14, row_y + 25),
                                 (lx + 26, row_y + 37)],
                                fill=COLOR_STATUS_OK)
            canvas.draw.text((lx + 36, row_y + 7), dev["ip"],
                             fill=COLOR_TEXT_PRIMARY, font=font_b)
            ping = ("%.1f ms" % dev["latency_ms"]
                    if dev.get("latency_ms") is not None else "—")
            canvas.draw.text(
                (lx + lw - 14
                 - canvas.draw.textlength(ping, font=font_b),
                 row_y + 7), ping,
                fill=COLOR_PHOSPHOR_GREEN, font=font_b)
            name = canvas.fit_text(dev["name"], font_sub, 200)
            canvas.draw.text((lx + 36, row_y + 35), name,
                             fill=COLOR_CYBER_CYAN, font=font_sub)
            vx = lx + 36 + canvas.draw.textlength(name, font=font_sub) + 10
            canvas.draw.text(
                (vx, row_y + 35),
                canvas.fit_text("• " + dev["vendor"], font_sub,
                                lx + lw - 14 - vx),
                fill=COLOR_TEXT_SECONDARY, font=font_sub)
            row_y += 68
        if self.is_scanning:
            canvas.draw_gauge(
                lx, 664, lw, 12, self.scan_progress,
                max(1, self.scan_total),
                label="SKANUJĘ %d/%d ADRESÓW…" % (
                    self.scan_progress, self.scan_total),
                color=COLOR_FLIPPER_AMBER)
        else:
            canvas.draw.text(
                (lx, 652),
                canvas.fit_text(self.status_msg, font_sub, lw - 90),
                fill=COLOR_TEXT_MUTED, font=font_sub)
            if len(self.devices) > visible:
                pos = "▲▼ %d/%d" % (self.selected_idx + 1,
                                    len(self.devices))
                canvas.draw.text(
                    (lx + lw - canvas.draw.textlength(pos, font=font_sub),
                     652), pos, fill=COLOR_TEXT_MUTED, font=font_sub)

        canvas.draw_card(right_x, 66, right_w, 634,
                         title="SZCZEGÓŁY HOSTA",
                         border_color=COLOR_BORDER)
        rx, ry, rw = right_x + 16, 118, right_w - 32
        host = (self.devices[self.selected_idx]
                if 0 <= self.selected_idx < len(self.devices)
                else None)
        if not host:
            canvas.draw.text((rx + 16, ry + 40),
                             "Wybierz hosta z listy po lewej",
                             fill=COLOR_TEXT_MUTED, font=font_td)
            return
        canvas.draw.rounded_rectangle(
            [(rx, ry), (rx + rw, ry + 128)], radius=8,
            fill=(22, 28, 38), outline=COLOR_CYBER_CYAN, width=1)
        canvas.draw.text(
            (rx + 14, ry + 10),
            canvas.fit_text(host["name"], get_font(15, bold=True),
                            rw - 28),
            fill=COLOR_CYBER_CYAN, font=get_font(15, bold=True))
        canvas.draw.text((rx + 14, ry + 44), "IP: %s" % host["ip"],
                         fill=COLOR_TEXT_PRIMARY, font=font_b)
        canvas.draw.text(
            (rx + 14, ry + 70),
            "MAC: %s" % (host["mac"] or "nieznany (poza ARP)"),
            fill=COLOR_TEXT_SECONDARY, font=font_td)
        canvas.draw.text(
            (rx + 14, ry + 96),
            canvas.fit_text("Wykryty przez: %s • %s"
                            % (host["source"], host["vendor"]),
                            font_td, rw - 28),
            fill=COLOR_FLIPPER_AMBER, font=font_td)

        ping_y = ry + 140
        canvas.draw.rounded_rectangle(
            [(rx, ping_y), (rx + rw, ping_y + 88)], radius=8,
            fill=(16, 20, 28), outline=COLOR_BORDER)
        canvas.draw.text((rx + 12, ping_y + 8),
                         "PING NA ŻYWO (ms)",
                         fill=COLOR_TEXT_SECONDARY, font=font_th)
        vals = [v for v in self.ping_history if v is not None]
        curr = ("Ostatni: %.1f ms" % vals[-1] if vals
                else "brak odpowiedzi")
        canvas.draw.text(
            (rx + rw - 12 - canvas.draw.textlength(curr, font=font_b),
             ping_y + 8), curr, fill=COLOR_PHOSPHOR_GREEN,
            font=font_b)
        if self.ping_history:
            max_lat = max(10.0, max(vals) * 1.2) if vals else 10.0
            bar_w = (rw - 24) // max(1, len(self.ping_history))
            gx, gy = rx + 12, ping_y + 76
            for v in self.ping_history:
                if v is not None:
                    h = int(min(34, v / max_lat * 34)) or 2
                    col = (COLOR_STATUS_OK if v < 10 else
                           COLOR_STATUS_WARN if v < 30
                           else COLOR_STATUS_ERR)
                    canvas.draw.rectangle(
                        [(gx, gy - h), (gx + bar_w - 2, gy)],
                        fill=col)
                gx += bar_w
        else:
            canvas.draw.text((rx + 12, ping_y + 44),
                             "Czekam na pierwszy pomiar…",
                             fill=COLOR_TEXT_MUTED, font=font_sub)

        port_y = ping_y + 100
        canvas.draw.rounded_rectangle(
            [(rx, port_y), (rx + rw, port_y + 326)], radius=8,
            fill=(20, 24, 32), outline=COLOR_BORDER)
        canvas.draw.text((rx + 12, port_y + 10), "AUDYT USŁUG (TCP)",
                         fill=COLOR_CYBER_CYAN,
                         font=get_font(12, bold=True))
        canvas.draw.line([(rx + 12, port_y + 38),
                          (rx + rw - 12, port_y + 38)],
                         fill=COLOR_BORDER, width=1)
        checked = self.port_scan_for == host["ip"] \
            and bool(self.port_scan_results)
        p_y = port_y + 48
        for port, s_name, desc in COMMON_PORTS:
            if checked:
                is_open = self.port_scan_results.get(port, False)
                stat = "OTWARTY" if is_open else "zamknięty"
                dot = COLOR_STATUS_OK if is_open else (50, 60, 75)
                scol = COLOR_STATUS_OK if is_open else COLOR_TEXT_MUTED
            else:
                stat, dot, scol = "nie sprawdzono", (90, 90, 60), \
                    COLOR_FLIPPER_AMBER
            canvas.draw.ellipse([(rx + 12, p_y + 4),
                                 (rx + 22, p_y + 14)], fill=dot)
            canvas.draw.text((rx + 30, p_y), ":%d" % port,
                             fill=COLOR_TEXT_PRIMARY, font=font_b)
            canvas.draw.text((rx + 92, p_y), s_name,
                             fill=COLOR_TEXT_PRIMARY, font=font_b)
            canvas.draw.text(
                (rx + rw - 12 - canvas.draw.textlength(stat, font=font_th),
                 p_y), stat, fill=scol, font=font_th)
            p_y += 32
        canvas.draw.text((rx + 12, port_y + 326 - 28),
                         "[A] audyt portów wybranego hosta",
                         fill=COLOR_TEXT_MUTED, font=font_sub)

    def handle_input(self, event):
        if event == "UP" and self.selected_idx > 0:
            self.selected_idx -= 1
            self.ping_history = []
            return True
        if event == "DOWN" \
                and self.selected_idx < len(self.devices) - 1:
            self.selected_idx += 1
            self.ping_history = []
            return True
        if event == "BTN_A" \
                and 0 <= self.selected_idx < len(self.devices):
            self._trigger_port_audit(
                self.devices[self.selected_idx]["ip"])
            return True
        if event == "BTN_X":
            self._trigger_subnet_scan()
            return True
        if event == "BTN_Y":
            self.ping_monitor_active = not self.ping_monitor_active
            return True
        return False
