# -*- coding: utf-8 -*-
"""BrickSystem: real telemetry from /proc and /sys.

Audit batch 4 (2026-12-24), verified read-only on Łukasz's
Brick (Knulli/Batocera 42, kernel 4.9.191, Allwinner A133
sun50iw10, 4x Cortex-A53 max 1.416 GHz, 998332 kB RAM,
axp2202 battery, thermal zones cpu/gpu/ddr/battery,
/userdata 112 GB, wlan0 up + wlan1 down).

The old module showed invented values that never updated:
CPU 24%, battery 88%, 14.2/64 GB storage, IPs 192.168.1.145 /
10.0.0.1 / 192.168.44.1 with fake CONNECTED/ACTIVE/LISTENING
states, kernel "5.4.125-sunxi64", "1.8 GHz", and a hint
promising "restart interfaces" that did nothing. Only temp,
uptime and RAM were real.

Now every number is read from the system (CPU% from /proc/stat
deltas - first sample shows a dash, not a guess) or shown as
"brak danych". Parsers are pure functions so they can be
tested against captured Brick data.
"""

import fcntl
import glob
import os
import socket
import struct
import time

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_PHOSPHOR_GREEN, COLOR_STATUS_OK, COLOR_STATUS_WARN,
    COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY)
from core.canvas import get_font

ZONE_PL = {"cpu_thermal_zone": "CPU", "gpu_thermal_zone": "GPU",
           "ddr_thermal_zone": "Pamięć DDR",
           "axp2202-battery": "Bateria"}
STATUS_PL = {"Discharging": "rozładowywanie", "Charging": "ładowanie",
             "Full": "pełna", "Not charging": "nie ładuje",
             "Unknown": "nieznany"}


# ------------------------------------------------------ parsers
def parse_meminfo(text):
    out = {}
    for line in text.splitlines():
        if ":" in line:
            key, rest = line.split(":", 1)
            parts = rest.split()
            if parts and parts[0].isdigit():
                out[key.strip()] = int(parts[0])  # kB
    return out


def parse_cpu_stat(text):
    """First 'cpu' line -> (busy, total) jiffies."""
    for line in text.splitlines():
        if line.startswith("cpu "):
            v = [int(x) for x in line.split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            return sum(v) - idle, sum(v)
    return None


def cpu_percent(prev, cur):
    if not prev or not cur:
        return None
    db, dt = cur[0] - prev[0], cur[1] - prev[1]
    if dt <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * db / dt))


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def read_thermal():
    zones = []
    for zone in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        raw = _read(os.path.join(zone, "temp"))
        if raw is None:
            continue
        try:
            temp = float(raw) / 1000.0
        except ValueError:
            continue
        ztype = _read(os.path.join(zone, "type")) or os.path.basename(zone)
        zones.append((ZONE_PL.get(ztype, ztype), temp))
    return zones


def read_battery():
    for supply in sorted(glob.glob("/sys/class/power_supply/*")):
        if _read(os.path.join(supply, "type")) != "Battery":
            continue
        def num(name, scale=1.0):
            raw = _read(os.path.join(supply, name))
            try:
                return float(raw) / scale if raw is not None else None
            except ValueError:
                return None
        return {
            "name": os.path.basename(supply),
            "capacity": num("capacity"),
            "status": _read(os.path.join(supply, "status")) or "?",
            "voltage_v": num("voltage_now", 1e6),
            "temp_c": num("temp", 10.0),
            "charge_mah": num("charge_counter"),
            "full_mah": num("charge_full"),
            "health": _read(os.path.join(supply, "health")),
            "time_to_empty_s": num("time_to_empty_now"),
        }
    return None


def iface_ip(name):
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        packed = struct.pack("256s", name[:15].encode())
        result = fcntl.ioctl(sock.fileno(), 0x8915, packed)  # SIOCGIFADDR
        return socket.inet_ntoa(result[20:24])
    except OSError:
        return None


def read_interfaces():
    ifaces = []
    for path in sorted(glob.glob("/sys/class/net/*")):
        name = os.path.basename(path)
        if name == "lo":
            continue

        def num(rel):
            raw = _read(os.path.join(path, rel))
            return int(raw) if raw and raw.isdigit() else None
        ifaces.append({
            "name": name,
            "operstate": _read(os.path.join(path, "operstate")) or "?",
            "ip": iface_ip(name),
            "rx": num("statistics/rx_bytes"),
            "tx": num("statistics/tx_bytes"),
        })
    return ifaces


def read_storage():
    for path in ("/userdata", "/"):
        if os.path.isdir(path):
            try:
                s = os.statvfs(path)
            except OSError:
                continue
            total = s.f_blocks * s.f_frsize
            free = s.f_bavail * s.f_frsize
            return path, total, total - (s.f_bfree * s.f_frsize), free
    return None


