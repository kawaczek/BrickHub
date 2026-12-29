#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickTerm - thin launcher, app lives in brickterm/ package."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickterm.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
