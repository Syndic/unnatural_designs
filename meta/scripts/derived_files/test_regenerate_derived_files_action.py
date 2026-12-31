"""Holds the regenerate-derived-files action to what it regenerates for a change, and in what order.

MODULE.bazel.lock's `facts` record what the Go module files resolve to, so its refresh has to run
when they moved, and after the step that settles them. The base-image pin is re-derived after the
refresh in turn, so the image is built against the settled lock. A Python change re-resolves
uv.lock and stops there: pip.parse reads uv.lock itself, so nothing about it is in the Bazel lock.
No PR of ours runs the action, so breaking any of that shows up on none of them.

The action is played rather than read. Its steps run in order in a scratch tree, with the real
scripts bar the pin sync, under stubs that record each command in place of the tools and git. A
`uses:` step is recorded and not run. Conditions are evaluated, so rewording one is free and
changing what it means is not.
"""

import ast
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.step_shell import install_stub, read_outputs, step_env
from meta.scripts.common.workflows import job_condition

_ACTION = yaml.safe_load(
    (RUNFILES_ROOT / ".github/actions/regenerate-derived-files/action.yml").read_text(
        encoding="utf-8"
    )
)

# The commands each kind of change runs, as the stubs record them.
_UV_SETUP = "uses astral-sh/setup-uv"
_GO = ["uses actions/setup-go", "a$ go mod tidy", "b$ go mod tidy", "go work sync"]
_BAZEL_SETUP = "uses bazel-contrib/setup-bazel"
_LOCK_REFRESH = "bazel mod deps --lockfile_mode=update"
_PIN = [
    "bazel build --config=local //meta/devcontainer_base:image",
    "python3 -m meta.scripts.derived_files.sync_base_image_pin",
]

# A context name in an `if:`, or a quoted string, matched so that nothing in it is taken for a name.
_NAME_RE = re.compile(r"'[^']*'|(?P<name>[\w-]+(?:\.[\w-]+)+)")
_EXPRESSION_RE = re.compile(r"\$\{\{\s*([\w.-]+)\s*\}\}")

# Records the command, prefixed with the directory when it is not the root, and fails if told to.
_TOOL_STUB = """#!/bin/bash
where="${PWD#"$STUB_ROOT"}"
line="${where:+${where#/}$ }$(basename "$0") $*"
echo "$line" >> "$STUB_LOG"
[ "$line" != "$STUB_FAILS" ]
"""

# The pin sync reads a built image, so it is recorded; the other modules run for real.
_PYTHON_STUB = """#!/bin/bash
case "$*" in
  *sync_base_image_pin*)
    echo "python3 $*" >> "$STUB_LOG"
    [ "python3 $*" != "$STUB_FAILS" ] ;;
  *) exec "$STUB_PYTHON" "$@" ;;
esac
"""

# Answers the two questions asked of it: where the root is, and which of the named paths moved.
_GIT_STUB = """#!/bin/bash
case "$*" in
  "rev-parse --show-toplevel") echo "$STUB_ROOT" ;;
  "diff --name-only -- "*)
    shift 3
    for path in "$@"; do
      grep -qxF -- "$path" <<< "$STUB_MOVED" && echo "$path"
    done
    exit 0 ;;
  *) echo "unexpected: git $*" >&2; exit 1 ;;
esac
"""


def holds(condition: str, context: dict[str, str]) -> bool:
    """Whether an `if:` is true given `context`, for the operators these conditions use.

    Python's grammar already gives `and`, `or`, `==`, `!=` and parentheses the precedence GitHub
    gives them, so it does the parsing. Anything else raises, rather than being guessed at.
    """

    def value(node: ast.expr) -> str | bool:
        match node:
            case ast.BoolOp(op=ast.And(), values=values):
                return all([value(each) for each in values])
            case ast.BoolOp(op=ast.Or(), values=values):
                return any([value(each) for each in values])
            case ast.Compare(left=left, ops=[ast.Eq()], comparators=[right]):
                return value(left) == value(right)
            case ast.Compare(left=left, ops=[ast.NotEq()], comparators=[right]):
                return value(left) != value(right)
            case ast.Constant(value=str(text)):
                return text
        raise AssertionError(f"cannot evaluate {ast.unparse(node)!r} in `if: {condition}`")

    def literal(hit: re.Match[str]) -> str:
        name = hit["name"]
        return repr(context.get(name, "")) if name else hit[0]

    # A name's value goes in before the parse, which would read a hyphen in it as a minus.
    python = condition.replace("&&", " and ").replace("||", " or ")
    python = _NAME_RE.sub(literal, python)
    return bool(value(ast.parse(python.strip(), mode="eval").body))


