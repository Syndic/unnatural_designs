"""Tests for shell_commands.py."""

import unittest

from meta.scripts.common.shell_commands import commands


class CommandsTest(unittest.TestCase):
    def read(self, script):
        return list(commands(script, lambda line: True))

    def test_an_operator_ends_a_command(self):
        self.assertEqual(self.read("run x --a && y --b"), [["run", "x", "--a"], ["y", "--b"]])

    def test_a_redirect_is_dropped_and_does_not_end_the_command(self):
        for redirect in ("> out.txt", "2>&1", "&>> out.txt", "< in.txt"):
            with self.subTest(redirect=redirect):
                self.assertEqual(self.read(f"run x {redirect} --a"), [["run", "x", "--a"]])

    def test_a_number_before_a_redirect_is_kept(self):
        self.assertEqual(self.read("run --timeout 15 > out.txt"), [["run", "--timeout", "15"]])

    def test_only_kept_lines_are_read(self):
        kept = commands("echo don't\nrun x", lambda line: "run" in line)
        self.assertEqual(list(kept), [["run", "x"]])


if __name__ == "__main__":
    unittest.main()
