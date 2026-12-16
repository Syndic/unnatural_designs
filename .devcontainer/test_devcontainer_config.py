"""Tests for the wiring between devcontainer.json, the Dockerfile, the base image, and .vscode.

Six couplings live across those files and none of them fails loudly:

  - The `BASE_IMAGE` override has an exact working shape. Every nearby shape either breaks
    every local `devcontainer up` (an empty `--build-arg` overriding the Dockerfile default)
    or silently truncates the digest (a substitution default is split on `:`).
  - The pinned base carries both a tag and a digest, because Renovate needs a tag to compare
    against and the digest is what makes the build reproducible.
  - The lifecycle hooks call the command the base image installs. Calling the workspace copy
    instead still works here — the scripts are checked in — so the mistake would only surface
    in Syndic/.dotfiles, which has no such copy.
  - An extension this repo configures is installed by devcontainer.json. Settings for an
    absent extension bind to nothing, so the feature is missing with no error anywhere.
  - Each cache volume is mounted at a cache *root*, the one anonymous volume is where the
    image's system bazelrc puts the output base (and the workspace rc does not override it),
    and post-create.sh chowns exactly the set of
    volume targets. Too narrow a target leaves the siblings ephemeral, too wide a one shadows
    image content with a stale volume copy, an output base off its volume lands in the
    container's own filesystem, and a target with no chown entry comes up root-owned.
  - Every `curl`/`wget` a Dockerfile RUN runs is a GitHub release download, verified against a
    per-arch sha512 pin that renovate.json can read. A pin Renovate cannot see goes stale, and
    nothing notices until the next version bump fails the image build.

The rationale for the first three is in meta/devcontainer-base/README.md, "Consuming the
image"; for the mounts — which are this repo's, not the base image's — it is in
.claude/CLAUDE.md, "Devcontainer cache volumes"; for the release pins, README "Release binaries".
The parsing helpers are pure so they can be exercised directly, same split as the shell tests
in this directory.
"""

import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.derived_files.sync_base_image_pin import pinned_digest

_HERE = RUNFILES_ROOT / ".devcontainer"
_DEVCONTAINER_JSON = _HERE / "devcontainer.json"
_SETTINGS_JSON = RUNFILES_ROOT / ".vscode" / "settings.json"
_EXTENSIONS_JSON = RUNFILES_ROOT / ".vscode" / "extensions.json"
_CI_WORKFLOW = RUNFILES_ROOT / ".github" / "workflows" / "ci.yml"
_WORKFLOWS_DIR = RUNFILES_ROOT / ".github" / "workflows"
_INSTALL_PINNED_ACTION = (
    RUNFILES_ROOT / ".github" / "actions" / "install-pinned-release-binary" / "action.yml"
)
_INSTALL_PINNED_SCRIPT = _INSTALL_PINNED_ACTION.parent / "install.sh"
_DOCKERFILE = _HERE / "Dockerfile"
_RENOVATE_JSON = RUNFILES_ROOT / "renovate.json"
_HOOKS = (_HERE / "post-create.sh", _HERE / "post-start.sh")
_DEVCONTAINER_WORKFLOW = RUNFILES_ROOT / ".github" / "workflows" / "devcontainer.yml"

# The host-side name CI sets and devcontainer.json reads. Namespaced on purpose — see
# test_the_host_variable_is_the_namespaced_one.
_HOST_ENV_VAR = "DEVCONTAINER_BASE_IMAGE"

# Where the base image installs the dispatcher. Consumers call it by absolute path rather
# than by name so a PATH surprise fails visibly instead of finding some other file.
_PLUMBING_COMMAND = "/usr/local/bin/devcontainer-plumbing"
_BASE_REPOSITORY = "ghcr.io/syndic/unnatural_designs-devcontainer-base"

# The cache roots the volumes persist. `$GOPATH/pkg` is derivable from nothing in this repo —
# `features/go` bakes GOPATH=/go into the image ENV — so this constant is the pin. None of its
# neighbours belongs here: `~/go` is not GOPATH and nothing writes it; `/go` holds image-built
# tools in `bin/` that a volume would shadow; `/go/pkg/mod` omits the sibling `sumdb` cache.
_GOPATH_PKG = "/go/pkg"
_XDG_CACHE_HOME = "~/.cache"

# Bazel's system rc on Linux, which only Bazel inside the container reads.
_SYSTEM_BAZELRC = "/etc/bazel.bazelrc"
_OUTPUT_BASE_RE = re.compile(r"\bstartup --output_base=(?P<path>/[^\s'\"]+)")
# A redirect or `tee` into the system rc; a RUN that only reads it is not a write.
_RC_WRITE_RE = re.compile(rf"(?:>>?|\btee(?:\s+-a)?)\s*{re.escape(_SYSTEM_BAZELRC)}(?![\w./-])")
# The workspace rc is read after the system rc, so its startup option would win.
_WORKSPACE_BAZELRC = RUNFILES_ROOT / ".bazelrc"
_RC_OUTPUT_BASE_LINE_RE = re.compile(r"^\s*startup\b.*--output_base\b", re.MULTILINE)

# Docker's `--mount` spellings for the same key.
_MOUNT_KEY_ALIASES = {"src": "source", "dst": "target", "destination": "target"}

_LOCAL_ENV_RE = re.compile(
    r"\A\$\{localEnv:(?P<var>[A-Za-z_][A-Za-z0-9_]*)(?::(?P<default>.*))?\}\Z"
)

# post-create.sh's ownership loop, split into the paths it names and the body that has to act
# on them. `.+?`/`.*?` are lazy so the first `done` at column 0 closes the loop.
_CHOWN_LOOP_RE = re.compile(
    r"^for volume_target in (?P<paths>.+?); do\n(?P<body>.*?)^done$",
    re.MULTILINE | re.DOTALL,
)
# The path has to be an argument of the chown itself, not merely a mention on the same line or
# somewhere below it — hence `[^;&|\n]`, which bounds the gap at both a command separator and a
# newline. The `\n` is not redundant with the absent DOTALL: `.` stops at a newline but a
# negated character class does not. Comment lines are stripped before this runs, so a chown
# that has been commented out — the realistic way this regresses, while someone is testing an
# ownership hypothesis by hand — does not read as one.
_CHOWN_OF_LOOP_VAR_RE = re.compile(r'\bchown\b[^;&|\n]*"\$volume_target"')
_SHELL_COMMENT_LINE_RE = re.compile(r"^\s*#.*$", re.MULTILINE)


def scan_outside_comments(text: str):
    """Yield `(char, in_string)` for every character of `text` that is not in a comment.

    `in_string` covers the quotes themselves, so a `//` inside a JSON string value is data
    and a `,` inside one is never mistaken for a trailing comma.
    """
    i, n, in_string = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_string:
            yield ch, True
            if ch == "\\" and i + 1 < n:
                yield text[i + 1], True
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            yield ch, True
            i += 1
            continue
        if text.startswith("//", i):
            nl = text.find("\n", i)
            i = n if nl == -1 else nl
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        yield ch, False
        i += 1