def expand(text: str, context: dict[str, str]) -> str:
    """`text` with each `${{ name }}` replaced. An absent name is empty, as on GitHub."""
    return _EXPRESSION_RE.sub(lambda hit: context.get(hit.group(1), ""), text)


class Played:
    """One run of the action: the commands it ran, whether it passed, and its outputs."""

    def __init__(self, *changed: str, moved: tuple[str, ...] = (), fails: str = "", **inputs: str):
        context = {
            f"inputs.{name}": spec.get("default", "") for name, spec in _ACTION["inputs"].items()
        }
        context["inputs.changed-paths"] = "\n".join(changed)
        for name, value in inputs.items():
            context[f"inputs.{name.replace('_', '-')}"] = value
        with tempfile.TemporaryDirectory() as tmp:
            # Resolved, because the stubs compare it with the shell's own idea of where it is.
            root = Path(tmp).resolve() / "tree"
            bin_dir = root.parent / "bin"
            bin_dir.mkdir()
            for module in ("a", "b"):
                (root / module).mkdir(parents=True)
            (root / "go.work").write_text("go 1.0.0\n\nuse ./a\nuse ./b\n", encoding="utf-8")
            (root / "meta").symlink_to(RUNFILES_ROOT / "meta")
            stubs = dict.fromkeys(("uv", "go", "bazel", "npm", "devcontainer"), _TOOL_STUB)
            for name, body in {**stubs, "python3": _PYTHON_STUB, "git": _GIT_STUB}.items():
                install_stub(bin_dir, name, body)
            log, output = root.parent / "log", root.parent / "output"
            log.touch()
            self.passed, self.stderr = True, ""
            for step in _ACTION["runs"]["steps"]:
                condition = job_condition(step)
                if condition is not None and not holds(condition, context):
                    continue
                if "uses" in step:
                    with log.open("a", encoding="utf-8") as f:
                        f.write(f"uses {step['uses'].partition('@')[0]}\n")
                    continue
                output.write_text("", encoding="utf-8")
                done = subprocess.run(
                    # What GitHub runs a `shell: bash` step with.
                    ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
                    capture_output=True,
                    text=True,
                    cwd=root,
                    env=step_env(
                        bin_dir,
                        output,
                        STUB_ROOT=str(root),
                        STUB_LOG=str(log),
                        STUB_PYTHON=sys.executable,
                        STUB_MOVED="\n".join(moved),
                        STUB_FAILS=fails,
                        **{k: expand(str(v), context) for k, v in step.get("env", {}).items()},
                    ),
                )
                if done.returncode:
                    self.passed, self.stderr = False, done.stderr
                    break
                for name, value in read_outputs(output).items():
                    context[f"steps.{step.get('id')}.outputs.{name}"] = value
            # Every run sets up Python for the scripts; what follows is what the change caused.
            ran = log.read_text(encoding="utf-8").splitlines()
            self.setup, self.commands = ran[:1], ran[1:]
        self.changed_files = expand(_ACTION["outputs"]["changed-files"]["value"], context)


class TestHolds(unittest.TestCase):
    """The evaluator, since every condition is read through it."""

    def test_and_binds_tighter_than_or(self):
        context = {"a.x": "true", "a.z": "set"}
        self.assertTrue(holds("a.x == 'true' || a.y == 'true' && a.z == ''", context))
        self.assertFalse(holds("(a.x == 'true' || a.y == 'true') && a.z == ''", context))

    def test_an_absent_output_is_empty(self):
        self.assertTrue(holds("a.x == ''", {}))
        self.assertTrue(holds("a.x != 'true'", {}))
        self.assertFalse(holds("a.x != ''", {}))

    def test_a_name_may_hold_a_hyphen_and_a_string_a_dot(self):
        self.assertTrue(holds("a.x-y == 'a.z'", {"a.x-y": "a.z", "a.z": "other"}))

    def test_an_operator_it_does_not_know_is_refused(self):
        with self.assertRaises(AssertionError):
            holds("a.x > 'true'", {})


