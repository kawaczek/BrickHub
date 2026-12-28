#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickESP — thin launcher. The whole app lives in the brickesp/
package (config, protocol, transport, settings, scan, ui, app)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickesp.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
