"""Tests for the shared path-classification pattern sets.

These are the sets three workflows and the `base-image-pin` pre-commit hook classify against, so the
tests are about *behaviour* — which sets a given path falls into — rather than about any loading
machinery, of which there is now none: the sets are module-level constants composed by set union.

This coverage used to live in `test_classify_changed_paths.py`, reading `--rule` arguments back out
of the workflows. It moved when the sets did: that suite tests the classifier, and the sets are no
longer part of it.
"""

import re
import unittest

import meta.scripts.path_classification.path_classification_pattern_sets as pattern_sets
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.path_classification.path_classification_pattern_sets import (
    BASE,
    BAZEL,
    CHANGED,
    COMMON,
    SETS,
    SETS_MODULE,
)


def fires(path: str) -> set[str]:
    """Every set the given path matches. One namespace, so this is the whole picture."""
    return {
        name
        for name, patterns in SETS.items()
        if any(re.search(pattern, path) for pattern in patterns)
    }


# The self-test set fires alone: nothing else in the repo classifies the action's directory.
_SELFTEST = {"commit_file_via_app"}


# Derived, never written twice. A literal here would be a second copy of the path `SETS_MODULE`
# already encodes, so every assertion comparing them would compare two hand-written strings and
# pass while both were stale — a rename that updated the import and neither constant would leave
# every set carrying a pattern matching no file in the tree, and the suite green. The import
# tracks the rename, so this does too.
_SETS_MODULE = pattern_sets.__name__.replace(".", "/") + ".py"


# The sets that do not carry `SETS_MODULE`, one reason each. Data rather than a narrower assertion,
# so a second cannot be added without appearing here.
_NOT_SELF_CARRYING = {
    "COMMON": (
        "it has to be disjoint from every ware's source file pattern set, and the module is in "
        "`BASE`. It gates no check: `File classification check` reads it on every commit, over "
        "every tracked file, so no edit to it can stand that check down."
    ),
}


def declared_sets() -> dict[str, tuple[str, ...]]:
    """Every pattern set the module defines, read off the module rather than out of `SETS`.

    `SETS` is the registry consumers select from, and a set can exist without being in it — the
    composed building blocks are exactly that. Reading the module catches those too, and catches a
    new set whose author has not registered it yet, which is the moment the convention is most
    likely to be missed."""
    return {
        name: value
        for name, value in vars(pattern_sets).items()
        if name.isupper()
        and isinstance(value, tuple)
        and all(isinstance(pattern, str) for pattern in value)
    }


class TestEverySetCarriesTheModuleThatDefinesIt(unittest.TestCase):
    """The one invariant a convention cannot hold on its own.

    A check's effective domain is part of its logic: dropping a pattern leaves the subject of the
    check untouched and changes the check's answer, so a single commit can edit a set and the path
    that set names, and have the gate stand down for exactly the commit that needed it. Every set
    therefore carries `SETS_MODULE` — directly when it composes nothing, otherwise through the set
    it composes. A set written later gets no reminder, so this is the reminder."""

    def test_every_declared_set_carries_it(self):
        for name, patterns in declared_sets().items():
            if name in _NOT_SELF_CARRYING:
                continue
            with self.subTest(set=name):
                self.assertTrue(
                    set(SETS_MODULE) <= set(patterns),
                    f"`{name}` does not carry SETS_MODULE, so a commit editing this module and a "
                    f"path in `{name}` together would classify itself out of `{name}`'s gate. "
                    "Splat `*SETS_MODULE` if it composes no other set; otherwise splat the set it "
                    "composes.",
                )

    def test_every_exception_is_a_set_that_really_does_not_carry_it(self):
        # An exception for a set that was renamed, or that started carrying the module, would
        # excuse whichever set took the name next.
        for name, reason in _NOT_SELF_CARRYING.items():
            with self.subTest(set=name):
                self.assertTrue(reason.strip(), "an exception with no reason is a hole")
                self.assertIn(name, declared_sets())
                self.assertFalse(set(SETS_MODULE) & set(declared_sets()[name]))

    def test_no_exception_is_selectable_as_a_gate(self):
        # The exception rests on the set gating nothing. `SETS` is what a workflow selects a gate
        # from, so a set in it has to carry the module after all.
        selectable = {id(patterns) for patterns in SETS.values()}
        for name in _NOT_SELF_CARRYING:
            with self.subTest(set=name):
                self.assertNotIn(id(declared_sets()[name]), selectable)

    def test_the_registry_is_covered_too(self):
        # `declared_sets()` is the wider net; this fails loudly if it ever stops seeing the
        # registry, which would make the test above pass by looking at nothing.
        self.assertTrue(set(SETS) <= {n.lower() for n in declared_sets()})

    def test_it_fires_every_registered_set(self):
        # The behavioural counterpart to the structural check above: the splats could all be in
        # place while the pattern matched nothing. Compared against `SETS` rather than a written
        # list, so adding a set does not date this.
        self.assertEqual(fires(_SETS_MODULE), set(SETS))

    def test_the_module_names_its_own_path(self):
        # The pattern has to match the file it lives in — an edit to the filename that missed this
        # constant would leave every set carrying a pattern that matches nothing.
        self.assertTrue(any(re.search(p, _SETS_MODULE) for p in SETS_MODULE))


