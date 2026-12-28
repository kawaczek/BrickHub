# -*- coding: utf-8 -*-
"""BrickESP — ESP32-S3 board toolbox for the Trimui Brick
(Knulli, 1024x768), modular like BrickCSI/BrickRF:

  config.py     constants, paths, colors, USB IDs, LED presets
  protocol.py   JSON-lines wire protocol, firmware 0.4.0 (pure)
  transport.py  userspace USB CDC (pyusb) + labeled simulator + client
  settings.py   settings.json (chmod 600, password masked)
  scan.py       BLE deduplication, channel chart, temp history
  input.py      evdev D-pad/buttons (hat -1/0/1 and ABS_X/Y)
  icons.py      vector tile icons
  ui.py         pygame screen drawing (measured footer, charts)
  app.py        loop, screens, buttons
  selftest.py   verification over SSH (screenshots, footer widths)
"""
