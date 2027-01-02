"""Build LightMeter.app into an output directory.

Runs on the macOS host, from the repository root:
  python3 -m workbench.light_meter.build <outdir>
"""

import argparse
from pathlib import Path

from workbench.macos_app import build_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("outdir", type=Path)
    build_app(
        parser.parse_args().outdir,
        "LightMeter",
        "NSCameraUsageDescription",
        "Measure light in the camera's view.",
        Path(__file__).with_name("capture.swift"),
    )
