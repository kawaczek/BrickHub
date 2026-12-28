# -*- coding: utf-8 -*-
"""BrickRF — CC1101 + nRF24 board for the Trimui Brick (Knulli,
1024x768), modular like BrickMesh/BrickSDR:

  config.py     constants, paths, bands, colors
  protocol.py   JSON-lines wire protocol (pure, testable)
  transport.py  userspace USB CDC (pyusb) + labeled simulator + client
  subfile.py    Flipper .sub RAW import/export
  decoder.py    EV1527/Princeton decoder for RAW timings
  ui.py         pygame screen drawing (measured auto-shrink footer)
  app.py        loop, screens, buttons
  selftest.py   verification over SSH (screenshots, footer widths)
"""
