# meta/scripts/releases

What this repository publishes, and the checks that keep that written down truthfully. The
vocabulary is the root [`CONTEXT.md`](../../../CONTEXT.md)'s, under "Releases", and the model is
[ADR-0004](../../../docs/adr/0004-releases-are-cut-by-our-own-tooling.md). The release jobs read
what is here and decide nothing themselves.

[`ware_registry.py`](ware_registry.py) is the registry: constants and nothing else, one record per
ware. A ware's source file pattern set is named there and defined in
[`path_classification/`](../path_classification/README.md), as is the common file pattern set.

| Module                         | Holds                                                                                   | CI job                                 |
| ------------------------------ | --------------------------------------------------------------------------------------- | -------------------------------------- |
| `check_ware_registry.py`       | each ware names a directory, a version file that parses, and a pattern set that exists    | `Ware registry check`                  |
| `check_snapshot_versions.py`   | each version file reads `X.Y.Z+snapshot`                                                  | `Snapshot version check`               |
| `check_file_classification.py` | each tracked file is a ware's or common, and none is both                                 | `File classification check`            |
| `check_publishing_targets.py`  | the build's publishing targets and the registry's are the same set                       | `Unregistered publishing target check` |
| `check_source_coverage.py`     | each ware's pattern set matches every checked-in input of its publishing target          | `Source coverage check`                |
| `check_pr_title.py`            | a PR's title is conventional, and neither `feat` nor `!` into an EBF release branch       | `Conventional PR title check`          |

The first five are in `ci.yml`: three read only the tree's declarations and are metadata checks,
and the two that run `bazel query` are content checks. The title check reads a pull request and
nothing in the tree, so it has a workflow of its own, `pr-title.yml`, with no `push` trigger.

`check_snapshot_versions.py` cannot hold on a release branch, which carries exact versions, and its
job is required, so it may not be skipped by a job-level `if:`. The job runs
[`branch_kinds.py`](branch_kinds.py) first, which writes a step output, `kind`: `release` for a
release branch cut from main, `ebf` for an EBF release branch, `other` for anything else. The
steps after it read that output. The check runs unless the kind is `release` or `ebf`, and
otherwise a step writes "not applicable" to the summary. The check's condition is the negative
one, so a kind that was never written runs the check.
`test_branch_kinds.py` holds the two conditions to being complements.

[`conventional_titles.py`](conventional_titles.py) maps a title to a change kind, and
[`minimum_bump.py`](minimum_bump.py) turns the kinds of the PRs that touched a ware into the least
its next release may bump by. Neither reads git or GitHub. Two things the release jobs supply:

- **The PRs.** `unreleased_since` says where to count from, the ware's highest release tag or else
  the commit that registered it. Listing the PRs merged since is the caller's.
- **Whether the `Release` app authored one.** `MergedPR.by_release_app` is a flag the caller sets:
  the caller authenticates as the app, so it is the one that knows the app's identity.
