# -*- coding: utf-8 -*-
"""Dedicated GUI screens for recommended Entware tools.

Every action is a fixed argv (no shell), scoped to the owner's
own device/LAN. Attack tooling is excluded in packages.py and
never gets a screen here.
"""
import re
import subprocess

from .config import SSH_HOST

# action: (label, plain description, argv or None for special)
TOOLS = {
    "nmap": ("nmap - own LAN scanner", [
        ("Scan home LAN", "find hosts on 192.168.1.0/24",
         ["nmap", "-sn", "192.168.1.0/24"]),
        ("Ports: leszy", "open ports on the home server",
         ["nmap", "-F", SSH_HOST]),
        ("Ports: this Brick", "open ports on 127.0.0.1",
         ["nmap", "-F", "127.0.0.1"]),
        ("Version", "nmap --version", ["nmap", "--version"]),
    ]),
    "tcpdump": ("tcpdump - own traffic capture", [
        ("Capture wlan0 x20", "20 packets, built-in Wi-Fi",
         ["tcpdump", "-i", "wlan0", "-c", "20", "-n"]),
        ("Capture wlan2 x20", "20 packets, Alfa adapter",
         ["tcpdump", "-i", "wlan2", "-c", "20", "-n"]),
        ("Interfaces", "list capture interfaces",
         ["tcpdump", "-D"]),
    ]),
    "tshark": ("tshark - capture analysis", [
        ("Capture wlan0 x20", "20 packets decoded",
         ["tshark", "-i", "wlan0", "-c", "20"]),
        ("Interfaces", "list capture interfaces",
         ["tshark", "-D"]),
        ("Version", "tshark --version", ["tshark", "-v"]),
    ]),
    "iperf3": ("iperf3 - throughput test", [
        ("Test to leszy", "client to home server :5201",
         ["iperf3", "-c", SSH_HOST, "-t", "5"]),
        ("Version", "iperf3 --version", ["iperf3", "--version"]),
    ]),
    "mtr": ("mtr - ping + traceroute", [
        ("Route to leszy", "5 cycles, report mode",
         ["mtr", "-r", "-c", "5", SSH_HOST]),
        ("Route to 1.1.1.1", "internet path check",
         ["mtr", "-r", "-c", "5", "1.1.1.1"]),
    ]),
    "bind-dig": ("dig - DNS lookup", [
        ("kawak.pl", "A record lookup", ["dig", "+short", "kawak.pl"]),
        ("leszy.kawak.pl", "A record lookup",
         ["dig", "+short", "leszy.kawak.pl"]),
        ("Version", "dig -v", ["dig", "-v"]),
    ]),
    "arp-scan": ("arp-scan - who is on my LAN", [
        ("Scan local network", "hosts on this LAN segment",
         ["arp-scan", "--localnet"]),
        ("Version", "arp-scan --version",
         ["arp-scan", "--version"]),
    ]),
    "kismet": ("kismet - Wi-Fi/BLE watch", [
        ("Status", "is kismet running, version",
         ["kismet", "--version"]),
        ("Interfaces", "wireless interfaces iw sees",
         ["iw", "dev"]),
    ]),
    "htop": ("htop - processes", [
        ("Top processes", "sorted by CPU, live snapshot",
         ["ps", "aux"]),
        ("Memory", "free -m", ["free", "-m"]),
        ("Version", "htop --version", ["htop", "--version"]),
    ]),
    "mc": ("mc - file manager", [
        ("Ports files", "launchers in roms/ports",
         ["ls", "-la", "/userdata/roms/ports"]),
        ("Card space", "df -h /userdata", ["df", "-h", "/userdata"]),
        ("Version", "mc --version", ["mc", "--version"]),
    ]),
    "git": ("git - version control", [
        ("Version", "git --version", ["git", "--version"]),
        ("Config list", "git config --list", ["git", "config",
                                               "--list"]),
    ]),
    "syncthing": ("syncthing - file sync", [
        ("Version", "syncthing --version",
         ["syncthing", "--version"]),
        ("Status port", "listening sockets :8384/:22000",
         ["ss", "-tln"]),
    ]),
}

BINARY = {"bind-dig": "dig"}


def tool_title(name):
    return TOOLS.get(name, (name, []))[0]


def tool_actions(name):
    return list(TOOLS.get(name, (name, []))[1])


def binary_name(name):
    return BINARY.get(name, name)


def parse_opkg_info(text):
    info = {}
    key = None
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z-]+):\s*(.*)$", line)
        if m:
            key = m.group(1).lower()
            info[key] = m.group(2).strip()
        elif key and line.startswith(" "):
            info[key] = (info[key] + " " + line.strip()).strip()
    return info


def parse_opkg_files(text):
    files = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("/") and not line.endswith(":"):
            files.append(line)
    return files


def binaries_from_files(files):
    return [f for f in files
            if "/bin/" in f or "/sbin/" in f]


def count_packets(lines):
    """tcpdump/tshark live counter: lines that look like packets."""
    n = 0
    for line in lines:
        if re.match(r"^\d\d:\d\d:\d\d", line) or \
                re.match(r"^\s*\d+\s+\d+\.\d+\s", line):
            n += 1
    return n


def hosts_from_nmap(lines):
    return [l for l in lines if "Nmap scan report" in l]


class LiveRun:
    """Streaming subprocess: output lines collected in a thread,
    hard timeout, kill on demand. No shell ever."""

    def __init__(self, argv, env=None, timeout=60):
        self.argv = argv
        self.lines = ["$ " + " ".join(argv)]
        self.done = False
        self.returncode = None
        self._proc = None
        self._env = env
        self._timeout = timeout

    def start(self):
        import threading
        try:
            self._proc = subprocess.Popen(
                self.argv, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True,
                env=self._env)
        except (OSError, ValueError) as exc:
            self.lines.append("ERROR: %s" % exc)
            self.done = True
            return self
        threading.Thread(target=self._pump, daemon=True).start()
        return self

    def _pump(self):
        import time
        start = time.time()
        try:
            for line in self._proc.stdout:
                self.lines.append(line.rstrip("\n"))
                if len(self.lines) > 400:
                    self.lines = self.lines[:1] + self.lines[-399:]
                if time.time() - start > self._timeout:
                    self.lines.append("(timeout, stopped)")
                    self.stop()
                    break
            self.returncode = self._proc.wait(timeout=5)
        except Exception as exc:  # noqa: BLE001 - shown in UI
            self.lines.append("ERROR: %s" % exc)
        self.done = True

    def stop(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