class TestCommon(unittest.TestCase):
    """The common file pattern set against the sets beside it. That every tracked file is
    classified is `File classification check`'s, which reads the tree; these hold the relations a
    tree cannot show until a file exists to break them."""

    def in_common(self, path: str) -> bool:
        return any(re.search(pattern, path) for pattern in COMMON)

    def test_it_does_not_claim_what_the_base_image_is_built_from(self):
        for path in (
            _SETS_MODULE,
            "MODULE.bazel",
            ".bazelversion",
            "meta/devcontainer-base/BUILD.bazel",
            "meta/devcontainer-base/VERSION",
            "meta/devcontainer-base/scripts/devcontainer-plumbing.sh",
        ):
            with self.subTest(path=path):
                self.assertIn("base", fires(path))
                self.assertFalse(self.in_common(path))

    def test_it_claims_the_rest_of_the_package_this_module_is_in(self):
        package = _SETS_MODULE.rsplit("/", 1)[0]
        for name in ("classify_changed_paths.py", "BUILD.bazel", "README.md"):
            with self.subTest(name=name):
                self.assertTrue(self.in_common(f"{package}/{name}"))

    def test_it_claims_what_the_glossary_says_it_does(self):
        # CI, repo tooling, docs, this repo's own devcontainer.
        for path in (
            ".github/workflows/ci.yml",
            "meta/scripts/releases/ware_registry.py",
            "docs/adr/0004-releases-are-cut-by-our-own-tooling.md",
            "README.md",
            ".devcontainer/Dockerfile",
            "MODULE.bazel.lock",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.in_common(path))

    def test_it_is_not_everything_else(self):
        for path in ("newdir/file.txt", "NEWFILE", "meta/newdir/file.txt", "MODULE.bazel.bak"):
            with self.subTest(path=path):
                self.assertFalse(self.in_common(path))

    def test_every_pattern_compiles(self):
        for pattern in COMMON:
            re.compile(pattern)


class TestSetsPresent(unittest.TestCase):
    """A set missing from SETS is unselectable, and one with no patterns is silently never hit."""

    def test_the_expected_sets_exist(self):
        self.assertEqual(
            sorted(SETS),
            ["base", "bazel", "changed", "commit_file_via_app", "devcontainer", "go", "python"],
        )

    def test_every_set_has_usable_patterns(self):
        for name, patterns in SETS.items():
            with self.subTest(name=name):
                self.assertTrue(patterns)
                for pattern in patterns:
                    re.compile(pattern)


