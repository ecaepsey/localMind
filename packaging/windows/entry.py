"""PyInstaller entry point of LocalMind.exe (see localmind.desktop.launcher)."""

import sys

from localmind.desktop.launcher import main

if __name__ == "__main__":
    sys.exit(main())
