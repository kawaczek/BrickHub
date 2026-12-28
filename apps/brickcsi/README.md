# BrickCSI

Wi-Fi **CSI presence / motion sensing** for the **Trimui Brick**
("cegła", Knulli, 1024×768): an ESP32-S3 board (firmware **0.3.0**)
joins your Wi-Fi network, pings it and streams Channel State
Information summaries over USB CDC; BrickCSI charts the motion
signal and shows **PRESENT / CLEAR**.

App version **0.1.0**. Same house style as BrickRF/BrickMesh:
tile menu, large fonts, measured footer that never wraps,
**B = back (never exits)**, **SELECT+START** is the only way out.

## Features

- **Start/Stop CSI** tile — CSI runs only after an explicit Start;
  Stop (and leaving the app) sends `csi_stop` to the board.
- **Live** — motion line + `amp_var` line chart with the threshold
  marked, big **PRESENT/CLEAR** indicator (smoothed motion with
  hysteresis, so it does not flap), RSSI, samples/s, `amp_mean`,
  `amp_var`, ping interval. Redraws only on change plus a ~10 fps
  tick while the chart runs.
- **Settings**
  - **Wi-Fi SSID** — picked from a `csi_scan` network list
    (strongest first, channel taken over) or typed manually (X)
    when the firmware has no scan.
  - **Wi-Fi password** — typed on the cegła with an on-screen
    keyboard (D-pad + A, X delete, Y space, Aa shift). Always
    shown only as `****`, never logged, never in screenshots.
  - **Channel** Auto / 1–13, **ping interval** 20–1000 ms,
    **motion threshold** 0.05–0.95 (lower = more sensitive).
  - Stored in `settings.json` **next to the app, chmod 600**
    (it contains the password — `.gitignore`d, do not commit it).
- **Help** — what CSI sensing does and the button map.
- **No board on USB?** A clearly labeled **SIMULATOR** with a
  realistic motion wave (quiet → someone walks through → quiet).
  Demo data is never presented as a measurement.
- **Board without CSI** (`info` without `"csi": true`): honest
  message — *"Flash firmware 0.3.0 to enable CSI"* — and Start
  refuses instead of pretending.

## Controls

| Button | Action |
|---|---|
| D-pad | move / change value (hat −1/0/1 and ABS_X/Y, threshold 16000) |
| A | select / Start-Stop CSI / type key |
| B | back — **never exits** |
| X | type SSID manually / delete key / context action |
| Y | clear password / space / rescan |
| SELECT+START | exit (only way out; sends `csi_stop` first) |

## Protocol (JSON lines over USB CDC, firmware 0.3.0)

USB IDs: `303a:0002`, `303a:1001`, `2886:0059` (same board as
BrickRF; userspace pyusb from vendored `lib/`, Knulli has no
`cdc_acm` kernel driver).

Host → board:

```json
{"cmd":"ping"}
{"cmd":"csi_scan"}
{"cmd":"csi_start","ssid":"...","password":"...","channel":0,"ping_ms":100}
{"cmd":"csi_stop"}
```

`channel: 0` = auto. The password travels only inside the
`csi_start` line to the board.

Board → host:

```json
{"type":"info","fw":"BrickCSI 0.3.0","csi":true}
{"type":"csi_scan","networks":[{"ssid":"...","rssi":-48,"channel":6,"auth":"WPA2"}]}
{"type":"csi_started","ssid":"...","channel":6,"ping_ms":100}
{"type":"csi","t":1200,"rssi":-54,"amp_mean":18.5,"amp_var":3.2,"motion":0.42,"amp":[/* optional */]}
{"type":"csi_stopped"}
{"type":"error","cmd":"csi_start","error":"..."}
```

Streamed `{"type":"csi_network",...}` scan replies are accepted
too. `motion` is 0..1; PRESENT = smoothed motion ≥ threshold,
CLEAR again below 70 % of the threshold.

## Layout

```
brickcsi.py          thin launcher
BrickCSI.sh          Ports launcher (app dir next to the script)
brickcsi/
  config.py          constants, paths, colors, USB IDs
  protocol.py        JSON-lines protocol (pure, testable)
  transport.py       USB CDC (pyusb) + SIMULATOR + client
  settings.py        settings.json, chmod 600, masked password
  presence.py        motion smoothing + PRESENT/CLEAR hysteresis
  input.py           evdev D-pad/buttons (from BrickRF)
  icons.py  ui.py    tile icons, drawing, live chart, keyboard
  app.py             screens, loop, buttons
  selftest.py        screenshots + footer width check
lib/usb/             vendored pyusb (copied from BrickRF)
tests/               unit tests (protocol, settings, presence,
                     simulator, app navigation/lifecycle)
selftest/            selftest screenshots
settings.json        created on the device (chmod 600, not in repo)
```

## Development (VM)

```sh
# unit tests (pygame from the grainbrick venv on this VM)
~/workspace/cegla-grainbrick/venv/bin/python -m unittest discover -s tests -v

# selftest screenshots (simulator, throwaway settings)
BRICKCSI_SELFTEST=1 ~/workspace/cegla-grainbrick/venv/bin/python -m brickcsi
# -> selftest/brickcsi-selftest-{menu,live,settings,scan,keyboard,help}.png
```

Deployment to the cegła / BrickHub catalogue is done separately;
this tree is the app source only.
