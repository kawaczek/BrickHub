# BrickCC1101

Sub-GHz radio for the **Trimui Brick** ("cegła"): a CC1101 module on an
**ESP32-S3** bridge board plugged into the Brick over USB-C, with a
Flipper-style gamepad GUI on the Brick's 1024×768 screen. Like
Flipper Zero's Sub-GHz app, but on a bigger colour screen and in one
place: Read, RAW capture, Saved, Send, Frequency Analyzer, Sensors
(rtl_433), Add Manually and Timing Tuner.

**Status: working on real hardware** (2026-12-27). App **0.5.0**,
firmware **0.4.0** (adds the BrickESP board toolbox: BLE/Wi-Fi scan,
board LED, temperature, OTA update and ESP-NOW chat, all on demand;
0.3.0 added on-demand WiFi CSI for BrickCSI; CC1101 unchanged).
Firmware 0.4.0 is built but not yet verified on the board — the LED
pin (GPIO48) in particular is unverified. Verified live: a Princeton/EV1527 433.92 MHz
remote decoded on the Brick exactly as on a Flipper Zero
(Key/Sn/Btn/Te/GT), RSSI, `.sub` save/replay.

## Features

- **Read** — auto-listening signal list (no button press needed).
  Decoded signals are selectable rows; A opens details
  (Key, Yek, Sn/Btn, Te, GT, repeats, RSSI) and actions:
  **Send** x3, **Save .sub**, **Edit code**, **RAW timings**, Delete.
  Noise is filtered (sync gap + repeat validation), so a quiet band
  shows zero frames instead of a pile of timings.
- **Static protocol decoders** (decode/display): Princeton/EV1527
  24bit, PT2262, CAME 12/24bit, Nice Flo 12bit, Linear 10bit,
  HT12X 12bit, SMC5326 25bit, Gate TX 24bit, Doitrand 37bit,
  plus generic PWM/Manchester/PPM frame analysis.
- **Rolling-code protocols** (Chamberlain, Hormann, FAAC SLH,
  AN-Motors) are **recognised and displayed only** — see Boundary.
- **Read RAW** — raw timing capture, Flipper `.sub` export.
- **Saved / Send** — library of saved `.sub` files, replay of own
  static codes x3 at the frequency/preset stored in the file.
- **Frequency Analyzer** — RSSI sweep with peak hold and waterfall.
- **Sensors (rtl_433)** — capture at 433.92 MHz and decode weather
  sensors etc. with rtl_433 (pulse-data `.ook` pipeline).
- **Add Manually** — build your own static EV1527 code, save/send.
- **Timing Tuner** — measured short/long/gap vs protocol definitions.
- Presets: **AM650 / AM270** (OOK), **FM476 / FM238** (2-FSK);
  frequencies 315 / 433.92 / 868.35 MHz, optional hopping.
- No board on USB? The app falls back to a clearly labelled
  **simulator** (demo data, never presented as measurement).

## Boundary

Receive, analyse, decode-for-display and replay of **own static
codes** only. No rolling-code emulation, counter increment,
brute force, jamming, or car-key decryption/generation. Rolling-code
frames are shown as name/structure only, with Send/Edit disabled.

## Hardware

- Trimui Brick running Knulli (Linux). Knulli has no `cdc_acm`
  kernel driver, so the app speaks USB CDC from userspace via
  pyusb (vendored in `lib/`, BSD-licensed PyUSB).
- ESP32-S3-N8R2 dev board (native USB-C port), firmware in
  `firmware/` (PlatformIO, Arduino framework). JSON-lines protocol
  over USB CDC; timings in Flipper RAW convention (signed µs).
- CC1101 module: Ebyte **E07-M1101D 433M** with SMA antenna.
  **3.3 V only — 5 V destroys the module.**

### Wiring (as built and verified)

Dupont colours used in the reference build:

| Colour | ESP32-S3 | E07 pin | Signal |
|--------|----------|---------|--------|
| black  | GND      | 1 | GND |
| white  | 3V3      | 2 | VCC (3.3 V only!) |
| yellow | GPIO 14  | 3 | GDO0 — RX data + TX data (async serial) |
| green  | GPIO 10  | 4 | CSN |
| grey   | GPIO 12  | 5 | SCK |
| purple | GPIO 11  | 6 | MOSI |
| blue   | GPIO 13  | 7 | MISO |
| orange | GPIO 15  | 8 | GDO2 (wired, currently unused) |

E07 orientation: component side facing you, SMA at the bottom —
edge row left→right reads **7, 5, 3, 1**, inner row **8, 6, 4, 2**.
Check neighbouring pins for shorts with a multimeter before first
power. Fit a 433 MHz antenna before transmitting.

Note: capture runs on **GDO0** (firmware ≥0.2.1). In the reference
build the GDO2 line never toggled, so RX data and TX data share
GDO0 — which the CC1101 async-serial mode supports.

Self-test: every `ping` reports CC1101 PARTNUM/VERSION
(healthy: `0x00`/`0x14`) and raw GDO0/GDO2 levels.

## Install

### Firmware (ESP32-S3)

```sh
cd firmware
pio run                 # build
pio run -t upload       # flash over the native USB port
```

If upload does not start: hold **BOOT**, tap **RESET**, release
BOOT, retry. Check with `{"cmd":"ping"}` on the CDC serial port —
expect `"cc1101":true`.

### Brick app

On the Brick the app is distributed through **BrickHub**
(catalog id `brickrf`, launcher `BrickRF.sh`, display name
BrickCC1101); only BrickHub shows in Ports, apps launch from inside
it. Saved `.sub` files live outside the app folder
(`/userdata/system/apps/.brickhub/data/brickrf/captures`) so updates
never delete them.

Manual install: copy this repo to the Brick, keep `lib/` next to
`brickrf.py`, and run `BrickRF.sh` (Python 3 + pygame required).
Desktop/simulator run:

```sh
python3 brickrf.py
```

## Screenshots

Selftest renders every screen to PNG (simulator data):

```sh
BRICKRF_SELFTEST=1 python3 -m brickrf   # writes selftest/*.png
```

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Includes a fixture of real Princeton timings captured from hardware.

## Layout

- `brickrf/` — Brick app (config, protocol, transport, decoder,
  subfile, rtl433, ui, app, selftest)
- `firmware/` — ESP32-S3 PlatformIO project (`src/`, `platformio.ini`)
- `tests/` — unit tests
- `lib/` — vendored PyUSB (BSD)
- `BrickRF.sh`, `brickrf.py` — launchers

GUI rules: tile menus, large fonts, **B = back and never exits**,
only exit is **SELECT+START**, data source and connection state
always visible, real data or an honest "unavailable" message.
