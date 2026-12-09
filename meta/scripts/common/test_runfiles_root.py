"""Holds `RUNFILES_ROOT` to the repository root, which it reaches by counting this tree's depth."""

import unittest

from meta.scripts.common.runfiles_root import RUNFILES_ROOT


class RunfilesRootTest(unittest.TestCase):
    def test_the_module_is_where_the_root_says_it_is(self):
        """A move that changes the module's depth without changing the count fails here."""
        self.assertTrue((RUNFILES_ROOT / "meta/scripts/common/runfiles_root.py").is_file())


if __name__ == "__main__":
    unittest.main()
