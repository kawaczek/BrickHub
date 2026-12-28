# BrickHub

One home for the whole TrimUI Brick (Knulli) app ecosystem: the BrickHub
store/launcher and every app it installs. Only BrickHub itself shows in the
Ports menu; all other apps launch from inside the hub.

## Layout

| Path | What |
|---|---|
| `hub/` | BrickHub 1.5.5 — store, installer, launcher (tabs: favorites, installed, store) |
| `catalog.json` | App catalog the hub reads (35 apps) |
| `tools/` | Package builder for catalog zips |
| `apps/brickcc1101/` | BrickCC1101 0.5.0 — Sub-GHz CC1101 suite + ESP32-S3 bridge firmware |
| `apps/brickcsi/` | BrickCSI 0.1.0 — Wi-Fi CSI motion sensing (on demand only) |
| `apps/brickesp/` | BrickESP 0.1.0 — BLE/Wi-Fi scan, LED, temperature, OTA, ESP-NOW chat |
| `apps/bricksdr/` | BrickSDR 1.0.0 — RTL-SDR waterfall and decoders |
| `apps/brickled/` | BrickLED 1.0.1 — LED colors, effects, button assignments |
| `apps/brickarchive/` | BrickArchive 2.2.0 |
| `apps/brickgps/` | BrickGPS 1.1.0 |
| `apps/micro/` | 26 micro apps 1.3.0 (clock, transit, rain radar, air, marine, …) |

BrickMesh lives in its own repository:
[github.com/kawaczek/BrickMesh](https://github.com/kawaczek/BrickMesh).

## Install

1. Copy the BrickHub package to the device and open **BrickHub** from Ports.
2. In the Store tab pick apps to install; updates and uninstalls happen there too.
3. The catalog is fetched from this repository
   (`https://raw.githubusercontent.com/kawaczek/BrickHub/main/catalog.json`),
   with a LAN mirror as fallback during development.

Radio apps (BrickCC1101, BrickCSI, BrickESP) talk over USB to an ESP32-S3
bridge board with a CC1101 module; firmware sources are in
`apps/brickcc1101/firmware/` (PlatformIO). Everything radio-related runs only
on demand — nothing scans or transmits in the background.

Rolling-code signals are recognized and displayed only; static codes can be
saved, edited and replayed.

## Development

Each app is plain Python + pygame, tile menus, large fonts, B = back,
SELECT+START = exit. Screenshots are generated locally, not committed:
run an app's selftest (e.g. `BRICKRF_SELFTEST=1`) to render them.
User data (`captures/*.sub`, `settings.json`) never belongs in this repo.
