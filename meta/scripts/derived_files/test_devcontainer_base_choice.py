"""Guards how devcontainer.yml answers an unpublished base-image pin.

The `pin` probe in `changes` reports whether GHCR serves the pinned digest. When it does not, the
required checks build and test the base from the tree, and the advisory `Base image pin published`
goes red. Two failures here pass every check while hiding the state they exist to show:

  - **The probe or the advisory check reads a failure as a pass.** A publish that never landed
    then shows nowhere until someone's `devcontainer up` cannot pull the pin.
  - **A gate stops reading the probe.** An unpublished pin then builds against an image GHCR does
    not serve and fails on the pull, or skips the base build that is the merge's evidence.

The steps are run rather than matched, for the reason
//meta/scripts/enforcement:test_devcontainer_required_checks gives: in a scratch tree holding the
real `meta/` and a Dockerfile the test controls, under the test's own interpreter, with a stub
`docker` playing the registry. What each answer means, the retries included, is
:test_base_image_served's; here it is that each step asks the right question and passes the answer
on. The `if:` conditions and the smoke tests' commands have no runnable equivalent here and are
compared.
"""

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

_WORKFLOW = RUNFILES_ROOT / ".github/workflows/devcontainer.yml"
_JOBS = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]

_REPO = "ghcr.io/syndic/unnatural_designs-devcontainer-base"
_PIN = "sha256:" + "a" * 64
_OTHER = "sha256:" + "b" * 64
_SHA = "c" * 40

# What `//meta/devcontainer_base:load` tags the image it loads.
_LOADED = "devcontainer-base:ci"

# The condition under which a consumer's base is the tree's own rather than the published pin.
_FROM_TREE = "needs.changes.outputs.pin != 'published'"
_PIN_VALUE_RE = re.compile(r"needs\.changes\.outputs\.pin\s*[!=]=\s*'([^']*)'")

# The registry. `serves` answers a digest reference with that digest and a tag with the pin, as
# `imagetools inspect` does when everything is published. `stale-latest` leaves :latest on another
# digest; `late-latest` does so only on the first ask, as propagation lag would.
_DOCKER_STUB = """#!/bin/bash
ref="${!#}"
echo "$ref" >> "$STUB_DOCKER_LOG"
case "$ref" in *@*) answer="${ref#*@}" ;; *) answer="$STUB_PIN" ;; esac
case "$STUB_DOCKER:$ref" in
  serves:*) ;;
  stale-latest:*:latest) answer="$STUB_OTHER" ;;
  stale-latest:*) ;;
  late-latest:*:latest)
    seen="$STUB_DOCKER_LOG.seen"
    if [ ! -e "$seen" ]; then touch "$seen"; answer="$STUB_OTHER"; fi ;;
  late-latest:*) ;;
  other:*) answer="$STUB_OTHER" ;;
  *) echo "ERROR: $ref: not found" >&2; exit 1 ;;
esac
echo "$answer"
"""


def step(job: str, predicate) -> dict:
    for candidate in _JOBS[job]["steps"]:
        if predicate(candidate):
            return candidate
    raise AssertionError(f"no matching step in `{job}`")


def probe_step() -> dict:
    return step("changes", lambda s: s.get("id") == "pin")


def build_step() -> dict:
    return step(
        "build-and-smoke-test", lambda s: str(s.get("uses", "")).startswith("devcontainers/ci@")
    )


