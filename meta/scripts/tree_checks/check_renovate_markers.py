#!/usr/bin/env python3
"""
Verifies that renovate.json's custom managers and the pins they track agree:
  - Every `# renovate:` marker comment is read by a custom manager
  - Every `matchStrings` and `managerFilePatterns` entry finds at least one pin
  - No pin a custom manager reads is commented out

Each of these otherwise fails silently: the pin never moves, and Renovate reports nothing. The last
is a pattern that matches, but on a comment that quotes a pin instead of on the pin.

What it can't see is a pin with no marker that no pattern was written for, or a manager that comes
from a preset in `extends`.

Usage: python3 -m meta.scripts.tree_checks.check_renovate_markers
"""

import json
import re
import sys
from pathlib import Path

from meta.scripts.common.workspace import exit_status, tracked_files, workspace_root
from meta.scripts.renovate.custom_managers import (
    custom_managers,
    extracted,
    readers,
    renovate_regex,
    selects,
)

_CONFIG = "renovate.json"
_MARKER_RE = re.compile(r"(?:#|//)[ \t]*renovate:", re.IGNORECASE)
# Preceded by a space or nothing, so that neither a URL nor a Bazel label counts.
_COMMENT_START_RE = re.compile(r"(?:^|\s)(?:#|//)")


def _diagnostic(path: str, text: str, start: int, end: int, message: str) -> str:
    """`message` in the format .vscode/tasks.json matches, at `text[start:end]`'s first line."""
    line_start = text.rfind("\n", 0, start) + 1
    line = text.count("\n", 0, start) + 1
    end = start + len(text[start:end].split("\n", 1)[0])
    return f"{path}:{line}:{start - line_start + 1}-{end - line_start + 1}: {message}"


def _before_on_line(text: str, offset: int) -> str:
    return text[text.rfind("\n", 0, offset) + 1 : offset]


def unread_markers(config: dict, files: dict[str, str]) -> list[str]:
    """Every marker comment that no custom manager's match starts at.

    In a file no manager reads, only a marker that starts its line counts: anywhere else it is
    prose or a string about markers.
    """
    found = []
    for path, text in files.items():
        is_read = bool(readers(config, path))
        claimed = {match.start() for match in extracted(config, path, text)}
        for marker in _MARKER_RE.finditer(text):
            if marker.start() in claimed:
                continue
            if is_read:
                message = f"no matchStrings entry in {_CONFIG} matches this marker and its pin"
            elif not _before_on_line(text, marker.start()).strip():
                message = f"no custom manager in {_CONFIG} reads this file, so nothing tracks it"
            else:
                continue
            found.append(_diagnostic(path, text, *marker.span(), message))
    return found


def commented_pins(config: dict, files: dict[str, str]) -> list[str]:
    """Every match whose version is inside a comment, so bumping it would change nothing.

    A match that starts at a marker is exempt: a digest pin's marker holds the version itself.
    """
    found = []
    for path, text in files.items():
        for match in extracted(config, path, text):
            if _MARKER_RE.match(match[0]):
                continue
            group = "currentValue" if match.groupdict().get("currentValue") else 0
            if _COMMENT_START_RE.search(_before_on_line(text, match.start(group))):
                message = f"a custom manager in {_CONFIG} reads this comment as a pin"
                found.append(_diagnostic(path, text, *match.span(group), message))
    return found


def _pattern_spans(config: dict, source: str) -> list[dict[str, tuple[int, int]]]:
    """Where each manager's patterns are in `source`, one dict per manager.

    Managers can repeat a pattern, so each one's is looked for after the previous one's.
    """
    searched: dict[str, int] = {}
    spans = []
    for manager in custom_managers(config):
        spans.append({})
        for pattern in manager["managerFilePatterns"] + manager["matchStrings"]:
            quoted = json.dumps(pattern, ensure_ascii=False)
            start = source.index(quoted, searched.get(pattern, 0))
            searched[pattern] = start + len(quoted)
            spans[-1][pattern] = (start, searched[pattern])
    return spans


def idle_patterns(config: dict, source: str, files: dict[str, str]) -> list[str]:
    """Every pattern in `source`, the text of `config`, that finds no pin in `files`."""
    found = []
    for manager, spans in zip(custom_managers(config), _pattern_spans(config, source), strict=True):
        regexes = {pattern: renovate_regex(pattern) for pattern in manager["matchStrings"]}
        selected = {
            file_pattern: [text for path, text in files.items() if selects(file_pattern, path)]
            for file_pattern in manager["managerFilePatterns"]
        }
        finds = {
            file_pattern: {
                pattern
                for pattern, regex in regexes.items()
                if any(regex.search(text) for text in texts)
            }
            for file_pattern, texts in selected.items()
        }
        working = set().union(*finds.values())
        idle = {}
        for file_pattern, texts in selected.items():
            if not texts:
                idle[file_pattern] = "selects no tracked file"
            elif working and not finds[file_pattern]:
                idle[file_pattern] = "this manager finds no pin in any file this selects"
        if any(selected.values()):
            for pattern in regexes.keys() - working:
                idle[pattern] = "finds no pin in any file this manager selects"
        found += [
            _diagnostic(_CONFIG, source, *span, idle[pattern])
            for pattern, span in spans.items()
            if pattern in idle
        ]
    return found


def problems(source: str, files: dict[str, str]) -> list[str]:
    """Every problem with renovate.json's text `source` over `files`, path to contents."""
    config = json.loads(source)
    return [
        *idle_patterns(config, source, files),
        *commented_pins(config, files),
        *unread_markers(config, files),
    ]


def read_tree(root: Path) -> dict[str, str]:
    """Every tracked file's contents, by path. One deleted but not yet staged is left out."""
    return {
        path: (root / path).read_text(encoding="utf-8", errors="replace")
        for path in tracked_files(root)
        if (root / path).is_file()
    }


def run(root: Path) -> int:
    files = read_tree(root)
    found = problems(files[_CONFIG], files)
    for problem in found:
        print(problem)
    if not found:
        print(f"Every Renovate marker is read, and every custom manager in {_CONFIG} finds a pin.")
    return len(found)


def main() -> int:
    return exit_status(run(workspace_root()))


if __name__ == "__main__":
    sys.exit(main())
