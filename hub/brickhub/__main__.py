# -*- coding: utf-8 -*-
import os
import sys

import pygame

from .config import SELFTEST


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        idx = argv.index("--selftest")
        out = argv[idx + 1] if idx + 1 < len(argv) else "selftest"
        os.environ["BRICKHUB_SELFTEST"] = "1"
        from . import selftest
        return selftest.main(out)
    pygame.init()
    pygame.font.init()
    from .app import App
    return App().run()


if __name__ == "__main__":
    sys.exit(main())
