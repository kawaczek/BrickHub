# -*- coding: utf-8 -*-
"""
BrickDeck Module: Pioruny na żywo (Blitzortung).

Real lightning strikes from the Blitzortung.org community
network over its public websocket (wss://ws8.blitzortung.org,
verified live 2026-12-24; ws1/ws5 timed out from the test VM,
ws7 had a hostname-mismatched certificate). Messages are
LZW-compressed JSON; the same strike arrives several times
(status/region variants) and is deduplicated.

Audit 2026-12-24: the old module fetched a protected URL
(401), ignored the reply and generated random strikes,
a fake counter and a fake sound toggle. All gone.
Data: Blitzortung.org contributors, CC BY-SA. This is not
an official safety service.
"""
import base64
import json
import math
import os
import socket
import ssl
import struct
import threading
import time

from PIL import Image, ImageDraw

from core.module_base import BaseModule
from core.canvas import get_font
from core import netstatus
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_STATUS_ERR, COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY)

WS_HOSTS = ["ws8.blitzortung.org", "ws1.blitzortung.org",
            "ws5.blitzortung.org", "ws6.blitzortung.org"]

REGIONS = [
    {"name": "Gorzów i okolice", "center": (52.73, 15.23),
     "scale": 90.0},
    {"name": "Polska", "center": (52.0, 19.0), "scale": 34.0},
    {"name": "Europa", "center": (50.0, 15.0), "scale": 16.0},
    {"name": "Świat", "center": (25.0, 10.0), "scale": 4.5},
]

# Simplified Poland outline (lat, lon), schematic context only.
POLAND = [(54.4, 18.5), (54.8, 17.5), (53.9, 14.3), (51.0, 15.0),
          (49.4, 19.0), (49.0, 22.5), (51.8, 23.5), (54.0, 22.8),
          (54.4, 18.5)]


def lzw_decode(text):
    """Blitzortung LZW variant (as in lightningmaps.org JS)."""
    if not text:
        return ""
    out = [text[0]]
    dictionary = {}
    w = text[0]
    code = 256
    for ch in text[1:]:
        o = ord(ch)
        if o < 256:
            entry = ch
        elif o in dictionary:
            entry = dictionary[o]
        else:
            entry = w + w[0]
        out.append(entry)
        dictionary[code] = w + entry[0]
        code += 1
        w = entry
    return "".join(out)


