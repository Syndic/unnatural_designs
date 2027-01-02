"""Build macOS app bundles for the workbench tools that need a privacy permission.

README.md says why they have to be bundles. Runs on the macOS host.
"""

import argparse
import plistlib
import subprocess
from pathlib import Path


def build_app(outdir: Path, name: str, usage_key: str, usage_text: str, source: Path) -> None:
    """Compile a Swift source into `<outdir>/<name>.app`, ad-hoc signed, and print its path.

    The bundle declares one privacy usage key, whose text macOS shows when it asks for permission.
    """
    app = outdir / f"{name}.app"
    executable = app / "Contents" / "MacOS" / name
    executable.parent.mkdir(parents=True, exist_ok=True)
    info = {
        "CFBundleIdentifier": f"local.unnatural-designs.workbench.{name.lower()}",
        "CFBundleName": name,
        "CFBundleExecutable": name,
        "CFBundlePackageType": "APPL",
        "LSUIElement": True,
        usage_key: usage_text,
    }
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    # S603, S607: Apple's own tools, found on PATH, given only paths the caller chose.
    subprocess.run(["swiftc", "-O", source, "-o", executable], check=True)  # noqa: S603, S607
    subprocess.run(["codesign", "--force", "-s", "-", app], check=True)  # noqa: S603, S607
    print(app, flush=True)


def main(sources: dict[str, Path], usage_key: str, usage_text: str) -> None:
    """Build one bundle per `{name: source}` into the `<outdir>` the command line names."""
    parser = argparse.ArgumentParser()
    parser.add_argument("outdir", type=Path)
    outdir = parser.parse_args().outdir
    for name, source in sources.items():
        build_app(outdir, name, usage_key, usage_text, source)
