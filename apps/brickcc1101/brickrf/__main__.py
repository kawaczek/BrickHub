# -*- coding: utf-8 -*-
"""BrickRF — package entry point: python3 -m brickrf"""
import sys

from .app import BrickRF
from .config import SELFTEST


def main():
    app = BrickRF()
    if SELFTEST:
        from .selftest import run_selftest
        return run_selftest(app)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