def strip_jsonc(text: str) -> str:
    """Turn JSONC (comments + trailing commas, which devcontainer.json uses) into JSON."""
    chars = list(scan_outside_comments(text))

    # Next significant character strictly after each index, precomputed in one reverse pass:
    # a trailing comma is one whose next significant character closes a container. Whitespace
    # *inside* a string stays significant, so a `,` in a string value is never a candidate.
    next_significant: list[str | None] = [None] * len(chars)
    nxt: str | None = None
    for idx in range(len(chars) - 1, -1, -1):
        next_significant[idx] = nxt
        ch, in_string = chars[idx]
        if in_string or not ch.isspace():
            nxt = ch

    return "".join(
        ch
        for idx, (ch, in_string) in enumerate(chars)
        if not (ch == "," and not in_string and next_significant[idx] in ("}", "]"))
    )


def parse_local_env(value: str) -> tuple[str, str | None]:
    """Split a `${localEnv:NAME}` / `${localEnv:NAME:default}` substitution.

    Returns `(name, default)` with `default` None when the substitution carries none — the
    case that passes an empty `--build-arg` and overrides the Dockerfile's own default.
    """
    match = _LOCAL_ENV_RE.match(value)
    if not match:
        raise ValueError(f"not a localEnv substitution: {value!r}")
    return match.group("var"), match.group("default")


def parse_mount(spec: str) -> dict[str, str]:
    """Split one `source=…,target=…,type=…` mount string into its fields.

    Valueless flags (`readonly`) are real mount syntax and come back mapped to `""`. Docker's
    aliases (`src`, `dst`, `destination`) come back under the key they alias.
    """
    fields = {}
    for part in spec.split(","):
        key, _, value = part.partition("=")
        key = key.strip()
        fields[_MOUNT_KEY_ALIASES.get(key, key)] = value.strip()
    return fields


def chown_targets(text: str) -> list[str]:
    """The paths post-create.sh actually makes writable.

    Both halves of the loop are checked, because either on its own is satisfiable without the
    other: the header names the paths, and the body has to chown the loop variable. A body that
    chowns a literal — or that stops chowning at all — leaves a volume root-owned with the
    header still reading exactly right, which is the failure this helper exists to catch.

    Paths come back as written, `$HOME` included — see `expand_home`.
    """
    match = _CHOWN_LOOP_RE.search(text)
    if not match:
        raise ValueError("post-create.sh has no `for volume_target in …; do … done` loop")
    body = _SHELL_COMMENT_LINE_RE.sub("", match.group("body"))
    if not _CHOWN_OF_LOOP_VAR_RE.search(body):
        raise ValueError('the volume_target loop body does not chown "$volume_target"')
    return [path.strip().strip('"') for path in match.group("paths").split()]


def expand_home(path: str, home: str) -> str:
    """Resolve `~` / `$HOME` against the *container's* home, never this runner's."""
    for prefix in ("~", "$HOME", "${HOME}"):
        if path == prefix or path.startswith(prefix + "/"):
            return home + path[len(prefix) :]
    return path


# A heredoc body is not instructions; see dockerfile_instructions.
_HEREDOC_RE = re.compile(r"<<-?\s*[\"']?[A-Za-z_]\w*")


def dockerfile_instructions(text: str) -> list[tuple[str, str]]:
    """Ordered `(KEYWORD, arguments)`, one per instruction, with `\\`-continuations joined.

    Comment lines are dropped, inside a continuation too, as Docker drops them. A heredoc raises
    instead of being read: its body would come back as instructions it isn't, and every check
    built on this would then be judging the wrong text.
    """
    instructions, current = [], None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _HEREDOC_RE.search(stripped):
            raise ValueError(f"heredocs are not supported by this reader: {stripped!r}")
        piece = stripped.removesuffix("\\").strip()
        current = piece if current is None else f"{current} {piece}"
        if not stripped.endswith("\\"):
            head, _, rest = current.partition(" ")
            instructions.append((head.upper(), rest.strip()))
            current = None
    if current is not None:
        raise ValueError("the Dockerfile ends inside a `\\` continuation")
    return instructions


def system_rc_output_base(dockerfile_text: str) -> str:
    """The output base the image's system bazelrc sets, read off the one RUN that writes it."""
    writes = [
        arguments
        for keyword, arguments in dockerfile_instructions(dockerfile_text)
        if keyword == "RUN" and _RC_WRITE_RE.search(arguments)
    ]
    if len(writes) != 1:
        raise ValueError(f"expected one RUN writing {_SYSTEM_BAZELRC}, found {len(writes)}")
    match = _OUTPUT_BASE_RE.search(writes[0])
    if not match:
        raise ValueError(f"the RUN writing {_SYSTEM_BAZELRC} sets no startup --output_base")
    return match.group("path")


def split_flags(arguments: str) -> tuple[list[str], str]:
    """Split an instruction's leading `--flag[=value]` tokens from the rest of its arguments."""
    flags, rest = [], arguments
    while rest.startswith("--"):
        flag, _, rest = rest.partition(" ")
        flags.append(flag)
        rest = rest.lstrip()
    return flags, rest


def parse_from(argument: str) -> tuple[str, str | None]:
    """Split a FROM argument into `(image, stage_alias)`, past any `--platform=` flag."""
    parts = split_flags(argument)[1].split()
    if len(parts) >= 3 and parts[1].upper() == "AS":
        return parts[0], parts[2]
    return parts[0], None


