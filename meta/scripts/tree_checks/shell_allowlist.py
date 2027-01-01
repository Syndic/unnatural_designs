"""The shell `check_shell_allowlist.py` admits: `{path: {where: why}}`, one occurrence per entry.

`where` is what a finding calls the occurrence: `shell script` for a whole file; the job and step
name, or id, for a step (`runs` is a composite action's job); a hook or lifecycle command's name;
and for Python, the function it is in.

`PENDING` only shrinks. Shell that has to stay goes in `PERMANENT`, with its reason, once review
agrees that it does; the rule is .claude/CLAUDE.md's "New logic is Python, not shell".
"""

from __future__ import annotations

from typing import Final

_RUNNER_PYTHON = (
    "runs on the runner's own Python, so porting it would mean keeping up a minimum version"
)
_EVERY_DEVCONTAINER = (
    "runs in every devcontainer built on the shared base image, which must not need Python for it"
)
_TESTS_A_SCRIPT = "a shell script that stays can only be tested by sourcing it in a shell"
_TESTS_A_STEP = "runs a workflow or action step's own script, to test what it does"

# Shell that stays; each value says why.
PERMANENT: Final = {
    ".devcontainer/initialize.sh": {
        "shell script": "runs on the host, where Python isn't a requirement",
    },
    ".devcontainer/test_devcontainer_config.py": {
        "run_smoke_block": _TESTS_A_STEP,
    },
    ".devcontainer/test_initialize.py": {
        "_sh": _TESTS_A_SCRIPT,
        "TestSourcingIsInert.test_sourcing_produces_no_output_and_no_error": _TESTS_A_SCRIPT,
        "TestDockerDesktopDetection._detects": _TESTS_A_SCRIPT,
    },
    ".github/actions/commit-file-via-app/action.yml": {
        "runs / diff": _RUNNER_PYTHON,
        "runs / Commit the changed files": _RUNNER_PYTHON,
    },
    ".github/actions/install-pinned-release-binary/install.sh": {
        "shell script": _RUNNER_PYTHON,
    },
    "meta/devcontainer_base/scripts/devcontainer-plumbing.sh": {
        "shell script": _EVERY_DEVCONTAINER,
    },
    "meta/devcontainer_base/scripts/host-state-bridge.sh": {
        "shell script": _EVERY_DEVCONTAINER,
    },
    "meta/devcontainer_base/test_plumbing.py": {
        "_run": _TESTS_A_SCRIPT,
        "_call": _TESTS_A_SCRIPT,
        "TestSourcingIsInert.test_sourcing_produces_no_output_and_no_error": _TESTS_A_SCRIPT,
        "TestSharedIndexConfig.test_pair_is_atomic_when_the_caller_suspends_errexit": (
            _TESTS_A_SCRIPT
        ),
        "TestWorktreePruneGuard._guard": _TESTS_A_SCRIPT,
    },
    "meta/scripts/common/test_step_shell.py": {
        "TestStepShell.test_a_step_finds_the_stub_its_output_file_and_the_extra_variables": (
            "tests the helper the step tests run a shell with, which takes running one"
        ),
    },
    "meta/scripts/derived_files/test_devcontainer_base_choice.py": {
        "Run.__init__": _TESTS_A_STEP,
    },
    "meta/scripts/derived_files/test_regenerate_derived_files_action.py": {
        "Played.__init__": _TESTS_A_STEP,
    },
    "meta/scripts/derived_files/test_renovate_derived_files_workflow.py": {
        "TestRenovateDerivedFiles.test_the_action_is_given_the_prs_three_dot_diff": _TESTS_A_STEP,
    },
    "meta/scripts/enforcement/test_ci_enforcement_manifest.py": {
        "run_fan_in": _TESTS_A_STEP,
    },
    "meta/scripts/enforcement/test_commit_file_via_app_selftest.py": {
        "run_gate": _TESTS_A_STEP,
    },
    "meta/scripts/enforcement/test_devcontainer_required_checks.py": {
        "run_guard": _TESTS_A_STEP,
    },
}

# Shell from before the rule; each value is the issue that ports it.
PENDING: Final = {
    ".devcontainer/post-create.sh": {"shell script": "#472"},
    ".devcontainer/post-start.sh": {"shell script": "#472"},
    ".github/workflows/ci.yml": {
        "bazel-lock-check / Check that `bazel mod tidy` changes nothing": "#468",
        "golangci-lint-all / Verify all golangci-lint jobs passed": "#468",
        "shellcheck / Shellcheck every tracked script": "#468",
        "build-and-test-all / Verify every platform passed": "#468",
        "coverage / Run the tests under coverage": "#468",
        "coverage / Locate merged lcov": "#468",
        "coverage / Check every tested language was measured": "#468",
    },
    ".github/workflows/commit-file-via-app-selftest.yml": {
        "selftest / Classify changed paths": "#470",
        "selftest / Decide whether the exercise runs": "#470",
        "selftest / Create scratch branch at the checked-out commit": "#470",
        "selftest / Assert a signed commit landed with the expected content": "#470",
        "selftest / Assert the no-diff run was a no-op": "#470",
        "selftest / Assert only the changed path was committed": "#470",
    },
    ".github/workflows/devcontainer.yml": {
        "changes / classify": "#469",
        "changes / pin": "#469",
        "base-image / Smoke test the base image": "#469",
        "base-image-all / Verify every base-image row passed": "#469",
        "build-and-smoke-test / Verify the classification ran": "#469",
        "build-and-smoke-test / Check the feature lock is in sync": "#469",
        "build-and-smoke-test / img": "#469",
        "build-and-smoke-test / Load the shared base image into Docker": "#469",
        "build-and-smoke-test / Build the devcontainer and smoke test it": "#469",
        "pin-published / Check the pinned base image is published": "#469",
        "publish / Push the shared base image": "#469",
        "publish / Verify the registry serves what main pins": "#469",
    },
    ".github/workflows/renovate-run-after-automerge.yml": {
        "request-run / Locate and fetch the Dependency Dashboard": "#471",
        "request-run / Wait for a clear checkbox": "#471",
        "request-run / Fail if the manual-job checkbox is missing": "#471",
        "request-run / Fail if the probe could not send its own request": "#471",
        "request-run / Request a Renovate run": "#471",
        "request-run / Verify Renovate acted on the request": "#471",
    },
    ".github/workflows/security.yml": {
        "codeql-all / Verify all codeql jobs passed": "#468",
        "govulncheck-all / Verify all govulncheck jobs passed": "#468",
    },
    "workbench/ble_probe/build.sh": {"shell script": "#474"},
    "workbench/light_meter/build.sh": {"shell script": "#474"},
    "workbench/macos_app.sh": {"shell script": "#474"},
}
