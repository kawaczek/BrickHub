# -*- coding: utf-8 -*-
"""BrickESP — package entry point: python3 -m brickesp"""
import sys

from .app import BrickESP
from .config import SELFTEST


def main():
    if SELFTEST:
        from .selftest import run_selftest
        return run_selftest()
    app = BrickESP()
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