class TestJsoncReader(unittest.TestCase):
    """The reader the config assertions stand on; a lenient one would make them vacuous."""

    def test_line_comment_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{\n// note\n"a": 1\n}')), {"a": 1})

    def test_block_comment_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{/* note */"a": 1}')), {"a": 1})

    def test_double_slash_inside_a_string_survives(self):
        # The failure this prevents: eating the rest of the line from a URL or an image
        # reference, which turns a real assertion into a parse error or a missing key.
        self.assertEqual(
            json.loads(strip_jsonc('{"a": "https://example.test/x", "b": 1}')),
            {"a": "https://example.test/x", "b": 1},
        )

    def test_trailing_comma_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{"a": [1, 2,],}')), {"a": [1, 2]})

    def test_comma_inside_a_string_before_a_brace_survives(self):
        self.assertEqual(json.loads(strip_jsonc('{"a": "x,}"}')), {"a": "x,}"})

    def test_escaped_quote_does_not_end_the_string(self):
        self.assertEqual(
            json.loads(strip_jsonc(r'{"a": "he said \"//\"", "b": 2}')),
            {"a": 'he said "//"', "b": 2},
        )


# Settings namespace -> the extension that contributes it. There is no offline registry for
# this — the link lives in each extension's own package.json — so it is a hand-kept table, and
# test_no_stale_mappings keeps it from rotting.
_CONFIGURED_BY = {
    "bazel": "bazelbuild.vscode-bazel",
    "coverage-gutters": "ryanluker.vscode-coverage-gutters",
    "go": "golang.go",
    "prettier": "esbenp.prettier-vscode",
    "python": "ms-python.python",
    "shellcheck": "timonwong.shellcheck",
    "taskManager": "cnshenj.vscode-task-manager",
    "todo-tree": "gruntfuggly.todo-tree",
    "triggerTaskOnSave": "Gruntfuggly.triggertaskonsave",
    "yaml": "redhat.vscode-yaml",
}

# VS Code's own namespaces, which no extension has to supply.
_BUILT_IN = frozenset({"editor", "files"})


def settings_namespaces(settings: dict) -> set[str]:
    """First segment of every real setting key. `// ...` are doc keys, `[lang]` are blocks."""
    return {
        key.split(".")[0]
        for key in settings
        if not key.startswith("//") and not key.startswith("[")
    }


def named_formatters(settings: dict) -> set[str]:
    """Extension ids named outright as a formatter, at top level or in a [language] block."""
    found = set()
    for key, value in settings.items():
        if key == "editor.defaultFormatter" and isinstance(value, str):
            found.add(value)
        elif key.startswith("[") and isinstance(value, dict):
            found |= named_formatters(value)
    return found


class TestConfiguredExtensions(unittest.TestCase):
    """Settings wire the editor to extensions; only devcontainer.json installs them.

    `.vscode/extensions.json` is a recommendation list — a dismissable prompt — and is
    deliberately not asserted against the install list in either direction. Recommending
    something the container does not bundle is a legitimate thing to do, and the container
    bundles one the list does not recommend (the task manager, which is container-only).

    What has to hold is narrower: an extension this repo *configures* must be installed, or
    the settings bind to nothing. That is how the shellcheck wiring first shipped — settings
    and docs in place, extension absent, nothing raising a word about it.
    """

    @classmethod
    def setUpClass(cls):
        config = json.loads(strip_jsonc(_DEVCONTAINER_JSON.read_text(encoding="utf-8")))
        vscode = config["customizations"]["vscode"]
        cls.installed = {name.casefold() for name in vscode["extensions"]}
        cls.workspace = json.loads(strip_jsonc(_SETTINGS_JSON.read_text(encoding="utf-8")))
        cls.container = vscode["settings"]
        cls.settings = (cls.workspace, cls.container)
        cls.namespaces = set().union(*(settings_namespaces(s) for s in cls.settings))
        recommendations = json.loads(strip_jsonc(_EXTENSIONS_JSON.read_text(encoding="utf-8")))
        cls.recommended = {name.casefold() for name in recommendations["recommendations"]}

    def test_every_configured_extension_is_installed(self):
        configured = {_CONFIGURED_BY[ns] for ns in self.namespaces if ns in _CONFIGURED_BY}
        missing = sorted(e for e in configured if e.casefold() not in self.installed)
        self.assertEqual(
            missing,
            [],
            "configured in settings but not in devcontainer.json's extensions list",
        )

    def test_every_settings_namespace_is_accounted_for(self):
        """Without this, a new extension's settings simply miss the table and go unchecked."""
        unknown = sorted(self.namespaces - set(_CONFIGURED_BY) - _BUILT_IN)
        self.assertEqual(
            unknown,
            [],
            "settings namespaces that are neither mapped in _CONFIGURED_BY nor listed in "
            "_BUILT_IN — add each to whichever it is",
        )

    def test_no_stale_mappings(self):
        stale = sorted(set(_CONFIGURED_BY) - self.namespaces)
        self.assertEqual(stale, [], "_CONFIGURED_BY entries whose settings are gone")

    def test_formatters_named_in_container_settings_are_installed(self):
        """`editor.defaultFormatter` names an extension by id rather than by namespace."""
        missing = sorted(
            n for n in named_formatters(self.container) if n.casefold() not in self.installed
        )
        self.assertEqual(missing, [], "named as editor.defaultFormatter but not installed")

    def test_formatters_named_in_workspace_settings_reach_both_windows(self):
        """Scope decides which list has to carry the extension.

        `editor.defaultFormatter` is the one setting that raises when its extension is absent —
        "configured as formatter but it is not available", on every save — where an unknown
        `go.*` or `coverage-gutters.*` key is simply inert. Workspace settings load in a host
        window as well as in the container, so a formatter named here has to be reachable from
        both lists.

        Empty today by construction: the [python] block lives in devcontainer.json's
        container-scoped settings precisely because ruff is not recommended host-side. That is
        the point — this fires the moment a formatter is named at a scope the host also reads.
        """
        named = named_formatters(self.workspace)
        self.assertEqual(
            sorted(n for n in named if n.casefold() not in self.recommended),
            [],
            "named as a formatter in .vscode/settings.json, which a host window reads, but not "
            "recommended there — move the block to devcontainer.json or recommend the extension",
        )
        self.assertEqual(
            sorted(n for n in named if n.casefold() not in self.installed),
            [],
            "named as a formatter in .vscode/settings.json but not installed in the container",
        )


class TestPinnedShellcheck(unittest.TestCase):
    """The editor extension runs the shellcheck the Dockerfile installs.

    A wrong `executablePath` makes the extension fail to spawn, so the editor shows no
    diagnostics and no error worth noticing. CI's half of the pin is
    TestCiInstallsTheDevcontainerPins.
    """

    @classmethod
    def setUpClass(cls):
        cls.dockerfile = _DOCKERFILE.read_text(encoding="utf-8")
        config = json.loads(strip_jsonc(_DEVCONTAINER_JSON.read_text(encoding="utf-8")))
        cls.settings = config["customizations"]["vscode"]["settings"]

    def test_the_extension_points_at_the_binary_the_dockerfile_installs(self):
        # Pulled out rather than matched in place, so a mismatch reports two paths instead of
        # the whole Dockerfile.
        installed = re.search(r'install -m 0755 "[^"]*/shellcheck" (\S+)', self.dockerfile)
        self.assertIsNotNone(installed, "no shellcheck install line found in the Dockerfile")
        self.assertEqual(
            self.settings["shellcheck.executablePath"],
            installed.group(1),
            "devcontainer.json points the extension somewhere other than where the Dockerfile "
            "installs shellcheck",
        )


class TestCiInstallsTheDevcontainerPins(unittest.TestCase):
    """CI's lint gates run the Dockerfile's pinned binaries, read through one composite action.

    A version restated in CI drifts from the container's, so whether a finding exists depends on
    where you looked; a gate that installs nothing lints under the runner image's own copy, which
    is the same drift with no restated version to grep for. Both stay green.
    """

    _ACTION_REF = "./.github/actions/install-pinned-release-binary"
    # What each lint gate must install. actionlint needs shellcheck too, for its `run:` blocks.
    _GATES = (("shellcheck", ["shellcheck"]), ("actionlint", ["shellcheck", "actionlint"]))
    _ARCHES = ("AMD64", "ARM64")

    @classmethod
    def setUpClass(cls):
        cls.dockerfile = _DOCKERFILE.read_text(encoding="utf-8")
        cls.ci_jobs = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
        cls.action = _INSTALL_PINNED_ACTION.read_text(encoding="utf-8")
        cls.script = _INSTALL_PINNED_SCRIPT.read_text(encoding="utf-8")
        # Every caller in every workflow, so a new one is covered without an edit here.
        cls.callers = {}
        for workflow in sorted(_WORKFLOWS_DIR.glob("*.y*ml")):
            jobs = yaml.safe_load(workflow.read_text(encoding="utf-8")).get("jobs", {})
            for job, body in jobs.items():
                steps = [st for st in body.get("steps", []) if st.get("uses") == cls._ACTION_REF]
                if steps:
                    cls.callers[(workflow.name, job)] = steps

    def test_each_gate_installs_its_pinned_tools(self):
        for job, tools in self._GATES:
            with self.subTest(job=job):
                steps = self.callers.get(("ci.yml", job), [])
                self.assertEqual([step["with"]["tool"] for step in steps], tools)

    def test_every_installed_tool_is_pinned_and_known_to_the_script(self):
        tools = {step["with"]["tool"] for steps in self.callers.values() for step in steps}
        self.assertTrue(tools, "no job installs anything through the action")
        for tool in sorted(tools):
            with self.subTest(tool=tool):
                self.assertRegex(self.dockerfile, rf"(?m)^ARG {tool.upper()}_VERSION=\S")
                for arch in self._ARCHES:
                    self.assertRegex(self.dockerfile, rf"(?m)^ARG {tool.upper()}_SHA512_{arch}=\S")
                self.assertRegex(
                    self.script, rf"(?m)^\s*{re.escape(tool)}\)", f"no release layout for {tool}"
                )

    def test_the_script_reads_the_pin_and_verifies_it(self):
        for needle in (
            '"s/^ARG ${prefix}_VERSION=//p"',
            '"s/^ARG ${prefix}_SHA512_${pin_arch}=//p"',
            "sha512sum -c -",
        ):
            # assertTrue, not assertIn: a failing assertIn renders the whole file.
            self.assertTrue(needle in self.script, f"the install script no longer has {needle}")
        self.assertTrue(
            '"${GITHUB_ACTION_PATH}/install.sh"' in self.action,
            "the action no longer runs the tracked script the shellcheck job lints",
        )

    def test_no_version_is_restated(self):
        # Any x.y.z literal, not just `tool-vX.Y`: `version="v0.11.0"` restates a pin as surely.
        # Workflow text is read from parsed steps, so a `uses:` SHA's `# v7.0.1` comment is not.
        literal = re.compile(r"v?\d+\.\d+\.\d+")
        sources = [("the action", self.action), ("install.sh", self.script)]
        for job, _ in self._GATES:
            for step in self.ci_jobs[job]["steps"]:
                for value in [step.get("run", ""), *step.get("with", {}).values()]:
                    sources.append((f"ci.yml:{job}", str(value)))
        for name, text in sources:
            with self.subTest(source=name):
                self.assertEqual(literal.findall(text), [], f"{name} restates a version")


def renovate_regex(pattern: str) -> re.Pattern:
    """Compile one of renovate.json's `matchStrings` — JS named groups — as a Python regex."""
    return re.compile(re.sub(r"\(\?<(?=[A-Za-z_])", "(?P<", pattern))


class TestRenovateRegex(unittest.TestCase):
    def test_named_groups_are_translated(self):
        self.assertEqual(renovate_regex("(?<v>\\d+)").match("12").group("v"), "12")

    def test_lookbehinds_are_left_alone(self):
        self.assertIsNotNone(renovate_regex("(?<=a)(?<!b)(?<v>c)").search("ac"))


class TestVerifiedReleaseDownloads(unittest.TestCase):
    """What the Dockerfile's own downloads must look like.

    Every `curl`/`wget` a RUN runs is a GitHub release download, saved with `-o` and checked with
    `sha512sum -c` before anything touches that file, and no `ADD` fetches a URL. Every arch has a
    pin naming the same release as the version ARG the download uses, and renovate.json's
    Dockerfile managers still extract every version and pin. Package-manager fetches (apt, uv)
    are out of scope.
    """

    # The base image is published for these (meta/devcontainer-base/BUILD.bazel), and each is a
    # `dpkg --print-architecture` value the install RUNs switch on.
    _ARCHES = ("amd64", "arm64")
    _VERSION_ARG_RE = re.compile(
        r"^# renovate: datasource=github-releases depName=(?P<dep>\S+)\n"
        r"ARG (?P<tool>\w+)_VERSION=(?P<version>\S+)$",
        re.MULTILINE,
    )
    # Any mention is a fetch, however it is invoked. The one exemption is an `apt-get install`
    # package list, which installs curl rather than running it; the list stops at a command
    # substitution, so nothing can run inside it unseen.
    _FETCH_RE = re.compile(r"\b(?:curl|wget)\b")
    _APT_INSTALL_RE = re.compile(r"\bapt-get\s+(?:-\S+\s+)*install\b[^&;|$`()]*")
    _RELEASE_URL_RE = re.compile(r"https://github\.com/(?P<dep>[^/]+/[^/]+)/releases/download/")
    _OUTPUT_RE = re.compile(r"\bcurl\b[^&|;]*?\s-o\s+(?P<path>\S+)")
    _VERSION_REF_RE = re.compile(r"\$\{(?P<tool>\w+)_VERSION\b")

    @classmethod
    def setUpClass(cls):
        cls.dockerfile = _DOCKERFILE.read_text(encoding="utf-8")
        cls.renovate = json.loads(_RENOVATE_JSON.read_text(encoding="utf-8"))
        cls.instructions = dockerfile_instructions(cls.dockerfile)
        cls.fetches = [
            command
            for kind, arguments in cls.instructions
            if kind == "RUN"
            for command in [cls._APT_INSTALL_RE.sub(" ", split_flags(arguments)[1])]
            if cls._FETCH_RE.search(command)
        ]
        cls.versions = {
            m.group("tool"): (m.group("dep"), m.group("version"))
            for m in cls._VERSION_ARG_RE.finditer(cls.dockerfile)
        }

    def release(self, run: str) -> tuple[str, str, str]:
        """`(dep, tool, version)` for a download RUN, asserting its URL and version ARG agree."""
        url = self._RELEASE_URL_RE.search(run)
        self.assertIsNotNone(url, f"fetch is not a GitHub release download: {run[:120]}")
        tools = {m.group("tool") for m in self._VERSION_REF_RE.finditer(run)}
        self.assertEqual(len(tools), 1, f"expected one *_VERSION ARG in: {run[:120]}")
        (tool,) = tools
        self.assertIn(tool, self.versions, f"no github-releases marker above {tool}_VERSION")
        dep, version = self.versions[tool]
        self.assertEqual(url.group("dep"), dep, f"{tool}_VERSION tracks {dep}, not the URL's repo")
        return dep, tool, version

    def pin(self, dep: str, tool: str, version: str, arch: str) -> str:
        """The digest pinned for `arch`, asserting the comment Renovate reads above it."""
        match = re.search(
            rf"^# renovate: datasource=github-release-attachments depName={re.escape(dep)} "
            rf"digestVersion=(?P<version>\S+)\nARG {tool}_SHA512_{arch.upper()}=(?P<digest>\S*)$",
            self.dockerfile,
            re.MULTILINE,
        )
        self.assertIsNotNone(match, f"no {tool}_SHA512_{arch.upper()} pin for {dep}")
        self.assertEqual(
            match.group("version"),
            version,
            f"{tool}_SHA512_{arch.upper()} is pinned for a different release than "
            f"{tool}_VERSION downloads",
        )
        self.assertRegex(match.group("digest"), r"\A[0-9a-f]{128}\Z", "not a sha512 hex digest")
        return match.group("digest")

    def test_there_are_fetches_to_check(self):
        # Guards the rest against vacuous passes if the fetch pattern ever stops matching.
        self.assertTrue(self.fetches)

    def test_each_fetch_is_one_pinned_release_download(self):
        for run in self.fetches:
            with self.subTest(run=run[:80]):
                # One per RUN, so every URL, output path and check below is unambiguous.
                self.assertEqual(len(self._FETCH_RE.findall(run)), 1)
                dep, tool, version = self.release(run)
                for arch in self._ARCHES:
                    self.pin(dep, tool, version, arch)
                    self.assertIn(f"${{{tool}_SHA512_{arch.upper()}}}", run)

    def test_each_download_is_verified_before_use(self):
        for run in self.fetches:
            with self.subTest(run=run[:80]):
                output = self._OUTPUT_RE.search(run)
                self.assertIsNotNone(output, "download is not saved with `curl -o`")
                path = output.group("path")
                check = f'echo "${{SHA512}}  {path}" | sha512sum -c -'
                self.assertIn(check, run, f"{path} is not the file sha512sum checks")
                # The lookahead stops `/tmp/yq` from matching `/tmp/yq-unchecked`.
                mention = rf"{re.escape(path)}(?![^\s\"'])"
                unchecked = run[output.end() : run.index(check)]
                self.assertNotRegex(unchecked, mention, f"{path} is used before its check")
                uses = [
                    m.start()
                    for m in re.finditer(rf"\b(?:install|tar)\b[^&|;]*{mention}", run)
                    if m.start() > run.index(check)
                ]
                self.assertTrue(uses, f"nothing installs or extracts the checked {path}")

    def test_no_add_fetches_a_url(self):
        # ADD's own download is unverified unless it carries `--checksum`, which nothing here
        # uses; a verified curl in a RUN is the one shape these checks understand.
        for kind, arguments in self.instructions:
            if kind == "ADD":
                with self.subTest(add=arguments[:80]):
                    self.assertNotRegex(split_flags(arguments)[1], r"\w+://|\bgit@")

    def test_renovate_reads_every_version_and_pin(self):
        managers = [
            renovate_regex(pattern)
            for manager in self.renovate["customManagers"]
            if "/^\\.devcontainer/Dockerfile$/" in manager["managerFilePatterns"]
            for pattern in manager["matchStrings"]
        ]
        extracted = {
            (
                m.groupdict().get("datasource"),
                m.group("depName"),
                m.group("currentValue"),
                m.groupdict().get("currentDigest"),
            )
            for regex in managers
            for m in regex.finditer(self.dockerfile)
        }
        for run in self.fetches:
            dep, tool, version = self.release(run)
            with self.subTest(tool=tool):
                self.assertIn(("github-releases", dep, version, None), extracted)
                for arch in self._ARCHES:
                    digest = self.pin(dep, tool, version, arch)
                    self.assertIn(("github-release-attachments", dep, version, digest), extracted)


class TestLocalEnvParsing(unittest.TestCase):
    def test_default_is_returned(self):
        self.assertEqual(parse_local_env("${localEnv:X:fallback}"), ("X", "fallback"))

    def test_missing_default_is_none(self):
        self.assertEqual(parse_local_env("${localEnv:X}"), ("X", None))

    def test_empty_default_is_distinct_from_missing(self):
        self.assertEqual(parse_local_env("${localEnv:X:}"), ("X", ""))

    def test_non_substitution_rejected(self):
        with self.assertRaises(ValueError):
            parse_local_env("plain-value")


class TestBaseImageOverride(unittest.TestCase):
    """The three-line Dockerfile shape and the substitution that selects between its halves."""

    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(strip_jsonc(_DEVCONTAINER_JSON.read_text(encoding="utf-8")))
        cls.instructions = dockerfile_instructions(_DOCKERFILE.read_text(encoding="utf-8"))
        cls.froms = [
            (idx, *parse_from(arg))
            for idx, (kind, arg) in enumerate(cls.instructions)
            if kind == "FROM"
        ]

    def _build_arg(self) -> str:
        return self.config["build"]["args"]["BASE_IMAGE"]

    def _global_arg_default(self) -> tuple[int, str]:
        for idx, (kind, arg) in enumerate(self.instructions):
            if kind == "ARG" and arg.startswith("BASE_IMAGE="):
                return idx, arg.split("=", 1)[1]
        raise AssertionError("Dockerfile declares no BASE_IMAGE ARG")

    def test_substitution_has_a_default(self):
        # Without one the CLI passes `--build-arg BASE_IMAGE=`, which overrides the
        # Dockerfile's ARG default with the empty string and breaks FROM for every local up.
        _, default = parse_local_env(self._build_arg())
        self.assertIsNotNone(default)
        self.assertNotEqual(default, "")

    def test_substitution_default_is_colon_free(self):
        # The CLI splits the substitution on `:` and takes field 2, so anything after a colon
        # is silently dropped — a digest, or even a plain `repo:tag`, cannot live here.
        _, default = parse_local_env(self._build_arg())
        self.assertNotIn(":", default)

    def test_the_host_variable_is_the_namespaced_one(self):
        # Deliberately not the build arg's own name: this one is read from the developer's
        # environment and goes into FROM unvalidated, so a stray generic `BASE_IMAGE` export
        # must not select their base image.
        name, _ = parse_local_env(self._build_arg())
        self.assertEqual(name, _HOST_ENV_VAR)

    def test_ci_sets_the_same_variable(self):
        # The two sides are a hand-coupling across files: a rename here without one in the
        # workflow leaves CI passing an env var nothing reads, and the override silently
        # degrades to the pinned digest — a green build that tested the wrong image.
        workflow = _DEVCONTAINER_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn(f"{_HOST_ENV_VAR}:", workflow)
        self.assertIn("devcontainer-base:ci", workflow)

    def test_arg_default_equals_the_substitution_default(self):
        # The two defaults are the same sentinel, so an unset BASE_IMAGE and an explicitly
        # passed `pinned-base` resolve to the same stage.
        _, arg_default = self._global_arg_default()
        _, substitution_default = parse_local_env(self._build_arg())
        self.assertEqual(arg_default, substitution_default)

    def test_arg_precedes_every_from(self):
        # An ARG after the first FROM is stage-scoped and invisible to FROM.
        arg_index, _ = self._global_arg_default()
        self.assertLess(arg_index, min(idx for idx, _, _ in self.froms))

    def test_sentinel_is_a_stage_alias_on_the_pinned_base(self):
        # `AS <sentinel>` is what makes Renovate treat the consuming FROM as an internal stage
        # reference and skip it; without the alias it emits `pinned-base` as a bogus dep.
        _, sentinel = self._global_arg_default()
        aliases = {alias: image for _, image, alias in self.froms if alias}
        self.assertIn(sentinel, aliases)
        self.assertTrue(aliases[sentinel].startswith(f"{_BASE_REPOSITORY}:"))

    def test_pinned_base_carries_both_a_tag_and_a_digest(self):
        # Digest for reproducibility, tag for Renovate to have something to compare against —
        # the same pairing MODULE.bazel's oci.pull uses for this image's own base.
        #
        # The digest half comes from sync_base_image_pin, which owns the pin and rewrites it;
        # a second regex here would be the copy that silently stops agreeing with the writer.
        _, sentinel = self._global_arg_default()
        image = next(img for _, img, alias in self.froms if alias == sentinel)
        reference, _, _ = image.partition("@")
        self.assertRegex(reference, rf"\A{re.escape(_BASE_REPOSITORY)}:[\w][\w.-]*\Z")
        # Raises if the Dockerfile carries no single well-formed pinned FROM.
        pinned_digest(_DOCKERFILE.read_text(encoding="utf-8"))

    def test_alias_precedes_the_consuming_from(self):
        # Renovate's stage-name check only knows aliases declared above the line it is looking
        # at, so the order — not just the presence of the alias — is what keeps it quiet.
        _, sentinel = self._global_arg_default()
        alias_index = next(idx for idx, _, alias in self.froms if alias == sentinel)
        consuming_index = next(idx for idx, image, _ in self.froms if "${BASE_IMAGE}" in image)
        self.assertLess(alias_index, consuming_index)

    def test_the_last_stage_is_the_overridable_one(self):
        # The image the devcontainer runs is the final stage; if the pinned-base stage were
        # last, the override would resolve and then be ignored.
        _, image, _ = self.froms[-1]
        self.assertEqual(image, "${BASE_IMAGE}")


_ARG_REF_RE = re.compile(r"\$(?:\{(?P<braced>\w+)\}|(?P<bare>\w+))")


def image_references(instructions: list[tuple[str, str]]) -> list[str]:
    """Images the build pulls: `FROM`, `COPY --from=`, and `RUN --mount=…,from=` sources.

    `$NAME`/`${NAME}` resolve to the latest ARG default above them; one with no default stays
    as written, so it fails a pin check rather than being skipped. A stage alias (compared
    case-insensitively, as Docker does) or a stage index names a stage of this build, not an
    image, which is how `${BASE_IMAGE}` drops out: its default is the `pinned-base` alias.
    """
    defaults, stages, images = {}, set(), []

    def resolve(reference: str) -> str:
        return _ARG_REF_RE.sub(lambda m: defaults.get(m["braced"] or m["bare"], m[0]), reference)

    for kind, arguments in instructions:
        flags, rest = split_flags(arguments)
        alias = None
        if kind == "ARG":
            # One ARG can declare several `NAME[=default]` pairs; shlex keeps quoted values whole.
            for declaration in shlex.split(rest):
                name, has_default, default = declaration.partition("=")
                if has_default:
                    defaults[name] = default
            continue
        if kind == "FROM":
            image, alias = parse_from(arguments)
            sources = [image]
        elif kind == "COPY":
            sources = [f.removeprefix("--from=") for f in flags if f.startswith("--from=")]
        elif kind == "RUN":
            sources = [
                option.removeprefix("from=")
                for f in flags
                if f.startswith("--mount=")
                for option in f.removeprefix("--mount=").split(",")
                if option.startswith("from=")
            ]
        else:
            continue
        for source in map(resolve, sources):
            if source.lower() not in stages and not source.isdigit():
                images.append(source)
        if alias:
            stages.add(alias.lower())
    return images


def run_smoke_block(
    pattern: re.Pattern, what: str, *, env: dict[str, str], cwd: Path | None = None
) -> subprocess.CompletedProcess:
    """Run the devcontainer.yml smoke-test block `pattern` matches, as written, under strict bash.

    `what` names the check for the failure raised when no block matches, so a deleted or reworded
    check fails its tests rather than passing with nothing run. bash is resolved up front, so
    `env` may carry a PATH that does not contain it.
    """
    block = pattern.search(_DEVCONTAINER_WORKFLOW.read_text(encoding="utf-8"))
    if block is None:
        raise AssertionError(f"devcontainer.yml's smoke test no longer {what}")
    bash = shutil.which("bash")
    if bash is None:
        raise AssertionError("bash is needed to run a smoke-test block")
    return subprocess.run(
        [bash, "-euo", "pipefail", "-c", textwrap.dedent(block.group(0))],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env,
    )


class TestSmokeTestChecksTheUvVersion(unittest.TestCase):
    """The smoke test fails when the uv it runs is not the version the Dockerfile's tag names.

    The pin test below holds both halves present; this holds them in agreement, which only a
    built image can show. The block is run as written, against the real Dockerfile and a stub uv,
    and found by its code rather than its comment, so rewording the comment cannot hide it.
    """

    _BLOCK_RE = re.compile(
        r"^( *)want=\"\$\(sed -n 's\|\^COPY --from=ghcr\.io/astral-sh/uv:.*?^\1fi$",
        re.MULTILINE | re.DOTALL,
    )

    def run_block(self, reported: str, dockerfile: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".devcontainer").mkdir()
            (root / ".devcontainer/Dockerfile").write_text(dockerfile, encoding="utf-8")
            uv = root / "bin/uv"
            uv.parent.mkdir()
            uv.write_text(f"#!/bin/sh\necho 'uv {reported} (x86_64-unknown-linux-musl)'\n")
            uv.chmod(uv.stat().st_mode | stat.S_IXUSR)
            return run_smoke_block(
                self._BLOCK_RE,
                "checks uv's version",
                cwd=root,
                env={**os.environ, "PATH": f"{uv.parent}{os.pathsep}{os.environ['PATH']}"},
            )

    def pinned_tag(self) -> str:
        """The tag as the image-pin test reads it, ARGs resolved, rather than another copy of the
        smoke test's own parse, so a uv line the sed cannot read fails here instead of agreeing."""
        dockerfile = _DOCKERFILE.read_text(encoding="utf-8")
        uv = [
            image
            for image in image_references(dockerfile_instructions(dockerfile))
            if image.startswith("ghcr.io/astral-sh/uv:")
        ]
        self.assertEqual(len(uv), 1, f"expected one uv image reference, got {uv}")
        return uv[0].removeprefix("ghcr.io/astral-sh/uv:").partition("@")[0]

    def test_the_pinned_version_passes(self):
        done = self.run_block(self.pinned_tag(), _DOCKERFILE.read_text(encoding="utf-8"))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_another_version_fails(self):
        done = self.run_block("0.0.1", _DOCKERFILE.read_text(encoding="utf-8"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"pins '{self.pinned_tag()}'", done.stderr)

    def test_a_dockerfile_it_cannot_read_fails(self):
        """A reworded COPY line must not leave an empty expectation that nothing is held to.

        Against a real version the mismatch branch already fails; a uv reporting no version would
        equal the empty expectation, and only the empty-expectation guard stops that passing.
        """
        tag = self.pinned_tag()
        unreadable = f"COPY --from=ghcr.io/astral-sh/uv:{tag} /uv /usr/local/bin/\n"
        for reported in (tag, ""):
            with self.subTest(reported=reported):
                done = self.run_block(reported, unreadable)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("pins ''", done.stderr)


class TestSmokeTestRefusesGh(unittest.TestCase):
    """The smoke test fails when `gh` is on the image's PATH, since `gh` runs on the host.

    Run as written against a PATH this test controls, so the runner's own `gh` decides nothing,
    and found by its code rather than its comment. Rationale: .claude/CLAUDE.md, "Run all tooling
    in the devcontainer".
    """

    _BLOCK_RE = re.compile(
        r"^( *)if command -v gh >/dev/null; then$.*?^\1fi$", re.MULTILINE | re.DOTALL
    )

    def run_block(self, with_gh: bool) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            if with_gh:
                gh = bin_dir / "gh"
                gh.write_text("#!/bin/sh\n")
                gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
            return run_smoke_block(self._BLOCK_RE, "refuses gh", env={"PATH": str(bin_dir)})

    def test_an_image_without_gh_passes(self):
        done = self.run_block(with_gh=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_an_image_with_gh_fails(self):
        done = self.run_block(with_gh=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("belongs on the host", done.stderr)


class TestImageReferencesArePinned(unittest.TestCase):
    """Every pulled image carries a tag for Renovate and an index digest for the build.

    The convention is README's "Image references"; the base image's own pin is additionally
    held by TestBaseImageOverride and //.devcontainer:test_base_image_pin. Whether a digest is
    the multi-arch index rather than one platform's needs the registry, so nothing here checks it.
    """

    _PINNED_RE = re.compile(r"\A[\w.-]+(?::\d+)?(?:/[\w.-]+)*:[\w][\w.-]*@sha256:[0-9a-f]{64}\Z")
    _DIGEST = "@sha256:" + "0" * 64

    def test_every_image_is_pinned_by_tag_and_digest(self):
        images = image_references(dockerfile_instructions(_DOCKERFILE.read_text(encoding="utf-8")))
        # Guards against a vacuous pass if the parsing ever stops finding the base and uv.
        self.assertGreaterEqual(len(images), 2)
        for image in images:
            with self.subTest(image=image):
                self.assertRegex(image, self._PINNED_RE)

    def test_a_docker_hub_short_name_can_be_pinned(self):
        self.assertRegex("debian:bookworm" + self._DIGEST, self._PINNED_RE)

    def test_references_are_found_through_every_shape(self):
        dockerfile = "\n".join(
            [
                "ARG BASE_IMAGE=Pinned",
                "FROM reg.example/a:1 AS pinned",
                "FROM --platform=$BUILDPLATFORM reg.example/b:2 AS Builder",
                "FROM ${BASE_IMAGE}",
                "ARG TOOL_IMAGE=reg.example/c:3",
                "COPY --from=builder /x /y",
                "COPY --from=0 /x /y",
                "COPY --chown=1:1 \\",
                "    --from=$TOOL_IMAGE /x /y",
                "RUN --mount=type=bind,from=reg.example/d:4,source=/d,target=/d true",
                'ARG FIRST=reg.example/e:5 SECOND="reg.example/f:6"',
                "COPY --from=${SECOND} /x /y",
                "COPY --from=${UNSET} /x /y",
            ]
        )
        self.assertEqual(
            image_references(dockerfile_instructions(dockerfile)),
            [
                "reg.example/a:1",
                "reg.example/b:2",
                "reg.example/c:3",
                "reg.example/d:4",
                "reg.example/f:6",
                "${UNSET}",
            ],
        )


# Loop fixtures for the chown_targets tests: one header, a body swapped per case.
_LOOP_PATHS = ["$HOME/.cache", "/go/pkg"]


def _loop(body: str) -> str:
    return f'prelude\nfor volume_target in "$HOME/.cache" /go/pkg; do\n{body}\ndone\ntail\n'


class TestMountParsing(unittest.TestCase):
    def test_fields_are_split(self):
        self.assertEqual(
            parse_mount("source=ud-cache,target=/home/vscode/.cache,type=volume"),
            {"source": "ud-cache", "target": "/home/vscode/.cache", "type": "volume"},
        )

    def test_aliases_are_normalized(self):
        # Otherwise a named volume spelled `src=` reads as anonymous.
        self.assertEqual(
            parse_mount("src=ud-cache,dst=/c,type=volume"),
            {"source": "ud-cache", "target": "/c", "type": "volume"},
        )
        self.assertEqual(parse_mount("destination=/c")["target"], "/c")

    def test_valueless_flag_is_kept(self):
        # `readonly` is how the allowed_signers bind spells itself; rejecting it would make
        # the volume filter below throw on a perfectly valid mount list.
        self.assertEqual(parse_mount("type=bind,readonly")["readonly"], "")

    def test_chown_targets_are_read_off_the_loop(self):
        self.assertEqual(chown_targets(_loop('sudo chown -R x "$volume_target"')), _LOOP_PATHS)

    def test_chown_targets_tolerates_a_guarded_body(self):
        # The real body wraps the chown in an ownership test, so the match cannot require the
        # chown to be the loop's only — or first — line.
        body = (
            '  if [ "$(stat -c \'%u\' "$volume_target")" != "$(id -u)" ]; then\n'
            '    sudo chown -R "$(id -u):$(id -g)" "$volume_target"\n'
            "  fi"
        )
        self.assertEqual(chown_targets(_loop(body)), _LOOP_PATHS)

    def test_chown_targets_requires_the_loop(self):
        with self.assertRaises(ValueError):
            chown_targets("sudo chown -R vscode /home/vscode/.cache\n")

    def test_chown_targets_requires_the_body_to_chown_the_loop_variable(self):
        # The header alone is not the coupling: these two bodies iterate the right paths and
        # still leave a volume root-owned.
        for body in ('  sudo chown -R x "$HOME/.cache"', "  echo skipped"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                chown_targets(_loop(body))

    def test_chown_targets_requires_the_chown_and_the_path_on_one_line(self):
        # A `chown` and a stray mention of the variable further down is not a chown of it.
        body = '  sudo chown -R x /some/other/path\n  echo "$volume_target"'
        with self.assertRaises(ValueError):
            chown_targets(_loop(body))

    def test_chown_targets_ignores_a_commented_out_chown(self):
        # The realistic regression: someone comments the chown out while testing an ownership
        # hypothesis by hand — the situation post-create.sh's own guard comment sends them
        # into — and doesn't restore it. Matched against raw text this reads as a chown.
        body = '  # sudo chown -R "$(id -u):$(id -g)" "$volume_target"'
        with self.assertRaises(ValueError):
            chown_targets(_loop(body))

    def test_chown_targets_requires_the_path_to_be_an_argument_of_the_chown(self):
        # Same line is not enough: the path has to belong to the chown, not to a command
        # chained after it.
        for separator in ("&&", ";", "|"):
            body = f'  sudo chown -R x /other {separator} echo "$volume_target"'
            with self.subTest(separator=separator), self.assertRaises(ValueError):
                chown_targets(_loop(body))

    def test_chown_targets_accepts_a_chown_with_a_trailing_clause(self):
        # The bound is on what sits *between* `chown` and the path; a `|| true` after it is
        # still a chown of that path, and must not be rejected.
        body = '  sudo chown -R x "$volume_target" || true'
        self.assertEqual(chown_targets(_loop(body)), _LOOP_PATHS)

    def test_home_expansion_uses_the_given_home(self):
        self.assertEqual(expand_home("$HOME/.cache", "/home/vscode"), "/home/vscode/.cache")
        self.assertEqual(expand_home("~/.cache", "/home/vscode"), "/home/vscode/.cache")
        self.assertEqual(expand_home("/go", "/home/vscode"), "/go")

    def test_home_expansion_is_path_segment_wise(self):
        # `~foo` is another user's home to a shell, not a subdirectory of ours.
        self.assertEqual(expand_home("~foo/.cache", "/home/vscode"), "~foo/.cache")


def _rc_write(line: str) -> str:
    return f"FROM x\nRUN echo '{line}' > {_SYSTEM_BAZELRC}\n"


class TestSystemRcOutputBase(unittest.TestCase):
    def test_the_path_is_read_off_the_write(self):
        dockerfile = _rc_write("startup --output_base=/bazel-output-base")
        self.assertEqual(system_rc_output_base(dockerfile), "/bazel-output-base")

    def test_no_write_is_an_error(self):
        with self.assertRaises(ValueError):
            system_rc_output_base("FROM x\nRUN true\n")

    def test_two_writes_are_an_error(self):
        # The second write would win at build time, so reading either one could be wrong.
        dockerfile = _rc_write("startup --output_base=/a") + _rc_write("startup --output_base=/b")
        with self.assertRaises(ValueError):
            system_rc_output_base(dockerfile)

    def test_a_write_without_the_option_is_an_error(self):
        with self.assertRaises(ValueError):
            system_rc_output_base(_rc_write("build --jobs=4"))

    def test_a_read_is_not_a_write(self):
        dockerfile = _rc_write("startup --output_base=/a") + f"RUN cat {_SYSTEM_BAZELRC}\n"
        self.assertEqual(system_rc_output_base(dockerfile), "/a")

    def test_an_append_or_tee_is_a_second_write(self):
        for second in (
            f"RUN echo 'build --jobs=4' >> {_SYSTEM_BAZELRC}\n",
            f"RUN echo 'build --jobs=4' | tee -a {_SYSTEM_BAZELRC}\n",
        ):
            with self.subTest(second=second), self.assertRaises(ValueError):
                system_rc_output_base(_rc_write("startup --output_base=/a") + second)


class TestCacheVolumes(unittest.TestCase):
    """The volumes that carry derived state across a container rebuild, and the output base."""

    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(strip_jsonc(_DEVCONTAINER_JSON.read_text(encoding="utf-8")))
        cls.home = f"/home/{cls.config['remoteUser']}"
        mounts = [parse_mount(spec) for spec in cls.config["mounts"]]
        volumes = [mount for mount in mounts if mount.get("type") == "volume"]
        cls.targets = [volume["target"] for volume in volumes]
        cls.named_targets = [volume["target"] for volume in volumes if volume.get("source")]
        cls.anonymous_targets = [volume["target"] for volume in volumes if not volume.get("source")]

    def test_the_named_volume_targets_are_the_two_cache_roots(self):
        # Exactly the roots, and the failure is silent in both directions. Too narrow —
        # `~/.cache/bazel` — persists one tool and leaves every sibling (go-build, bazelisk, uv,
        # pre-commit) ephemeral. Too wide — `/go` rather than the `pkg/` inside it — shadows
        # image content with a stale volume copy.
        self.assertCountEqual(
            self.named_targets, [expand_home(_XDG_CACHE_HOME, self.home), _GOPATH_PKG]
        )

    def test_the_output_base_is_the_one_anonymous_volume(self):
        # Off the volume, the output base would grow the container's own filesystem; on a named
        # one, it would outlive the container it belongs to.
        dockerfile = _DOCKERFILE.read_text(encoding="utf-8")
        self.assertEqual(self.anonymous_targets, [system_rc_output_base(dockerfile)])

    def test_the_workspace_rc_does_not_move_the_output_base(self):
        # It is read after the system rc, so its value would win and the test above would stay
        # green. `.bazelrc.user` can do the same, but it is untracked and nothing here can read it.
        rc = _WORKSPACE_BAZELRC.read_text(encoding="utf-8")
        self.assertEqual(_RC_OUTPUT_BASE_LINE_RE.findall(rc), [])

    def test_post_create_chowns_exactly_the_volume_targets(self):
        # A volume whose target the image has no directory for arrives root-owned, so a mount
        # added without a chown entry is simply unwritable by remoteUser.
        script = (_HERE / "post-create.sh").read_text(encoding="utf-8")
        chowned = [expand_home(path, self.home) for path in chown_targets(script)]
        self.assertCountEqual(chowned, self.targets)


class TestHooksCallTheInstalledCommand(unittest.TestCase):
    def test_hooks_use_the_image_path(self):
        for hook in _HOOKS:
            with self.subTest(hook=hook.name):
                self.assertIn(_PLUMBING_COMMAND, hook.read_text(encoding="utf-8"))

    def test_hooks_do_not_call_the_workspace_copy(self):
        # The in-repo scripts are the image's *source*. Calling them directly works here and
        # nowhere else, so it would look correct until a second consumer adopted the image.
        for hook in _HOOKS:
            with self.subTest(hook=hook.name):
                self.assertNotIn("devcontainer-plumbing.sh", hook.read_text(encoding="utf-8"))

    def test_hooks_pass_both_locations_explicitly(self):
        # The command lives outside the workspace, so it cannot derive either from $0; its
        # cwd-based defaults are a fallback the consumer should not be relying on.
        for hook in _HOOKS:
            with self.subTest(hook=hook.name):
                text = hook.read_text(encoding="utf-8")
                self.assertIn("PLUMBING_WORKSPACE=", text)
                self.assertIn("PLUMBING_DIR=", text)


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
