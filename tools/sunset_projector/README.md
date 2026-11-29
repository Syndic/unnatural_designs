# Sunset projector command-line tool

Controls the "Sunset lights" projector from a Mac or a Linux machine: power, colour, brightness,
scenes, effect speed, timers, clock sync, and reading the device's state. It is a thin front end
over [`//libs/sunset_projector`](../../libs/sunset_projector/README.md); the protocol itself is in
that library's [`PROTOCOL.md`](../../libs/sunset_projector/PROTOCOL.md).

## Running it

It needs a machine with a Bluetooth radio, so it runs on the host, not in the devcontainer (Docker
Desktop's VM has no Bluetooth).

- **macOS** grants Bluetooth access to the app that started the tool. Run from a terminal, that's
  the terminal, so the first run asks once on its behalf (for example, "Ghostty would like to use
  Bluetooth") and the tool is an ordinary binary. Started by an app that doesn't declare
  `NSBluetoothAlwaysUsageDescription`, the process is killed instead; to run it from such an app,
  wrap it in a minimal `.app` bundle that declares the key and launch it with `open`.
- **Linux** reaches Bluetooth through BlueZ over D-Bus, so the user needs D-Bus access to BlueZ
  (on most distributions, membership of the `bluetooth` group).
