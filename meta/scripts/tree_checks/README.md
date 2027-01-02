# meta/scripts/tree_checks

Repo-health gates. Each `check_*.py` here enforces a cross-cutting invariant that doesn't fit inside
a single language toolchain. All of them run in CI; the table says which also run in pre-commit
(where a check can fix or block) and which run on save in the editor (where they surface findings
without blocking).

| Script                  | Enforces                                                                                       | CI job (`.github/workflows/`) | Pre-commit hook       | On-save (`.vscode/settings.json`) |
| ----------------------- | ---------------------------------------------------------------------------------------------- | ----------------------------- | --------------------- | --------------------------------- |
| `check_modules.py`      | Go module matrix/config and Python workspace/lock invariants are consistent (see below)        | `ci.yml`                      | —                     | `check: modules`                  |
| `check_go_work.py`      | Every Go module in the repo is registered in `go.work`                                         | `ci.yml`                      | —                     | `check: go work`                  |
| `check_no_cgo.py`       | No `import "C"` in our Go source and no transitive deps that compile C/C++/cgo/SWIG            | `ci.yml`                      | —                     | —                                 |
| `check_adr_numbers.py`  | ADR numbers are unique repo-wide and filenames are `NNNN-kebab-slug.md`         | `ci.yml`                      | —                     | `check: adr numbers`              |
| `check_secrets_dir.py`  | `secrets/` contains no committed files other than `secrets.md`                                 | `ci.yml`                      | `check-secrets-dir`   | —                                 |
| `check_python_version.py` | Every Python language-level declaration agrees with `//:.python-version` (see below)          | `ci.yml`                      | —                     | `check: python version`           |
| `check_go_version.py`   | Every Go version declaration agrees with `go.work`'s `go` line (see below)                     | `ci.yml`                      | —                     | `check: go version`               |
| `check_composite_action_scripts.py` | shellcheck is clean over every composite action's shell `run:` steps, as actionlint checks workflows' | `ci.yml` (`actionlint`) | —                     | —                                 |
| `check_shell_allowlist.py` | Every piece of shell in the tree is named in `shell_allowlist.py`, and no entry's shell is gone | `ci.yml` | —                     | —                                 |

`check_modules.py`'s matrix check parses the workflow as YAML
([`common/workflows.py`](../common/workflows.py)), so how a matrix is *written* — block or flow
style, `include:` items, quoting, comments, nesting — is not something the check has an opinion
about. Coverage is the base axis plus `include:`. `exclude:` is ignored in both directions — a
module excluded for cause has been handled appropriately, which is the question this check asks, and
`exclude:` can only ever shrink GitHub's cross product, so it can never be the thing that puts a
module into the run set.

What is left is an axis that is present under the key and cannot be read — a `fromJSON`
expression, say. That is *reported*, via `unrecognised_matrix_keys`, rather than skipped: a
matrix nobody can read is otherwise indistinguishable from a workflow that has none, and the
second reading is the one that passes.

A wholly computed `matrix:` is deliberately not reported. The key's presence is itself unknown
there, it is usually an unrelated axis, and failing CI on workflows that never mention the
language would reintroduce the false-positive class this replaced. The cost — a per-module
matrix converted to `fromJSON` stops being verified quietly — is tracked in #271.

This replaced a line-oriented scanner. It is worth knowing why, because the intermediate step is
the tempting one: the scanner missed flow style entirely, and widening its patterns to cover more
spellings produced a scan with no notion of matrix context, which flagged `workflow_call` inputs,
step `with:` values, job `env:` entries and lines inside `run: |` blocks. Structure is what tells
those apart, so the parser supplies structure.

`check_adr_numbers.py` also answers `--next`, which prints the next free ADR number and nothing
else. That is the supported way to pick one — the alternative is a repo-wide search, since the
numbering is global while the directories are per-context. It deliberately has no counter file to
read: the numbers already live in the filenames, and a second copy would be a derived file needing
its own freshness check, and a merge conflict on every concurrent ADR.

`check_python_version.py` holds the four copies of the language level that cannot read
`//:.python-version` — `pyproject.toml`'s `requires-python`, `MODULE.bazel`'s two
`python_version` call sites, and the devcontainer `ARG` — to the value in that file, and refuses
a `setup-python` step that carries a literal instead of reading it. Each of those copies fails
*silently* on drift, because a stale language level is still a valid one, so every tool stays
green while targeting the wrong version. ruff and ty are deliberately absent from the list: both
derive their target from `requires-python`, which is why neither `[tool.ruff] target-version` nor
`[tool.ty.environment] python-version` is set.

It reads steps through `common/workflows.py` for the same reason `check_modules.py` reads matrices
that way, and it covers `.github/actions/*/action.yml` alongside `.github/workflows/*.yml` — a step
pins the level wherever it lives.

Two step shapes are rejected outright rather than interpreted. **Both inputs on one step**, because
`setup-python` prefers `python-version` and merely warns about the file, so `.python-version` reads
as the source while doing nothing — and an expression that resolves empty flips the action back to
the file, making the same YAML install different interpreters. **An expression it cannot resolve**,
because an unreadable pin is otherwise indistinguishable from a correct one, and the second reading
is the one that passes.

The single expression form accepted is a whole-value `${{ matrix.<axis> }}` reference whose axis
the job defines as a plain list — and that list must contain the pin. A job may test *more*
versions than the pin (testing a member across its supported range, #272) but never fewer.
Otherwise the level just moves into a list nothing verifies, and the job silently stops exercising
the version the rest of the repo targets as soon as the pin advances.

`check_go_version.py` is its Go counterpart. The canonical version is `go.work`'s, because that is
the file `setup-go` reads. `MODULE.bazel`'s `go_sdk.download` calls and the devcontainer's `go`
feature must equal it. A module's `go.mod` declares the oldest Go that module supports, so it may
trail the pin and fails only above it.

`test_precommit_config.py` has no script half. It asserts that README's pre-commit hook table, and
the paragraph that classifies each hook, still agree with `.pre-commit-config.yaml`, and that every
hook in it resolves to `language: unsupported` — pre-commit provisions an interpreter of its own
for every other language, ignoring the one this repo pins. `unsupported` rather than its deprecated
alias `system`, which pre-commit rewrites on load and will eventually drop. Both cover every hook
regardless of which repo declares it, since `repo:` names where a hook's implementation lives
rather than what it checks; it decides only what an *absent* `language` means, which the schema
defaults per repo kind. Neither is a check over the tree, so the assertions are the whole gate and
they ride `bazel test //...` instead of costing a CI job.