def fmt_bytes(n):
    if n is None:
        return "brak danych"
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0


def fmt_uptime(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m = sec // 60
    return ("%dd %dh %dm" % (d, h, m)) if d else "%dh %dm" % (h, m)


class SystemModule(BaseModule):
    name = "System Telemetry"
    short_name = "System"
    icon = "⚙️"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.stats = {}
        self._prev_cpu = None
        self._last = 0.0
        self.read_at = None

    def on_activate(self):
        self.is_active = True
        self._refresh()

    def data_status(self):
        bat = self.stats.get("battery") or {}
        cpu_temp = next((t for n, t in self.stats.get("thermal", [])
                         if n == "CPU"), None)
        bits = []
        if bat.get("capacity") is not None:
            bits.append("bateria %.0f%%" % bat["capacity"])
        if cpu_temp is not None:
            bits.append("CPU %.1f°C" % cpu_temp)
        return ("Odczyt z /proc i /sys tej cegły"
                + (": " + ", ".join(bits) if bits else "") + ".",
                bool(self.stats))

    def get_hotkey_hints(self):
        return [("A", "Odśwież teraz")]

    # -------------------------------------------------- reading
    def _refresh(self):
        s = {}
        cur_cpu = parse_cpu_stat(_read("/proc/stat") or "")
        s["cpu_pct"] = cpu_percent(self._prev_cpu, cur_cpu)
        self._prev_cpu = cur_cpu
        s["load"] = (_read("/proc/loadavg") or "").split()[:3]
        up = _read("/proc/uptime")
        s["uptime_s"] = float(up.split()[0]) if up else None
        s["mem"] = parse_meminfo(_read("/proc/meminfo") or "")
        s["thermal"] = read_thermal()
        s["battery"] = read_battery()
        s["storage"] = read_storage()
        s["ifaces"] = read_interfaces()
        freqs = []
        for path in sorted(glob.glob(
                "/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq")):
            raw = _read(path)
            if raw and raw.isdigit():
                freqs.append(int(raw) / 1000.0)  # MHz
        s["freq_mhz"] = freqs
        s["governor"] = _read(
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
        uname = os.uname()
        s["kernel"] = "%s %s %s" % (uname.sysname, uname.release,
                                    uname.machine)
        s["hostname"] = uname.nodename
        model = _read("/proc/device-tree/model")
        s["model"] = model.strip("\x00 ") if model else None
        s["cores"] = os.cpu_count()
        self.stats = s
        self.read_at = time.time()
        self._last = self.read_at

    def update(self, dt):
        if time.time() - self._last > 1.0:
            self._refresh()

    # -------------------------------------------------- draw
    def render(self, canvas):
        s = self.stats
        if not s:
            self._refresh()
            s = self.stats
        read = time.strftime("%H:%M:%S", time.localtime(self.read_at))
        canvas.draw_card(
            32, 66, 960, 634, title="SYSTEM CEGLY",
            subtitle="odczyt %s | źródła: /proc, /sys" % read,
            border_color=self.accent_color)

        def panel(x, y, w, h, title):
            canvas.draw.rounded_rectangle(
                [(x, y), (x + w, y + h)], radius=10,
                fill=(20, 24, 32), outline=COLOR_BORDER, width=1)
            canvas.draw.text((x + 20, y + 14), title,
                             fill=COLOR_CYBER_CYAN,
                             font=get_font(12, bold=True))

        def line(x, y, text, col=COLOR_TEXT_SECONDARY, w=390):
            canvas.draw.text((x, y),
                             canvas.fit_text(text, get_font(12), w),
                             fill=col, font=get_font(12))

        def bar(x, y, w, label, pct, color):
            # own bar: canvas.draw_gauge prints "value / max"
            # over the label when the label is long
            canvas.draw.text((x, y - 26),
                             canvas.fit_text(label, get_font(12),
                                             w - 70),
                             fill=COLOR_TEXT_SECONDARY,
                             font=get_font(12))
            pct_txt = "%.0f%%" % pct if pct is not None else "—"
            canvas.draw.text(
                (x + w - canvas.draw.textlength(pct_txt,
                                                font=get_font(12)), y - 26),
                pct_txt, fill=COLOR_TEXT_PRIMARY, font=get_font(12))
            canvas.draw.rounded_rectangle(
                [(x, y), (x + w, y + 16)], radius=8, fill=(28, 34, 46))
            if pct:
                fill_w = int(w * max(0.0, min(100.0, pct)) / 100)
                if fill_w > 16:
                    canvas.draw.rounded_rectangle(
                        [(x, y), (x + fill_w, y + 16)], radius=8,
                        fill=color)

        # CPU + temperatures
        panel(60, 130, 430, 252, "PROCESOR I TEMPERATURY")
        pct = s.get("cpu_pct")
        bar(80, 196, 390,
            "Obciążenie CPU" if pct is not None
            else "Obciążenie CPU: mierzę... (sekunda)",
            pct, COLOR_CYBER_CYAN)
        y = 228
        if s.get("load"):
            line(80, y, "Load (1/5/15 min): %s" % "  ".join(s["load"]),
                 COLOR_TEXT_PRIMARY)
            y += 30
        if s.get("freq_mhz"):
            line(80, y, "Taktowanie: %s MHz%s" % (
                "/".join("%.0f" % f for f in s["freq_mhz"]),
                " (%s)" % s["governor"] if s.get("governor") else ""))
            y += 30
        if s.get("thermal"):
            for name, temp in s["thermal"]:
                col = COLOR_STATUS_WARN if temp >= 70 \
                    else COLOR_PHOSPHOR_GREEN
                line(80, y, "%s: %.1f °C" % (name, temp), col)
                y += 28
        else:
            line(80, y, "Temperatury: brak czujników thermal",
                 COLOR_STATUS_WARN)

        # RAM + storage + battery
        panel(534, 130, 430, 252, "PAMIĘĆ, DYSK, BATERIA")
        mem = s.get("mem") or {}
        total = mem.get("MemTotal")
        avail = mem.get("MemAvailable")
        if total and avail is not None:
            used = total - avail
            bar(554, 196, 390,
                "RAM %d/%d MB, wolne %d MB"
                % (used // 1024, total // 1024, avail // 1024),
                used / total * 100, COLOR_CYBER_CYAN)
        else:
            line(554, 172, "RAM: brak danych z /proc/meminfo",
                 COLOR_STATUS_WARN)
        y = 228
        if mem.get("SwapTotal"):
            line(554, y, "Swap: %d / %d MB" % (
                (mem["SwapTotal"] - mem.get("SwapFree", 0)) // 1024,
                mem["SwapTotal"] // 1024))
            y += 30
        if s.get("storage"):
            path, tot, used, free = s["storage"]
            bar(554, y + 26, 390,
                "Dysk %s: %s/%s, wolne %s"
                % (path, fmt_bytes(used), fmt_bytes(tot),
                   fmt_bytes(free)),
                used / tot * 100 if tot else 0, COLOR_STATUS_OK)
            y += 62
        bat = s.get("battery")
        if bat and bat.get("capacity") is not None:
            extra = []
            if bat.get("voltage_v"):
                extra.append("%.2f V" % bat["voltage_v"])
            if bat.get("temp_c") is not None:
                extra.append("%.1f °C" % bat["temp_c"])
            if bat.get("charge_mah") and bat.get("full_mah"):
                extra.append("%.0f/%.0f mAh"
                             % (bat["charge_mah"], bat["full_mah"]))
            if bat.get("time_to_empty_s") and \
                    bat["status"] == "Discharging":
                extra.append("zostało ok. %s"
                             % fmt_uptime(bat["time_to_empty_s"]))
            line(554, y, "Bateria %s: %.0f%% (%s)%s" % (
                bat["name"], bat["capacity"],
                STATUS_PL.get(bat["status"], bat["status"]),
                " | " + ", ".join(extra) if extra else ""),
                COLOR_TEXT_PRIMARY)
        else:
            line(554, y, "Bateria: brak w /sys/class/power_supply",
                 COLOR_STATUS_WARN)

        # network + system
        panel(60, 402, 904, 278, "SIEĆ I SYSTEM")
        y = 448
        if s.get("ifaces"):
            for iface in s["ifaces"]:
                up = iface["operstate"] == "up"
                text = "%s: %s | IP: %s | odebrano %s, wysłano %s" % (
                    iface["name"],
                    "działa" if up else iface["operstate"],
                    iface["ip"] or "brak",
                    fmt_bytes(iface["rx"]), fmt_bytes(iface["tx"]))
                line(80, y, text,
                     COLOR_TEXT_PRIMARY if up else COLOR_TEXT_MUTED,
                     w=864)
                y += 32
        else:
            line(80, y, "Interfejsy sieciowe: brak w /sys/class/net",
                 COLOR_STATUS_WARN, w=864)
            y += 32
        y += 6
        line(80, y, "Host: %s | model: %s | rdzeni: %s" % (
            s.get("hostname") or "?", s.get("model") or "brak danych",
            s.get("cores") or "?"), w=864)
        y += 32
        line(80, y, "Kernel: %s" % s.get("kernel", "?"), w=864)
        y += 32
        if s.get("uptime_s") is not None:
            line(80, y, "Działa od: %s (uptime)" % fmt_uptime(
                s["uptime_s"]), w=864)

    def handle_input(self, event):
        if event == "BTN_A":
            self._refresh()
            return True
        return False
