#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickRF — thin launcher. The whole app lives in the brickrf/
package (config, protocol, transport, subfile, decoder, ui, app)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickrf.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
