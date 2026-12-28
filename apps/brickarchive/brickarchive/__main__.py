# -*- coding: utf-8 -*-
import os
import sys

from .config import SELFTEST


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if SELFTEST or "--selftest" in argv:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
        from .selftest import main as selftest_main
        out = argv[argv.index("--selftest") + 1] \
            if "--selftest" in argv and \
            len(argv) > argv.index("--selftest") + 1 else "selftest"
        return selftest_main(out)
    from .app import App
    return App().run()


if __name__ == "__main__":
    sys.exit(main())