class Run:
    """One execution of a step's shell in a scratch tree, with the runner's output files."""

    def __init__(
        self,
        script: str,
        env: dict[str, str],
        docker: str = "serves",
        pin: str | None = _PIN,
        with_meta: bool = True,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if with_meta:
                (root / "meta").symlink_to(RUNFILES_ROOT / "meta")
            (root / ".devcontainer").mkdir()
            pin_line = f"FROM {_REPO}:latest@{pin} AS pinned-base" if pin else "FROM debian"
            (root / ".devcontainer/Dockerfile").write_text(
                f"ARG BASE_IMAGE=pinned-base\n{pin_line}\nFROM ${{BASE_IMAGE}}\n", encoding="utf-8"
            )
            bin_dir = root / "bin"
            bin_dir.mkdir()
            install_stub(bin_dir, "docker", _DOCKER_STUB)
            (bin_dir / "python3").symlink_to(sys.executable)
            output, log, event = root / "output", root / "docker.log", root / "event.json"
            output.touch()
            log.touch()
            event.write_text("{}", encoding="utf-8")
            done = subprocess.run(
                ["bash", "-c", script],
                capture_output=True,
                text=True,
                cwd=root,
                env=step_env(
                    bin_dir,
                    output,
                    **env,
                    RUNNER_TEMP=tmp,
                    GITHUB_SHA=_SHA,
                    GITHUB_EVENT_PATH=str(event),
                    STUB_PIN=pin or "",
                    STUB_OTHER=_OTHER,
                    STUB_DOCKER=docker,
                    STUB_DOCKER_LOG=str(log),
                ),
            )
            self.returncode = done.returncode
            self.stdout = done.stdout
            self.log = f"{done.stdout}{done.stderr}".strip()
            self.outputs = read_outputs(output)
            self.asked = log.read_text(encoding="utf-8").splitlines()


def probe(base_edited: str, **kwargs) -> Run:
    return Run(probe_step()["run"], {"BASE_EDITED": base_edited}, **kwargs)


def verify(**kwargs) -> Run:
    script = step("publish", lambda s: s.get("name") == "Verify the registry serves what main pins")
    return Run(script["run"], {}, **kwargs)


def advisory(state: str, **kwargs) -> Run:
    script = step("pin-published", lambda s: "run" in s)["run"]
    return Run(script, {"PIN": state}, **kwargs)


class ScratchTreeTest(unittest.TestCase):
    def test_the_steps_run_what_is_in_the_scratch_tree(self):
        """If a step could import its module from anywhere else, it would not be reading this
        tree's Dockerfile as its caller does, so without `meta/` it has nothing to run."""
        run = probe("false", with_meta=False)
        self.assertNotEqual(run.returncode, 0, run.log)
        self.assertRegex(run.log, "No module named '?meta")
        self.assertEqual(run.outputs, {})


class ProbeTest(unittest.TestCase):
    """Each answer the registry can give, and the state the probe reports for it."""

    def assert_state(self, run: Run, state: str):
        self.assertEqual(run.returncode, 0, run.log)
        self.assertEqual(run.outputs, {"pin": state})

    def test_a_base_edit_is_not_probed(self):
        """Its image publishes on merge, so an unresolvable pin there is expected, not a failure."""
        run = probe("true")
        self.assert_state(run, "edited")
        self.assertEqual(run.asked, [])

    def test_a_served_pin_is_published(self):
        run = probe("false", docker="serves")
        self.assert_state(run, "published")
        self.assertEqual(run.asked, [f"{_REPO}@{_PIN}"])

    def test_a_missing_pin_is_unpublished_and_logs_the_registry_response(self):
        run = probe("false", docker="missing")
        self.assert_state(run, "unpublished")
        self.assertIn(f"{_REPO}@{_PIN}", run.stdout)
        self.assertIn("not found", run.stdout)

    def test_a_pin_resolving_to_another_digest_is_unpublished(self):
        self.assert_state(probe("false", docker="other"), "unpublished")

    def test_an_unreadable_pin_fails_rather_than_reporting_a_state(self):
        run = probe("false", pin=None)
        self.assertNotEqual(run.returncode, 0, run.log)
        self.assertEqual(run.outputs, {})
        self.assertEqual(run.asked, [])

    def test_an_unexpected_classification_fails(self):
        for value in ("", "True", "1"):
            with self.subTest(base_edited=value):
                run = probe(value)
                self.assertNotEqual(run.returncode, 0, run.log)
                self.assertEqual(run.outputs, {})


class VerifyTest(unittest.TestCase):
    """`publish`'s check that the push it just made is what main pins, digest and both tags."""

    def test_a_complete_publish_passes(self):
        run = verify(docker="serves")
        self.assertEqual(run.returncode, 0, run.log)
        self.assertEqual(run.asked, [f"{_REPO}@{_PIN}", f"{_REPO}:latest", f"{_REPO}:sha-{_SHA}"])

    def test_a_tag_that_catches_up_on_retry_passes(self):
        run = verify(docker="late-latest")
        self.assertEqual(run.returncode, 0, run.log)
        self.assertEqual(run.asked.count(f"{_REPO}:latest"), 2)

    def test_a_tag_left_behind_fails_naming_it(self):
        run = verify(docker="stale-latest")
        self.assertNotEqual(run.returncode, 0)
        errors = [line for line in run.stdout.splitlines() if line.startswith("::error")]
        self.assertEqual(len(errors), 1, run.log)
        self.assertIn(":latest", errors[0])
        self.assertEqual(run.asked.count(f"{_REPO}:latest"), 3)

    def test_a_helper_error_fails_at_once_without_retrying(self):
        """An unreadable pin is not lag; retrying it would only delay the same failure."""
        run = verify(pin=None)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("base_image_served.py failed", run.stdout)
        self.assertEqual(run.asked, [])
        self.assertEqual(run.stdout.count("base_image_served.py failed"), 1, run.log)


class AdvisoryCheckTest(unittest.TestCase):
    """`Base image pin published`: red exactly while GHCR does not serve the pin, asked again.

    It takes only the `edited` classification from the probe. Whether the pin is served it asks
    the registry itself, since re-running just this failed job reuses `changes`' old answer.
    """

    def test_a_base_edit_passes_without_asking(self):
        run = advisory("edited", docker="missing")
        self.assertEqual(run.returncode, 0, run.log)
        self.assertEqual(run.asked, [])

    def test_a_served_pin_passes_whatever_the_probe_said(self):
        """`unpublished` here is the re-run after the publish landed, which has to go green."""
        for state in ("published", "unpublished"):
            with self.subTest(probe=state):
                run = advisory(state, docker="serves")
                self.assertEqual(run.returncode, 0, run.log)
                self.assertEqual(run.asked, [f"{_REPO}@{_PIN}"])

    def test_an_unserved_pin_fails_whatever_the_probe_said(self):
        for state in ("published", "unpublished"):
            for docker in ("missing", "other"):
                with self.subTest(probe=state, registry=docker):
                    run = advisory(state, docker=docker)
                    self.assertNotEqual(run.returncode, 0)
                    errors = [ln for ln in run.stdout.splitlines() if ln.startswith("::error")]
                    self.assertEqual(len(errors), 1, run.log)
                    self.assertIn("re-run this check", errors[0])
                    self.assertIn("run the Devcontainer workflow on main", errors[0])

    def test_a_helper_error_fails_without_reporting_a_state(self):
        run = advisory("published", pin=None)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("base_image_served.py failed", run.stdout)
        self.assertNotIn("Base image pin not published", run.stdout)

    def test_anything_else_fails_without_asking(self):
        """Empty is what a failed `changes` leaves, and is not evidence of a published pin."""
        for state in ("", "Published", "unknown"):
            with self.subTest(pin=state):
                run = advisory(state)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.asked, [])

    def test_it_reads_the_probe_and_checks_out_the_helper_first(self):
        steps = _JOBS["pin-published"]["steps"]
        check = step("pin-published", lambda s: "run" in s)
        self.assertEqual(check.get("env", {}).get("PIN"), "${{ needs.changes.outputs.pin }}")
        checkout = [
            i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/checkout@")
        ]
        self.assertTrue(checkout, "the check runs base_image_served.py, so it needs the tree")
        self.assertLess(checkout[0], steps.index(check))