class TestComposition(unittest.TestCase):
    """The relations that used to be comments asking a reader to keep two regexes in step."""

    def test_each_set_literally_contains_the_one_it_composes(self):
        # Asserted on the constants, not just on behaviour: the point is that the relation is
        # structural. Sample paths could pass while the splat was deleted and the patterns copied
        # back in, which is the drift this replaced.
        self.assertTrue(set(BAZEL) < set(BASE))
        self.assertTrue(set(BASE) < set(CHANGED))

    def test_bazel_is_a_subset_of_base_which_is_a_subset_of_changed(self):
        # The invariant the publish job and the pin re-derivation both depend on: a path that
        # feeds the image must reach the job that publishes it.
        for path in _SAMPLE_PATHS:
            with self.subTest(path=path):
                hit = fires(path)
                if "bazel" in hit:
                    self.assertIn("base", hit)
                if "base" in hit:
                    self.assertIn("changed", hit)


class TestBazelAndBaseImageSets(unittest.TestCase):
    def test_module_bazel(self):
        self.assertEqual(fires("MODULE.bazel"), {"bazel", "base", "changed"})

    def test_bazelversion(self):
        self.assertEqual(fires(".bazelversion"), {"bazel", "base", "changed"})

    def test_nested_module_bazel_is_not_matched(self):
        # Root-anchored: there is one Bazel module, at the root. This is narrower than the rule
        # renovate-derived-files.yml used to carry on its own, which matched at any depth — an
        # unreachable breadth, since that workflow's own `paths:` trigger names root MODULE.bazel.
        self.assertEqual(fires("vendor/MODULE.bazel"), set())

    def test_decoy_bazelversion_suffix(self):
        self.assertEqual(fires(".bazelversion.bak"), set())

    def test_module_bazel_lock_is_derived_not_a_trigger(self):
        # The derived lock must not trigger its own regeneration, and records no oci extension
        # state, so it never carries a base change either.
        self.assertEqual(fires("MODULE.bazel.lock"), set())

    def test_decoy_module_bazel_template(self):
        self.assertEqual(fires("infra/MODULE.bazel.tmpl"), set())

    def test_base_image_sources(self):
        self.assertEqual(
            fires("meta/devcontainer_base/scripts/host-state-bridge.sh"), {"base", "changed"}
        )

    def test_base_image_readme_also_counts(self):
        # A plain prefix, so the rationale doc rebuilds the image. Cheap, and an allowlist would
        # drift from the directory.
        self.assertEqual(fires("meta/devcontainer_base/README.md"), {"base", "changed"})

    def test_sibling_meta_dir_not_matched(self):
        self.assertEqual(fires("meta/scripts/tree_checks/check_modules.py"), set())


class TestDevcontainerSets(unittest.TestCase):
    def test_devcontainer_json_fires_both_its_sets(self):
        # `devcontainer` re-resolves the feature lock; `changed` rebuilds the container.
        self.assertEqual(fires(".devcontainer/devcontainer.json"), {"devcontainer", "changed"})

    def test_devcontainer_lock_rebuilds_but_does_not_re_resolve(self):
        # Same posture as MODULE.bazel.lock for its own regeneration; it is still under
        # .devcontainer/, so the container itself is rebuilt.
        self.assertEqual(fires(".devcontainer/devcontainer-lock.json"), {"changed"})

    def test_dockerfile_and_lifecycle_scripts_rebuild_only(self):
        self.assertEqual(fires(".devcontainer/Dockerfile"), {"changed"})
        self.assertEqual(fires(".devcontainer/post-create.sh"), {"changed"})

    def test_nested_devcontainer_json_is_not_matched(self):
        # `^`-anchored: this repo has exactly one devcontainer, and a vendored copy under some
        # subdirectory is not ours to re-resolve.
        self.assertEqual(fires("vendor/.devcontainer/devcontainer.json"), set())

    def test_own_workflow_rebuilds(self):
        self.assertEqual(fires(".github/workflows/devcontainer.yml"), {"changed"})

    def test_the_base_gate_cannot_be_classified_away(self):
        # The bypass the membership closes: edit the image's own sources and drop their pattern in
        # the same commit. Without the module in `base`, the publish gate and the base-image smoke
        # test both stand down on the one commit that most needs them.
        doctored = tuple(p for p in BASE if "devcontainer_base" not in p)
        changed = ["meta/devcontainer_base/scripts/host-state-bridge.sh", _SETS_MODULE]
        self.assertTrue(
            any(re.search(p, f) for p in doctored for f in changed),
            "a commit that removes the base-image pattern must still classify as a base change, "
            "on the strength of having edited this module at all",
        )

    def test_sibling_workflow_does_not(self):
        self.assertEqual(fires(".github/workflows/ci.yml"), set())


