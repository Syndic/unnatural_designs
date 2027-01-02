"""Build BLEScan.app, BLEGatt.app and BLEPoke.app into an output directory.

Runs on the macOS host, from the repository root:
  python3 -m workbench.ble_probe.build <outdir>
"""

from pathlib import Path

from workbench.macos_app import main

HERE = Path(__file__).parent

if __name__ == "__main__":
    main(
        {
            "BLEScan": HERE / "scan.swift",
            "BLEGatt": HERE / "gatt.swift",
            "BLEPoke": HERE / "poke.swift",
        },
        "NSBluetoothAlwaysUsageDescription",
        "Probe Bluetooth Low Energy devices.",
    )
