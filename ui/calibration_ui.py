#!/usr/bin/env python3
"""
Grid calibration: the same wizard as continuous_calibration_ui.py, but the dot
only holds on a 3×3 grid per monitor (no sweeps). Quicker, slightly less accurate.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from ui.continuous_calibration_ui import main

if __name__ == "__main__":
    sys.exit(main(["--mode", "grid", *sys.argv[1:]]))
