"""What a test needs to run a step's `run:` script: stub commands, and the environment to find them.

For tests that play a workflow or composite action's shell rather than match its text.
"""

import os
from pathlib import Path


def install_stub(bin_dir: Path, name: str, body: str) -> None:
    """Write `body` as the executable `name` in `bin_dir`."""
    stub = bin_dir / name
    stub.write_text(body, encoding="utf-8")
    stub.chmod(0o755)


def step_env(bin_dir: Path, output: Path, **extra: str) -> dict[str, str]:
    """This process's environment with `bin_dir` first on PATH, step outputs going to `output`, and
    `extra` on top.
    """
    return {
        **os.environ,
        # The bootstrap starts a test with it set, and under it `python3 -m` leaves the working
        # directory off sys.path, so a step's `meta` modules would not import.
        "PYTHONSAFEPATH": "",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "GITHUB_OUTPUT": str(output),
        **extra,
    }
