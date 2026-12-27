"""Tests for minimum_bump.py."""

import unittest

from meta.scripts.releases.minimum_bump import (
    Level,
    MergedPR,
    minimum_bump,
    release_tag,
    unreleased_since,
)
from meta.scripts.releases.versions import Version
from meta.scripts.releases.ware_registry import Ware

_IMAGE = Ware("images/base", "images/base/VERSION", "image", "//images/base:push")
_TOOL = Ware("tools/thing", "tools/thing/pyproject.toml", "tool", "//tools/thing:push")
_SETS = {
    "image": (r"^images/base/", r"^MODULE\.bazel$"),
    "tool": (r"^tools/thing/", r"^MODULE\.bazel$"),
}

_RELEASED = Version(1, 4, 2, snapshot=True)
_UNRELEASED = Version(0, 3, 0, snapshot=True)


def pr(title: str, *files: str, by_release_app: bool = False) -> MergedPR:
    return MergedPR(title, files, by_release_app)


def bump(ware: Ware, version: Version, *prs: MergedPR) -> Level | None:
    return minimum_bump(ware, version, prs, _SETS)


class TestMinimumBump(unittest.TestCase):
    def test_no_prs_is_no_unreleased_changes(self):
        self.assertIsNone(bump(_IMAGE, _RELEASED))

    def test_prs_that_touch_other_files_are_no_unreleased_changes(self):
        self.assertIsNone(
            bump(_IMAGE, _RELEASED, pr("feat!: rework", "tools/thing/main.py", "README.md"))
        )

    def test_each_kind_alone(self):
        for title, level in (
            ("fix: mend", Level.PATCH),
            ("chore(deps): update", Level.PATCH),
            ("feat: add", Level.MINOR),
            ("feat!: drop", Level.MAJOR),
            ("fix!: change", Level.MAJOR),
        ):
            with self.subTest(title=title):
                self.assertEqual(bump(_IMAGE, _RELEASED, pr(title, "images/base/x.sh")), level)

    def test_mixed_levels_take_the_highest(self):
        prs = (
            pr("fix: mend", "images/base/a.sh"),
            pr("feat: add", "images/base/b.sh"),
            pr("docs: say", "images/base/README.md"),
        )
        self.assertEqual(bump(_IMAGE, _RELEASED, *prs), Level.MINOR)
        self.assertEqual(
            bump(_IMAGE, _RELEASED, *prs, pr("refactor!: move", "images/base/c.sh")), Level.MAJOR
        )

    def test_a_higher_kind_that_missed_the_ware_does_not_raise_its_level(self):
        prs = (pr("fix: mend", "images/base/a.sh"), pr("feat!: drop", "tools/thing/main.py"))
        self.assertEqual(bump(_IMAGE, _RELEASED, *prs), Level.PATCH)
        self.assertEqual(bump(_TOOL, _RELEASED, *prs), Level.MAJOR)

    def test_a_pr_touching_two_wares_counts_the_same_toward_both(self):
        both = pr("feat: add", "images/base/a.sh", "tools/thing/main.py")
        self.assertEqual(bump(_IMAGE, _RELEASED, both), Level.MINOR)
        self.assertEqual(bump(_TOOL, _RELEASED, both), Level.MINOR)

    def test_a_file_in_two_wares_sets_counts_toward_both(self):
        shared = pr("feat: bump rules_oci", "MODULE.bazel")
        self.assertEqual(bump(_IMAGE, _RELEASED, shared), Level.MINOR)
        self.assertEqual(bump(_TOOL, _RELEASED, shared), Level.MINOR)

    def test_a_release_app_commit_is_ignored(self):
        recorded = pr(
            "chore(release): images/base 1.4.2", "images/base/VERSION", by_release_app=True
        )
        self.assertIsNone(bump(_IMAGE, _RELEASED, recorded))
        self.assertEqual(
            bump(_IMAGE, _RELEASED, recorded, pr("fix: mend", "images/base/a.sh")), Level.PATCH
        )

    def test_a_release_app_commit_is_ignored_whatever_its_title(self):
        self.assertIsNone(
            bump(_IMAGE, _RELEASED, pr("feat!: x", "images/base/VERSION", by_release_app=True))
        )

    def test_before_1_0_0_every_level_shifts_down_one(self):
        for title, level in (
            ("feat!: drop", Level.MINOR),
            ("fix!: change", Level.MINOR),
            ("feat: add", Level.PATCH),
            ("fix: mend", Level.PATCH),
        ):
            with self.subTest(title=title):
                self.assertEqual(bump(_IMAGE, _UNRELEASED, pr(title, "images/base/x.sh")), level)

    def test_before_1_0_0_nothing_computes_a_major(self):
        prs = (pr("feat!: drop", "images/base/a.sh"), pr("feat: add", "images/base/b.sh"))
        self.assertEqual(bump(_IMAGE, Version(0, 0, 0, snapshot=True), *prs), Level.MINOR)

    def test_the_shift_reads_the_major_alone(self):
        self.assertEqual(
            bump(_IMAGE, Version(1, 0, 0, snapshot=False), pr("feat!: drop", "images/base/a.sh")),
            Level.MAJOR,
        )

    def test_a_counted_title_that_is_not_conventional_is_an_error(self):
        with self.assertRaises(ValueError):
            bump(_IMAGE, _RELEASED, pr("Add a thing", "images/base/a.sh"))

    def test_an_uncounted_title_is_never_read(self):
        self.assertIsNone(bump(_IMAGE, _RELEASED, pr("Add a thing", "tools/thing/main.py")))

    def test_a_ware_naming_no_pattern_set_is_an_error(self):
        orphan = Ware("x", "x/VERSION", "missing", "//x:push")
        with self.assertRaises(SystemExit):
            bump(orphan, _RELEASED, pr("fix: mend", "x/a"))


class TestUnreleasedSince(unittest.TestCase):
    """Where the PRs handed to `minimum_bump` are counted from."""

    def test_a_ware_with_no_release_tag_counts_from_its_registration(self):
        self.assertEqual(unreleased_since(_IMAGE, [], "abc123"), "abc123")

    def test_another_wares_tags_are_not_this_wares_releases(self):
        tags = ["tools/thing/v1.0.0", "images/base-other/v2.0.0", "v3.0.0"]
        self.assertEqual(unreleased_since(_IMAGE, tags, "abc123"), "abc123")

    def test_a_released_ware_counts_from_its_highest_release(self):
        tags = ["images/base/v1.2.0", "images/base/v1.10.0", "images/base/v1.9.3"]
        self.assertEqual(unreleased_since(_IMAGE, tags, "abc123"), "images/base/v1.10.0")

    def test_highest_by_version_not_by_order(self):
        # An EBF tags `1.2.4` after `1.3.0` exists.
        tags = ["images/base/v1.3.0", "images/base/v1.2.4"]
        self.assertEqual(unreleased_since(_IMAGE, tags, "abc123"), "images/base/v1.3.0")

    def test_a_tag_that_is_no_release_version_is_not_counted(self):
        tags = ["images/base/v1.0.0+snapshot", "images/base/vnext", "images/base/v1.0"]
        self.assertEqual(unreleased_since(_IMAGE, tags, "abc123"), "abc123")

    def test_the_tag_a_release_gets_is_the_tag_counted_from(self):
        tag = release_tag(_IMAGE, Version(2, 0, 0, snapshot=False))
        self.assertEqual(tag, "images/base/v2.0.0")
        self.assertEqual(unreleased_since(_IMAGE, [tag], "abc123"), tag)


if __name__ == "__main__":
    unittest.main()
