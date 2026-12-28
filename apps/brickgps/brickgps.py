#!/usr/bin/env python3
"""BrickGPS - u-blox 7 USB GPS dashboard, almanac loader & background track logger for Trimui Brick."""

import csv
import datetime
import glob
import json
import math
import os
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
TILES_DIR = os.path.join(APP_DIR, "tiles")
TRACKS_DIR = os.path.join(APP_DIR, "tracks")
PID_FILE = os.path.join(TRACKS_DIR, "daemon.pid")
STATE_FILE = os.path.join(TRACKS_DIR, "last_fix.json")
CMD_ASSIST_FILE = os.path.join(TRACKS_DIR, "cmd_assist")
ALP_FILE = os.path.join(TILES_DIR, "current_14d.alp")
os.makedirs(TILES_DIR, exist_ok=True)
os.makedirs(TRACKS_DIR, exist_ok=True)

# Common Brick palette (same as BrickHub/BrickLED/BrickSDR)
BG_COLOR = (18, 20, 27)
PANEL_COLOR = (31, 35, 46)
PANEL_SEL = (0, 84, 150)
CARD_BORDER = (60, 68, 84)
ACCENT_COLOR = (64, 170, 255)
GREEN_COLOR = (63, 200, 90)
WARN_COLOR = (255, 150, 40)
ERR_COLOR = (248, 81, 73)
TEXT_COLOR = (235, 240, 248)
MUTED_COLOR = (150, 160, 175)
VERSION = "1.1.0"
SELFTEST = os.environ.get("BRICKGPS_SELFTEST") == "1"
if SELFTEST:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

UBLOX_IDS = [
    (0x1546, 0x01A7),  # u-blox 7
    (0x1546, 0x01A8),  # u-blox 8
    (0x1546, 0x01A6),  # u-blox 6
]

TABS = ["Live GPS", "BG Logger", "Almanac", "NMEA Logs"]
TAB_DESCS = ["position, sats, map", "log tracks in background",
             "AssistNow + almanac", "raw receiver stream"]


def build_ubx_aid_ini_time():
    """Build UBX-AID-INI (0x0B 0x01) UTC time-aiding packet for faster u-blox 7 fix."""
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = bytearray(48)
    gps_epoch = datetime.datetime(1980, 1, 6, tzinfo=datetime.timezone.utc)
    delta = now - gps_epoch
    wn = delta.days // 7
    tow_ms = ((delta.days % 7) * 86400 + delta.seconds) * 1000
    struct.pack_into("<HIiIIiII", payload, 18, wn, tow_ms, 0, 2000, 0, 0, 0, 0x02)
    hdr = struct.pack("<BBBBH", 0xB5, 0x62, 0x0B, 0x01, 48)
    chk_a = 0
    chk_b = 0
    for b in hdr[2:] + payload:
        chk_a = (chk_a + b) & 0xFF
        chk_b = (chk_b + chk_a) & 0xFF
    return hdr + bytes(payload) + bytes([chk_a, chk_b])


def build_ubx_packet(cls_id, msg_id, payload):
    """Wrap payload in UBX frame with Fletcher checksum."""
    hdr = struct.pack("<BBBBH", 0xB5, 0x62, cls_id, msg_id, len(payload))
    chk_a = 0
    chk_b = 0
    for b in hdr[2:] + payload:
        chk_a = (chk_a + b) & 0xFF
        chk_b = (chk_b + chk_a) & 0xFF
    return hdr + payload + bytes([chk_a, chk_b])


def get_alp_data(force_download=False):
    """Download/cache 14-day u-blox AssistNow Offline .alp file (no token needed)."""
    try:
        stale = (
            force_download
            or not os.path.exists(ALP_FILE)
            or (time.time() - os.path.getmtime(ALP_FILE) > 86400)
        )
        if stale:
            urllib.request.urlretrieve("http://alp.u-blox.com/current_14d.alp", ALP_FILE)
        with open(ALP_FILE, "rb") as f:
            return f.read()
    except Exception:
        return None


def nmea_to_deg(val, hemi):
    """Convert NMEA ddmm.mmmm to signed decimal degrees."""
    if not val or "." not in val:
        return None
    dot = val.index(".")
    deg = float(val[: dot - 2])
    mins = float(val[dot - 2 :])
    res = deg + mins / 60.0
    if hemi in ("S", "W"):
        res = -res
    return res


def get_daemon_pid():
    """Return alive daemon PID or None."""
    if not os.path.exists(PID_FILE):
        return None
    try:
        with open(PID_FILE, "r", encoding="utf-8") as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return pid
    except (ValueError, ProcessLookupError, PermissionError, OSError):
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
        return None


def is_daemon_running():
    """Return True if BrickGPS background daemon PID is alive."""
    return get_daemon_pid() is not None


def stop_daemon():
    """Stop BrickGPS background daemon cleanly."""
    pid = get_daemon_pid()
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            time.sleep(0.1)
            try:
                os.kill(pid, 0)
            except OSError:
                break
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
        return True
    except Exception:
        return False


