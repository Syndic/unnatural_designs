# meta/scripts/path_classification

`path_classification_pattern_sets.py` is the single definition of every named pattern set this
repo classifies paths against. It has no logic at all — the sets are module-level constants
composed by set union (`BASE = (..., *BAZEL)`), so there is no format to parse and no resolver to
get wrong. A set referenced by name inside the module is an import-time `NameError` if misspelled,
rather than a silently empty group; a set named on `classify_changed_paths.py`'s command line is
checked by its `select`, which refuses an unknown name instead of emitting `name=false` forever.
Being plain Python also keeps `classify_changed_paths.py` dependency-free under a bare `python3`,
which matters in the job that feeds a required check. The constants carry their own rationale, so
neither this file nor the workflows restate which paths are in a set.

Every set there matches the module's own path, so an edit to a set re-runs whatever that set
gates.

Three more kinds of set say which ware a file counts toward, for the release checks in
[`releases/`](../releases/README.md). Each is defined in a module of its own, and that module is in
the set it defines, so an edit to one counts toward exactly the wares it describes:

- `COMMON`, in `common_file_pattern_set.py`, matches what every ware is built from. A change
  under it is a change to every ware.
- `SOURCES`, in a `source_file_pattern_set.py` in each ware's directory, matches what else that
  ware is built from. A change under it is a change to that ware.
- `REPO`, in `repository_file_pattern_set.py`, matches every file that belongs to no ware. A
  change under it is a change to no ware.

A ware's *source file pattern set* is `COMMON` and its own `SOURCES`, joined for every ware in
[`releases/sources.py`](../releases/sources.py). Registering a ware is that module in its
directory, an entry in that join, and an entry in the
[ware registry](../releases/ware_registry.py). An `import` statement has to be able to name the
module, so each segment of the ware's directory path is a Python identifier.
[ADR-0008](../../../docs/adr/0008-a-wares-own-source-patterns-live-in-its-directory.md) has why
the sets are split this way.

The sets CI gates on are built from these where they mean the same files: `BAZEL` holds `COMMON`'s
manifests, and `BASE`, the base image's publish gate, holds that ware's whole source file pattern
set. So `path_classification_pattern_sets.py` itself is the repository's, and an edit to a set
only CI reads counts toward no ware.

`classify_changed_paths.py` and
[`derived_files/base_image_pin_hook.py`](../derived_files/base_image_pin_hook.py) are its consumers.
The first turns changed paths into `name=true|false` step outputs: a three-dot diff for
`devcontainer.yml`, which has it pick the base from the event, and for
`commit-file-via-app-selftest.yml`, which names one, and a list on stdin for the
[`regenerate-derived-files`](../../../.github/actions/regenerate-derived-files/action.yml) action,
whose caller may not have committed its changes. An empty list is refused. The second is the
`base-image-pin` pre-commit entry, which exists because pre-commit's `files:` cannot read a shared
definition — so the hook takes no filter, gates on the shared set itself, and does nothing on a
commit touching none of it. `test_classify_changed_paths_callers.py` holds every `--emit` those
callers pass to the first against the sets, and every read of that step's outputs against what it
emitted, finding the callers by glob, so a new one is covered with no edit. It reads a step's
command line through `classifier_invocations.py`, test support that `enforcement/`'s guard on
`devcontainer.yml` shares; `test_classifier_invocations.py` covers it.

`list_changed_paths.py` emits the diff itself, unclassified, for `renovate-derived-files.yml` to
hand to that action.
