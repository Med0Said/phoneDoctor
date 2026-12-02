"""PyInstaller entry point (python -m phonedoctor does the same)."""
import sys

from phonedoctor.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