def start_daemon():
    """Spawn BrickGPS headless --daemon process."""
    if is_daemon_running():
        return True
    log_path = os.path.join(TRACKS_DIR, "daemon.log")
    with open(log_path, "a", encoding="utf-8") as lf:
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--daemon"],
            cwd=APP_DIR,
            stdout=lf,
            stderr=lf,
            stdin=subprocess.DEVNULL,
            env=os.environ.copy(),
            start_new_session=True,
        )
    for _ in range(15):
        time.sleep(0.1)
        if is_daemon_running():
            return True
    return False


def today_csv_path():
    """Return path to today's CSV track log."""
    day = datetime.datetime.now().strftime("%Y-%m-%d")
    return os.path.join(TRACKS_DIR, f"track_{day}.csv")


def export_today_gpx():
    """Convert today's CSV track to GPX file; returns (ok, message)."""
    csv_path = today_csv_path()
    if not os.path.exists(csv_path):
        return False, "No track logged today yet."
    gpx_path = csv_path.replace(".csv", ".gpx")
    pts = []
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                pts.append(row)
        if not pts:
            return False, "Track CSV has 0 points."
        with open(gpx_path, "w", encoding="utf-8") as out:
            out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
            out.write('<gpx version="1.1" creator="BrickGPS">\n<trk><name>BrickGPS Track</name><trkseg>\n')
            for p in pts:
                ts_i = int(p.get("timestamp", 0) or 0)
                iso = datetime.datetime.fromtimestamp(ts_i, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                ele = p.get("alt", "0") or "0"
                out.write(f'<trkpt lat="{p["lat"]}" lon="{p["lon"]}"><ele>{ele}</ele><time>{iso}</time></trkpt>\n')
            out.write("</trkseg></trk>\n</gpx>\n")
        return True, f"Exported {len(pts)} pts -> {os.path.basename(gpx_path)}"
    except Exception as exc:
        return False, f"GPX error: {exc}"


class GpsReader:
    """Shared USB GPS reader, NMEA parser, AssistNow sender, and CSV/JSON track logger."""

    def __init__(self, on_fix_coords=None):
        self.running = False
        self.status = "Searching for u-blox USB GPS..."
        self.assist_status = "AssistNow: idle"
        self.fix = "NO FIX"
        self.lat = "--"
        self.lon = "--"
        self.lat_f = None
        self.lon_f = None
        self.alt = "--"
        self.sats = "0"
        self.speed = "0.0 km/h"
        self.speed_num = 0.0
        self.utc = "--:--:--"
        self.nmea_lines = []
        self.sats_snr = {}
        self.rf_diag = "RF: polling UBX-MON-HW..."
        self.rf_jam = 0
        self.log_count = 0
        self._last_log_ts = 0.0
        self._last_state_ts = 0.0
        self._last_mon_ts = 0.0
        self._ubx_buf = bytearray()
        self._usb_ep_out = None
        self._usb_dev = None
        self._serial_handle = None
        self._on_fix_coords = on_fix_coords

    def _log_track_point(self):
        """Append valid fix to daily CSV track file (throttled to 2s)."""
        if self.lat_f is None or self.lon_f is None or self.fix == "NO FIX":
            return
        now = time.time()
        if now - self._last_log_ts < 2.0:
            return
        self._last_log_ts = now
        csv_path = today_csv_path()
        new_file = not os.path.exists(csv_path)
        try:
            with open(csv_path, "a", encoding="utf-8") as f:
                if new_file:
                    f.write("timestamp,utc,lat,lon,alt,speed_kmh,sats,fix\n")
                f.write(
                    f"{int(now)},{self.utc},{self.lat_f:.6f},{self.lon_f:.6f},"
                    f"{self.alt.replace(' m', '')},{self.speed_num:.1f},{self.sats},{self.fix}\n"
                )
            self.log_count += 1
        except Exception:
            pass

    def _write_state(self, force=False):
        """Atomically write current GPS state to last_fix.json."""
        now = time.time()
        if not force and (now - self._last_state_ts < 0.8):
            return
        self._last_state_ts = now
        payload = {
            "ts": int(now),
            "status": self.status,
            "assist_status": self.assist_status,
            "fix": self.fix,
            "lat": self.lat,
            "lon": self.lon,
            "lat_f": self.lat_f,
            "lon_f": self.lon_f,
            "alt": self.alt,
            "sats": self.sats,
            "speed": self.speed,
            "utc": self.utc,
            "log_count": self.log_count,
            "rf_diag": self.rf_diag,
            "rf_jam": self.rf_jam,
            "sats_snr": self.sats_snr,
            "nmea": self.nmea_lines[-12:],
        }
        tmp = STATE_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, STATE_FILE)
        except Exception:
            pass

    def parse_nmea(self, line):
        """Parse GPRMC / GPGGA NMEA lines and log valid fixes."""
        line = line.strip()
        if not line.startswith("$"):
            return
        self.nmea_lines.append(line[:72])
        if len(self.nmea_lines) > 14:
            self.nmea_lines.pop(0)
        parts = line.split("*")[0].split(",")
        tag = parts[0][3:] if len(parts[0]) >= 6 else ""
        if tag == "RMC" and len(parts) >= 8:
            if parts[1] and len(parts[1]) >= 6:
                self.utc = f"{parts[1][0:2]}:{parts[1][2:4]}:{parts[1][4:6]} UTC"
            self.fix = "FIX OK" if parts[2] == "A" else "NO FIX"
            if parts[3] and parts[5]:
                la = nmea_to_deg(parts[3], parts[4])
                lo = nmea_to_deg(parts[5], parts[6])
                if la is not None and lo is not None:
                    self.lat_f, self.lon_f = la, lo
                    self.lat = f"{la:.6f}"
                    self.lon = f"{lo:.6f}"
                    if self._on_fix_coords:
                        self._on_fix_coords(la, lo)
                    self._log_track_point()
            if parts[7]:
                try:
                    self.speed_num = float(parts[7]) * 1.852
                    self.speed = f"{self.speed_num:.1f} km/h"
                except ValueError:
                    pass
        elif tag == "GGA" and len(parts) >= 10:
            if parts[6] in ("1", "2"):
                self.fix = "3D FIX"
            if parts[7]:
                self.sats = parts[7].lstrip("0") or "0"
            if parts[9]:
                self.alt = f"{parts[9]} m"
        elif tag == "GSV" and len(parts) >= 4:
            if parts[2] == "1":
                self._gsv_tmp = {}
            for i in range(4, len(parts) - 3, 4):
                prn = parts[i].strip()
                snr = parts[i + 3].strip()
                if prn:
                    self._gsv_tmp[prn] = int(snr) if snr.isdigit() else 0
            if parts[1] == parts[2]:
                self.sats_snr = getattr(self, "_gsv_tmp", {})
        self._write_state()

    def _parse_ubx_bytes(self, chunk):
        """Scan incoming stream for UBX-MON-HW (0x0A 0x09) frames."""
        self._ubx_buf.extend(chunk)
        if len(self._ubx_buf) > 2048:
            self._ubx_buf = self._ubx_buf[-1024:]
        while True:
            idx = self._ubx_buf.find(b"\xb5\x62\x0a\x09")
            if idx == -1 or idx + 6 > len(self._ubx_buf):
                break
            ln = struct.unpack_from("<H", self._ubx_buf, idx + 4)[0]
            if idx + 8 + ln > len(self._ubx_buf):
                break
            pl = self._ubx_buf[idx + 6 : idx + 6 + ln]
            del self._ubx_buf[: idx + 8 + ln]
            if len(pl) >= 46:
                noise, agc, a_status, _a_pwr = struct.unpack_from("<HHBB", pl, 16)
                jam_ind = pl[45]
                st_map = {0: "INIT", 1: "?", 2: "OK", 3: "SHORT", 4: "OPEN"}
                self.rf_jam = jam_ind
                self.rf_diag = f"RF: Jam={jam_ind}/255 AGC={agc} Noise={noise} Ant={st_map.get(a_status, str(a_status))}"
                self._write_state()

    def poll_mon_hw(self):
        """Request UBX-MON-HW (0x0A 0x09) RF noise/jamming/antenna status."""
        pkt = build_ubx_packet(0x0A, 0x09, b"")
        try:
            if self._serial_handle is not None:
                self._serial_handle.write(pkt)
            elif self._usb_ep_out is not None:
                self._usb_ep_out.write(pkt, timeout=400)
        except Exception:
            pass

    def send_assist_now(self, include_alp=True, force_download=False):
        """Send valid UBX-AID-INI UTC time-aiding to u-blox 7."""
        self.assist_status = "AssistNow: sending UTC..."
        if force_download:
            get_alp_data(force_download=True)
        pkt_time = build_ubx_aid_ini_time()
        try:
            if self._serial_handle is not None:
                self._serial_handle.write(pkt_time)
            elif self._usb_ep_out is not None:
                self._usb_ep_out.write(pkt_time, timeout=500)
            else:
                self.assist_status = "AssistNow: GPS not connected!"
                self._write_state(force=True)
                return
            self.assist_status = f"AssistNow OK: {len(pkt_time)} B (UBX-AID-INI UTC)"
        except Exception as exc:
            self.assist_status = f"AssistNow error: {exc}"
        self._write_state(force=True)

    def _check_daemon_commands(self):
        """Process IPC trigger files when running in daemon mode."""
        if os.path.exists(CMD_ASSIST_FILE):
            try:
                with open(CMD_ASSIST_FILE, "r", encoding="utf-8") as f:
                    mode = f.read().strip()
                os.remove(CMD_ASSIST_FILE)
                self.send_assist_now(include_alp=(mode != "utc"))
            except Exception:
                pass

    def _close_handles(self):
        """Release serial / pyusb handles cleanly."""
        if self._serial_handle is not None:
            try:
                self._serial_handle.close()
            except Exception:
                pass
            self._serial_handle = None
        if self._usb_dev is not None:
            try:
                import usb.util
                usb.util.dispose_resources(self._usb_dev)
            except Exception:
                pass
            self._usb_dev = None
            self._usb_ep_out = None

    def _open_usb_gps(self):
        """Open u-blox via /dev/ttyACM* or pyusb CDC-ACM."""
        ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
        if ports:
            import serial
            ser = serial.Serial(ports[0], baudrate=9600, timeout=1.0)
            self._serial_handle = ser
            self.send_assist_now()
            self.status = f"Connected: {ports[0]}"
            return ("serial", ser)

        import usb.core
        import usb.util
        for vid, pid in UBLOX_IDS:
            dev = usb.core.find(idVendor=vid, idProduct=pid)
            if dev is not None:
                for cfg in dev:
                    for intf in cfg:
                        if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                            try:
                                dev.detach_kernel_driver(intf.bInterfaceNumber)
                            except usb.core.USBError:
                                pass
                try:
                    dev.set_configuration()
                except usb.core.USBError:
                    pass
                cfg = dev.get_active_configuration()
                ep_in = None
                ep_out = None
                for intf in cfg:
                    if intf.bInterfaceClass == 0x0A:
                        for ep in intf:
                            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN:
                                ep_in = ep
                            elif usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT:
                                ep_out = ep
                if ep_in is not None:
                    try:
                        dev.ctrl_transfer(0x21, 0x20, 0, 0, struct.pack("<IBBB", 9600, 0, 0, 8), timeout=500)
                        dev.ctrl_transfer(0x21, 0x22, 1, 0, None, timeout=500)
                    except Exception:
                        pass
                    self._usb_dev = dev
                    self._usb_ep_out = ep_out
                    if ep_out is not None:
                        self.send_assist_now()
                    self.status = f"Connected: usb:{vid:04x}:{pid:04x}"
                    return ("usb", (dev, ep_in))
        return None

    def run_loop(self):
        """Blocking NMEA reader loop until self.running becomes False."""
        self.running = True
        buf = bytearray()
        while self.running:
            conn = None
            try:
                conn = self._open_usb_gps()
                if not conn:
                    self.status = "Waiting for u-blox USB GPS..."
                    self._write_state()
                    time.sleep(1.2)
                    continue
                kind, handle = conn
                while self.running:
                    self._check_daemon_commands()
                    now = time.time()
                    if now - self._last_mon_ts >= 3.0:
                        self._last_mon_ts = now
                        self.poll_mon_hw()
                    if kind == "serial":
                        raw = handle.readline()
                        if raw:
                            self._parse_ubx_bytes(raw)
                            self.parse_nmea(raw.decode("ascii", errors="ignore"))
                    else:
                        import usb.core
                        _, ep_in = handle
                        try:
                            data = ep_in.read(64, timeout=800)
                            self._parse_ubx_bytes(data)
                            buf.extend(data)
                            while b"\n" in buf:
                                idx = buf.index(b"\n")
                                line = bytes(buf[:idx]).decode("ascii", errors="ignore")
                                del buf[: idx + 1]
                                self.parse_nmea(line)
                        except usb.core.USBTimeoutError:
                            self._write_state()
            except Exception as exc:
                self.status = f"GPS Error: {exc}"
                self._write_state()
                time.sleep(1.2)
            finally:
                self._close_handles()


