"""Build BLEScan.app, BLEGatt.app and BLEPoke.app into an output directory.

Runs on the macOS host, from the repository root:
  python3 -m workbench.ble_probe.build <outdir>
"""

import argparse
from pathlib import Path

from workbench.macos_app import build_app

APPS = {"BLEScan": "scan.swift", "BLEGatt": "gatt.swift", "BLEPoke": "poke.swift"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("outdir", type=Path)
    outdir = parser.parse_args().outdir
    for name, source in APPS.items():
        build_app(
            outdir,
            name,
            "NSBluetoothAlwaysUsageDescription",
            "Probe Bluetooth Low Energy devices.",
            Path(__file__).with_name(source),
        )