class WiringTest(unittest.TestCase):
    """What reads the probe. A break here passes every check above."""

    def test_every_state_compared_is_one_the_probe_reports(self):
        """A misspelled state is never equal, so a gate on it silently takes its other branch."""
        reported = {
            probe(edited, docker=docker).outputs["pin"]
            for edited, docker in (("true", "serves"), ("false", "serves"), ("false", "missing"))
        }
        compared = set(_PIN_VALUE_RE.findall(_WORKFLOW.read_text(encoding="utf-8")))
        self.assertTrue(compared, f"nothing in {_WORKFLOW.name} reads the probe")
        self.assertEqual(sorted(compared - reported), [])

    def test_the_base_matrix_and_the_consumer_load_share_one_condition(self):
        """The matrix is the merge's evidence for the base the consumer is built on."""
        load_steps = [
            s
            for s in _JOBS["build-and-smoke-test"]["steps"]
            if s.get("uses") == "./.github/actions/setup-bazel-remote"
            or "//meta/devcontainer_base:load" in s.get("run", "")
        ]
        self.assertEqual(len(load_steps), 2, "expected the Bazel setup and the `:load` step")
        self.assertEqual(job_condition(_JOBS["base-image"]), _FROM_TREE)
        for load in load_steps:
            with self.subTest(step=load.get("name") or load.get("uses")):
                self.assertEqual(load.get("if"), _FROM_TREE)

    def test_the_buildbuddy_key_is_gone_before_the_container_sees_the_workspace(self):
        """setup-bazel-remote writes the key into the workspace devcontainers/ci mounts."""
        steps = _JOBS["build-and-smoke-test"]["steps"]
        removals = [i for i, s in enumerate(steps) if s.get("run") == "rm -f .bazelrc.user"]
        self.assertEqual(len(removals), 1, "expected one step removing .bazelrc.user")
        self.assertNotIn("if", steps[removals[0]], "a condition could skip it and leave the key")
        needs_key = [
            i
            for i, s in enumerate(steps)
            if s.get("uses") == "./.github/actions/setup-bazel-remote"
            or s.get("run", "").startswith("bazel ")
        ]
        self.assertLess(max(needs_key), removals[0])
        self.assertLess(removals[0], steps.index(build_step()))

    def test_the_consumer_build_runs_its_smoke_test(self):
        """`runCmd` is optional in devcontainers/ci: without it the image builds, nothing in it is
        checked, and the required check passes."""
        self.assertEqual(
            build_step().get("with", {}).get("runCmd"),
            "python3 -m meta.scripts.devcontainer_smoke.smoke_test_devcontainer",
        )
        self.assertNotIn("continue-on-error", build_step())

    def test_every_base_build_is_loaded_and_then_smoke_tested(self):
        steps = _JOBS["base-image"]["steps"]
        load = step("base-image", lambda s: "//meta/devcontainer_base:load" in s.get("run", ""))
        smoke = step("base-image", lambda s: s.get("name") == "Smoke test the base image")
        self.assertEqual(
            smoke["run"],
            f"python3 -m meta.scripts.devcontainer_smoke.smoke_test_base_image {_LOADED}",
        )
        self.assertLess(steps.index(load), steps.index(smoke))
        for required in (load, smoke):
            with self.subTest(step=required["name"]):
                self.assertNotIn("if", required)
                self.assertNotIn("continue-on-error", required)

    def test_the_build_uses_the_pin_only_when_it_is_published(self):
        self.assertEqual(
            build_step().get("env", {}).get("DEVCONTAINER_BASE_IMAGE"),
            f"${{{{ needs.changes.outputs.pin == 'published' && 'pinned-base' || '{_LOADED}' }}}}",
        )

    def test_an_unpublished_pin_builds_the_consumer_whatever_the_change_touched(self):
        """Otherwise a PR touching nothing in the devcontainer merges with no evidence at all."""
        self.assertIn("needs.changes.outputs.pin == 'unpublished'", build_step().get("if", ""))

    def test_a_manual_run_takes_the_base_path_on_main(self):
        """The republish: base and consumer built and smoke-tested, then published."""
        classify = step("changes", lambda s: s.get("id") == "classify")["run"]
        run = Run(classify, {"GITHUB_EVENT_NAME": "workflow_dispatch"})
        self.assertEqual(run.returncode, 0, run.log)
        self.assertEqual(run.outputs, {"changed": "true", "base": "true"})
        self.assertIn(
            "github.event_name == 'workflow_dispatch'", job_condition(_JOBS["publish"]) or ""
        )


if __name__ == "__main__":
    unittest.main()
