#!/usr/bin/env python3
"""Explicit local bulk detection entry point (not part of periodic scanning)."""
from pathlib import Path
from pictureframe.detection_driver import main

if __name__ == '__main__':
    raise SystemExit(main(Path(__file__).resolve().parent))
