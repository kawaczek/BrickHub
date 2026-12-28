# BrickESP

ESP32-S3 **board toolbox** for the **Trimui Brick** ("cegła",
Knulli, 1024×768): the board (firmware **0.4.0**) talks JSON
lines over USB CDC; BrickESP gives it a tile-menu face for BLE /
Wi-Fi scanning, the board LED, temperature, OTA firmware update
and ESP-NOW chat.

App version **0.1.0**. Same house style as BrickCSI/BrickRF:
tile menu, large fonts, measured footer that never wraps,
**B = back (never exits)**, **SELECT+START** is the only way out.
Transport, input, icons, UI and settings are copied/adapted from
BrickCSI, including the vendored pyusb in `lib/`.

**Everything runs only on explicit Start.** Entering a screen
starts nothing; leaving a screen stops what it started
(`ble_scan_stop`, temp stream stop, `espnow_stop`). OTA has no
stop command — once started it runs on the board to the restart.

## Screens

- **Scan** — two tabs (left/right or X):
  - **BLE**: A starts/stops `ble_scan_start`; devices are
    deduplicated by MAC (a learned name is never erased by a
    later nameless advert), sorted strongest RSSI first, with
    `adv_type` and advert count; stale devices (>30 s) drop out.
  - **Wi-Fi**: A runs `wifi_scan`; network list (SSID, channel,
    RSSI, auth) plus a **channel 1–13 load chart** — bar height
    is overlap-weighted congestion (a network spills into ±4
    neighbouring channels), the number is APs exactly on that
    channel, dots mark the non-overlapping 1/6/11, and the
    quietest of 1/6/11 is called out.
- **LED** — 8 colour presets (swatches), mode
  **off/on/blink/auto**, brightness 0–100 % (scales r/g/b).
  Up/down picks the section, left/right changes it, **A sends**
  `led {r,g,b,mode}` to the board, X is a quick off. A preview
  circle shows the exact colour that will be sent.
- **Temp** — A starts/stops the temperature stream, X reads
  once, Y clears. Big current value, min/avg/max, history chart.
- **OTA** — settings rows: **SSID** (A picks from a `wifi_scan`
  list, X types manually), **password** (on-screen keyboard,
  always shown only as `****`, Y clears), **firmware URL**
  (keyboard), **Start OTA**. Starting is two-step: first A arms
  with the restart warning, second A sends
  `ota_start {ssid,password,url}`. Progress bar follows
  `{"type":"ota","pct"}`; errors are shown, not hidden.
  `ota_info` is requested on entering the screen (X refreshes)
  and displayed as-is. **The board downloads, flashes and
  restarts — do not unplug it during OTA.**
- **ESP-NOW Chat** — channel 1–13 (left/right, only while
  stopped; persisted in settings), A starts/stops ESP-NOW,
  X types a message on the keyboard (OK sends), Y clears.
  Received messages show MAC + RSSI; own messages are green.
  Sending while stopped keeps the text as a draft.
- **Help** — what each screen does and the button map.

Settings (SSID, password, OTA URL, ESP-NOW channel, LED
preset/mode/brightness, scan mode) live in `settings.json`
**next to the app, chmod 600** (it contains the password —
`.gitignore`d, do not commit it).

- **No board on USB?** A clearly labeled **SIMULATOR** with
  invented BLE devices, Wi-Fi networks, temperature wave, OTA
  progress and a "SIM peer" answering ESP-NOW messages. Demo
  data is never presented as a measurement.
- **Board without 0.4.0** (`info` without the
  `ble/led/temp/ota/espnow` fields): honest message —
  *"Flash firmware 0.4.0"* — and every Start refuses instead of
  pretending. A board with only some features keeps those.

## Controls

| Button | Action |
|---|---|
| D-pad | move / change value (hat −1/0/1 and ABS_X/Y, threshold 16000) |
| A | select / start-stop / send / type key |
| B | back — **never exits** |
| X | context: switch scan tab, LED off, read temp once, type SSID/message, delete key |
| Y | context: clear/rescan, clear password/history/chat, space |
| L1/R1 | switch scan tab / ESP-NOW channel −/+ |
| SELECT+START | exit (only way out; stops all streams first) |

