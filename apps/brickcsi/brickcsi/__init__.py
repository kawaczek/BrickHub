# -*- coding: utf-8 -*-
"""BrickCSI — Wi-Fi CSI presence/motion sensing for the Trimui
Brick (Knulli, 1024x768), modular like BrickRF/BrickMesh:

  config.py     constants, paths, colors, USB IDs
  protocol.py   JSON-lines wire protocol (pure, testable)
  transport.py  userspace USB CDC (pyusb) + labeled simulator + client
  settings.py   settings.json (chmod 600, password masked)
  presence.py   motion smoothing + PRESENT/CLEAR hysteresis
  input.py      evdev D-pad/buttons (hat -1/0/1 and ABS_X/Y)
  icons.py      vector tile icons
  ui.py         pygame screen drawing (measured footer, chart)
  app.py        loop, screens, buttons
  selftest.py   verification over SSH (screenshots, footer widths)
"""
