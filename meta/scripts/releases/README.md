# meta/scripts/releases

What this repository publishes, and the checks that keep that written down truthfully. The
vocabulary is the root [`CONTEXT.md`](../../../CONTEXT.md)'s, under "Releases", and the model is
[ADR-0004](../../../docs/adr/0004-releases-are-cut-by-our-own-tooling.md). The release jobs read
what is here and decide nothing themselves.

[`ware_registry.py`](ware_registry.py) is the registry: constants and nothing else, one record per
ware. A ware's source file pattern set is named there and built in [`sources.py`](sources.py) from
the common file pattern set and the ware's own patterns, which are a module in the ware's
directory. [`path_classification/`](../path_classification/README.md) has where each kind of set
is defined.

| Module                         | Holds                                                                                   | CI job                                 |
| ------------------------------ | --------------------------------------------------------------------------------------- | -------------------------------------- |
| `check_ware_registry.py`       | each ware's name imports and is a directory, its version parses, its pattern set exists   | `Ware registry check`                  |
| `check_version_files.py`       | each version file holds the version its branch calls for                                  | `Version file check`                   |
| `check_file_classification.py` | each tracked file is a ware's or the repository's, none both                              | `File classification check`            |
| `check_publishing_targets.py`  | the build's publishing targets and the registry's are the same set                       | `Unregistered publishing target check` |
| `check_source_coverage.py`     | each ware's pattern set matches every checked-in input of its publishing target          | `Source coverage check`                |
| `check_pr_title.py`            | a PR's title is conventional, and neither `feat` nor `!` into an EBF release branch       | `Conventional PR title check`          |

The first five are in `ci.yml`: three read only the tree's declarations and are metadata checks,
and the two that run `bazel query` are content checks. The title check reads a pull request and
nothing in the tree, so it has a workflow of its own, `pr-title.yml`, with no `push` trigger.

`check_version_files.py` picks its rule by the kind of the run's target branch: a pull request's
base branch, or else the branch pushed to ([`branch_kinds.py`](branch_kinds.py)). The kind is
`release` for a release branch cut from main, `ebf` for an EBF release branch, and `other` for
anything else. Its docstring has what each kind calls for. It has no rule for `release` or `ebf`,
and a kind with no rule fails. On `other`, every version file reads `X.Y.Z+snapshot`. So the job
runs under one name on every branch, with no conditional step.

[`conventional_titles.py`](conventional_titles.py) maps a title to a change kind, and
[`minimum_bump.py`](minimum_bump.py) turns the kinds of the PRs that touched a ware into the least
its next release may bump by. Neither reads git or GitHub. Two things the release jobs supply:

- **The PRs.** `unreleased_since` says where to count from, the ware's highest release tag or else
  the commit that registered it. Listing the PRs merged since is the caller's.
- **Whether the `Release` app authored one.** `MergedPR.by_release_app` is a flag the caller sets:
  the caller authenticates as the app, so it is the one that knows the app's identity.