class TestCommitFileViaAppSet(unittest.TestCase):
    """The set that decides whether the action's self-test runs. Unlike the sets around it this one
    gates a required check rather than a derived file, so a path that falls out of it does not go
    stale — it goes unexercised, and the check reports success having run nothing."""

    _ACTION = ".github/actions/commit-file-via-app/action.yml"
    _WORKFLOW = ".github/workflows/commit-file-via-app-selftest.yml"

    def test_the_paths_asserted_here_exist(self):
        # Both rename easily and neither rename fails anything else: a constant here and the
        # pattern could go stale together and stay green, matching a path nothing has any more.
        for path in (self._ACTION, self._WORKFLOW):
            with self.subTest(path=path):
                self.assertTrue((RUNFILES_ROOT / path).is_file(), f"{path} does not exist")

    def test_the_action_and_everything_beside_it(self):
        self.assertEqual(fires(self._ACTION), _SELFTEST)
        self.assertEqual(fires(".github/actions/commit-file-via-app/README.md"), _SELFTEST)

    def test_the_self_test_workflow_itself(self):
        # The workflow decides what the exercise covers, so editing it has to re-run the exercise.
        self.assertEqual(fires(self._WORKFLOW), _SELFTEST)

    def test_a_sibling_composite_action_is_not_matched(self):
        self.assertEqual(fires(".github/actions/setup-bazel-remote/action.yml"), set())

    def test_the_workflow_that_consumes_the_action_is_not_matched(self):
        # renovate-derived-files.yml calls the action but is not part of its contract; a change
        # there cannot break the external consumers this gate exists for.
        self.assertEqual(fires(".github/workflows/renovate-derived-files.yml"), set())


class TestPythonAndGoSets(unittest.TestCase):
    def test_nested_pyproject(self):
        self.assertEqual(fires("apps/foo/pyproject.toml"), {"python"})

    def test_uv_lock_is_python_not_bazel(self):
        # A Python change never refreshes the Bazel lock, so it must not reach the `bazel` set —
        # which would also publish a base image it cannot have changed.
        self.assertEqual(fires("uv.lock"), {"python"})

    def test_decoy_uv_lock_backup(self):
        self.assertEqual(fires("uv.lock.bak"), set())

    def test_nested_go_mod(self):
        # A Renovate Go bump edits a per-module go.mod; `(^|/)` catches it at depth.
        self.assertEqual(fires("tools/net/go.mod"), {"go"})

    def test_go_work(self):
        self.assertEqual(fires("go.work"), {"go"})

    def test_go_sum_is_derived_not_a_trigger(self):
        self.assertEqual(fires("tools/net/go.sum"), set())

    def test_go_work_sum_is_derived_not_a_trigger(self):
        self.assertEqual(fires("go.work.sum"), set())

    def test_decoy_go_mod_backup(self):
        self.assertEqual(fires("tools/net/go.mod.bak"), set())


class TestUnrelated(unittest.TestCase):
    def test_readme(self):
        self.assertEqual(fires("README.md"), set())


_SAMPLE_PATHS = (
    "MODULE.bazel",
    ".bazelversion",
    "vendor/MODULE.bazel",
    "MODULE.bazel.lock",
    "meta/devcontainer_base/scripts/host-state-bridge.sh",
    "meta/devcontainer_base/README.md",
    "meta/scripts/tree_checks/check_modules.py",
    _SETS_MODULE,
    ".devcontainer/devcontainer.json",
    ".devcontainer/Dockerfile",
    ".github/workflows/devcontainer.yml",
    ".github/workflows/ci.yml",
    ".github/actions/commit-file-via-app/action.yml",
    ".github/workflows/commit-file-via-app-selftest.yml",
    "uv.lock",
    "apps/foo/pyproject.toml",
    "tools/net/go.mod",
    "go.work",
    "README.md",
)


if __name__ == "__main__":
    unittest.main()
