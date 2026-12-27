"""Holds renovate.json to lock maintenance for Python only, on an explicit schedule.

Lock maintenance is Renovate re-resolving a lock file with no manifest change behind it. `uv.lock`
is the one lock here with something to gain: the root `pyproject.toml` pins direct dependencies
exactly and leaves transitive ones to uv, so a transitive release reaches the lock only when
something re-resolves it. `renovate-derived-files.yml` does that on every Python PR; maintenance
covers the stretches with none.

Two things about the setting fail silently, so each gets an assertion:

- **Where it is enabled.** Under `pep621` it reaches `uv.lock` alone. At the top level it reaches
  every manager with a lock file. `MODULE.bazel.lock` has nothing for it to pick up, since Bazel's
  version selection does not move to a newer release on its own.
- **Its schedule.** Left unset it inherits Renovate's default, a window early on Mondays, so a
  transitive fix waits up to a week. The schedule is written out so the cadence is a decision in
  this repo and not a default in someone else's.

README's "Dependency updates" has the two paths side by side.
"""

import json
import unittest

from meta.scripts.common.runfiles_root import RUNFILES_ROOT

_RENOVATE = RUNFILES_ROOT / "renovate.json"

_KEY = "lockFileMaintenance"

# The manager that reads `pyproject.toml` and owns `uv.lock`.
_PYTHON_MANAGER = "pep621"


def enabled_at(node: object, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Every place in the config that turns lock maintenance on, as the path of keys to it."""
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == _KEY and isinstance(value, dict) and value.get("enabled") is True:
                found.append(path)
            found.extend(enabled_at(value, (*path, key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(enabled_at(value, (*path, str(index))))
    return found


class TestEnabledAt(unittest.TestCase):
    """The search, since "nowhere else" is only as good as what it can see."""

    def test_finds_the_top_level_and_nested_blocks(self):
        config = {
            _KEY: {"enabled": True},
            "gomod": {_KEY: {"enabled": True}},
            "packageRules": [{}, {_KEY: {"enabled": True}}],
        }
        self.assertEqual(
            sorted(enabled_at(config)),
            [(), ("gomod",), ("packageRules", "1")],
        )

    def test_a_disabled_block_is_not_found(self):
        self.assertEqual(enabled_at({_KEY: {"enabled": False}}), [])


class TestLockMaintenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(_RENOVATE.read_text(encoding="utf-8"))

    def test_it_is_enabled_for_python_and_nowhere_else(self):
        self.assertEqual(
            enabled_at(self.config),
            [(_PYTHON_MANAGER,)],
            f"lock maintenance belongs under `{_PYTHON_MANAGER}` only: uv.lock is the lock a "
            "re-resolve can move",
        )

    def test_its_schedule_is_written_out(self):
        schedule = self.config[_PYTHON_MANAGER][_KEY].get("schedule")
        self.assertEqual(
            schedule,
            ["at any time"],
            "without an explicit schedule lock maintenance inherits Renovate's weekly default",
        )


if __name__ == "__main__":
    unittest.main()
