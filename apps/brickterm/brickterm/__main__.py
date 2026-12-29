# -*- coding: utf-8 -*-
import os
import sys

if os.environ.get("BRICKTERM_SELFTEST") == "1":
    from .selftest import main
else:
    def main():
        from .app import App
        return App().run()

if __name__ == "__main__":
    sys.exit(main())
