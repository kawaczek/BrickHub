#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build BrickHub packages (zip) and catalog.json.

Packages are built from the app source trees in ~/workspace.
Private/user data never goes into a package: MeshCore contacts
and channels, logs, recordings, map tiles, settings with
locations, captures. Those paths are listed as manifest "keep"
so updates preserve them and keep-data uninstall restores them.

Run: python3 tools/build_packages.py
Output: packages/<id>-<version>.zip and catalog.json in repo root.
"""
import hashlib
import json
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKSPACE = os.path.dirname(ROOT)


RELEASE_TAG = "v1.5.5"
RAW = ("https://github.com/kawaczek/BrickHub/releases/download/"
       + RELEASE_TAG + "/")

EXCLUDE_DIRS = {"__pycache__", "selftest", "tests", ".git"}
EXCLUDE_SUFFIXES = (".log", ".pyc")


def _png_1x1():
    """Deterministic 1x1 PNG placeholder icon."""
    import struct
    import zlib

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)
                              & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x40\x80\xff\xff")
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def launcher(app_dir, entry, pre=""):
    return ("#!/bin/bash\n"
            "# %s for Ports (Trimui Brick / Knulli), "
            "installed by BrickHub.\n"
            "%s"
            "cd /userdata/system/apps/%s || exit 1\n"
            "exec python3 /userdata/system/apps/%s/%s "
            ">> /userdata/system/apps/%s/%s.log 2>&1\n"
            % (entry, pre, app_dir, app_dir, entry, app_dir,
               entry.replace(".py", "")))


APPS = [
    {
        "id": "brickhub", "name": "BrickHub", "version": "1.5.6",
        "description": "Tabs: favorites, installed, store; "
                       "install and launch our apps",
        "install_dir": "brickhub", "launcher_name": "BrickHub.sh",
        "launcher": launcher("brickhub", "brickhub.py"),
        "source": os.path.join(ROOT, "hub"),
        "include": ["brickhub.py", "brickhub", "BrickHub.sh"],
        "keep": ["brickhub.log"],
        "notes": "1.5.6: download status pill moved to a reserved band above the footer, no longer covering the tabs. 1.5.5: BrickESP 0.1.0 in the catalog (35 apps), chip+Wi-Fi icon. 1.5.2: D-pad hat mode (ABS_HAT0X/Y -1/0/1) ""handled alongside ABS_X/Y. 1.5.1: cached app list "
                 "and icons, redraw only on change, input "
                 "poll blocks instead of spinning (was 98% "
                 "CPU, D-pad felt dead). 1.5: app icons. "
                 "Only BrickHub shows in Ports.",
    },
    {
        "id": "brickled", "name": "BrickLED", "version": "1.0.1",
        "description": "LED colors, brightness, effects, palettes "
                       "and button assignments",
        "install_dir": "brickled", "launcher_name": "BrickLED.sh",
        "launcher": launcher("brickled", "brickled.py"),
        "source": os.path.join(ROOT, "apps", "brickled"),
        "include": ["brickled.py", "brickled", "BrickLED.sh",
                    "README.md", "PRZYCISKI-BRICK.md"],
        "keep": ["buttons.json", "presets.json"],
        "notes": "FN side switch still wins: silence = LEDs off "
                 "plus mute.",
    },
    {
        "id": "bricksdr", "name": "BrickSDR", "version": "1.0.0",
        "description": "RTL-SDR receiver: waterfall, audio, "
                       "decoders, MeshCore, ADS-B map",
        "install_dir": "rtlsdr", "launcher_name": "BrickSDR.sh",
        "launcher": launcher(
            "rtlsdr", "bricksdr.py",
            "export LD_LIBRARY_PATH=/userdata/system/apps/rtlsdr"
            "/lib:$LD_LIBRARY_PATH\n"),
        "source": os.path.join(ROOT, "apps", "bricksdr"),
        "include": ["bricksdr.py", "bricksdr",
                    "licenses", "README.md", "LICENSE",
                    "sdr-menu.sh", "bin", "lib"],
        # bin/ + lib/ are prebuilt aarch64 binaries and live
        # in this repo under apps/bricksdr/. The release
        # asset below is only a fallback for checkouts where
        # bin/ or lib/ is missing.
        "release_binaries": {
            "asset": "bricksdr-1.0.0.zip",
            "prefixes": ("bin/", "lib/"),
        },
        "keep": ["meshcore-contacts.json",
                 "meshcore-channels.json", "favorites.json",
                 "state.json", "logs", "recordings", "maps"],
        "notes": "Offline map tiles (34 MB) are not in the "
                 "package; contacts/channels stay on the device.",
    },
    {
        "id": "brickrf", "name": "BrickCC1101", "version": "0.5.0",
        "description": "Sub-GHz CC1101 Flipper-style: Read, RAW, "
                       "Saved, Send, analyzer, rtl_433 sensors",
        "install_dir": "brickrf", "launcher_name": "BrickRF.sh",
        "launcher": launcher(
            "brickrf", "brickrf.py",
            "export PYTHONPATH=/userdata/system/apps/brickrf"
            "/lib:$PYTHONPATH\n"),
        "source": os.path.join(ROOT, "apps", "brickcc1101"),
        "include": ["brickrf.py", "brickrf", "lib", "README.md"],
        "keep": ["captures", "saved"],
        "notes": "0.5.0: mega-app stage 1 look+animations - vector icon tiles with breathing selection, board/CC1101 status in header, Read RSSI bar + fresh-frame flash + radar, Analyzer live bars + peak hold + waterfall history + strongest marker, Send wave animation with repeat counter, optional confirmation beep in Settings (off default), screen fade transitions; animations throttled ~10fps, decode throttle kept. 0.4.4: Flipper-style rich signal screen (protocol/bits/freq/preset, Key, Yek bit-reversed, Sn/Btn, Te, GT Te*N, repeats, RSSI, last seen) with action tiles below; richer Read rows. 0.4.3: signals saved from Read are visible in Saved/Send again - the Princeton/EV1527 slash no longer creates a hidden captures/princeton/ subdir (safe filenames everywhere, startup migration flattens subdirs and rescues old-dir orphans, Saved/Send list recursively). 0.4.2: captures live outside the app dir (.brickhub/data) so Store updates never delete saved .sub files. 0.4.1: nRF24 removed from UI (menu/Help/status), dormant in firmware. 0.4.0: Read is a selectable signal list (one best protocol per frame, Princeton wins over CAME/SMC shadows), signal screen with Send/Save/Edit code/RAW/Delete tiles, hex editor, rolling display-only. 0.3.6: decode throttled to 4x/s, buffer capped 2000, shared decode results (0.3.5 hang fix). 0.3.5: static decoder library (CAME/Nice/Linear/HT12X/SMC5326/GateTX/Doitrand/PT2262, rolling recognition read-only). 0.3.4: Princeton/EV1527 decoder fixed (sync after bits, repeats), noise filter, AM270 default. 0.3.3: Read/RAW/Sensors auto-start listening like "
                 "Flipper Sub-GHz Read (A pause/resume, start retry). "
                 "0.3.2: USB reconnect no longer fights over CDC "
                 "interfaces (Errno 16/5), D-pad hat fix, lower CPU. "
                 "0.3.1: dedicated Send screen (transmit saved .sub "
                 "x3, TX status). 0.3: Flipper-style screens, presets "
                 "AM650/AM270/FM476/FM238, rtl_433 sensors, timing "
                 "tuner, add manually. Simulator without the board.",
    },
    {
        "id": "brickcsi", "name": "BrickCSI", "version": "0.1.0",
        "description": "WiFi CSI motion/presence sensing on the "
                       "ESP32-S3 board (firmware 0.3.0), on demand only",
        "install_dir": "brickcsi", "launcher_name": "BrickCSI.sh",
        "launcher": launcher(
            "brickcsi", "brickcsi.py",
            "export PYTHONPATH=/userdata/system/apps/brickcsi"
            "/lib:$PYTHONPATH\n"),
        "source": os.path.join(ROOT, "apps", "brickcsi"),
        "include": ["brickcsi.py", "brickcsi", "lib", "README.md"],
        "keep": ["settings.json"],
        "notes": "0.1.0: Start/Stop CSI only on demand, live motion "
                 "graph + PRESENT/CLEAR, Settings with SSID scan, "
                 "on-screen keyboard, channel/ping/threshold; "
                 "password in settings.json chmod 600 on device only. "
                 "Needs board firmware 0.3.0; simulator otherwise.",
    },
    {
        "id": "brickesp", "name": "BrickESP", "version": "0.1.0",
        "description": "ESP32-S3 board toolbox (firmware 0.4.0): "
                       "BLE/Wi-Fi scan, LED, temperature, OTA, "
                       "ESP-NOW chat, on demand only",
        "install_dir": "brickesp", "launcher_name": "BrickESP.sh",
        "launcher": launcher(
            "brickesp", "brickesp.py",
            "export PYTHONPATH=/userdata/system/apps/brickesp"
            "/lib:$PYTHONPATH\n"),
        "source": os.path.join(ROOT, "apps", "brickesp"),
        "include": ["brickesp.py", "brickesp", "lib", "README.md"],
        "keep": ["settings.json"],
        "notes": "0.1.0: BLE/Wi-Fi scan with channel load chart, "
                 "board LED presets/modes, temperature stream, "
                 "OTA update (two-step confirm), ESP-NOW chat; "
                 "everything only on explicit Start. OTA "
                 "password in settings.json chmod 600 on device "
                 "only. Needs board firmware 0.4.0; labeled "
                 "SIMULATOR otherwise. Board LED pin GPIO48 "
                 "not yet verified on hardware.",
    },
    {
        "id": "brickterm", "name": "BrickTerm", "version": "0.4.0",
        "description": "Diagnostic terminal + package GUI: "
                       "install/update/uninstall, Entware tools",
        "install_dir": "brickterm", "launcher_name": "BrickTerm.sh",
        "launcher": launcher("brickterm", "brickterm.py"),
        "source": os.path.join(ROOT, "apps", "brickterm"),
        "include": ["brickterm.py", "brickterm", "README.md"],
        "keep": ["history.json"],
        "notes": "0.4.0: A on an installed Entware package opens its app screen (info, binaries, dedicated GUI actions for recommended tools, run with arguments live, help, uninstall). 0.3.1: package status moved to a reserved band above footer hints, lists/progress/keyboard no longer overlap it. 0.3.0: Entware A installs Entware itself "
                 "(ext4 loop image on /opt) then the package; "
                 "full Entware catalogue with on-screen search, "
                 "attack tools excluded; errors stay on screen. "
                 "0.2.0: Packages GUI. 0.1.0: terminal.",
    },
    {
        "id": "brickmesh", "name": "BrickMesh", "version": "1.0.0",
        "description": "MeshCore off-grid chat, GPS radar, "
                       "offline map, firmware flasher",
        "install_dir": "BrickMesh",
        "launcher_name": "BrickMesh.sh",
        "launcher": ("#!/bin/bash\n"
                     "# BrickMesh for Ports, installed by "
                     "BrickHub.\n"
                     "exec /bin/sh /userdata/system/apps/"
                     "BrickMesh/launch.sh\n"),
        "source": os.path.join(ROOT, "apps", "brickmesh"),
        "include_glob": ["*.py"],
        "include": ["launch.sh", "config.json", "settings.json",
                    "firmware_catalog.json", "README.md"],
        "keep": ["settings.json", "ble_config.json",
                 "chat_history.json", "contacts_import.txt",
                 "tiles", "lib", "firmware"],
        "notes": "Code only: the big lib/, firmware/ and tiles/ "
                 "folders stay on the device (keep list) and are "
                 "not in the package.",
    },
    {
        "id": "brickarchive", "name": "BrickArchive",
        "version": "2.2.0",
        "description": "Archive.org, Homebrew Hub and MAMEDev "
                       "game browser and downloader",
        "install_dir": "BrickArchive",
        "launcher_name": "BrickArchive.sh",
        "launcher": launcher("BrickArchive", "brickarchive.py"),
        "source": os.path.join(ROOT, "apps", "brickarchive"),
        "include": ["brickarchive.py", "brickarchive",
                    "BrickArchive.sh", "README.md",
                    "PRZYCISKI-BRICK.md"],
        "keep": [".ia_auth.json", "brickarchive.log"],
        "notes": "2.1: list scrolling fixed (highlight "
                 "always visible), every result shows "
                 "system, source, size and roms/<system>; "
                 "Y opens details with year and description.",
    },
    {
        "id": "brickgps", "name": "BrickGPS", "version": "1.1.0",
        "description": "u-blox USB GPS: live position, map, "
                       "background track logger",
        "install_dir": "BrickGPS",
        "launcher_name": "BrickGPS.sh",
        "launcher": ("#!/bin/bash\n"
                     "# BrickGPS for Ports, installed by "
                     "BrickHub.\n"
                     "exec /bin/sh /userdata/system/apps/"
                     "BrickGPS/launch.sh\n"),
        "source": os.path.join(ROOT, "apps", "brickgps"),
        "include": ["brickgps.py", "launch.sh", "config.json"],
        "keep": ["tracks", "tiles", "brickgps.log"],
        "notes": "Needs a u-blox USB GPS; tracks and map tiles "
                 "stay on the device. Exit is SELECT+START "
                 "(or hold MENU 2 s).",
    },
]

# --- BrickDeck split into small apps (2026-12-24) -------------
# Every former BrickDeck module is its own BrickHub app with the
# shared miniapp runner (tile menu, evdev input, SELECT+START
# exit). Module 027 (BrickStore) is intentionally not an app:
# BrickHub itself is the store now. BrickDeck as a whole left
# the catalog; its sources stay in ~/workspace/brickdeck.
DECK = os.path.join(ROOT, "apps", "micro")
MINI_APPS = [
    # id, name, module file, plain description, extra, keep
    ("brickclock", "BrickClock", "001_mod_clock.py",
     "Desk clock, weather and MZK departures", ["transit"],
     ["transit_config.json", "stops_cache.json"]),
    ("bricktransit", "BrickTransit", "002_mod_mzk_map.py",
     "Gorzow live transit map, vehicles on GPS", ["transit"],
     ["transit_config.json"]),
    ("brickrain", "BrickRain", "003_mod_rain.py",
     "Pixel weather scene, Open-Meteo (not a radar)", [], []),
    ("brickair", "BrickAir", "004_mod_air_radar.py",
     "Aircraft ADS-B and ISS position", [], []),
    ("brickmarine", "BrickMarine", "005_mod_marine.py",
     "Ships AIS live, Digitraffic Finland", [], []),
    ("brickblitz", "BrickBlitz", "006_mod_blitz.py",
     "Lightning strikes radar (Blitzortung)", [], []),
    ("bricksky", "BrickSky", "007_mod_sky.py",
     "Planetarium and current ISS position", [], []),
    ("brickspace", "BrickSpace", "008_mod_space.py",
     "NOAA space weather and aurora", [], []),
    ("brickcrypto", "BrickCrypto", "009_mod_crypto.py",
     "Cipher and Enigma lab", [], []),
    ("brickseismo", "BrickSeismo", "010_mod_seismo.py",
     "Earthquakes USGS live", [], []),
    ("bricksurvival", "BrickSurvival", "011_mod_survival.py",
     "Survival and off-grid manual", ["data"],
     ["data/survival/custom"]),
    ("brickflipper", "BrickFlipper", "012_mod_flipper.py",
     "Flipper Zero companion screen", [], []),
    ("brickpwngotchi", "BrickPwngotchi",
     "013_mod_pwngotchi.py", "Pwnagotchi companion screen",
     [], []),
    ("brickradio", "BrickRadio", "014_mod_radio.py",
     "Internet radio, real PCM level meter", [], []),
    ("bricknetscan", "BrickNetScan", "015_mod_netscan.py",
     "LAN discovery and port recon", [], []),
    ("brickradar", "BrickRadar", "016_mod_radar.py",
     "BLE devices radar", [], []),
    ("brickwifi", "BrickWiFi", "017_mod_wifi.py",
     "Wi-Fi scan and channel occupancy", [], []),
    ("brickpinouts", "BrickPinouts", "018_mod_pinouts.py",
     "Hardware pinouts cheat-sheet", [], []),
    ("brickcalc", "BrickCalc", "019_mod_calc.py",
     "CIDR, subnet and hacker utils", [], []),
    ("brickqr", "BrickQR", "020_mod_qr.py",
     "QR and barcode generator", [], []),
    ("bricksandbox", "BrickSandbox", "021_mod_sandbox.py",
     "Powder and physics sandbox", [], []),
    ("brickhass", "BrickHass", "022_mod_hass.py",
     "Home Assistant controller (needs your HA)", ["transit"],
     ["transit_config.json"]),
    ("brickuart", "BrickUART", "023_mod_uart.py",
     "UART serial monitor", [], []),
    ("brickcamera", "BrickCamera", "024_mod_camera.py",
     "USB borescope and camera viewer", [], ["captures"]),
    ("brickdiag", "BrickDiag", "025_mod_diag.py",
     "Hardware diagnostics and button test", [], []),
    ("bricksystem", "BrickSystem", "026_mod_system.py",
     "System telemetry: CPU, RAM, battery", [], []),
]


def mini_files(app_id, name, module_file, description, extra):
    """Explicit (path, arcname, content) list for a mini app."""
    files = [
        (os.path.join(DECK, "miniapp.py"), app_id + ".py", None),
        (None, "app.json", json.dumps(
            {"id": app_id, "name": name,
             "module": module_file[:-3],
             "description": description}, indent=1).encode()),
        (None, "settings.json",
         b'{\n    "locale": "auto",\n'
         b'    "theme": "cyber_dark"\n}\n'),
        (None, "icon.png", _png_1x1()),
        (os.path.join(DECK, "modules", "__init__.py"),
         "modules/__init__.py", None),
        (os.path.join(DECK, "modules", module_file),
         "modules/" + module_file, None),
    ]
    for folder in ("core", "locales"):
        for base, dirs, filenames in os.walk(
                os.path.join(DECK, folder)):
            dirs[:] = sorted(d for d in dirs
                             if d not in EXCLUDE_DIRS)
            for filename in sorted(filenames):
                if filename.endswith(EXCLUDE_SUFFIXES):
                    continue
                full = os.path.join(base, filename)
                files.append((full, os.path.relpath(full, DECK),
                              None))
    if "transit" in extra:
        files.append((os.path.join(DECK, "transit_config.json"),
                      "transit_config.json", None))
    if "data" in extra:
        for base, dirs, filenames in os.walk(
                os.path.join(DECK, "data")):
            dirs[:] = sorted(d for d in dirs
                             if d not in EXCLUDE_DIRS)
            for filename in sorted(filenames):
                full = os.path.join(base, filename)
                files.append((full, os.path.relpath(full, DECK),
                              None))
    return files


MINI_VERSIONS = {}
MINI_NOTES = {
    "brickclock": "1.2.1: departures start from the next "
                  "future course; past courses dropped, "
                  "after-midnight courses sorted as tomorrow "
                  "(was: morning courses shown first). ",
    "bricktransit": "1.2.1: rebuilt with the BrickClock "
                    "departure-order fix. ",
}

for _id, _name, _mod, _desc, _extra, _keep in MINI_APPS:
    APPS.append({
        "id": _id, "name": _name,
        "version": MINI_VERSIONS.get(_id, "1.3.0"),
        "description": _desc,
        "install_dir": _name, "launcher_name": _name + ".sh",
        "launcher": launcher(_name, _id + ".py"),
        "source": DECK,
        "files": mini_files(_id, _name, _mod, _desc, _extra),
        "keep": _keep + [_id + ".log"],
        "notes": MINI_NOTES.get(_id, "") + "1.3: full audit - real data only, no fake/simulated values, honest source and connection status, real battery/WiFi in header. 1.2: data-source info + visible connection indicator; BrickClock stop picker with favorites/search. 1.1: readable fonts (16-32 px), layouts rebuilt. Former BrickDeck module, now its own app. "
                 "Tile menu, MENU back to tiles, exit "
                 "SELECT+START (or hold MENU 2 s).",
    })


def release_binary_files(app):
    """(None, arcname, bytes) for bin/lib from a release asset.

    Downloads RAW + asset into .cache/ once, then extracts the
    entries under the configured prefixes. Fails loudly: a
    BrickSDR package without its binaries is useless.
    """
    spec = app["release_binaries"]
    cache = os.path.join(ROOT, ".cache")
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, spec["asset"])
    if not os.path.isfile(path):
        import urllib.request
        url = RAW + spec["asset"]
        print("  fetching binaries:", url)
        with urllib.request.urlopen(url) as response, \
                open(path + ".part", "wb") as out:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(path + ".part", path)
    files = []
    with zipfile.ZipFile(path) as zf:
        for name in sorted(zf.namelist()):
            if name.startswith(spec["prefixes"]) \
                    and not name.endswith("/"):
                files.append((None, name, zf.read(name)))
    if not files:
        raise SystemExit(
            "no %s entries in %s" % (spec["prefixes"], path))
    return files


def collect(app):
    if app.get("files"):
        return [(path, arc, content)
                for path, arc, content in app["files"]]
    files = []  # (abs path, arcname, content)
    source = app["source"]
    names = list(app.get("include", []))
    for pattern in app.get("include_glob", []):
        import glob
        names += sorted(os.path.basename(p) for p in
                        glob.glob(os.path.join(source, pattern)))
    for name in names:
        path = os.path.join(source, name)
        if os.path.isfile(path):
            files.append((path, name, None))
        elif os.path.isdir(path):
            for base, dirs, filenames in os.walk(path):
                dirs[:] = sorted(d for d in dirs
                           if d not in EXCLUDE_DIRS)
                for filename in sorted(filenames):
                    if filename.endswith(EXCLUDE_SUFFIXES):
                        continue
                    full = os.path.join(base, filename)
                    arc = os.path.relpath(full, source)
                    files.append((full, arc, None))
        elif app.get("release_binaries") and name in (
                "bin", "lib"):
            pass  # release-asset fallback below covers it
        else:
            print("  ! missing:", path)
    if app.get("release_binaries"):
        have = {arc for _path, arc, _content in files}
        prefixes = app["release_binaries"]["prefixes"]
        # Repo copies win: only fetch the release asset when
        # some prefix (bin/ or lib/) is absent from source.
        if not all(any(arc.startswith(prefix) for arc in have)
                   for prefix in prefixes):
            files += [entry
                      for entry in release_binary_files(app)
                      if entry[1] not in have]
            files.sort(key=lambda entry: entry[1])
    return files


def build(app):
    manifest = {k: app[k] for k in
                ("id", "name", "version", "description",
                 "install_dir", "launcher_name", "launcher",
                 "keep", "notes")}
    package_name = "%s-%s.zip" % (app["id"], app["version"])
    package_path = os.path.join(ROOT, "packages", package_name)
    os.makedirs(os.path.dirname(package_path), exist_ok=True)
    files = collect(app)
    with zipfile.ZipFile(package_path, "w",
                         zipfile.ZIP_STORED) as zf:
        for full, arc, content in files:
            info = zipfile.ZipInfo(arc, date_time=(2026, 12, 24,
                                                   0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o755 << 16 if \
                arc.endswith(".sh") or "/bin/" in arc or \
                arc.startswith("bin/") else 0o644 << 16
            if content is not None:
                zf.writestr(info, content)
            else:
                with open(full, "rb") as f:
                    zf.writestr(info, f.read())
        info = zipfile.ZipInfo("brickhub-manifest.json",
                               date_time=(2026, 12, 24, 0, 0, 0))
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, json.dumps(manifest, indent=1))
    data = open(package_path, "rb").read()
    entry = dict(manifest)
    entry["url"] = RAW + package_name
    entry["size"] = len(data)
    entry["sha256"] = hashlib.sha256(data).hexdigest()
    print("%-10s %6.1f KB  %d files  %s" %
          (app["id"], len(data) / 1024.0, len(files) + 1,
           package_name))
    return entry



INSTALLER_LAUNCHER = """#!/bin/bash
# BrickHub installer/launcher for Ports (Trimui Brick / Knulli).
# First run copies the bundled hub into /userdata/system/apps,
# later runs just launch it. Updates happen inside BrickHub.
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST=/userdata/system/apps/brickhub
mkdir -p "$DEST"
if [ ! -f "$DEST/.installed-1.5.6" ]; then
  cp -r "$HERE/brickhub-app/." "$DEST/"
  touch "$DEST/.installed-1.5.6"
