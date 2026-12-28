#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickArchive — thin launcher. The app lives in the brickarchive/ package
(config, led, ui, app, selftest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickarchive.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
