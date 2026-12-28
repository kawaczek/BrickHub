# -*- coding: utf-8 -*-
"""BrickArchive 2.0 — rebuilt. Internet Archive / Homebrew Hub /
MAMEDev game browser and downloader for Trimui Brick (Knulli).

What was broken in 1.1.3 (found 2026-12-24): evdev codes for A/B
and Menu/Select were swapped (304 is B, 305 is A, 314 is Menu,
316 is Select), so A acted as B and pressing Select quit the
app; exit was a single MENU press instead of SELECT+START;
D-pad had no key repeat; the updater pointed at a LAN PC
(192.168.1.205:8765) and the old kawaczek/brik repo. The search
and download engine itself worked, so it is kept (engine.py)
with cancel + incomplete-download checks. Updates now come
from BrickHub, there is no built-in updater.

Controls: D-pad moves (hold repeats), A opens/downloads,
B back (never quits), X search/filter keyboard, Y details in
results / download-all in file list, L1/R1 target system,
L2/R2 page, SELECT+START exit, emergency MENU held 2 s.
Lists scroll statefully: the highlighted row is always fully
visible, down and back up, with a scrollbar. Every result
shows system/platform, source, size and roms/<system>; Y
opens details (year, creator, collection, description).
Input from evdev, see PRZYCISKI-BRICK.md.
"""
import threading
import time

import pygame

from . import netstatus, ui

netstatus.install()  # visible connection pill
from .config import H, SELFTEST, VERSION, W
from .engine import (KNULLI_SYSTEMS, ArchiveDownloadWorker,
                     fetch_item_metadata, get_ia_auth_summary,
                     get_roms_root, search_archive,
                     search_homebrew_hub, search_mamedev)
from .input import InputReader

B_BTN, A_BTN, X_BTN, Y_BTN = 4, 5, 6, 7
L1, R1, L2, R2 = 8, 9, 10, 11
MENU, START, SELECT = 12, 13, 14
L3, R3 = 15, 16

SOURCES = [
    ("archive", "Archive.org",
     "Huge library: homebrew, collections, disc games"),
    ("homebrew_hub", "Homebrew Hub",
     "Game Boy, GBC and GBA homebrew games"),
    ("mamedev", "MAMEDev legal",
     "Free legal arcade ROMs from mamedev.org"),
]

PRESETS = {
    "archive": [
        ("Homebrew GBA", "homebrew gba", ""),
        ("Homebrew NES", "homebrew nes", ""),
        ("Homebrew SNES", "homebrew snes", ""),
        ("GB / GBC", "homebrew gameboy", ""),
        ("PICO-8", "pico-8", ""),
        ("MAME arcade", "mame arcade", ""),
        ("GoodNES set", "nintendo-entertainment-system-all-nes-roms-goodnes", ""),
        ("Public domain", "public domain rom", ""),
    ],
    "homebrew_hub": [
        ("All homebrew", "", ""),
        ("Game Boy", "", "GB"),
        ("GB Color", "", "GBC"),
        ("GB Advance", "", "GBA"),
        ("Platformers", "platform", ""),
        ("Puzzle", "puzzle", ""),
        ("RPG", "rpg", ""),
    ],
    "mamedev": [
        ("All 28 games", "", ""),
        ("Exidy", "exidy", ""),
        ("Shooters", "fire", ""),
        ("Racing / sport", "car", ""),
        ("Card games", "witch", ""),
    ],
}

OSK_ROWS = [
    list("1234567890-"),
    list("qwertyuiop"),
    list("asdfghjkl_"),
    list("zxcvbnm. "),
    ["SPACE", "DELETE", "CLEAR", "SEARCH"],
]

FOOT_HOME = "A open  X search  SELECT+START exit"
FOOT_PRESETS = "A browse  X type a search  B back"
FOOT_RESULTS = "A open/download  Y details  X search  L2/R2 page  B back"
FOOT_DETAILS = "A open/download  B back to results"
FOOT_FILES = "A download  Y all files  L1/R1 system  X filter  B back"
FOOT_QUEUE = "X clear finished  Y cancel active  B back"
FOOT_OSK = "A letter  B delete  START search  X close"

SOURCE_NAMES = dict((sid, name) for sid, name, _d in SOURCES)

