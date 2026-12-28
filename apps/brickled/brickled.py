#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickLED — thin launcher. The app lives in the brickled/ package
(config, led, ui, app, selftest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickled.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
