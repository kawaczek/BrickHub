# -*- coding: utf-8 -*-
"""BrickCSI — package entry point: python3 -m brickcsi"""
import sys

from .app import BrickCSI
from .config import SELFTEST


def main():
    if SELFTEST:
        from .selftest import run_selftest
        return run_selftest()
    app = BrickCSI()
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