def run_daemon():
    """Run headless background GPS track logger."""
    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    reader = GpsReader()

    def _on_sig(_signum, _frame):
        reader.running = False

    signal.signal(signal.SIGTERM, _on_sig)
    signal.signal(signal.SIGINT, _on_sig)
    try:
        reader.run_loop()
    finally:
        reader._close_handles()
        try:
            os.remove(PID_FILE)
        except OSError:
            pass


class BrickGPSApp:
    """Split-pane Pygame UI for u-blox USB GPS, background logger, and Almanac."""

    def __init__(self):
        import pygame

        self.pygame = pygame
        pygame.init()
        pygame.joystick.init()
        self.joysticks = [
            pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())
        ]
        for js in self.joysticks:
            js.init()

        info = pygame.display.Info()
        w = info.current_w if info.current_w > 0 else 1024
        h = info.current_h if info.current_h > 0 else 768
        if SELFTEST:
            w, h = 1024, 768
        self.screen = pygame.display.set_mode((w, h))
        pygame.display.set_caption("BrickGPS")

        self.font_lg = pygame.font.SysFont("dejavusansmono", 28, bold=True)
        self.font_md = pygame.font.SysFont("dejavusansmono", 22)
        self.font_sm = pygame.font.SysFont("dejavusansmono", 18)

        self.running = True
        self.tab_idx = 0
        self.focus = "sidebar"
        self.selected_idx = 0
        self.info_msg = "Ready."
        self.map_zoom = 15
        self.map_tile = None
        self.map_marker = (128, 128)
        self._last_tile_key = None
        self._reader_thread = None
        self.reader = GpsReader(on_fix_coords=self._update_map_tile)
        self._axis_dir = (0, 0)
        self._axis_repeat_at = 0.0
        self._menu_since = None
        self.daemon_active = False if SELFTEST else is_daemon_running()
        if not self.daemon_active and not SELFTEST:
            self._start_local_reader()

    def _start_local_reader(self):
        """Start foreground GPS reader thread when daemon is OFF."""
        if self._reader_thread and self._reader_thread.is_alive():
            return
        self._reader_thread = threading.Thread(target=self.reader.run_loop, daemon=True)
        self._reader_thread.start()

    def _stop_local_reader(self):
        """Stop foreground GPS reader thread and wait for USB release."""
        self.reader.running = False
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.5)
        self.reader._close_handles()

    def toggle_daemon(self):
        """Toggle background GPS logging daemon ON / OFF."""
        if is_daemon_running():
            stop_daemon()
            self.daemon_active = False
            self.info_msg = "Background daemon stopped."
            self._start_local_reader()
        else:
            self._stop_local_reader()
            self.daemon_active = start_daemon()
            if self.daemon_active:
                self.info_msg = "Background daemon started (logs after exit)."
            else:
                self.info_msg = "Failed to start daemon!"
                self._start_local_reader()

    def _trigger_assist(self, include_alp=True, force_download=False):
        """Trigger AssistNow/Almanac download or upload (works with or without daemon)."""
        if force_download:
            self.info_msg = "Downloading 14-day Almanac (.alp)..."
            alp = get_alp_data(force_download=True)
            if alp:
                self.info_msg = f"Almanac downloaded: {len(alp) // 1024} KB"
            else:
                self.info_msg = "Almanac download failed (check Wi-Fi)."
            return
        if self.daemon_active:
            try:
                with open(CMD_ASSIST_FILE, "w", encoding="utf-8") as f:
                    f.write("alp" if include_alp else "utc")
                self.info_msg = "Sent AssistNow request to background daemon."
            except Exception as exc:
                self.info_msg = f"Daemon IPC error: {exc}"
        else:
            self.reader.send_assist_now(include_alp=include_alp)
            self.info_msg = self.reader.assist_status

    def _sync_from_daemon_state(self):
        """Read live GPS state from last_fix.json when daemon owns USB."""
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                st = json.load(f)
            self.reader.status = st.get("status", self.reader.status)
            self.reader.assist_status = st.get("assist_status", self.reader.assist_status)
            self.reader.fix = st.get("fix", "NO FIX")
            self.reader.lat = st.get("lat", "--")
            self.reader.lon = st.get("lon", "--")
            self.reader.alt = st.get("alt", "--")
            self.reader.sats = st.get("sats", "0")
            self.reader.speed = st.get("speed", "0.0 km/h")
            self.reader.utc = st.get("utc", "--:--:--")
            self.reader.log_count = st.get("log_count", 0)
            self.reader.rf_diag = st.get("rf_diag", self.reader.rf_diag)
            self.reader.rf_jam = st.get("rf_jam", 0)
            self.reader.sats_snr = st.get("sats_snr", {})
            self.reader.nmea_lines = st.get("nmea", [])
            la, lo = st.get("lat_f"), st.get("lon_f")
            if la is not None and lo is not None:
                self.reader.lat_f, self.reader.lon_f = la, lo
                self._update_map_tile(la, lo)
        except Exception:
            pass

    def _update_map_tile(self, lat, lon):
        """Fetch and cache the OSM 256x256 tile for (lat, lon) and compute marker pixel."""
        zoom = self.map_zoom
        n = 2 ** zoom
        xf = (lon + 180.0) / 360.0 * n
        lat_rad = math.radians(lat)
        yf = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
        xt, yt = int(xf), int(yf)
        self.map_marker = (int((xf - xt) * 256), int((yf - yt) * 256))
        key = (zoom, xt, yt)
        if key == self._last_tile_key:
            return
        self._last_tile_key = key
        tile_path = os.path.join(TILES_DIR, f"{zoom}_{xt}_{yt}.png")
        try:
            if not os.path.exists(tile_path):
                url = f"https://tile.openstreetmap.org/{zoom}/{xt}/{yt}.png"
                req = urllib.request.Request(url, headers={"User-Agent": "BrickGPS/1.0"})
                with urllib.request.urlopen(req, timeout=5) as r, open(tile_path, "wb") as f:
                    f.write(r.read())
            self.map_tile = self.pygame.image.load(tile_path)
        except Exception:
            pass

    def handle_nav(self, dx, dy):
        """D-pad: Left/Right pick a tile on top, Down/A opens it;
        in content Up/Down move, B (or Up past the top) goes back
        to the tiles. B never exits."""
        if self.focus == "sidebar":
            if dx != 0:
                self.tab_idx = (self.tab_idx + dx) % len(TABS)
                self.selected_idx = 0
            if dy > 0:
                self.focus = "content"
                self.selected_idx = 0
        else:
            if dy < 0 and self.selected_idx == 0:
                self.focus = "sidebar"
            elif dy != 0:
                self.selected_idx = max(0, self.selected_idx + dy)

    def handle_action(self):
        """Handle A / Enter press in sidebar or active tab."""
        if self.focus == "sidebar":
            self.focus = "content"
            self.selected_idx = 0
            return

        if self.tab_idx == 0:  # Live GPS
            threading.Thread(target=self._trigger_assist, args=(True, False), daemon=True).start()
        elif self.tab_idx == 1:  # BG Logger
            sel = self.selected_idx % 4
            if sel == 0:
                threading.Thread(target=self.toggle_daemon, daemon=True).start()
            elif sel == 1:
                p = today_csv_path()
                if os.path.exists(p):
                    sz = os.path.getsize(p)
                    with open(p, "r", encoding="utf-8") as f:
                        lines = max(0, sum(1 for _ in f) - 1)
                    self.info_msg = f"Today: {lines} pts ({sz // 1024} KB)"
                else:
                    self.info_msg = "No track file created today yet."
            elif sel == 2:
                _, msg = export_today_gpx()
                self.info_msg = msg
            else:
                p = today_csv_path()
                if os.path.exists(p):
                    os.remove(p)
                    self.reader.log_count = 0
                    self.info_msg = "Cleared today's CSV track."
                else:
                    self.info_msg = "Nothing to clear."
        elif self.tab_idx == 2:  # Almanac & AssistNow
            sel = self.selected_idx % 3
            if sel == 0:
                threading.Thread(target=self._trigger_assist, args=(True, True), daemon=True).start()
            elif sel == 1:
                threading.Thread(target=self._trigger_assist, args=(True, False), daemon=True).start()
            else:
                threading.Thread(target=self._trigger_assist, args=(False, False), daemon=True).start()

    def _poll_pad(self):
        """D-pad from joystick axes 0/1 (ABS_X/ABS_Y on the Brick;
        the hat never fires there), with auto-repeat, plus the
        SELECT+START exit combo and MENU-held-2s emergency exit.
        Raw button indices: B=4 A=5 X=6 Y=7 Menu=12 Start=13
        Select=14 (PRZYCISKI-BRICK.md)."""
        now = time.monotonic()
        for js in self.joysticks:
            if js.get_numbuttons() > 14 and js.get_button(14) \
                    and js.get_button(13):
                self.running = False
            if js.get_numbuttons() > 12 and js.get_button(12):
                if self._menu_since is None:
                    self._menu_since = now
                elif now - self._menu_since >= 2.0:
                    self.running = False
            else:
                self._menu_since = None
            if js.get_numaxes() >= 2:
                ax, ay = js.get_axis(0), js.get_axis(1)
                direction = (1 if ax > 0.5 else -1 if ax < -0.5 else 0,
                             1 if ay > 0.5 else -1 if ay < -0.5 else 0)
                if direction != self._axis_dir:
                    self._axis_dir = direction
                    if direction != (0, 0):
                        self.handle_nav(direction[0], direction[1])
                        self._axis_repeat_at = now + 0.35
                elif direction != (0, 0) and now >= self._axis_repeat_at:
                    self.handle_nav(direction[0], direction[1])
                    self._axis_repeat_at = now + 0.09

    def handle_events(self):
        """Handle Trimui Brick buttons and keyboard."""
        pygame = self.pygame
        self._poll_pad()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_q):
                    self.running = False
                elif event.key == pygame.K_LEFT:
                    self.handle_nav(-1, 0)
                elif event.key == pygame.K_RIGHT:
                    self.handle_nav(1, 0)
                elif event.key == pygame.K_UP:
                    self.handle_nav(0, -1)
                elif event.key == pygame.K_DOWN:
                    self.handle_nav(0, 1)
                elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                    self.handle_action()
            elif event.type == pygame.JOYHATMOTION:
                pass  # phantom hat on the Brick; D-pad is axes, see _poll_pad
            elif event.type == pygame.JOYBUTTONDOWN:
                if event.button == 5:  # A
                    self.handle_action()
                elif event.button == 4:  # B
                    if self.focus == "content":
                        self.focus = "sidebar"
                elif event.button == 6 and self.tab_idx == 0:  # X -> Zoom In
                    self.map_zoom = min(19, self.map_zoom + 1)
                    if self.reader.lat_f is not None:
                        self._update_map_tile(self.reader.lat_f, self.reader.lon_f)
                elif event.button == 7 and self.tab_idx == 0:  # Y -> Zoom Out
                    self.map_zoom = max(6, self.map_zoom - 1)
                    if self.reader.lat_f is not None:
                        self._update_map_tile(self.reader.lat_f, self.reader.lon_f)
                elif event.button == 12:  # Menu short: back to tiles
                    self.focus = "sidebar"  # (held 2 s exits, _poll_pad)

    def _draw_menu_list(self, items, cx, y, cw, active_idx=None):
        """Draw selectable menu items inside content card."""
        pygame = self.pygame
        sel = self.selected_idx % len(items)
        for idx, label in enumerate(items):
            is_sel = idx == sel and self.focus == "content"
            if is_sel:
                pygame.draw.rect(self.screen, PANEL_SEL, (cx - 6, y - 4, cw - 24, 30), border_radius=6)
                col = TEXT_COLOR
            else:
                col = GREEN_COLOR if idx == active_idx else (ACCENT_COLOR if idx == sel else TEXT_COLOR)
            self.screen.blit(self.font_sm.render(label, True, col), (cx, y + 2))
            y += 34
        return y

    def draw(self):
        """Render split-pane GPS dashboard."""
        pygame = self.pygame
        w, h = self.screen.get_size()
        self.screen.fill(BG_COLOR)

        # Header
        pygame.draw.rect(self.screen, PANEL_COLOR, (14, 10, w - 28, 48), border_radius=10)
        pygame.draw.rect(self.screen, CARD_BORDER, (14, 10, w - 28, 48), 1, border_radius=10)
        self.screen.blit(self.font_md.render("BrickGPS  |  u-blox USB", True, ACCENT_COLOR), (28, 22))

        fix_col = GREEN_COLOR if "FIX" in self.reader.fix and self.reader.fix != "NO FIX" else WARN_COLOR
        badge = self.font_sm.render(self.reader.fix, True, BG_COLOR)
        bw = badge.get_width() + 18
        pygame.draw.rect(self.screen, fix_col, (w - bw - 26, 20, bw, 28), border_radius=14)
        self.screen.blit(badge, (w - bw - 17, 24))

        bg_txt = "BG LOG: ON" if self.daemon_active else "BG LOG: OFF"
        bg_col = GREEN_COLOR if self.daemon_active else MUTED_COLOR
        bg_surf = self.font_sm.render(bg_txt, True, BG_COLOR)
        bg_w = bg_surf.get_width() + 18
        pygame.draw.rect(self.screen, bg_col, (w - bw - bg_w - 38, 20, bg_w, 28), border_radius=14)
        self.screen.blit(bg_surf, (w - bw - bg_w - 29, 24))

        # Tab tiles on top (common Brick tile menu, draw_tiles style)
        cols, left, top, gap, tile_h = len(TABS), 32, 68, 16, 72
        tile_w = (w - left * 2 - gap * (cols - 1)) // cols
        for idx, tname in enumerate(TABS):
            x = left + idx * (tile_w + gap)
            sel = idx == self.tab_idx
            focused = sel and self.focus == "sidebar"
            pygame.draw.rect(self.screen, PANEL_SEL if sel else PANEL_COLOR,
                             (x, top, tile_w, tile_h), border_radius=12)
            if not sel or focused:
                pygame.draw.rect(self.screen,
                                 ACCENT_COLOR if focused else CARD_BORDER,
                                 (x, top, tile_w, tile_h),
                                 2 if focused else 1, border_radius=12)
            self.screen.blit(self.font_md.render(tname, True, TEXT_COLOR),
                             (x + 16, top + 10))
            desc_col = (210, 225, 245) if sel else MUTED_COLOR
            self.screen.blit(self.font_sm.render(TAB_DESCS[idx], True,
                                                 desc_col),
                             (x + 16, top + 42))

        # Content card below the tiles, full width
        cx = 48
        cw = w - 96
        ct_border = ACCENT_COLOR if self.focus == "content" else CARD_BORDER
        pygame.draw.rect(self.screen, PANEL_COLOR, (32, 156, w - 64, h - 220), border_radius=10)
        pygame.draw.rect(self.screen, ct_border, (32, 156, w - 64, h - 220), 2 if self.focus == "content" else 1, border_radius=10)

        y = 176
        if self.tab_idx == 0:  # Live GPS
            rows = [
                f"Lat:  {self.reader.lat}",
                f"Lon:  {self.reader.lon}",
                f"Alt:  {self.reader.alt}  |  Sats: {self.reader.sats}",
                f"Spd:  {self.reader.speed}  |  {self.reader.utc}",
                f"Log:  {self.reader.log_count} pts",
            ]
            for r in rows:
                self.screen.blit(self.font_md.render(r, True, TEXT_COLOR), (cx, y))
                y += 34
            y += 6
            self.screen.blit(
                self.font_sm.render(
                    self.reader.assist_status,
                    True,
                    GREEN_COLOR if "OK" in self.reader.assist_status else WARN_COLOR,
                ),
                (cx, y),
            )
            y += 26
            jam_col = ERR_COLOR if self.reader.rf_jam > 120 else (WARN_COLOR if self.reader.rf_jam > 40 else GREEN_COLOR)
            self.screen.blit(self.font_sm.render(self.reader.rf_diag, True, jam_col), (cx, y))
            y += 26
            snr_items = sorted(self.reader.sats_snr.items(), key=lambda kv: kv[1], reverse=True)
            snr_txt = " ".join(f"{k}:{v}" for k, v in snr_items[:6]) if snr_items else "none"
            self.screen.blit(self.font_sm.render(f"In View ({len(snr_items)}): {snr_txt}", True, TEXT_COLOR), (cx, y))
            mx, my = w - 304, 176
            pygame.draw.rect(self.screen, BG_COLOR, (mx, my, 256, 256), border_radius=6)
            if self.map_tile is not None:
                self.screen.blit(self.map_tile, (mx, my))
                px, py = self.map_marker
                pygame.draw.circle(self.screen, (235, 64, 52), (mx + px, my + py), 7)
                pygame.draw.circle(self.screen, (255, 255, 255), (mx + px, my + py), 7, 2)
            else:
                self.screen.blit(self.font_sm.render("Waiting for fix...", True, MUTED_COLOR), (mx + 28, my + 118))
            pygame.draw.rect(self.screen, CARD_BORDER, (mx, my, 256, 256), 1, border_radius=6)
            self.screen.blit(self.font_sm.render(f"OSM z={self.map_zoom} ([X/Y] Zoom)", True, MUTED_COLOR), (mx, my + 264))
        elif self.tab_idx == 1:  # BG Logger
            pid = get_daemon_pid()
            st_lbl = f"RUNNING (PID {pid})" if pid else "STOPPED"
            self.screen.blit(self.font_md.render(f"Background Logger: {st_lbl}", True, GREEN_COLOR if pid else WARN_COLOR), (cx, y))
            y += 38
            items = [
                "Stop Background Daemon" if pid else "Start Background Daemon",
                "Check Today's Track Stats",
                "Export Today's Track to GPX",
                "Clear Today's Track CSV",
            ]
            y = self._draw_menu_list(items, cx, y, cw)
            y += 12
            self.screen.blit(self.font_sm.render(f"Info: {self.info_msg}", True, MUTED_COLOR), (cx, y))
        elif self.tab_idx == 2:  # Almanac & AssistNow
            self.screen.blit(self.font_md.render("u-blox Almanac & AssistNow", True, ACCENT_COLOR), (cx, y))
            y += 34
            if os.path.exists(ALP_FILE):
                sz = os.path.getsize(ALP_FILE) // 1024
                age_h = int((time.time() - os.path.getmtime(ALP_FILE)) // 3600)
                alp_lbl = f"Cached: current_14d.alp ({sz} KB, {age_h}h old)"
            else:
                alp_lbl = "Cached: None (download via Wi-Fi)"
            self.screen.blit(self.font_sm.render(alp_lbl, True, TEXT_COLOR), (cx, y))
            y += 32
            items = [
                "[Wi-Fi] Download Fresh 14-day Almanac (.alp)",
                "Upload Almanac + UTC Time to u-blox",
                "Send UTC Time Only (UBX-AID-INI)",
            ]
            y = self._draw_menu_list(items, cx, y, cw)
            y += 12
            self.screen.blit(self.font_sm.render(f"Status: {self.info_msg}", True, WARN_COLOR), (cx, y))
        elif self.tab_idx == 3:  # NMEA Logs
            self.screen.blit(self.font_md.render("Raw NMEA Stream & USB Status", True, ACCENT_COLOR), (cx, y))
            y += 34
            for ln in self.reader.nmea_lines[-11:]:
                self.screen.blit(self.font_sm.render(ln[:64], True, MUTED_COLOR), (cx, y))
                y += 23

        # Footer (measured: shrink/truncate so nothing is cut off)
        pygame.draw.rect(self.screen, PANEL_COLOR, (0, h - 54, w, 54))
        hint = (
            "[D-Pad] Tab  [A/Down] Open  [SELECT+START] Exit"
            if self.focus == "sidebar"
            else ("[A] AssistNow  [X/Y] Zoom  [B] Back  [SELECT+START] Exit"
                  if self.tab_idx == 0
                  else "[A] Run  [B] Back  [SELECT+START] Exit")
        )
        text = f"{self.reader.status}  |  {hint}"
        while text and self.font_sm.size(text)[0] > w - 40:
            text = text[:-1]
        self.screen.blit(self.font_sm.render(text, True, TEXT_COLOR),
                         (20, h - 38))
        pygame.display.flip()

    def run(self):
        """Main loop."""
        clock = self.pygame.time.Clock()
        sync_ticks = 0
        while self.running:
            self.handle_events()
            if self.daemon_active:
                sync_ticks += 1
                if sync_ticks >= 10:
                    sync_ticks = 0
                    self.daemon_active = is_daemon_running()
                    self._sync_from_daemon_state()
            self.draw()
            clock.tick(20)
        if not self.daemon_active:
            self._stop_local_reader()
        self.pygame.quit()


if __name__ == "__main__":
    if "--daemon" in sys.argv:
        run_daemon()
    else:
        BrickGPSApp().run()
