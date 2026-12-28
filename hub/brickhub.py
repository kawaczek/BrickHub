#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrickHub entry point (Ports launcher runs this)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickhub.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
