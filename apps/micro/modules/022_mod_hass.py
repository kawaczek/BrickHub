# -*- coding: utf-8 -*-
"""BrickHass: Home Assistant controller (real REST API only).

Audit batch 4 (2026-12-24): the old module shipped eight
invented demo entities (lights, a 3D printer, a thermostat...)
with randomly wobbling fake power readings, and even after a
successful /api/states fetch it never replaced them - the
"live" data was parsed and thrown away. All of that is gone.

Now: without a configured URL + long-lived token the app says
so plainly and explains how to add one. With a token it shows
the real entities from GET /api/states, A really toggles via
POST /api/services/<domain>/toggle, Left/Right really set
brightness / target temperature, and every failure is shown
as a failure. The token is never drawn or logged.

Config (first match wins):
  env HASS_URL / HASS_TOKEN
  hass.json next to the app: {"url": ..., "token": ...}
  transit_config.json: hass_url / hass_token
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request

from core.module_base import BaseModule
from core.theme import (
    COLOR_BORDER, COLOR_CYBER_CYAN, COLOR_FLIPPER_AMBER,
    COLOR_PHOSPHOR_GREEN, COLOR_STATUS_ERR, COLOR_STATUS_OK,
    COLOR_STATUS_WARN, COLOR_TEXT_MUTED, COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY)
from core.canvas import get_font

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# domains worth a card, controllable first
DOMAINS = ("light", "switch", "fan", "input_boolean", "cover",
           "climate", "binary_sensor", "sensor")
TOGGLABLE = ("light", "switch", "fan", "input_boolean", "cover")
DOMAIN_PL = {"light": "Światło", "switch": "Przełącznik",
             "fan": "Wentylator", "input_boolean": "Przełącznik",
             "cover": "Roleta/brama", "climate": "Termostat",
             "binary_sensor": "Czujnik", "sensor": "Pomiar"}
STATE_PL = {"on": "WŁĄCZONE", "off": "WYŁĄCZONE", "open": "OTWARTE",
            "closed": "ZAMKNIĘTE", "opening": "OTWIERA SIĘ",
            "closing": "ZAMYKA SIĘ", "heat": "GRZEJE",
            "cool": "CHŁODZI", "auto": "AUTO", "unavailable":
            "NIEDOSTĘPNE", "unknown": "NIEZNANY"}


def load_config():
    """(url, token, source_label). Token may be empty."""
    url = os.environ.get("HASS_URL", "")
    token = os.environ.get("HASS_TOKEN", "")
    if url or token:
        return url.rstrip("/"), token, "zmienne HASS_URL/HASS_TOKEN"
    for fname, ukey, tkey in (("hass.json", "url", "token"),
                              ("transit_config.json",
                               "hass_url", "hass_token")):
        path = os.path.join(APP_DIR, fname)
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            continue
        url = str(cfg.get(ukey) or "")
        token = str(cfg.get(tkey) or "")
        if url or token:
            return url.rstrip("/"), token, fname
    return "", "", ""


def parse_entities(states):
    """Real /api/states payload -> card dicts (pure, testable)."""
    cards = []
    for st in states or []:
        eid = st.get("entity_id", "")
        domain = eid.split(".", 1)[0] if "." in eid else ""
        if domain not in DOMAINS:
            continue
        attrs = st.get("attributes") or {}
        cards.append({
            "id": eid, "domain": domain,
            "name": attrs.get("friendly_name") or eid,
            "state": str(st.get("state", "?")),
            "unit": attrs.get("unit_of_measurement") or "",
            "brightness": attrs.get("brightness"),
            "temperature": attrs.get("temperature"),
            "current_temperature": attrs.get("current_temperature"),
            "device_class": attrs.get("device_class") or "",
        })
    cards.sort(key=lambda c: (DOMAINS.index(c["domain"]),
                              c["name"].lower()))
    return cards


class HassModule(BaseModule):
    name = "Home Assistant Pocket Controller"
    short_name = "SmartHome"
    icon = "🏠"
    accent_color = COLOR_CYBER_CYAN

    def __init__(self, app_context=None):
        super().__init__(app_context)
        self.url = self.token = self.cfg_source = ""
        self.entities = []
        self.total_entities = 0
        self.state = "unconfigured"  # unconfigured|loading|ok|error
        self.message = ""
        self.fetched_at = None
        self.cursor = 0
        self._lock = threading.Lock()
        self._busy = False
        self._last_auto = 0.0

    # -------------------------------------------------- lifecycle
    def on_activate(self):
        self.is_active = True
        self._reload()

    def on_deactivate(self):
        self.is_active = False

    def _reload(self):
        self.url, self.token, self.cfg_source = load_config()
        if not self.url or not self.token:
            self.state = "unconfigured"
            self.entities = []
            return
        self._fetch()

    def data_status(self):
        if self.state == "unconfigured":
            return ("Brak konfiguracji Home Assistant (brak adresu "
                    "albo tokenu) - nic tu nie jest wymyślone.",
                    False)
        if self.state == "ok":
            return ("Połączono z %s, encji: %d, odczyt %s."
                    % (self.url, self.total_entities,
                       time.strftime("%H:%M:%S",
                                     time.localtime(self.fetched_at))),
                    True)
        if self.state == "loading":
            return ("Łączę z %s..." % self.url, False)
        return ("Błąd połączenia z %s: %s" % (self.url, self.message),
                False)

    def get_hotkey_hints(self):
        if self.state == "unconfigured":
            return [("X", "Sprawdź konfigurację")]
        return [("D-Pad", "Wybór"), ("A", "Włącz/wyłącz"),
                ("L1/R1", "Jasność/temp."), ("X", "Odśwież")]

    # -------------------------------------------------- network
    def _request(self, path, payload=None):
        data = None
        headers = {"Authorization": "Bearer " + self.token,
                   "Content-Type": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url + path, data=data,
                                     headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            body = resp.read().decode("utf-8", "replace")
        return json.loads(body) if body.strip() else None

    def _fetch(self):
        with self._lock:
            if self._busy:
                return
            self._busy = True
        if not self.entities:
            self.state = "loading"

        def worker():
            try:
                states = self._request("/api/states")
                cards = parse_entities(states)
                with self._lock:
                    self.entities = cards
                    self.total_entities = len(states or [])
                    self.fetched_at = time.time()
                    self.state = "ok"
                    self.message = ""
                    self.cursor = min(self.cursor,
                                      max(0, len(cards) - 1))
            except urllib.error.HTTPError as e:
                self._fail("HTTP %d (%s)" % (
                    e.code, "zły token?" if e.code in (401, 403)
                    else e.reason))
            except Exception as e:
                self._fail(str(e) or e.__class__.__name__)
            finally:
                with self._lock:
                    self._busy = False
        threading.Thread(target=worker, daemon=True).start()

    def _fail(self, msg):
        with self._lock:
            self.state = "error"
            self.message = msg[:160]

    def _call_service(self, domain, service, payload, label):
        with self._lock:
            if self._busy:
                return
            self._busy = True
        self.message = label + "..."

        def worker():
            try:
                self._request("/api/services/%s/%s" % (domain, service),
                              payload)
                with self._lock:
                    self._busy = False
                time.sleep(0.6)  # let HA settle, then show truth
                self._fetch()
            except Exception as e:
                with self._lock:
                    self._busy = False
                self._fail("%s nie wyszło: %s" % (label, e))
        threading.Thread(target=worker, daemon=True).start()

    def update(self, dt):
        now = time.time()
        if (self.is_active and self.state == "ok"
                and now - self._last_auto > 30):
            self._last_auto = now
            self._fetch()

    # -------------------------------------------------- actions
    def _selected(self):
        if 0 <= self.cursor < len(self.entities):
            return self.entities[self.cursor]
        return None

    def _toggle(self):
        ent = self._selected()
        if not ent:
            return
        if ent["domain"] not in TOGGLABLE:
            self.message = ("%s to tylko odczyt - nie da się "
                            "przełączyć." % DOMAIN_PL[ent["domain"]])
            return
        self._call_service(ent["domain"], "toggle",
                           {"entity_id": ent["id"]},
                           "Przełączam " + ent["name"])

    def _adjust(self, delta):
        ent = self._selected()
        if not ent:
            return
        if ent["domain"] == "light":
            cur = ent["brightness"]
            pct = round((cur or 0) / 255 * 100)
            pct = max(5, min(100, pct + delta * 10))
            self._call_service("light", "turn_on",
                               {"entity_id": ent["id"],
                                "brightness_pct": pct},
                               "Jasność %s: %d%%" % (ent["name"], pct))
        elif ent["domain"] == "climate" \
                and ent["temperature"] is not None:
            temp = round(max(5.0, min(35.0,
                                      ent["temperature"] + delta * 0.5)), 1)
            self._call_service("climate", "set_temperature",
                               {"entity_id": ent["id"],
                                "temperature": temp},
                               "Nastawa %s: %.1f°C" % (ent["name"], temp))
        else:
            self.message = "Dla tej encji nie ma regulacji L/P."

    # -------------------------------------------------- draw
    def render(self, canvas):
        if self.state == "unconfigured":
            self._render_unconfigured(canvas)
            return
        status = {"loading": "Łączę z Home Assistant...",
                  "ok": "Połączono | encji %d (pokazuję %d) | %s"
                        % (self.total_entities,
                           len(self.entities),
                           time.strftime(
                               "%H:%M:%S",
                               time.localtime(self.fetched_at or 0))),
                  "error": "BŁĄD: " + self.message}[self.state]
        canvas.draw_card(32, 66, 960, 634, title="HOME ASSISTANT",
                         subtitle=canvas.fit_text(status, get_font(12),
                                                  600),
                         border_color=self.accent_color)
        if self.state == "error":
            canvas.text_box(
                64, 160,
                "Nie udało się pobrać encji z %s. Sprawdź, czy "
                "Home Assistant działa, cegła jest w domowym Wi-Fi "
                "i token w konfiguracji (%s) jest ważny. "
                "X: spróbuj ponownie."
                % (self.url, self.cfg_source or "brak"),
                get_font(14), COLOR_TEXT_PRIMARY, 896,
                line_h=34, max_lines=6)
            return
        if not self.entities:
            canvas.text_box(64, 160, "Pobieram listę encji...",
                            get_font(14), COLOR_TEXT_PRIMARY, 896)
            return
        page = self.cursor // 8
        cards = self.entities[page * 8:(page + 1) * 8]
        pages = (len(self.entities) + 7) // 8
        for i, ent in enumerate(cards):
            idx = page * 8 + i
            cx = 48 + (i % 2) * 476
            cy = 118 + (i // 2) * 138
            self._card(canvas, cx, cy, 460, 124, ent,
                       idx == self.cursor)
        foot = "%s | strona %d/%d" % (self.url, page + 1, pages)
        if self.message:
            foot += "  |  " + self.message
        canvas.draw.text((48, 672),
                         canvas.fit_text(foot, get_font(12), 928),
                         fill=COLOR_STATUS_WARN, font=get_font(12))

    def _card(self, canvas, cx, cy, w, h, ent, sel):
        on = ent["state"] in ("on", "open", "heat", "cool", "auto")
        canvas.draw.rounded_rectangle(
            [(cx, cy), (cx + w, cy + h)], radius=10,
            fill=(34, 46, 64) if sel else (22, 27, 37),
            outline=COLOR_CYBER_CYAN if sel else
            (COLOR_PHOSPHOR_GREEN if on else COLOR_BORDER),
            width=2 if sel else 1)
        badge = STATE_PL.get(ent["state"], ent["state"].upper())
        if ent["domain"] == "sensor":
            badge = ("%s %s" % (ent["state"], ent["unit"])).strip()
        elif ent["domain"] == "binary_sensor":
            badge = {"on": "AKTYWNY", "off": "SPOKÓJ"}.get(
                ent["state"], badge)
        bf = get_font(11, bold=True)
        bw = int(canvas.draw.textlength(badge, font=bf)) + 14
        canvas.draw_badge(cx + w - 14 - bw, cy + 12, badge,
                          bg_color=(30, 110, 60) if on else (40, 48, 58),
                          text_color=COLOR_TEXT_PRIMARY)
        canvas.draw.text(
            (cx + 16, cy + 12),
            canvas.fit_text(ent["name"], get_font(13, bold=True),
                            w - 44 - bw),
            fill=COLOR_TEXT_PRIMARY, font=get_font(13, bold=True))
        detail = "%s | %s" % (DOMAIN_PL[ent["domain"]], ent["id"])
        if ent["domain"] == "light" and ent["brightness"] is not None:
            detail += " | jasność %d%%" % round(
                ent["brightness"] / 255 * 100)
        if ent["domain"] == "climate":
            if ent["current_temperature"] is not None:
                detail += " | teraz %.1f°C" % ent["current_temperature"]
            if ent["temperature"] is not None:
                detail += " | cel %.1f°C" % ent["temperature"]
        canvas.text_box(cx + 16, cy + 48, detail, get_font(11),
                        COLOR_TEXT_SECONDARY, w - 32,
                        line_h=23, max_lines=2)
        if ent["domain"] == "light":
            hint = "A: włącz/wyłącz  L1/R1: jasność"
        elif ent["domain"] == "climate":
            hint = "L1/R1: temperatura docelowa"
        elif ent["domain"] in TOGGLABLE:
            hint = "A: włącz/wyłącz"
        else:
            hint = "tylko odczyt"
        canvas.draw.text((cx + 16, cy + h - 30), hint,
                         fill=COLOR_TEXT_MUTED, font=get_font(11))

    def _render_unconfigured(self, canvas):
        canvas.draw_card(32, 66, 960, 634, title="HOME ASSISTANT",
                         subtitle="brak konfiguracji",
                         border_color=COLOR_STATUS_WARN)
        y = 140
        lines = [
            ("Nie mam kompletnej konfiguracji Home Assistant "
             "(adres + token), więc nie pokazuję żadnych "
             "urządzeń. Stan na dole ekranu.", COLOR_TEXT_PRIMARY),
            ("", None),
            ("Jak podłączyć (raz, na komputerze):", COLOR_CYBER_CYAN),
            ("1. W Home Assistant: Twój profil (lewy dół) -> "
             "Bezpieczeństwo -> Tokeny dostępu długoterminowego "
             "-> Utwórz token.", COLOR_TEXT_SECONDARY),
            ("2. W katalogu tej aplikacji utwórz plik hass.json:",
             COLOR_TEXT_SECONDARY),
            ('   {"url": "http://homeassistant.local:8123", '
             '"token": "WKLEJ_TOKEN"}', COLOR_FLIPPER_AMBER),
            ("   (albo wpisz hass_url i hass_token w "
             "transit_config.json).", COLOR_TEXT_SECONDARY),
            ("3. Wróć tu i naciśnij X - pobiorę prawdziwe encje.",
             COLOR_TEXT_SECONDARY),
            ("", None),
            ("Stan teraz: adres=%s, token=%s, źródło=%s."
             % (self.url or "brak",
                "jest" if self.token else "brak",
                self.cfg_source or "brak"), COLOR_TEXT_MUTED),
        ]
        for text, col in lines:
            if text:
                y = canvas.text_box(64, y, text, get_font(14), col,
                                    896, line_h=34, max_lines=3)
            else:
                y += 18

    # -------------------------------------------------- input
    def handle_input(self, event):
        if event == "BTN_X":
            self._reload()
            return True
        if self.state != "ok" or not self.entities:
            return False
        if event == "UP":
            self.cursor = max(0, self.cursor - 2)
        elif event == "DOWN":
            self.cursor = min(len(self.entities) - 1, self.cursor + 2)
        elif event == "LEFT":
            if self.cursor % 2 == 1:
                self.cursor -= 1
            else:
                self._adjust(-1)
        elif event == "RIGHT":
            if self.cursor % 2 == 0 and \
                    self.cursor + 1 < len(self.entities):
                self.cursor += 1
            else:
                self._adjust(1)
        elif event == "BTN_A":
            self._toggle()
        elif event in ("BTN_L1", "BTN_L2"):
            self._adjust(-1)
        elif event in ("BTN_R1", "BTN_R2"):
            self._adjust(1)
        else:
            return False
        return True
