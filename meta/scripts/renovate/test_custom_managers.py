"""Tests for custom_managers.py."""

import unittest

from meta.scripts.renovate.custom_managers import (
    custom_managers,
    extracted,
    readers,
    renovate_regex,
)


def manager(**overrides) -> dict:
    return {
        "customType": "regex",
        "managerFilePatterns": ["/^a/.*\\.yml$/"],
        "matchStrings": ["pin=(?<v>\\d+)"],
        **overrides,
    }


class TestRenovateRegex(unittest.TestCase):
    def test_named_groups_are_translated(self):
        self.assertEqual(renovate_regex("(?<v>\\d+)").match("12").group("v"), "12")

    def test_lookbehinds_are_left_alone(self):
        self.assertIsNotNone(renovate_regex("(?<=a)(?<!b)(?<v>c)").search("ac"))

    def test_anchors_are_the_ends_of_the_file(self):
        self.assertIsNone(renovate_regex("^go").search("module x\ngo 1.2\n"))
        self.assertIsNone(renovate_regex("go$").search("go\n"))
        self.assertIsNotNone(renovate_regex("go$").search("go"))

    def test_an_escaped_or_bracketed_token_is_a_literal(self):
        self.assertIsNotNone(renovate_regex("\\$x").search("$x"))
        self.assertIsNotNone(renovate_regex("[$]x[^\\]$]").search("$xy"))
        self.assertIsNotNone(renovate_regex("\\(?<a").search("(<a"))

    def test_digits_and_word_characters_are_ascii(self):
        self.assertIsNone(renovate_regex("\\d|\\w").search("\u0663\u00e9"))


class TestCustomManagers(unittest.TestCase):
    def test_a_manager_it_cannot_read_is_refused(self):
        for unreadable in (
            {"customType": "jsonata"},
            {"matchStringsStrategy": "recursive"},
            {"matchStringsStrategy": "combination"},
        ):
            with self.subTest(unreadable), self.assertRaises(ValueError):
                custom_managers({"customManagers": [manager(**unreadable)]})

    def test_having_none_is_refused(self):
        with self.assertRaises(ValueError):
            custom_managers({"customManagers": []})

    def test_the_default_strategy_can_be_spelled_out(self):
        managers = [manager(matchStringsStrategy="any")]
        self.assertEqual(custom_managers({"customManagers": managers}), managers)


class TestExtracted(unittest.TestCase):
    def setUp(self):
        self.config = {"customManagers": [manager()]}

    def test_only_a_manager_that_reads_the_file_extracts_from_it(self):
        found = extracted(self.config, "a/x.yml", "pin=1 pin=2")
        self.assertEqual([match.group("v") for match in found], ["1", "2"])
        self.assertEqual(extracted(self.config, "b/x.yml", "pin=1"), [])

    def test_any_file_pattern_makes_a_manager_a_reader(self):
        both = manager(managerFilePatterns=["/^x$/", "/^y$/"])
        config = {"customManagers": [both, manager()]}
        self.assertEqual(readers(config, "y"), [both])

    def test_a_glob_is_refused(self):
        config = {"customManagers": [manager(managerFilePatterns=["a/**"])]}
        with self.assertRaises(ValueError):
            extracted(config, "a/x.yml", "")


if __name__ == "__main__":
    unittest.main()