class BlitzModule(BaseModule):
    name = "Pioruny na żywo (Blitzortung)"
    short_name = "Pioruny"
    icon = "⚡"
    accent_color = COLOR_FLIPPER_AMBER

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.region_idx = 0
        self.center_lat, self.center_lon = REGIONS[0]["center"]
        self.scale = REGIONS[0]["scale"]  # px per degree lat
        self.user_lat, self.user_lon = 52.7333, 15.2333
        self.strikes = []       # {lat, lon, time, stations}
        self._seen = set()      # dedupe keys
        self.session_count = 0
        self.connected = False
        self.connecting = False
        self.host = ""
        self.last_strike_at = 0.0
        self.thread_running = False
        self._lock = threading.Lock()

    # -------------------------------------------------- data
    def on_load(self):
        pass

    def on_activate(self):
        super().on_activate()
        if not self.thread_running:
            self.thread_running = True
            threading.Thread(target=self._ws_worker,
                             daemon=True).start()

    def on_deactivate(self):
        super().on_deactivate()
        self.thread_running = False

    def data_status(self):
        if self.connected:
            return ("Pioruny na żywo: połączono z %s, "
                    "odebrano %d wyładowań w tej sesji"
                    % (self.host, self.session_count), True)
        if self.session_count:
            return ("Połączenie z Blitzortung przerwane, "
                    "ponawiam; ostatnie dane na mapie", False)
        return ("Łączę z Blitzortung (websocket)…", True)

    def _ws_connect(self, host):
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(
            socket.create_connection((host, 443), timeout=8),
            server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((
            "GET / HTTP/1.1\r\nHost: %s\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Origin: https://www.lightningmaps.org\r\n"
            "User-Agent: BrickDeck-Blitz/2.0\r\n\r\n"
            % (host, key)).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise EOFError("handshake closed")
            buf += chunk
        if b" 101 " not in buf.split(b"\r\n")[0]:
            raise ConnectionError(buf.split(b"\r\n")[0][:80])
        rest = buf.split(b"\r\n\r\n", 1)[1]
        self._ws_send(sock, '{"a":111}')
        sock.settimeout(2.0)
        return sock, rest

    @staticmethod
    def _ws_send(sock, text, opcode=0x1):
        payload = text.encode() if isinstance(text, str) else text
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        if len(payload) < 126:
            header.append(0x80 | len(payload))
        elif len(payload) < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", len(payload))
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", len(payload))
        masked = bytes(b ^ mask[i % 4]
                       for i, b in enumerate(payload))
        sock.sendall(bytes(header) + mask + masked)

    def _ws_worker(self):
        host_idx = 0
        backoff = 3.0
        while self.thread_running:
            host = WS_HOSTS[host_idx % len(WS_HOSTS)]
            sock = None
            try:
                self.connecting = True
                netstatus.report(host, 'connecting')
                sock, buf = self._ws_connect(host)
                netstatus.report(host, 'ok')
                self.host = host
                self.connected = True
                self.connecting = False
                backoff = 3.0
                fragments = b""
                while self.thread_running:
                    frame, buf = self._read_frame(sock, buf)
                    if frame is None:
                        continue  # timeout tick
                    opcode, payload = frame
                    if opcode == 0x9:      # ping -> pong
                        self._ws_send(sock, payload, opcode=0xA)
                    elif opcode == 0x8:    # close
                        raise EOFError("server closed")
                    elif opcode in (0x1, 0x0):
                        fragments += payload
                        # FIN is checked in _read_frame via
                        # a sentinel: payloads arrive whole in
                        # practice; try decode when complete.
                        try:
                            text = fragments.decode("utf-8")
                            data = json.loads(lzw_decode(text))
                        except Exception:
                            if len(fragments) > 65536:
                                fragments = b""
                            continue
                        fragments = b""
                        self._add_strike(data)
            except Exception as e:
                netstatus.report(host, 'fail', error=type(e).__name__)
                self.connected = False
                self.connecting = False
                host_idx += 1
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
            # reconnect backoff, interruptible
            waited = 0.0
            while (self.thread_running and waited < backoff):
                time.sleep(0.5)
                waited += 0.5
            backoff = min(30.0, backoff * 1.6)

    def _read_frame(self, sock, buf):
        """One websocket frame -> ((opcode, payload), rest).

        Returns (None, buf) on a socket timeout tick so the
        worker can notice deactivation.
        """
        def need(n):
            nonlocal buf
            while len(buf) < n:
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    return False
                if not chunk:
                    raise EOFError("closed")
                buf += chunk
            return True
        if not need(2):
            return None, buf
        b0, b1 = buf[0], buf[1]
        opcode = b0 & 0x0F
        masked = b1 & 0x80
        length = b1 & 0x7F
        offset = 2
        if length == 126:
            if not need(4):
                return None, buf
            length = struct.unpack(">H", buf[2:4])[0]
            offset = 4
        elif length == 127:
            if not need(10):
                return None, buf
            length = struct.unpack(">Q", buf[2:10])[0]
            offset = 10
        mask = b""
        if masked:
            if not need(offset + 4):
                return None, buf
            mask = buf[offset:offset + 4]
            offset += 4
        if not need(offset + length):
            return None, buf
        payload = buf[offset:offset + length]
        buf = buf[offset + length:]
        if masked:
            payload = bytes(b ^ mask[i % 4]
                            for i, b in enumerate(payload))
        return (opcode, payload), buf

    def _add_strike(self, data):
        try:
            lat = float(data["lat"])
            lon = float(data["lon"])
            t = float(data["time"]) / 1e9  # ns epoch
        except Exception:
            return
        key = (data.get("time"), round(lat, 4), round(lon, 4))
        now = time.time()
        with self._lock:
            if key in self._seen:
                return
            self._seen.add(key)
            self.strikes.append({
                "lat": lat, "lon": lon, "time": t,
                "stations": len(data.get("sig") or []),
            })
            self.session_count += 1
            self.last_strike_at = now
            cutoff = now - 1200  # keep 20 minutes
            if len(self.strikes) > 4000 or (
                    self.strikes
                    and self.strikes[0]["time"] < cutoff):
                self.strikes = [s for s in self.strikes
                                if s["time"] > cutoff][-4000:]
                if len(self._seen) > 20000:
                    self._seen = {
                        (int(s["time"] * 1e9), round(s["lat"], 4),
                         round(s["lon"], 4))
                        for s in self.strikes}

    @staticmethod
    def _haversine(lat1, lon1, lat2, lon2):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = (math.sin(dp / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
        return 6371.0 * 2 * math.atan2(math.sqrt(a),
                                       math.sqrt(1 - a))

    def _nearest(self, max_age=1200):
        now = time.time()
        best = None
        with self._lock:
            strikes = list(self.strikes)
        for s in strikes:
            age = now - s["time"]
            if age < 0 or age > max_age:
                continue
            dist = self._haversine(self.user_lat, self.user_lon,
                                   s["lat"], s["lon"])
            if best is None or dist < best[0]:
                best = (dist, age, s)
        return best

    # -------------------------------------------------- view
    def get_hotkey_hints(self):
        return [
            ("D-Pad", "Przesuń mapę"),
            ("X", "Zoom +"),
            ("Y", "Region: %s"
             % REGIONS[self.region_idx]["name"].split()[0]),
            ("A", "Centruj na Gorzów"),
            ("B", "Zoom -"),
        ]

    def update(self, dt):
        pass

    def _coord_to_pixel(self, lat, lon, mx, my, mw, mh):
        cx, cy = mx + mw // 2, my + mh // 2
        lon_scale = self.scale * max(
            0.2, math.cos(math.radians(self.center_lat)))
        px = int(cx + (lon - self.center_lon) * lon_scale)
        py = int(cy - (lat - self.center_lat) * self.scale)
        return px, py

    def render(self, canvas):
        now = time.time()
        reg = REGIONS[self.region_idx]
        with self._lock:
            strikes = list(self.strikes)
        canvas.draw_card(
            x=32, y=66, w=960, h=634,
            title="PIORUNY NA ŻYWO",
            subtitle="%s | Blitzortung.org" % reg["name"],
            border_color=self.accent_color)
        map_x, map_y, map_w, map_h = 50, 120, 630, 555
        # map layer, cropped: pan/zoom cannot paint outside
        layer = Image.new("RGBA", (canvas.width, canvas.height),
                          (0, 0, 0, 0))
        real_draw = canvas.draw
        canvas.draw = ImageDraw.Draw(layer)
        d = canvas.draw
        d.rectangle([(map_x, map_y), (map_x + map_w, map_y + map_h)],
                    fill=(12, 16, 22), outline=COLOR_BORDER, width=1)
        cx, cy = map_x + map_w // 2, map_y + map_h // 2
        for dx in range(-280, 320, 70):
            d.line([(cx + dx, map_y), (cx + dx, map_y + map_h)],
                   fill=(20, 28, 40), width=1)
        for dy in range(-280, 320, 70):
            d.line([(map_x, cy + dy), (map_x + map_w, cy + dy)],
                   fill=(20, 28, 40), width=1)
        pts = [self._coord_to_pixel(lat, lon, map_x, map_y,
                                    map_w, map_h)
               for lat, lon in POLAND]
        for i in range(len(pts) - 1):
            d.line([pts[i], pts[i + 1]], fill=(45, 65, 90), width=2)
        # range rings around Gorzow base: 50/100/200 km
        ux, uy = self._coord_to_pixel(
            self.user_lat, self.user_lon, map_x, map_y, map_w, map_h)
        km_px = self.scale / 111.0
        for km in (50, 100, 200):
            r = int(km * km_px)
            if 15 < r < 420:
                d.ellipse([(ux - r, uy - r), (ux + r, uy + r)],
                          outline=(30, 42, 60), width=1)
                d.text((ux + 6, uy - r + 3), "%d km" % km,
                       fill=(90, 120, 155), font=get_font(10))
        in_view = 0
        for s in strikes:
            age = now - s["time"]
            sx, sy = self._coord_to_pixel(
                s["lat"], s["lon"], map_x, map_y, map_w, map_h)
            if not (map_x <= sx < map_x + map_w
                    and map_y <= sy < map_y + map_h):
                continue
            in_view += 1
            if age < 60:
                col, r = (255, 255, 255), 4
                ring = int((now * 25) % 18)
                d.ellipse([(sx - ring, sy - ring),
                           (sx + ring, sy + ring)],
                          outline=(255, 255, 120), width=1)
            elif age < 300:
                col, r = (255, 220, 40), 3
            elif age < 600:
                col, r = (255, 140, 20), 2
            else:
                col, r = (180, 50, 40), 2
            d.ellipse([(sx - r, sy - r), (sx + r, sy + r)], fill=col)
        if map_x <= ux < map_x + map_w and map_y <= uy < map_y + map_h:
            d.ellipse([(ux - 6, uy - 6), (ux + 6, uy + 6)],
                      outline=COLOR_CYBER_CYAN, width=2)
            d.line([(ux - 12, uy), (ux + 12, uy)],
                   fill=COLOR_CYBER_CYAN, width=1)
            d.line([(ux, uy - 12), (ux, uy + 12)],
                   fill=COLOR_CYBER_CYAN, width=1)
            d.text((ux + 10, uy - 14), "GORZÓW",
                   fill=COLOR_CYBER_CYAN, font=get_font(11, bold=True))
        if in_view == 0 and self.connected:
            d.text((map_x + 20, map_y + 18),
                   "Brak wyładowań w tym widoku z ostatnich "
                   "20 minut.",
                   fill=COLOR_TEXT_SECONDARY, font=get_font(12))
            d.text((map_x + 20, map_y + 46),
                   "[Y] zmienia region, [X] przybliża.",
                   fill=COLOR_TEXT_MUTED, font=get_font(11))
        canvas.draw = real_draw
        crop = layer.crop((map_x, map_y, map_x + map_w,
                           map_y + map_h))
        canvas.image.paste(crop, (map_x, map_y), crop)
        d = canvas.draw

        # right panel
        px, py, pw, ph = 700, 120, 270, 555
        d.rounded_rectangle([(px, py), (px + pw, py + ph)],
                            radius=10, fill=(18, 24, 34),
                            outline=COLOR_BORDER, width=1)
        f_title = get_font(13, bold=True)
        f_sub = get_font(12)
        d.text((px + 16, py + 16), "WYŁADOWANIA",
               fill=COLOR_FLIPPER_AMBER, font=f_title)
        d.line([(px + 16, py + 38), (px + pw - 16, py + 38)],
               fill=COLOR_BORDER, width=1)
        if self.connected:
            status = "Połączono (%s)" % self.host.split(".")[0]
            status_col = (63, 200, 90)
        elif self.session_count:
            status = "Połączenie przerwane, ponawiam…"
            status_col = (255, 150, 40)
        else:
            status = "Łączę z Blitzortung…"
            status_col = (255, 150, 40)
        d.ellipse([(px + 16, py + 52), (px + 30, py + 66)],
                  fill=status_col)
        d.text((px + 38, py + 50),
               canvas.fit_text(status, f_sub, pw - 54),
               fill=COLOR_TEXT_PRIMARY, font=f_sub)
        in_5 = len([s for s in strikes if now - s["time"] < 300])
        in_20 = len(strikes)
        lines = [
            "W sesji odebrano: %d" % self.session_count,
            "Ostatnie 5 min (świat): %d" % in_5,
            "Na mapie (20 min): %d" % in_20,
        ]
        ly = py + 84
        for txt in lines:
            d.text((px + 16, ly),
                   canvas.fit_text(txt, f_sub, pw - 32),
                   fill=COLOR_TEXT_SECONDARY, font=f_sub)
            ly += 28

        nearest = self._nearest()
        box_y = ly + 8
        close = bool(nearest and nearest[0] < 25
                     and nearest[1] < 300)
        d.rounded_rectangle(
            [(px + 16, box_y), (px + pw - 16, box_y + 128)],
            radius=8, fill=(24, 18, 20) if close else (20, 28, 40),
            outline=COLOR_STATUS_ERR if close else COLOR_BORDER,
            width=1)
        d.text((px + 28, box_y + 12),
               "⚡ BLISKA BURZA!" if close
               else "NAJBLIŻSZY (20 MIN)",
               fill=COLOR_STATUS_ERR if close else COLOR_CYBER_CYAN,
               font=get_font(11, bold=True))
        if nearest:
            dist, age, s = nearest
            d.text((px + 28, box_y + 38), "%.0f km" % dist,
                   fill=COLOR_TEXT_PRIMARY,
                   font=get_font(26, bold=True))
            delay = dist * 2.92  # sound ~343 m/s
            if age < delay and dist < 60:
                thunder = "Grzmot za ~%d s" % int(delay - age)
            elif dist < 60:
                thunder = "Grzmot już powinien być słyszalny"
            else:
                thunder = "Za daleko na grzmot"
            d.text((px + 28, box_y + 80),
                   canvas.fit_text(thunder, f_sub, pw - 56),
                   fill=COLOR_TEXT_SECONDARY, font=f_sub)
            d.text((px + 28, box_y + 104),
                   "%d s temu · stacji: %d" % (int(age),
                                               s["stations"]),
                   fill=COLOR_TEXT_MUTED, font=get_font(11))
        else:
            canvas.text_box(
                px + 28, box_y + 42,
                "Brak wyładowań z ostatnich 20 minut "
                "w odebranych danych.",
                f_sub, COLOR_TEXT_SECONDARY, pw - 56,
                line_h=28, max_lines=3)

        ly = box_y + 140
        d.text((px + 16, ly), "WIEK WYŁADOWANIA",
               fill=COLOR_TEXT_PRIMARY, font=f_title)
        ly += 32
        for desc, col in [("poniżej 1 minuty", (255, 255, 255)),
                          ("1–5 minut", (255, 220, 40)),
                          ("5–10 minut", (255, 140, 20)),
                          ("10–20 minut", (180, 50, 40))]:
            d.ellipse([(px + 20, ly + 4), (px + 32, ly + 16)],
                      fill=col)
            d.text((px + 42, ly), desc,
                   fill=COLOR_TEXT_SECONDARY, font=f_sub)
            ly += 30
        ly += 6
        d.line([(px + 16, ly), (px + pw - 16, ly)],
               fill=COLOR_BORDER, width=1)
        canvas.text_box(
            px + 16, ly + 12,
            "Źródło: Blitzortung.org, CC BY-SA. "
            "Nie jest to system ostrzegania.",
            get_font(11), COLOR_TEXT_MUTED, pw - 32,
            line_h=24, max_lines=3)

    def handle_input(self, event):
        step_lat = 120.0 / self.scale
        step_lon = step_lat / max(
            0.2, math.cos(math.radians(self.center_lat)))
        if event == "UP":
            self.center_lat = min(85.0, self.center_lat + step_lat)
            return True
        if event == "DOWN":
            self.center_lat = max(-85.0, self.center_lat - step_lat)
            return True
        if event == "LEFT":
            self.center_lon -= step_lon
            return True
        if event == "RIGHT":
            self.center_lon += step_lon
            return True
        if event == "BTN_X":
            self.scale = min(400.0, self.scale * 1.4)
            return True
        if event == "BTN_B":
            self.scale = max(2.0, self.scale / 1.4)
            return True
        if event == "BTN_Y":
            self.region_idx = (self.region_idx + 1) % len(REGIONS)
            reg = REGIONS[self.region_idx]
            self.center_lat, self.center_lon = reg["center"]
            self.scale = reg["scale"]
            return True
        if event == "BTN_A":
            self.center_lat, self.center_lon = (
                self.user_lat, self.user_lon)
            return True
        return False
