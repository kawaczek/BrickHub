#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickCSI — thin launcher. The whole app lives in the brickcsi/
package (config, protocol, transport, settings, presence, ui, app)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickcsi.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
