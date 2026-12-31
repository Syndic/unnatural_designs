"""Reads what renovate.json's custom managers extract from a file, for the tests that hold a pin to
being tracked: a pin no manager matches never moves, and Renovate reports nothing.
"""

import re


def renovate_regex(pattern: str) -> re.Pattern:
    """Compile a renovate.json regex, whose named groups are JS's, as a Python one."""
    return re.compile(re.sub(r"\(\?<(?=[A-Za-z_])", "(?P<", pattern))


def _selects(file_pattern: str, path: str) -> bool:
    """Whether a `managerFilePatterns` entry selects `path`. A glob is refused, not guessed at."""
    if len(file_pattern) < 2 or not (file_pattern[0] == file_pattern[-1] == "/"):
        raise ValueError(f"managerFilePatterns entry is not a /regex/: {file_pattern!r}")
    return bool(renovate_regex(file_pattern[1:-1]).search(path))


def extracted(config: dict, path: str, text: str) -> list[re.Match]:
    """Every match of every custom manager that reads `path`, over its contents `text`."""
    return [
        match
        for manager in config["customManagers"]
        if any(_selects(pattern, path) for pattern in manager["managerFilePatterns"])
        for pattern in manager["matchStrings"]
        for match in renovate_regex(pattern).finditer(text)
    ]
