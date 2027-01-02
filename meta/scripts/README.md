# meta/scripts

The repository's own automation, one Bazel package per subject. Each package's README carries its
modules' rationale; what every package shares is below.

| Package                                         | Subject                                                                                             |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| [`common/`](common/README.md)                   | Helpers the other packages share: workspace discovery, workflow YAML, the runfiles root             |
| [`path_classification/`](path_classification/README.md) | The named path pattern sets, and the classifier workflows gate on                           |
| [`tree_checks/`](tree_checks/README.md)         | Cross-cutting invariants over the tree that fit inside no single language toolchain                  |
| [`enforcement/`](enforcement/README.md)         | What `main` requires, and the guards holding workflows and the live repository to it                |
| [`scan_completeness/`](scan_completeness/README.md) | Reports that fail when a scanner or `bazel coverage` read less than the tree holds             |
| [`derived_files/`](derived_files/README.md)     | Regenerating files derived from others: Go module lists, the devcontainer base-image pin            |
| [`devcontainer_smoke/`](devcontainer_smoke/README.md) | The smoke tests `devcontainer.yml` runs on the images it builds                               |
| [`renovate/`](renovate/README.md)               | Requesting a Renovate run, and guards on `renovate.json`                                            |
| [`releases/`](releases/README.md)               | The ware registry, the checks holding the tree to it, and the minimum bump                          |
| `smoke_py/`                                     | A transient `py_test` proving the Python plumbing chain (below)                                     |

**Run as modules, from the repository root.** Every caller invokes
`python3 -m meta.scripts.<package>.<module>`, which puts the working directory on `sys.path` and
lets each module import the tree as `meta.scripts...` at any depth. `meta/` needs no
`__init__.py` for that. A caller has to run from the root, and without `-I`, `-P` or
`PYTHONSAFEPATH`, any of which keeps the root off `sys.path` under `-m`.
[`test_callers.py`](test_callers.py), the one target here, holds every caller in the workflows,
composite actions, pre-commit config and `.vscode/tasks.json` to that shape, and to a module that
exists and has a `__main__` guard.

**`uv run` or a bare `python3`.** A module whose imports reach a third-party package — PyYAML
through [`common/workflows.py`](common/workflows.py), say — runs under `uv run`, with `--frozen` to
use the committed lock as-is. Every other module runs on a bare `python3`, because `uv run` makes a
script depend on uv accepting `uv.lock` and on the packages in it installing.
[`renovate-derived-files.yml`](../../.github/workflows/renovate-derived-files.yml), which
regenerates `uv.lock` on Renovate's PRs, runs scripts before it does so. Under `uv run`, a lock
naming a package file the package index no longer serves would stop those scripts, and with them the
job that repairs the lock. Jobs holding credentials would also install packages their scripts never
use. `test_callers.py` fails a caller that needs `uv run` and lacks it, by following the module's
imports.

**A test with "no script half"** is a guard on its own: most guards here are a module plus the
test covering it, and one with no module beside it holds the tree to its rule from the test itself.

**Failure format** across the guards is `path:line: message`, so VS Code task matchers can turn
each finding into a Problems-panel entry with a squiggle at the offending line.

`smoke_py/` is a transient `py_test` that proves the end-to-end Python plumbing chain
(`pyproject.toml` → `uv.lock` → `pip.parse` →
`@unnatural_designs_pypi//...`) by importing `requests` and asserting it loads. Slated for deletion
once gazelle_python is wired (see [#239](https://github.com/Syndic/unnatural_designs/issues/239)).
