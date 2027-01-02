#!/usr/bin/env python3
"""
Verifies that renovate.json's custom managers and the pins they track agree:
  - Every `# renovate:` marker comment is read by a custom manager
  - Every `matchStrings` and `managerFilePatterns` entry finds at least one pin
  - Every version a custom manager reads could be one, and isn't inside a comment

Each of these otherwise fails silently: the pin never moves, and Renovate reports nothing. The last
is a pattern that matches, but on a comment that quotes a pin, or with a pin's quotes included.

What it can't see:
  - A pin with no marker that no pattern was written for, or that its pattern misses while finding
    others
  - A marker in Markdown that no manager reads, which is taken as an example
  - What presets in `extends` add: their custom managers, and their `ignorePaths`, which keep
    Renovate out of directories like `test/` and `examples/` whatever a manager selects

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
# Loose, since every datasource has its own format: a digit, and no quoting or interpolation.
_VERSION_RE = re.compile(r"""(?=.*\d)[^\s"'`${}]+""")


def _diagnostic(path: str, text: str, start: int, end: int, message: str) -> str:
    """`message` in the format .vscode/tasks.json matches, at `text[start:end]`'s first line."""
    line_start = text.rfind("\n", 0, start) + 1
    line = text.count("\n", 0, start) + 1
    end = start + len(text[start:end].split("\n", 1)[0])
    return f"{path}:{line}:{start - line_start + 1}-{end - line_start + 1}: {message}"


def _before_on_line(text: str, offset: int) -> str:
    return text[text.rfind("\n", 0, offset) + 1 : offset]


def _in_comment(text: str, offset: int) -> bool:
    return bool(_COMMENT_START_RE.search(_before_on_line(text, offset)))


def unread_markers(config: dict, files: dict[str, str]) -> list[str]:
    """Every marker comment that no custom manager's match starts at.

    One inside another comment is prose about markers. So is one in a file no manager reads, unless
    it starts its line and the file isn't Markdown.
    """
    found = []
    for path, text in files.items():
        is_read = bool(readers(config, path))
        claimed = {match.start() for match in extracted(config, path, text)}
        for marker in _MARKER_RE.finditer(text):
            if marker.start() in claimed or _in_comment(text, marker.start()):
                continue
            if is_read:
                message = f"no matchStrings entry in {_CONFIG} matches this marker and its pin"
            elif not path.endswith(".md") and not _before_on_line(text, marker.start()).strip():
                message = f"no custom manager in {_CONFIG} reads this file, so nothing tracks it"
            else:
                continue
            found.append(_diagnostic(path, text, *marker.span(), message))
    return found


def misread_pins(config: dict, files: dict[str, str]) -> list[str]:
    """Every match whose `currentValue` is inside a comment or can't be a version.

    A match that starts at a marker may have its version in that comment: a digest pin's does.
    """
    found = []
    for path, text in files.items():
        for match in extracted(config, path, text):
            value = match.groupdict().get("currentValue")
            group = 0 if value is None else "currentValue"
            if _in_comment(text, match.start(group)) and not _MARKER_RE.match(match[0]):
                message = f"a custom manager in {_CONFIG} reads this comment as a pin"
            elif value is not None and not _VERSION_RE.fullmatch(value):
                message = f"a custom manager in {_CONFIG} reads this as a version, and it isn't one"
            else:
                continue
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
        *misread_pins(config, files),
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