fi
cd "$DEST" || exit 1
exec python3 "$DEST/brickhub.py" >> "$DEST/brickhub.log" 2>&1
"""

INSTALLER_README = """BrickHub 1.5.6 - install
========================

1. Unzip BrickHub.zip into roms/ports on the SD card.
   You should get BrickHub.sh and a brickhub-app folder.
2. On the Trimui Brick (Knulli) open Ports -> BrickHub.
   First run installs the hub; pick apps in the Store tab.
3. Updates and uninstalls happen inside BrickHub.

Only BrickHub shows in Ports; every other app launches
from inside the hub. Catalog and packages come from
github.com/kawaczek/BrickHub releases.
"""


def build_installer():
    """BrickHub.zip: unzip into roms/ports, run from Ports."""
    path = os.path.join(ROOT, "BrickHub.zip")
    hub = os.path.join(ROOT, "hub")
    files = [(None, "BrickHub.sh",
              INSTALLER_LAUNCHER.encode()),
             (None, "README-INSTALL.txt",
              INSTALLER_README.encode())]
    for name in ("brickhub.py", "brickhub"):
        full = os.path.join(hub, name)
        if os.path.isfile(full):
            files.append((full, "brickhub-app/" + name, None))
        else:
            for base, dirs, filenames in os.walk(full):
                dirs[:] = sorted(
                    d for d in dirs if d not in EXCLUDE_DIRS)
                for filename in sorted(filenames):
                    if filename.endswith(EXCLUDE_SUFFIXES):
                        continue
                    f = os.path.join(base, filename)
                    files.append(
                        (f, "brickhub-app/"
                         + os.path.relpath(f, hub), None))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        for full, arc, content in files:
            info = zipfile.ZipInfo(arc, date_time=(2026, 12, 24,
                                                   0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = (0o755 if arc.endswith(".sh")
                                  else 0o644) << 16
            zf.writestr(info, content if content is not None
                        else open(full, "rb").read())
    print("installer BrickHub.zip %d files %d bytes"
          % (len(files), os.path.getsize(path)))


def main():
    entries = [build(app) for app in APPS]
    build_installer()
    catalog = {"name": "BrickHub catalog", "apps": entries}
    with open(os.path.join(ROOT, "catalog.json"), "w") as f:
        json.dump(catalog, f, indent=1)
    # LAN mirror catalog: same entries, package URLs on leszy.
    # BrickHub refresh falls back to this when GitHub is not
    # reachable (or the repo does not exist yet).
    lan = json.loads(json.dumps(catalog))
    for entry in lan["apps"]:
        entry["url"] = entry["url"].replace(
            RAW, "http://192.168.1.205:8899/packages/")
    with open(os.path.join(ROOT, "catalog-lan.json"), "w") as f:
        json.dump(lan, f, indent=1)
    print("catalog.json + catalog-lan.json:", len(entries),
          "apps")


if __name__ == "__main__":
    main()
