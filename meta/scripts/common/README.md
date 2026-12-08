# meta/scripts/common

Helpers the other packages share. Their libraries are visible only within `//meta/scripts`, bar
`runfiles_root`.

`workspace.py` is a shared helper for the tree checks (Bazel workspace discovery, module
enumeration); `test_workspace.py` covers it directly. `workflows.py` is the same idea for GitHub
Actions YAML, and is the only module here with a third-party dependency —
`tree_checks/check_modules.py` and `tree_checks/check_python_version.py` are its two consumers,
which is why both run under `uv run --frozen` in CI while the others use a bare `python3`.

`runfiles_root.py` is the repository root as a test sees it, and every test that reads a file by
path builds it from `RUNFILES_ROOT`. Its library is visible beyond `//meta/scripts` because
`.devcontainer/` and `meta/devcontainer-base/` import it too. Why it is the runfiles tree and never
`.resolve()`d is its docstring; tests reading generated data deps fail if that ever changes.
