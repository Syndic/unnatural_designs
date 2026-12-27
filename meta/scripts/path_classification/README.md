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

Two kinds of set live there. Most gate whether a workflow step runs. A ware's *source file pattern
set* is one of those that [`releases/ware_registry.py`](../releases/ware_registry.py) also names,
as `BASE` is for the base image; and `COMMON`, the *common file pattern set*, matches the tracked
files that belong to no ware. `COMMON` is not in `SETS`, so no caller can select it as a gate, and
it is the one set that does not carry the module's own path, which is `BASE`'s.

`classify_changed_paths.py` and
[`derived_files/base_image_pin_hook.py`](../derived_files/base_image_pin_hook.py) are its consumers.
The first turns a three-dot diff into `name=true|false` step outputs for `devcontainer.yml`,
`renovate-derived-files.yml` and `commit-file-via-app-selftest.yml`; the second is the
`base-image-pin` pre-commit entry, which exists because pre-commit's `files:` cannot read a shared
definition — so the hook takes no filter, gates on the shared set itself, and does nothing on a
commit touching none of it. `test_classify_changed_paths_callers.py` holds every `--emit` those
workflows pass to the first against the sets, and every read of that step's outputs against what it
emitted, finding the callers by glob, so a new one is covered with no edit.