class TestWhatAChangeRegenerates(unittest.TestCase):
    """Whole command lists, so a step that should not have run fails as surely as a missing one."""

    def assert_runs(self, played: Played, *commands: str):
        self.assertTrue(played.passed, played.stderr)
        self.assertEqual(played.commands, list(commands))

    def test_the_scripts_get_the_repos_python(self):
        self.assertEqual(Played("README.md").setup, ["uses actions/setup-python"])

    def test_an_unrelated_change_regenerates_nothing(self):
        self.assert_runs(Played("README.md"))

    def test_a_python_manifest_re_resolves_uv_lock_without_upgrading(self):
        for path in ("pyproject.toml", "libs/x/pyproject.toml", "uv.lock"):
            with self.subTest(path=path):
                self.assert_runs(Played(path), _UV_SETUP, "uv lock")

    def test_the_transitive_upgrade_is_opt_in(self):
        played = Played("pyproject.toml", upgrade_python_transitives="true")
        self.assert_runs(played, _UV_SETUP, "uv lock --upgrade")

    def test_a_go_manifest_settles_go_then_refreshes_the_bazel_lock(self):
        # Go cannot move the image, and its publish gate does not fire for it.
        for path in ("a/go.mod", "go.work"):
            with self.subTest(path=path):
                self.assert_runs(Played(path), *_GO, _BAZEL_SETUP, _LOCK_REFRESH)

    def test_a_bazel_manifest_refreshes_the_lock_then_the_pin(self):
        for path in ("MODULE.bazel", ".bazelversion"):
            with self.subTest(path=path):
                self.assert_runs(Played(path), _BAZEL_SETUP, _LOCK_REFRESH, *_PIN)

    def test_the_base_images_version_file_re_derives_only_the_pin(self):
        self.assert_runs(Played("meta/devcontainer_base/VERSION"), _BAZEL_SETUP, *_PIN)

    def test_devcontainer_json_re_resolves_the_feature_lock(self):
        played = Played(".devcontainer/devcontainer.json")
        node, install, upgrade = played.commands
        self.assertEqual(node, "uses actions/setup-node")
        self.assertRegex(install, r"^npm install -g --ignore-scripts @devcontainers/cli@\d")
        self.assertEqual(upgrade, "devcontainer upgrade --workspace-folder .")

    def test_a_grouped_change_settles_go_then_the_lock_then_the_pin(self):
        played = Played("MODULE.bazel", "a/go.mod", "pyproject.toml")
        self.assert_runs(played, _UV_SETUP, "uv lock", *_GO, _BAZEL_SETUP, _LOCK_REFRESH, *_PIN)


class TestAMiswiredCallerIsRefused(unittest.TestCase):
    """An input GitHub let through empty or wrong fails before anything is regenerated."""

    def assert_refused(self, played: Played):
        self.assertFalse(played.passed)
        self.assertEqual(played.commands, [])

    def test_an_empty_path_list(self):
        for paths in ((), ("",), ("", " ", "")):
            with self.subTest(paths=paths):
                self.assert_refused(Played(*paths))

    def test_an_opt_in_that_is_neither_true_nor_false(self):
        for value in ("yes", ""):
            with self.subTest(value=value):
                self.assert_refused(Played("README.md", upgrade_python_transitives=value))


class TestAFailingStepFailsTheAction(unittest.TestCase):
    """The caller commits what it is handed, so a failure has to stop the action, not be skipped."""

    def test_nothing_runs_after_a_failure(self):
        for change, upgrade in (
            ("pyproject.toml", "false"),
            ("pyproject.toml", "true"),
            ("a/go.mod", "false"),
            ("MODULE.bazel", "false"),
            (".devcontainer/devcontainer.json", "false"),
        ):
            ran = Played(change, upgrade_python_transitives=upgrade).commands
            for position, command in enumerate(ran):
                if command.startswith("uses "):
                    continue
                with self.subTest(command=command):
                    played = Played(change, upgrade_python_transitives=upgrade, fails=command)
                    self.assertFalse(played.passed)
                    self.assertEqual(played.commands, ran[: position + 1])
                    self.assertEqual(played.changed_files, "")

    def test_no_step_is_allowed_to_fail(self):
        for step in _ACTION["runs"]["steps"]:
            self.assertNotIn("continue-on-error", step)


class TestWhatIsReported(unittest.TestCase):
    _DERIVED = (
        "a/go.mod",
        "a/go.sum",
        "b/go.mod",
        "b/go.sum",
        "go.work.sum",
        "uv.lock",
        "MODULE.bazel.lock",
        ".devcontainer/Dockerfile",
        ".devcontainer/devcontainer-lock.json",
    )

    def test_every_derived_file_that_moved_is_reported(self):
        played = Played("README.md", moved=self._DERIVED)
        self.assertEqual(played.changed_files.splitlines(), list(self._DERIVED))

    def test_a_file_that_is_not_derived_is_not_reported(self):
        played = Played("pyproject.toml", moved=("pyproject.toml", "uv.lock"))
        self.assertEqual(played.changed_files, "uv.lock")

    def test_nothing_stale_is_empty(self):
        self.assertEqual(Played("pyproject.toml").changed_files, "")


if __name__ == "__main__":
    unittest.main()
