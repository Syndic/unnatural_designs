"""What a test needs to run a step's `run:` script: stub commands, the environment to find them, and
the outputs the step wrote.

For tests that play a workflow or composite action's shell rather than match its text.
"""

import os
import re
from pathlib import Path

# GitHub's two forms: `name=value`, and a heredoc whose delimiter the step chose.
_OUTPUT_RE = re.compile(
    r"^(?P<list>[\w-]+)<<(?P<end>.+)\n(?P<lines>(?:.*\n)*?)(?P=end)$"
    r"|^(?P<name>[\w-]+)=(?P<value>.*)$",
    re.M,
)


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


def read_outputs(output: Path) -> dict[str, str]:
    """The outputs a step wrote to `output`, as a later step reads them."""
    return {
        hit["list"] or hit["name"]: hit["lines"].removesuffix("\n") if hit["list"] else hit["value"]
        for hit in _OUTPUT_RE.finditer(output.read_text(encoding="utf-8"))
    }
