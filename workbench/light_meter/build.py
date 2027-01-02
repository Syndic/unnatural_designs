"""Build LightMeter.app into an output directory.

Runs on the macOS host, from the repository root:
  python3 -m workbench.light_meter.build <outdir>
"""

from pathlib import Path

from workbench.macos_app import main

if __name__ == "__main__":
    main(
        {"LightMeter": Path(__file__).with_name("capture.swift")},
        "NSCameraUsageDescription",
        "Measure light in the camera's view.",
    )
