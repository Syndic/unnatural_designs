#!/usr/bin/env bash
# Compile Swift sources into a minimal, ad-hoc-signed macOS app bundle that declares one privacy
# usage key. Launched with `open`, the bundle is its own responsible app for macOS's privacy checks,
# so the tool works even when started by an app that lacks the key; see README.md. Runs on the
# macOS host.
# Usage: macos_app.sh <outdir> <AppName> <usage-key> <usage-text> <source.swift>...
set -euo pipefail

if [[ $# -lt 5 ]]; then
  echo "usage: $0 <outdir> <AppName> <usage-key> <usage-text> <source.swift>..." >&2
  exit 64
fi
outdir="$1" name="$2" key="$3" text="$4"
shift 4
app="$outdir/$name.app"
id="local.unnatural-designs.workbench.$(tr '[:upper:]' '[:lower:]' <<<"$name")"
mkdir -p "$app/Contents/MacOS"
cat >"$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$id</string>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleExecutable</key><string>$name</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
  <key>$key</key><string>$text</string>
</dict></plist>
EOF
swiftc -O "$@" -o "$app/Contents/MacOS/$name"
codesign --force -s - "$app"
echo "$app"