SYSTEM_NAMES = {
    "auto": "auto (by file)", "gba": "Game Boy Advance",
    "gbc": "Game Boy Color", "gb": "Game Boy", "nes": "NES",
    "snes": "Super Nintendo", "n64": "Nintendo 64",
    "nds": "Nintendo DS", "psx": "PlayStation",
    "psp": "PlayStation Portable", "megadrive": "Mega Drive",
    "mastersystem": "Master System", "gamegear": "Game Gear",
    "segacd": "Sega CD", "pcengine": "PC Engine",
    "pcenginecd": "PC Engine CD", "fbneo": "FBNeo arcade",
    "mame": "MAME arcade", "arcade": "Arcade",
    "neogeo": "Neo Geo", "dreamcast": "Dreamcast",
    "atari2600": "Atari 2600", "atari7800": "Atari 7800",
    "lynx": "Atari Lynx", "ngp": "Neo Geo Pocket",
    "wonderswan": "WonderSwan", "pico8": "PICO-8",
    "ports": "Ports", "scummvm": "ScummVM", "bios": "BIOS",
}


def system_label(system):
    if not system:
        return "system ?"
    return "%s (%s)" % (SYSTEM_NAMES.get(system, system), system)


def fmt_size(num):
    num = int(num or 0)
    if num <= 0:
        return "?"
    if num < 1024:
        return "%d B" % num
    if num < 1048576:
        return "%.0f KB" % (num / 1024.0)
    if num < 1073741824:
        return "%.1f MB" % (num / 1048576.0)
    return "%.2f GB" % (num / 1073741824.0)


