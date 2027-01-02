"""The named pattern sets every site in this repo classifies paths against.

One definition each, composed by set union, so no site restates another's patterns. Consumers
name a set: `classify_changed_paths.py` turns changed paths into `name=true|false` step outputs for
devcontainer.yml, commit-file-via-app-selftest.yml and the regenerate-derived-files action, and
`base_image_pin_hook.py` gates the `base-image-pin` pre-commit hook on `BASE`.

One definition is the point. `BASE` decides both whether a new devcontainer base image is published
and whether the consumer's pin in .devcontainer/Dockerfile is re-derived. Those two have to agree: a
path that re-derives the pin without triggering a publish writes a digest no job ever pushes — a red
PR with no way to green it.

Patterns are matched with `re.search`, so each one anchors itself.
"""

from __future__ import annotations

# Imported as modules, not names: :test_path_classification_pattern_sets reads every upper-case
# tuple in this namespace as a set defined here.
from meta.devcontainer_base import source_file_pattern_set as devcontainer_base
from meta.scripts.path_classification import common_file_pattern_set as common

# The module you are reading, as a path. Every set below carries it — directly if it composes no
# other set, otherwise through the one it composes — because a check's effective domain is part of
# its logic: dropping a pattern leaves the subject of the check untouched and changes the check's
# *answer*, so one commit can edit a set and the path that set names and have the gate stand down
# for exactly the commit that needed it. Naming the path once and composing it is what keeps that
# true for a set written later; :test_path_classification_pattern_sets fails a set that does not
# carry it, which is the half a convention cannot enforce on its own.
SETS_MODULE = (r"^meta/scripts/path_classification/path_classification_pattern_sets\.py$",)

# The Bazel manifests. Two uses, one set. For the regenerate-derived-files action they are inputs
# that invalidate MODULE.bazel.lock: the module graph, and the bazel release, whose
# `lockFileVersion` and recorded extension shape the lock tracks. For the base image they are what
# it is *assembled from*: the `devcontainers_base_debian` oci.pull it sits on, plus the rules_oci /
# rules_pkg versions that lay it out.
#
# Not every input that invalidates the lock is here. Its `facts` also record what the Go module
# files resolve to, and that action refreshes the lock for those on its own condition. Adding them
# to this set would add them to `BASE`, and every Go bump would publish a base image it cannot have
# changed.
#
# MODULE.bazel is deliberately matched whole-file rather than grepped for the pull's name. It moves
# on roughly 1 in 6 commits here and most of those cannot touch the image, so the false positives
# are real and not cheap: two base-image runners, plus a consumer build that cold-misses `cacheFrom`
# from the FROM layer down. Narrowing to one dep name would trade that for silence on a rules_oci or
# rules_pkg bump that *does* change the assembled bytes — the hole this exists to close.
#
# `.bazelversion` is the expensive direction, deliberately: the bazel version cannot enter `pkg_tar`
# layers over a pulled base, so every bazelisk bump buys a publish of a byte-identical index. The
# cheap alternative — leave it out of the re-derivation and let //.devcontainer:test_base_image_pin
# fail if the digest ever does move — leaves the recovery path needing a config change at the moment
# someone is already confused. A recurring known cost beats a rare unrecoverable one.
#
# Root-anchored: there is one Bazel module and one .bazelversion, both at the repo root, and
# bazelisk resolves upward to the root copy regardless. If a nested module ever appears, whether it
# restales the base-image pin deserves a deliberate answer rather than one inherited from a set
# written for something else.
#
# The patterns are the common file pattern set's, since every ware is built from them. That module
# is here too because it decides what they are.
BAZEL = (
    *common.BAZEL_MANIFESTS,
    *common.MODULE,
    *SETS_MODULE,
)

# Everything the publish job's gate and the pin's re-derivation have to see: what the base image is
# assembled from, plus the patterns deciding whether either fires at all. Without the manifests
# above, Renovate's automerged digest bump would move the pin, skip every base job, and never
# republish, so the published image would keep the superseded Debian layers and the bump would reach
# nothing.
#
# It holds the base image's whole source file pattern set: its own patterns here, and the common
# file pattern set through `BAZEL`. So nothing counts toward the ware's version without also
# reaching this gate.
BASE = (
    *devcontainer_base.SOURCES,
    *BAZEL,
)

# Anything that can change what this repo's own devcontainer builds. A superset of BASE by
# construction, which is what the BASE_IMAGE override needs: the load step is gated on `base` and
# the consumer build on `changed`, so a path setting `base` alone would load an image nothing then
# builds against. Including BASE is also what gates an automerged bump on a real consumer build,
# which is what the publish job requires.
#
# The smoke tests are here for SETS_MODULE's reason: they are what the build is checked with, and
# nothing else runs them against an image. That covers only the consumer's. The base image's runs
# when a `BASE` path changes or the pin is not served, and being in `BASE` would make an edit to it
# a publish.
CHANGED = (
    r"^\.devcontainer/",
    r"^\.github/workflows/devcontainer\.yml$",
    r"^meta/scripts/devcontainer_smoke/",
    *BASE,
)

# Python files whose change re-resolves uv.lock: a manifest, on a dependency bump or a new project
# version, and uv.lock itself, which Renovate moves on lock maintenance. Neither needs a Bazel lock
# refresh — pip.parse reads uv.lock itself and records nothing about it in MODULE.bazel.lock.
# `(^|/)` rather than `^`: a workspace member's pyproject.toml lives at depth.
PYTHON = (
    r"(^|/)pyproject\.toml$",
    r"(^|/)uv\.lock$",
    *SETS_MODULE,
)

# A Renovate Go bump always edits a go.mod (and go.sum alongside it), so go.mod covers every case;
# go.sum and go.work.sum are derived by tidy/sync and never the sole trigger. go.work carries the go
# directive and the workspace member list. `(^|/)` catches the per-module go.mod at any depth.
GO = (
    r"(^|/)go\.mod$",
    r"(^|/)go\.work$",
    *SETS_MODULE,
)

# Only devcontainer.json moves the feature references, and the lock is keyed by the reference
# string, so any edit here restales every entry. `^`-anchored: this repo has exactly one
# devcontainer, and a vendored copy under some subdirectory is not ours to re-resolve. The
# Dockerfile and lifecycle scripts feed the image build instead — CHANGED covers those.
DEVCONTAINER = (
    r"^\.devcontainer/devcontainer\.json$",
    *SETS_MODULE,
)

# Everything `Action self-test`'s verdict depends on: the action it exercises, the workflow that
# decides what exercising means, and this module, which decides whether it runs at all.
#
# Unlike every other set here this one is not about a derived file — it gates a required status
# check, whose workflow therefore carries no trigger-level `paths:` filter (see .claude/CLAUDE.md
# "A required check cannot be filtered at the trigger"). The classification moved in here so the
# gate is a step inside the job that reports the check rather than a filter GitHub applies first.
COMMIT_FILE_VIA_APP = (
    # A plain prefix: action.yml, the README that states the contract, and anything added beside
    # them are all inputs to what the self-test asserts.
    r"^\.github/actions/commit-file-via-app/",
    r"^\.github/workflows/commit-file-via-app-selftest\.yml$",
    *SETS_MODULE,
)

# The name each set is selected by on the command line and in `$GITHUB_OUTPUT`.
SETS: dict[str, tuple[str, ...]] = {
    "bazel": BAZEL,
    "base": BASE,
    "changed": CHANGED,
    "python": PYTHON,
    "go": GO,
    "devcontainer": DEVCONTAINER,
    "commit_file_via_app": COMMIT_FILE_VIA_APP,
}
