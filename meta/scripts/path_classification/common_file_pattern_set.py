"""The common file pattern set: every tracked file that belongs to no ware.

A change under it counts toward no ware's version (root CONTEXT.md, "Releases"). `File
classification check` holds each tracked file to at least one of this set and the wares' source
file pattern sets (`meta/scripts/releases/ware_registry.py`), and to never both this set and a
ware's.

It is a module of its own, beside `path_classification_pattern_sets.py`, because every set there
carries that module's path and `BASE`, a ware's set, is one of them: a set defined there would
have to match a file a ware already claims. Here it matches the file that defines it like any
other repo tooling, and an edit to it is a change to no ware.

Written out root by root instead of as "everything else", so a new top-level directory or root
file is unclassified until someone decides whose it is. A ware registered under one of the
prefixes below is in both sets until its directory is carved out here, and the check says so.

Patterns are matched with `re.search`, so each one anchors itself.
"""

from __future__ import annotations

COMMON = (
    # CI, and the configuration agents and editors read.
    r"^\.github/",
    r"^\.claude/",
    r"^\.vscode/",
    # This repo's own devcontainer, which consumes the base image and is no part of it.
    r"^\.devcontainer/",
    # Docs and glossaries.
    r"^docs/",
    r"^meta/docs/",
    r"^README\.md$",
    r"^CONTEXT(-MAP)?\.md$",
    r"^meta/CONTEXT\.md$",
    # Repo tooling, this module included. Everything under meta/scripts/ but the module
    # defining the other pattern sets, which `BASE` carries.
    r"^meta/scripts/(?!path_classification/path_classification_pattern_sets\.py$)",
    r"^meta/BUILD\.bazel$",
    # Root configuration. MODULE.bazel and .bazelversion are absent because `BASE` has them;
    # MODULE.bazel.lock is here because nothing reads a ware's inputs from it.
    r"^\.bazelrc$",
    r"^BUILD\.bazel$",
    r"^MODULE\.bazel\.lock$",
    r"^\.gitignore$",
    r"^\.golangci\.yml$",
    r"^\.pre-commit-config\.yaml$",
    r"^\.python-version$",
    r"^\.shellcheckrc$",
    r"^\.worktreeinclude$",
    r"^codecov\.yml$",
    r"^go\.work(\.sum)?$",
    r"^pyproject\.toml$",
    r"^uv\.lock$",
    r"^requirements_lock\.txt$",
    r"^renovate\.json$",
    # Code this repository builds and publishes nothing from.
    r"^(apps|infra|libs|platforms|secrets|services|tools|workbench)/",
)