class App:
    TITLE = "BrickArchive"

    def __init__(self):
        self.W, self.H = W, H
        pygame.init()
        pygame.font.init()
        self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("BrickArchive")
        pygame.mouse.set_visible(False)
        self.fonts = ui.Fonts()
        self.reader = InputReader()
        self.worker = ArchiveDownloadWorker(get_roms_root())
        self.screen_name = "home"
        self.sel = 0
        self.source_idx = 0
        self.query = ""
        self.platform = ""
        self.results = []
        self.num_found = 0
        self.loading = ""
        self.message = ""
        self.message_until = 0
        self.item_id = ""
        self.item_title = ""
        self.item_meta = {}
        self.detail_item = None
        self._list_scroll = {}
        self.all_files = []
        self.entries = []
        self.filtered = []
        self.file_filter = ""
        self.sys_idx = 0
        self.osk_target = "search"
        self.osk_buffer = ""
        self.osk_row, self.osk_col = 1, 0
        self._menu_held_since = None
        self._dpad_repeat = (0, 0, 0.0)
        self._search_seq = 0
        if SELFTEST:
            self._seed_selftest()

    # ----------------------------------------------------- helpers
    def _seed_selftest(self):
        self.query = "dragon"
        systems = ["nes", "snes", "gba", "megadrive", "psx", ""]
        self.results = []
        for i in range(25):
            system = systems[i % len(systems)]
            self.results.append({
                "source": "archive",
                "identifier": "dragon-demo-%d" % (i + 1),
                "title": "Dragon Quest Demo %02d%s" % (
                    i + 1, " (%s)" % system.upper() if system
                    else ""),
                "downloads": 1000 + i,
                "item_size": 1048576 * (i + 1),
                "system": system, "system_guess": bool(system),
                "description": "A dragon adventure demo entry "
                               "used to check scrolling and the "
                               "details screen.",
                "year": str(1986 + i % 20),
                "collection": "demo_collection, softwarelibrary",
                "creator": "Demo Studio",
                "subject": "dragon; rpg",
            })
        self.results[1].update({
            "source": "homebrew_hub", "title": "Dragon Homebrew",
            "system": "gba", "system_guess": False,
            "filename": "dragon.gba",
            "download_url": "https://example.invalid/dragon.gba",
            "creator": "Homebrew Dev",
            "collection": "platformer"})
        self.results[2].update({
            "source": "mamedev", "title": "Dragon Arcade",
            "system": "mame", "system_guess": False,
            "filename": "dragon.zip",
            "download_url": "https://example.invalid/dragon.zip",
            "creator": "Exidy", "collection": "MAMEDev legal ROMs"})
        self.num_found = 1234
        self.detail_item = self.results[0]
        self.item_title = "Demo collection"
        self.item_meta = {"year": "1990",
                          "collection": "demo_collection",
                          "creator": "Demo Studio"}
        self.entries = self.filtered = [
            {"name": "game%02d.gba" % i,
             "basename": "dragon-game-%02d.gba" % i,
             "ext": ".gba", "size": 8388608,
             "total_size": 8388608, "companions": [],
             "guessed_system": "gba"}
            for i in range(1, 13)
        ] + [
            {"name": "disc.cue", "basename": "dragon-disc.cue",
             "ext": ".cue", "size": 512, "total_size": 650000000,
             "companions": [{"name": "disc.bin"}],
             "guessed_system": "psx"},
        ]

    def say(self, text, seconds=5):
        self.message = text
        self.message_until = time.time() + seconds
        print("BrickArchive:", text, flush=True)

    def source(self):
        return SOURCES[self.source_idx]

    def queue_count(self):
        snap = self.worker.get_snapshot()
        return snap["pending"]

    # ------------------------------------------------------ search
    def run_search(self, query, platform=""):
        self.query, self.platform = query, platform
        self._search_seq += 1
        seq = self._search_seq
        src = self.source()[0]
        self.loading = "Searching %s..." % self.source()[1]
        self.screen_name = "results"
        self.sel = 0
        self._list_scroll.pop("results", None)

        def job():
            try:
                if src == "archive":
                    res = search_archive(query or "homebrew",
                                         rows=40)
                elif src == "homebrew_hub":
                    res = search_homebrew_hub(query,
                                              platform=platform,
                                              limit=40)
                else:
                    res = search_mamedev(query)
                items = res.get("items", [])
                found = res.get("num_found", len(items))
                err = ""
            except Exception as exc:
                items, found, err = [], 0, str(exc)
            if seq != self._search_seq:
                return
            self.results, self.num_found = items, found
            # Never leave the highlight outside the new list:
            # it used to hide below the list and stay hidden
            # while pressing Up through the overshoot.
            self.sel = max(0, min(self.sel,
                                  max(0, len(items) - 1)))
            self.loading = ""
            if err:
                self.say("Search failed: %s" % err[:90], 8)
            elif not items:
                self.say("Nothing found - try other words", 6)

        threading.Thread(target=job, daemon=True).start()

    def open_item(self, item):
        if item.get("source") in ("mamedev", "homebrew_hub"):
            self.worker.enqueue_direct_download(
                identifier=item["identifier"], title=item["title"],
                download_url=item["download_url"],
                filename=item["filename"], system=item["system"],
                expected_size=item.get("item_size", 0))
            self.say("Queued: %s/%s" % (item["system"],
                                        item["filename"]))
            return
        self.loading = "Loading file list..."
        self.item_id = item["identifier"]
        self.item_title = item["title"]
        seq = self._search_seq

        def job():
            try:
                res = fetch_item_metadata(item["identifier"])
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            if seq != self._search_seq:
                return
            self.loading = ""
            if not res.get("ok"):
                self.say(res.get("error", "Cannot open item")[:110],
                         8)
                return
            self.all_files = res.get("all_files", [])
            self.entries = res.get("entries", [])
            self.item_meta = dict(
                (k, res.get(k, "")) for k in
                ("description", "year", "collection", "creator",
                 "subject"))
            self._list_scroll.pop("files", None)
            self.file_filter = ""
            self._apply_filter()
            self.sel = 0
            self.screen_name = "files"
            if not self.entries:
                self.say("No downloadable games in this item", 6)

        threading.Thread(target=job, daemon=True).start()

    def _apply_filter(self):
        q = self.file_filter.lower()
        self.filtered = [e for e in self.entries
                         if q in e["basename"].lower()] \
            if q else list(self.entries)
        self.sel = max(0, min(self.sel,
                              max(0, len(self.filtered) - 1)))
        self._sync_system()

    def _sync_system(self):
        if self.filtered:
            guessed = self.filtered[self.sel].get(
                "guessed_system", "auto")
            if guessed in KNULLI_SYSTEMS:
                self.sys_idx = KNULLI_SYSTEMS.index(guessed)

    # -------------------------------------------------------- draw
    def draw(self):
        name = self.screen_name
        if name == "home":
            self._draw_home()
        elif name == "presets":
            self._draw_presets()
        elif name == "results":
            self._draw_results()
        elif name == "details":
            self._draw_details()
        elif name == "files":
            self._draw_files()
        elif name == "queue":
            self._draw_queue()
        elif name == "help":
            self._draw_help()
        elif name == "osk":
            self._draw_osk()
        if self.loading:
            self._draw_loading()
        elif self.message and time.time() < self.message_until:
            self._draw_toast()

    def _draw_loading(self):
        s, f = self.screen, self.fonts
        pygame.draw.rect(s, ui.PANEL, (212, 330, 600, 90),
                         border_radius=12)
        pygame.draw.rect(s, ui.BORDER, (212, 330, 600, 90), 1,
                         border_radius=12)
        surf = ui.fit_text(f.lg, self.loading, 560, ui.TEXT)
        s.blit(surf, (512 - surf.get_width() // 2, 360))

    def _draw_toast(self):
        s, f = self.screen, self.fonts
        surf = ui.fit_text(f.md, self.message, 920, ui.TEXT)
        w = surf.get_width() + 40
        x = (self.W - w) // 2
        pygame.draw.rect(s, ui.PANEL_SEL, (x, 656, w, 52),
                         border_radius=10)
        s.blit(surf, (x + 20, 668))

    def _home_items(self):
        items = [(name, desc, None) for _id, name, desc in SOURCES]
        items.append(("Search", "Type a game name and search "
                                "the chosen source", None))
        pending = self.queue_count()
        items.append(("Downloads",
                      "Queue, progress and finished downloads",
                      ("%d active" % pending) if pending else None))
        items.append(("Help", "Buttons, sources and where "
                              "games are saved", None))
        return items

    def _draw_home(self):
        auth = get_ia_auth_summary()
        sub = "v%s  %s" % (VERSION,
                           "archive.org: %s" % auth["screenname"]
                           if auth["logged_in"] else
                           "games go to roms/<system>")
        ui.draw_header(self, sub)
        ui.draw_tiles(self, self._home_items(), self.sel,
                      cols=3, top=96, tile_h=170)
        ui.draw_footer(self, FOOT_HOME)

    def _draw_presets(self):
        ui.draw_header(self, self.source()[1])
        presets = PRESETS[self.source()[0]]
        items = [("Search...", "Type your own words", None)]
        items += [(label, "Browse: %s" % (q or "everything"),
                   None) for label, q, _p in presets]
        ui.draw_tiles(self, items, self.sel, cols=3, top=96,
                      tile_h=150)
        ui.draw_footer(self, FOOT_PRESETS)

    def _list_window(self, key, count, sel, visible):
        """Stateful list scroll, like the tile grid: the window
        moves only as far as needed, so the selected row is
        always fully visible going down AND coming back up.
        Returns (start, clamped_sel)."""
        sel = max(0, min(sel, count - 1)) if count else 0
        scroll = self._list_scroll.get(key, 0)
        if sel < scroll:
            scroll = sel
        elif sel >= scroll + visible:
            scroll = sel - visible + 1
        scroll = max(0, min(scroll, max(0, count - visible)))
        self._list_scroll[key] = scroll
        return scroll, sel

    def _rows(self, rows, sel, top=96, row_h=76, key="list"):
        s, f = self.screen, self.fonts
        gap = 10
        # Reserve room for the toast so it never covers the
        # highlighted bottom row.
        bottom = self.H - 52
        if self.message and time.time() < self.message_until \
                and not self.loading:
            bottom = 648
        visible = max(1, (bottom - top + gap) // (row_h + gap))
        start, sel = self._list_window(key, len(rows), sel,
                                       visible)
        for i in range(start, min(len(rows), start + visible)):
            title, desc, value = rows[i]
            y = top + (i - start) * (row_h + gap)
            selected = i == sel
            pygame.draw.rect(
                s, ui.PANEL_SEL if selected else ui.PANEL,
                (32, y, self.W - 64, row_h), border_radius=10)
            if not selected:
                pygame.draw.rect(s, ui.BORDER,
                                 (32, y, self.W - 64, row_h), 1,
                                 border_radius=10)
            s.blit(ui.fit_text(f.menu_label, title,
                               self.W - 320, ui.TEXT),
                   (52, y + 10))
            s.blit(ui.fit_text(
                f.menu_desc, desc, self.W - 104,
                (210, 225, 245) if selected else ui.MUTED),
                (52, y + 44))
            if value:
                surf = f.badge.render(value, True, (10, 12, 16))
                w = surf.get_width() + 20
                pygame.draw.rect(s, ui.GREEN,
                                 (self.W - 48 - w, y + 12, w, 30),
                                 border_radius=8)
                s.blit(surf, (self.W - 48 - w + 10, y + 16))
        if len(rows) > visible:
            track_h = visible * (row_h + gap) - gap
            thumb_h = max(36, track_h * visible // len(rows))
            thumb_y = top + (track_h - thumb_h) * start // \
                max(1, len(rows) - visible)
            pygame.draw.rect(s, ui.BORDER,
                             (self.W - 20, top, 6, track_h),
                             border_radius=3)
            pygame.draw.rect(s, ui.ACCENT,
                             (self.W - 20, thumb_y, 6, thumb_h),
                             border_radius=3)
        return sel

    def _result_desc(self, item):
        system = item.get("system") or ""
        parts = []
        if system:
            label = system_label(system)
            if item.get("system_guess"):
                label += "?"
            parts.append(label)
            parts.append("-> roms/%s" % system)
        else:
            parts.append("system ? - open to see files")
        parts.append(SOURCE_NAMES.get(item.get("source"),
                                      item.get("source", "")))
        if item.get("year"):
            parts.append(str(item["year"]))
        if item.get("creator"):
            parts.append(str(item["creator"]))
        elif item.get("downloads"):
            parts.append("%s downloads" % item["downloads"])
        return "  |  ".join(p for p in parts if p)

    def _draw_results(self):
        title = self.query or "everything"
        ui.draw_header(self, "%s: %s (%d)" % (
            self.source()[1], title[:28], self.num_found))
        if not self.results and not self.loading:
            s, f = self.screen, self.fonts
            s.blit(f.lg.render("No results", True, ui.TEXT),
                   (48, 180))
            s.blit(f.md.render(
                "Press X to search other words, B to go back.",
                True, ui.MUTED), (48, 230))
        rows = [(item["title"], self._result_desc(item),
                 fmt_size(item.get("item_size")))
                for item in self.results]
        self.sel = self._rows(rows, self.sel, key="results")
        pos = "%d/%d  " % (self.sel + 1, len(rows)) if rows else ""
        ui.draw_footer(self, pos + FOOT_RESULTS)

    def _draw_details(self):
        item = self.detail_item or {}
        ui.draw_header(self, "details")
        s, f = self.screen, self.fonts
        y = 88
        for line in ui.wrap_text(f.lg, item.get("title", "?"),
                                 self.W - 96, 2):
            s.blit(f.lg.render(line, True, ui.TEXT), (48, y))
            y += 34
        y += 8
        system = item.get("system") or ""
        if system:
            system_text = system_label(system) + (
                " (guessed from title - confirm in file list)"
                if item.get("system_guess") else "")
            save_text = "roms/%s" % system
            if item.get("filename"):
                save_text += "/%s" % item["filename"]
        else:
            system_text = "unknown yet - open the item, the " \
                          "file list shows the system per file"
            save_text = "roms/<system> chosen in the file list"
        facts = [
            ("System", system_text),
            ("Saves to", save_text),
            ("Source", SOURCE_NAMES.get(item.get("source"),
                                        item.get("source", ""))),
            ("Size", fmt_size(item.get("item_size"))),
        ]
        if item.get("year"):
            facts.append(("Year", str(item["year"])))
        if item.get("creator"):
            facts.append(("Creator", str(item["creator"])))
        if item.get("collection"):
            facts.append(("Collection", str(item["collection"])))
        if item.get("downloads"):
            facts.append(("Downloads", str(item["downloads"])))
        facts.append(("ID", str(item.get("identifier", ""))))
        for label, value in facts:
            s.blit(f.md.render(label, True, ui.MUTED), (48, y))
            s.blit(ui.fit_text(f.md, value, self.W - 280,
                               ui.TEXT), (232, y))
            y += 34
        desc = item.get("description") or item.get("subject") \
            or item.get("subtitle") or ""
        if desc:
            y += 10
            for line in ui.wrap_text(f.md, desc, self.W - 96, 6):
                if y > self.H - 90:
                    break
                s.blit(f.md.render(line, True, ui.MUTED), (48, y))
                y += 30
        ui.draw_footer(self, FOOT_DETAILS)

    def _draw_files(self):
        system = KNULLI_SYSTEMS[self.sys_idx]
        ui.draw_header(self, "save to roms/%s" % system)
        s, f = self.screen, self.fonts
        meta = "  |  ".join(
            str(self.item_meta[k]) for k in
            ("year", "creator", "collection")
            if self.item_meta.get(k))
        heading = self.item_title + (("  |  " + meta) if meta
                                     else "")
        s.blit(ui.fit_text(f.md, heading, 920, ui.MUTED),
               (48, 72))
        if not self.filtered and not self.loading:
            s.blit(f.lg.render("No files match", True, ui.TEXT),
                   (48, 200))
        rows = []
        for ent in self.filtered:
            comp = len(ent.get("companions", []))
            guessed = ent.get("guessed_system") or "auto"
            target = guessed if system == "auto" else system
            desc = "%s  |  %s%s  -> roms/%s" % (
                ent["ext"], system_label(guessed),
                (" +%d companion files" % comp) if comp else "",
                target)
            rows.append((ent["basename"], desc,
                         fmt_size(ent.get("total_size"))))
        self.sel = self._rows(rows, self.sel, top=112,
                              key="files")
        pos = "%d/%d  " % (self.sel + 1, len(rows)) if rows else ""
        ui.draw_footer(self, pos + FOOT_FILES)

    def _draw_queue(self):
        ui.draw_header(self, "downloads")
        snap = self.worker.get_snapshot()
        jobs = snap["jobs"]
        if not jobs:
            s, f = self.screen, self.fonts
            s.blit(f.lg.render("Queue is empty", True, ui.TEXT),
                   (48, 180))
            s.blit(f.md.render(
                "Downloads you start will show up here with "
                "progress.", True, ui.MUTED), (48, 230))
        rows = []
        for job in jobs:
            total = job.get("total") or 0
            done = job.get("downloaded") or 0
            pct = int(100 * done / total) if total else 0
            if job["status"] == "downloading":
                desc = "%d%%  %s / %s  file %d/%d" % (
                    pct, fmt_size(done), fmt_size(total),
                    job.get("file_idx", 1),
                    job.get("file_total", 1))
            elif job["status"] == "error":
                desc = job.get("error", "error")[:90]
            else:
                desc = "to roms/%s" % job.get("system", "?")
            rows.append((job["title"], desc, job["status"]))
        self.sel = self._rows(rows, self.sel, key="queue")
        pos = "%d/%d  " % (self.sel + 1, len(rows)) if rows else ""
        ui.draw_footer(self, pos + FOOT_QUEUE)

    def _draw_help(self):
        ui.draw_header(self, "help")
        lines = [
            ("Archive.org", "Search the huge software library. "
                            "Restricted items need an account "
                            "session file."),
            ("Homebrew Hub", "Free GB/GBC/GBA homebrew, direct "
                             "download to the right folder."),
            ("MAMEDev legal", "28 free legal arcade ROMs, "
                              "saved to roms/mame."),
            ("Where games go", "roms/<system> on the card. "
                               "Zip packs are unpacked and "
                               "routed by content."),
            ("Buttons", "A open/download, Y details (system, "
                        "year, description), B back, X keyboard, "
                        "L1/R1 system in file list."),
            ("Which system?", "Every result shows its system "
                              "and roms/<system> folder. A ? "
                              "means guessed from the title - "
                              "the file list confirms it."),
            ("Exit", "SELECT+START. Emergency: hold MENU "
                     "2 seconds. B never quits."),
        ]
        items = [(a, b, None) for a, b in lines]
        ui.draw_tiles(self, items, self.sel, cols=2, top=96,
                      tile_h=180)
        ui.draw_footer(self, "B back  SELECT+START exit")

    def _draw_osk(self):
        ui.draw_header(self, "search" if self.osk_target
                       == "search" else "filter files")
        s, f = self.screen, self.fonts
        pygame.draw.rect(s, ui.PANEL, (32, 88, self.W - 64, 64),
                         border_radius=10)
        pygame.draw.rect(s, ui.BORDER, (32, 88, self.W - 64, 64),
                         1, border_radius=10)
        text = self.osk_buffer + "_"
        s.blit(ui.fit_text(f.lg, text, self.W - 120, ui.TEXT),
               (52, 104))
        for r, row in enumerate(OSK_ROWS):
            y = 176 + r * 92
            cell_w = (self.W - 64 - (len(row) - 1) * 10) // len(row)
            for c, tok in enumerate(row):
                x = 32 + c * (cell_w + 10)
                sel = (r == self.osk_row and c == self.osk_col)
                pygame.draw.rect(
                    s, ui.PANEL_SEL if sel else ui.PANEL,
                    (x, y, cell_w, 80), border_radius=10)
                if not sel:
                    pygame.draw.rect(s, ui.BORDER,
                                     (x, y, cell_w, 80), 1,
                                     border_radius=10)
                surf = f.lg.render(tok, True, ui.TEXT)
                s.blit(surf, (x + (cell_w - surf.get_width()) // 2,
                              y + 24))
        ui.draw_footer(self, FOOT_OSK)

    # ------------------------------------------------------- input
    def _move_grid(self, dx, dy, count, cols):
        if count <= 0:
            return
        row, col = divmod(self.sel, cols)
        rows = (count + cols - 1) // cols
        col = max(0, min(cols - 1, col + dx))
        row = max(0, min(rows - 1, row + dy))
        self.sel = min(count - 1, row * cols + col)

    def _move_list(self, dy, count):
        if count:
            self.sel = max(0, min(count - 1, self.sel + dy))
            if self.screen_name == "files":
                self._sync_system()

    def handle_dpad(self, dx, dy):
        name = self.screen_name
        if name == "osk":
            self.osk_row = (self.osk_row + dy) % len(OSK_ROWS)
            self.osk_col = (self.osk_col + dx) % len(
                OSK_ROWS[self.osk_row])
            self.osk_col = min(self.osk_col,
                               len(OSK_ROWS[self.osk_row]) - 1)
        elif name == "home":
            self._move_grid(dx, dy, len(self._home_items()), 3)
        elif name == "presets":
            count = 1 + len(PRESETS[self.source()[0]])
            self._move_grid(dx, dy, count, 3)
        elif name == "help":
            self._move_grid(dx, dy, 7, 2)
        elif name == "results":
            self._move_list(dy, len(self.results))
        elif name == "files":
            self._move_list(dy, len(self.filtered))
            if dx:
                self.sys_idx = (self.sys_idx + dx) % len(
                    KNULLI_SYSTEMS)
        elif name == "queue":
            snap = self.worker.get_snapshot()
            self._move_list(dy, len(snap["jobs"]))

    def open_osk(self, target, initial):
        self.osk_target = target
        self.osk_buffer = initial
        self.osk_row, self.osk_col = 1, 0
        self._osk_return = self.screen_name
        self.screen_name = "osk"

    def commit_osk(self):
        text = self.osk_buffer.strip()
        if self.osk_target == "search":
            self.run_search(text, self.platform)
        else:
            self.file_filter = text
            self.screen_name = "files"
            self._apply_filter()

    def handle_button(self, idx):
        name = self.screen_name
        if name == "osk":
            if idx == A_BTN:
                tok = OSK_ROWS[self.osk_row][self.osk_col]
                if tok == "SPACE":
                    self.osk_buffer += " "
                elif tok == "DELETE":
                    self.osk_buffer = self.osk_buffer[:-1]
                elif tok == "CLEAR":
                    self.osk_buffer = ""
                elif tok == "SEARCH":
                    self.commit_osk()
                else:
                    self.osk_buffer += tok
            elif idx == B_BTN:
                self.osk_buffer = self.osk_buffer[:-1]
            elif idx == START:
                self.commit_osk()
            elif idx == X_BTN:
                self.screen_name = getattr(self, "_osk_return",
                                           "home")
            return True

        if idx == B_BTN:
            if name == "details":
                # Back to the same highlighted result.
                self.screen_name = "results"
                return True
            back = {"presets": "home", "results": "presets",
                    "files": "results", "queue": "home",
                    "help": "home"}
            if name in back:
                self.screen_name = back[name]
                self.sel = 0
            return True

        if name == "home":
            if idx == A_BTN:
                if self.sel < 3:
                    self.source_idx = self.sel
                    self.screen_name = "presets"
                    self.sel = 0
                elif self.sel == 3:
                    self.open_osk("search", self.query)
                elif self.sel == 4:
                    self.screen_name = "queue"
                    self.sel = 0
                else:
                    self.screen_name = "help"
                    self.sel = 0
            elif idx == X_BTN:
                self.open_osk("search", self.query)
        elif name == "presets":
            presets = PRESETS[self.source()[0]]
            if idx == A_BTN:
                if self.sel == 0:
                    self.open_osk("search", self.query)
                else:
                    _label, q, plat = presets[self.sel - 1]
                    self.run_search(q, plat)
            elif idx == X_BTN:
                self.open_osk("search", self.query)
        elif name == "results":
            if idx == A_BTN and self.results:
                self.open_item(self.results[self.sel])
            elif idx == Y_BTN and self.results:
                self.detail_item = self.results[self.sel]
                self.screen_name = "details"
            elif idx == X_BTN:
                self.open_osk("search", self.query)
            elif idx in (L2, R2):
                page = 7 if idx == R2 else -7
                self._move_list(page, len(self.results))
        elif name == "details":
            if idx == A_BTN and self.detail_item:
                self.open_item(self.detail_item)
        elif name == "files":
            if idx == A_BTN and self.filtered:
                ent = self.filtered[self.sel]
                system = KNULLI_SYSTEMS[self.sys_idx]
                self.worker.enqueue_entry(
                    identifier=self.item_id, entry=ent,
                    all_files=self.all_files, system=system)
                self.say("Queued: %s -> roms/%s" % (
                    ent["basename"][:44], system))
            elif idx == Y_BTN and self.all_files:
                system = KNULLI_SYSTEMS[self.sys_idx]
                self.worker.enqueue_all_files(
                    identifier=self.item_id,
                    title=self.item_title,
                    all_files=self.all_files, system=system)
                self.say("Queued whole set -> roms/%s" % system)
            elif idx == X_BTN:
                self.open_osk("filter", self.file_filter)
            elif idx in (L1, R1):
                step = 1 if idx == R1 else -1
                self.sys_idx = (self.sys_idx + step) % len(
                    KNULLI_SYSTEMS)
            elif idx in (L2, R2):
                page = 7 if idx == R2 else -7
                self._move_list(page, len(self.filtered))
        elif name == "queue":
            if idx == X_BTN:
                self.worker.clear_finished()
                self.sel = 0
                self.say("Finished downloads cleared")
            elif idx == Y_BTN:
                self.worker.cancel_active()
                self.say("Cancelling active download")
        return True

    # ---------------------------------------------------------- run
    def run(self):
        self.worker.start()
        clock = pygame.time.Clock()
        running = True
        while running:
            now = time.time()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    keymap = {
                        pygame.K_UP: (0, -1),
                        pygame.K_DOWN: (0, 1),
                        pygame.K_LEFT: (-1, 0),
                        pygame.K_RIGHT: (1, 0),
                    }
                    if event.key in keymap:
                        self.handle_dpad(*keymap[event.key])
                    elif event.key in (pygame.K_RETURN,
                                       pygame.K_SPACE):
                        self.handle_button(A_BTN)
                    elif event.key == pygame.K_b:
                        self.handle_button(B_BTN)
                    elif event.key == pygame.K_x:
                        self.handle_button(X_BTN)
                    elif event.key == pygame.K_y:
                        self.handle_button(Y_BTN)
            for ev in self.reader.poll():
                if ev[0] == "button" and ev[2]:
                    print("BrickArchive input:", ev[3], flush=True)
                    self.handle_button(ev[1])
                elif ev[0] == "dpad" and (ev[1] or ev[2]):
                    print("BrickArchive input:", ev[3], flush=True)
                    self.handle_dpad(ev[1], ev[2])
                    self._dpad_repeat = (ev[1], ev[2], now + 0.38)
                elif ev[0] == "dpad":
                    self._dpad_repeat = (0, 0, 0.0)
            # D-pad hold repeat
            dx, dy, when = self._dpad_repeat
            if (dx or dy) and now >= when:
                if self.reader.dpad == (dx, dy):
                    self.handle_dpad(dx, dy)
                    self._dpad_repeat = (dx, dy, now + 0.12)
                else:
                    self._dpad_repeat = (0, 0, 0.0)
            # exit combos
            pressed = self.reader.pressed
            if SELECT in pressed and START in pressed:
                running = False
            if MENU in pressed:
                if self._menu_held_since is None:
                    self._menu_held_since = now
                elif now - self._menu_held_since >= 2.0:
                    running = False
            else:
                self._menu_held_since = None
            self.draw()
            ui.draw_net_pill(self)
            pygame.display.flip()
            clock.tick(30)
        self.worker.stop()
        self.reader.close()
        return 0
