"""Tests custom_managers.py, and holds every marker comment in a composite action to a custom
manager in renovate.json that reads it.

Only composite actions are covered; a repo-wide check is
https://github.com/Syndic/unnatural_designs/issues/241.
"""

import json
import re
import unittest

from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.workflows import composite_action_files
from meta.scripts.renovate.custom_managers import extracted, renovate_regex

_MARKER_RE = re.compile(r"#\s*renovate:")


class TestRenovateRegex(unittest.TestCase):
    def test_named_groups_are_translated(self):
        self.assertEqual(renovate_regex("(?<v>\\d+)").match("12").group("v"), "12")

    def test_lookbehinds_are_left_alone(self):
        self.assertIsNotNone(renovate_regex("(?<=a)(?<!b)(?<v>c)").search("ac"))


class TestExtracted(unittest.TestCase):
    def setUp(self):
        manager = {"managerFilePatterns": ["/^a/.*\\.yml$/"], "matchStrings": ["pin=(?<v>\\d+)"]}
        self.config = {"customManagers": [manager]}

    def test_only_a_manager_that_reads_the_file_extracts_from_it(self):
        found = extracted(self.config, "a/x.yml", "pin=1 pin=2")
        self.assertEqual([match.group("v") for match in found], ["1", "2"])
        self.assertEqual(extracted(self.config, "b/x.yml", "pin=1"), [])

    def test_a_glob_is_refused(self):
        config = {"customManagers": [{"managerFilePatterns": ["a/**"], "matchStrings": []}]}
        with self.assertRaises(ValueError):
            extracted(config, "a/x.yml", "")


class TestCompositeActionPins(unittest.TestCase):
    def test_every_marker_is_read_by_a_custom_manager(self):
        config = json.loads((RUNFILES_ROOT / "renovate.json").read_text(encoding="utf-8"))
        markers = 0
        for action in composite_action_files(RUNFILES_ROOT):
            path = action.relative_to(RUNFILES_ROOT).as_posix()
            text = action.read_text(encoding="utf-8")
            read = {match.start() for match in extracted(config, path, text)}
            for marker in _MARKER_RE.finditer(text):
                markers += 1
                line = text.count("\n", 0, marker.start()) + 1
                with self.subTest(marker=f"{path}:{line}"):
                    self.assertIn(marker.start(), read, "no custom manager reads this pin")
        self.assertTrue(markers, "no marker comment in any composite action; this test is vacuous")


if __name__ == "__main__":
    unittest.main()
