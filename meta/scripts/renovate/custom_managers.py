"""Reads what renovate.json's custom managers extract from a file, for the checks that hold a pin to
being tracked: a pin no manager matches never moves, and Renovate reports nothing.

A manager this can't read the way Renovate would raises ValueError, since a guess could pass a pin
Renovate ignores.
"""

import re

# What differs between the dialects, and the tokens that have to be skipped to find it: an escape
# or a character class can hold either one as a literal.
_TOKEN_RE = re.compile(r"\\.|\[(?:\\.|[^\]\\])*\]|\(\?<(?=[A-Za-z_])|\$", re.DOTALL)
_TRANSLATIONS = {"(?<": "(?P<", "$": r"\Z"}


def renovate_regex(pattern: str) -> re.Pattern:
    r"""Compile a renovate.json regex as a Python one that matches the same text.

    Renovate sets no `m` flag, so `^` and `$` are the ends of the file. Python's `$` would also
    match before a final newline, and its `\d` and `\w` would match beyond ASCII.
    """
    translated = _TOKEN_RE.sub(lambda token: _TRANSLATIONS.get(token[0], token[0]), pattern)
    return re.compile(translated, re.ASCII)


def custom_managers(config: dict) -> list[dict]:
    """Every custom manager. Having none, or one that isn't a plain list of regexes, is refused."""
    managers = config["customManagers"]
    if not managers:
        raise ValueError("customManagers is empty, so there is nothing to check")
    for manager in managers:
        if manager["customType"] != "regex":
            raise ValueError(f"custom manager is not a regex one: {manager['customType']!r}")
        if manager.get("matchStringsStrategy", "any") != "any":
            strategy = manager["matchStringsStrategy"]
            raise ValueError(f"custom manager's matchStringsStrategy is not `any`: {strategy!r}")
    return managers


def selects(file_pattern: str, path: str) -> bool:
    """Whether a `managerFilePatterns` entry selects `path`. A glob is refused, not guessed at."""
    if len(file_pattern) < 2 or not (file_pattern[0] == file_pattern[-1] == "/"):
        raise ValueError(f"managerFilePatterns entry is not a /regex/: {file_pattern!r}")
    return bool(renovate_regex(file_pattern[1:-1]).search(path))


def readers(config: dict, path: str) -> list[dict]:
    """Every custom manager that reads `path`."""
    return [
        manager
        for manager in custom_managers(config)
        if any(selects(pattern, path) for pattern in manager["managerFilePatterns"])
    ]


def extracted(config: dict, path: str, text: str) -> list[re.Match]:
    """Every match of every custom manager that reads `path`, over its contents `text`."""
    return [
        match
        for manager in readers(config, path)
        for pattern in manager["matchStrings"]
        for match in renovate_regex(pattern).finditer(text)
    ]