## Protocol (JSON lines over USB CDC, firmware 0.4.0)

USB IDs: `303a:1001` (Espressif USB Serial/JTAG), `303a:0002`
(TinyUSB CDC); userspace pyusb from vendored `lib/`, Knulli has
no `cdc_acm` kernel driver.

Host → board:

```json
{"cmd":"ping"}
{"cmd":"ble_scan_start"}            {"cmd":"ble_scan_stop"}
{"cmd":"wifi_scan"}
{"cmd":"led","r":128,"g":0,"b":204,"mode":"blink"}
{"cmd":"temp"}
{"cmd":"temp_stream","action":"start"}   {"cmd":"temp_stream","action":"stop"}
{"cmd":"ota_info"}
{"cmd":"ota_start","ssid":"...","password":"...","url":"https://.../fw.bin"}
{"cmd":"espnow_start","channel":6}
{"cmd":"espnow_send","text":"hej"}
{"cmd":"espnow_stop"}
```

The password travels only inside the `ota_start` line to the
board; it is never logged and never shown unmasked.

Board → host:

```json
{"type":"info","fw":"BrickESP 0.4.0","csi":true,"ble":true,"led":true,"temp":true,"ota":true,"espnow":true}
{"type":"ble","mac":"AA:BB:CC:00:00:01","name":"Phone","rssi":-52,"adv_type":"ADV_IND"}
{"type":"wifi_scan","networks":[{"ssid":"...","rssi":-46,"channel":6,"auth":"WPA2"}]}
{"type":"led","r":128,"g":0,"b":204,"mode":"blink"}
{"type":"temp","celsius":36.5}
{"type":"ota","pct":42}
{"type":"ota_info","fw":"...","partition":"app0","free_kb":1536}
{"type":"espnow","mac":"AA:BB:CC:00:00:99","text":"hej","rssi":-58}
{"type":"error","cmd":"ota_start","error":"..."}
```

Tolerant parsing, for firmware variants: the BrickCSI-era
`csi_scan` reply shape (and streamed `csi_network`) is accepted
for Wi-Fi scans, and if `wifi_scan` is refused the app retries
once as `csi_scan`. Likewise, if `temp_stream {action}` is
refused it retries once as `temp_stream_start`/`temp_stream_stop`.
Acks `ble_scan_started/stopped`, `espnow_started/stopped/sent`
and `temp_stream {action}` are understood but not required.

## Layout

```
brickesp.py          thin launcher
BrickESP.sh          Ports launcher (app dir next to the script)
brickesp/
  config.py          constants, paths, colors, USB IDs, LED presets
  protocol.py        JSON-lines protocol 0.4.0 (pure, testable)
  transport.py       USB CDC (pyusb) + SIMULATOR + client
  settings.py        settings.json, chmod 600, masked password
  scan.py            BLE dedup, channel chart data, temp history
  input.py           evdev D-pad/buttons (from BrickCSI)
  icons.py  ui.py    tile icons, drawing, charts, keyboard
  app.py             screens, loop, buttons
  selftest.py        screenshots + footer width + start/stop checks
lib/usb/             vendored pyusb (copied from BrickCSI)
tests/               pytest/unittest tests (protocol, BLE dedup,
                     channel chart, settings, simulator, app)
selftest/            selftest screenshots
settings.json        created on the device (chmod 600, not in repo)
```

## Development (VM)

```sh
# tests (pytest collects them; unittest runs them too).
# pygame comes from the grainbrick venv on this VM:
~/workspace/cegla-grainbrick/venv/bin/python -m unittest discover -s tests -v
# with pytest available:  python3 -m pytest tests -v

# selftest screenshots (simulator, throwaway settings)
BRICKESP_SELFTEST=1 ~/workspace/cegla-grainbrick/venv/bin/python -m brickesp
# -> selftest/brickesp-selftest-{menu,scan,scan-wifi,led,temp,ota,chat,help}.png
```

Deployment to the cegła / BrickHub catalogue is done separately;
this tree is the app source only.
