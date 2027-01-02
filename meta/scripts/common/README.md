# meta/scripts/common

Helpers the other packages share. Their libraries are visible only within `//meta/scripts`, bar
`runfiles_root` and `jsonc`.

`workspace.py` is a shared helper for the tree checks (Bazel workspace discovery, module
enumeration); `test_workspace.py` covers it directly. `workflows.py` is the same idea for GitHub
Actions YAML and pre-commit's config, and is the only module here with a third-party dependency;
what that means for the modules importing it is [../README.md](../README.md)'s "`uv run` or a bare
`python3`".

`runfiles_root.py` is the repository root as a test sees it, and every test that reads a file by
path builds it from `RUNFILES_ROOT`. Its library is visible beyond `//meta/scripts` because
`.devcontainer/` and `meta/devcontainer_base/` import it too. Why it is the runfiles tree and never
`.resolve()`d is its docstring; tests reading generated data deps fail if that ever changes.

`shell.py` reads commands out of a `run:` script, so every reader of one agrees on what a command
is; `test_shell.py` covers it. `shell_commands.py` splits a script into those commands for the tests
that look for one, and only tests can depend on it; `test_shell_commands.py` covers it.

`jsonc.py` reads JSON with comments, and is visible to `.devcontainer/` too; `test_jsonc.py` covers
it.

`step_outputs.py` writes the outputs of the step that runs a module; `test_step_outputs.py` covers
it.

`step_shell.py` installs stub commands, builds the environment for a test that runs a step's script,
and reads back the outputs the step wrote; `test_step_shell.py` covers it.

`github.py` is how a module reaches GitHub's REST API: it reads a path or writes to one, and holds
every caller to the same rules for retries, refusals, redirects and paging. The rules, and when an
operation earns a named helper, are its docstring; `test_github.py` covers it. Tests of its callers
use `in_memory_github.py`, which replaces only the HTTP layer, so they run those rules too;
`test_in_memory_github.py` covers it.

`polling.py` repeats a read until a condition holds or a time budget runs out, and tells a
condition that never held from a read that never worked. It knows nothing about GitHub: the caller
names the exception that means "unavailable, keep going". `test_polling.py` covers it.
