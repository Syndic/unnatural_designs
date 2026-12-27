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
gates. A set can also be a ware's *source file pattern set*: the
[ware registry](../releases/ware_registry.py) names one per ware, and `BASE` is the base image's.

`common_file_pattern_set.py` defines `COMMON`, the *common file pattern set*: every tracked file
that belongs to no ware. It gates nothing, and no caller selects it by name. It is a module of its
own because a set in the first module would match that module's path, which `BASE` already
claims, and no file may be both common and a ware's.

`classify_changed_paths.py` and
[`derived_files/base_image_pin_hook.py`](../derived_files/base_image_pin_hook.py) are its consumers.
The first turns a three-dot diff into `name=true|false` step outputs for `devcontainer.yml`,
`renovate-derived-files.yml` and `commit-file-via-app-selftest.yml`; the second is the
`base-image-pin` pre-commit entry, which exists because pre-commit's `files:` cannot read a shared
definition — so the hook takes no filter, gates on the shared set itself, and does nothing on a
commit touching none of it. `test_classify_changed_paths_callers.py` holds every `--emit` those
workflows pass to the first against the sets, and every read of that step's outputs against what it
emitted, finding the callers by glob, so a new one is covered with no edit.
