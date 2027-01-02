"""Holds the one guard that reads outside the tree to its fail-closed promise.

The comparison is a pure function, tested the ordinary way. main() is run against an in-memory
GitHub, so that each way of not getting an answer is shown to fail the check. Which answers those
are is `meta/scripts/common/test_github.py`'s.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from meta.scripts.common.github import Response
from meta.scripts.common.in_memory_github import InMemoryGitHub, Sent, reply
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.enforcement import check_repository_constraints, ci_enforcement_manifest
from meta.scripts.enforcement.check_repository_constraints import (
    UnreadableRules,
    canonical,
    comparable,
    differences,
)
from meta.scripts.enforcement.ci_enforcement_manifest import RULES

_ENV = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "Syndic/unnatural_designs"}
_PATH = "/repos/Syndic/unnatural_designs/rules/branches/main?per_page=100"
_SOURCE = {"ruleset_source": "Syndic/unnatural_designs", "ruleset_source_type": "Repository"}


def _status_rule(*contexts: str, strict: bool = True) -> dict:
    return {
        "type": "required_status_checks",
        "parameters": {
            "strict_required_status_checks_policy": strict,
            "required_status_checks": [
                {"context": context, "integration_id": 15368} for context in contexts
            ],
        },
        **_SOURCE,
    }


class CanonicalTest(unittest.TestCase):
    def test_list_order_does_not_survive_canonicalisation(self):
        self.assertEqual(canonical([3, 1, 2]), canonical([2, 3, 1]))

    def test_nested_lists_of_objects_are_ordered_too(self):
        one = [{"b": [2, 1]}, {"a": 1}]
        other = [{"a": 1}, {"b": [1, 2]}]
        self.assertEqual(canonical(one), canonical(other))

    def test_content_still_distinguishes(self):
        self.assertNotEqual(canonical([1, 2]), canonical([1, 3]))


class ComparableTest(unittest.TestCase):
    def test_ruleset_id_is_dropped(self):
        with_id = [dict(_status_rule("a"), ruleset_id=14538709)]
        self.assertEqual(comparable(with_id), comparable([_status_rule("a")]))

    def test_ruleset_source_is_kept(self):
        renamed = [dict(_status_rule("a"), ruleset_source="Syndic/elsewhere")]
        self.assertNotEqual(comparable(renamed), comparable([_status_rule("a")]))

    def test_integration_id_is_kept(self):
        rule = _status_rule("a")
        rule["parameters"]["required_status_checks"][0]["integration_id"] = 99
        self.assertNotEqual(comparable([rule]), comparable([_status_rule("a")]))

    def test_context_order_is_not_a_difference(self):
        self.assertEqual(comparable([_status_rule("a", "b")]), comparable([_status_rule("b", "a")]))

    def test_a_body_that_is_not_a_list_is_unreadable(self):
        with self.assertRaises(UnreadableRules):
            comparable({"message": "Not Found"})

    def test_a_rule_without_a_type_is_unreadable(self):
        with self.assertRaises(UnreadableRules):
            comparable([{"parameters": {}}])

    def test_a_rule_that_is_not_an_object_is_unreadable(self):
        with self.assertRaises(UnreadableRules):
            comparable(["required_status_checks"])

    def test_a_status_check_entry_without_a_context_is_unreadable(self):
        """An entry that names no check cannot be compared, so it is refused at the shape gate."""
        rule = _status_rule("a")
        rule["parameters"]["required_status_checks"].append({"integration_id": 777})
        with self.assertRaises(UnreadableRules):
            comparable([rule])

    def test_a_status_check_entry_that_is_not_an_object_is_unreadable(self):
        rule = _status_rule("a")
        rule["parameters"]["required_status_checks"].append("ruff")
        with self.assertRaises(UnreadableRules):
            comparable([rule])

    def test_no_status_check_rule_is_unreadable_rather_than_agreement(self):
        """An empty answer is the shape a token without the permission produces."""
        with self.assertRaises(UnreadableRules):
            comparable([])
        with self.assertRaises(UnreadableRules):
            comparable([{"type": "deletion", **_SOURCE}])


class DifferencesTest(unittest.TestCase):
    def test_identical_rules_agree(self):
        rules = [_status_rule("a", "b")]
        self.assertEqual(differences(comparable(rules), comparable(rules)), [])

    def test_the_manifest_as_committed_agrees_with_itself(self):
        """Guards the mirror against being unreadable by its own comparison."""
        demanded = comparable(list(RULES))
        self.assertEqual(differences(demanded, demanded), [])

    def test_a_context_the_repository_dropped_is_reported(self):
        found = differences(comparable([_status_rule("a", "b")]), comparable([_status_rule("a")]))
        self.assertTrue(any("`b`" in message for message in found), found)

    def test_a_context_the_repository_added_is_reported(self):
        found = differences(comparable([_status_rule("a")]), comparable([_status_rule("a", "b")]))
        self.assertTrue(any("`b`" in message for message in found), found)

    def test_a_membership_change_is_reported_once_by_name(self):
        """A dump of all the unchanged contexts around the one that moved is not a finding."""
        found = differences(comparable([_status_rule("a", "b")]), comparable([_status_rule("a")]))
        self.assertEqual(len(found), 1, found)
        self.assertIn("`b`", found[0])

    def test_an_integration_id_change_is_a_difference(self):
        """The names match, so only the entry objects can carry this — and they must."""
        ours = _status_rule("a")
        theirs = _status_rule("a")
        theirs["parameters"]["required_status_checks"][0]["integration_id"] = 99
        found = differences(comparable([ours]), comparable([theirs]))
        self.assertTrue(found, "a check reported by a different app read as agreement")

    def test_a_duplicated_entry_is_a_difference(self):
        """`_contexts` is a set, so a duplicate is invisible to a name-only comparison."""
        ours = _status_rule("a")
        theirs = _status_rule("a")
        theirs["parameters"]["required_status_checks"].append(
            dict(theirs["parameters"]["required_status_checks"][0])
        )
        found = differences(comparable([ours]), comparable([theirs]))
        self.assertTrue(found, "a duplicated context entry read as agreement")

    def test_unequal_rules_always_produce_a_finding(self):
        """The invariant the two tests above are instances of: no silent disagreement.

        `differences` returning nothing for rules that do not compare equal is the fail-open this
        guard exists to prevent, one level down. Asserting the general form stops the next field
        GitHub adds inside an entry from reopening it.
        """
        cases = []
        for mutate in (
            lambda r: r["parameters"]["required_status_checks"][0].update(integration_id=99),
            lambda r: r["parameters"]["required_status_checks"][0].update(unknown_future="x"),
            lambda r: r["parameters"]["required_status_checks"].append(
                dict(r["parameters"]["required_status_checks"][0])
            ),
            lambda r: r["parameters"].update(strict_required_status_checks_policy=False),
        ):
            theirs = _status_rule("a", "b")
            mutate(theirs)
            cases.append(theirs)

        for theirs in cases:
            ours = comparable([_status_rule("a", "b")])
            enforced = comparable([theirs])
            with self.subTest(rule=theirs):
                self.assertNotEqual(ours, enforced, "test case does not differ")
                self.assertTrue(differences(ours, enforced), "unequal rules reported agreement")

    def test_an_unnameable_difference_still_reports(self):
        """The backstop, exercised by blinding the naming logic it backs up.

        Every named case is a chance to call unequal rules equal; this is the guarantee that the
        guard fails closed anyway. Forcing `_names_are_the_whole_difference` to agree simulates
        the defect class directly rather than waiting for the next instance of it.
        """
        ours = comparable([_status_rule("a")])
        theirs = comparable([_status_rule("b")])
        with mock.patch.object(
            check_repository_constraints, "_names_are_the_whole_difference", return_value=True
        ):
            found = differences(ours, theirs)
        self.assertTrue(found, "unequal rules reported agreement with the naming logic blinded")

    def test_equal_rules_never_trip_the_backstop(self):
        """The backstop must not turn agreement into a finding."""
        rules = comparable([_status_rule("a", "b")])
        self.assertEqual(differences(rules, rules), [])

    def test_a_parameter_change_still_shows_the_rule(self):
        """The dump is not gone, only reserved for what a name cannot describe."""
        found = differences(
            comparable([_status_rule("a", strict=True)]),
            comparable([_status_rule("a", strict=False)]),
        )
        self.assertEqual(len(found), 1, found)
        self.assertIn("strict_required_status_checks_policy", found[0])

    def test_a_parameter_change_is_reported(self):
        found = differences(
            comparable([_status_rule("a", strict=True)]),
            comparable([_status_rule("a", strict=False)]),
        )
        self.assertTrue(found)

    def test_a_rule_only_the_repository_has_is_reported(self):
        found = differences(
            comparable([_status_rule("a")]),
            comparable([_status_rule("a"), {"type": "required_signatures", **_SOURCE}]),
        )
        self.assertTrue(any("required_signatures" in message for message in found), found)

    def test_a_rule_only_the_manifest_has_is_reported(self):
        found = differences(
            comparable([_status_rule("a"), {"type": "required_signatures", **_SOURCE}]),
            comparable([_status_rule("a")]),
        )
        self.assertTrue(any("required_signatures" in message for message in found), found)


class MainExitStatusTest(unittest.TestCase):
    """main() reports pass/fail, and every way of not knowing the answer is fail.

    The comparison is covered above; this covers the wiring that turns an answer into an exit
    status. Untested, a guard can do all of its work correctly and still return 0 — which is the
    failure the whole manifest exists to prevent, one layer down.
    """

    def setUp(self):
        # `_problem` reads the manifest to anchor a finding at the RULES line, so main() needs a
        # root with one. A tempdir keeps the assertions off the real file's line numbers.
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        manifest = root / check_repository_constraints.MANIFEST
        manifest.parent.mkdir(parents=True)
        manifest.write_text('"""doc."""\n\nRULES = ()\n')
        self.root = root
        self.addCleanup(self.tmp.cleanup)

    def _run(self, *outcomes, env=_ENV):
        """main() with a fake workspace and a scripted GitHub, stdout captured."""
        self.github = InMemoryGitHub(self)
        self.github.on("GET", _PATH, *outcomes)
        with (
            mock.patch.object(
                check_repository_constraints, "workspace_root", return_value=self.root
            ),
            mock.patch.object(check_repository_constraints, "GitHub", self.github.connect),
            mock.patch.dict(os.environ, env, clear=True),
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return check_repository_constraints.main([]), out.getvalue()

    def test_a_missing_token_fails(self):
        """No token is not "nothing to check"; it is not having checked."""
        code, out = self._run(env={"GITHUB_REPOSITORY": "Syndic/unnatural_designs"})
        self.assertEqual(code, 1)
        self.assertIn("GITHUB_TOKEN", out)

    def test_a_missing_repository_fails(self):
        code, out = self._run(env={"GITHUB_TOKEN": "t"})
        self.assertEqual(code, 1)
        self.assertIn("GITHUB_REPOSITORY", out)

    def test_every_way_of_not_getting_the_rules_fails(self):
        agreement = reply(200, list(RULES))
        cases = {
            "refused": [reply(403, {"message": "Resource not accessible"})],
            "unavailable": [reply(503), reply(502), TimeoutError("timed out")],
            "a page of several": [agreement._replace(link='<https://x>; rel="next"')],
            "not JSON": [Response(200, b"<html>maintenance</html>")],
            "not rules": [reply(200, {"message": "moved"})],
        }
        for name, outcomes in cases.items():
            with self.subTest(name):
                code, out = self._run(*outcomes)
                self.assertEqual(code, 1)
                self.assertIn("could not be read", out)

    def test_agreement_passes(self):
        code, out = self._run(reply(200, list(RULES)))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")

    def test_it_asks_once_for_the_largest_page(self):
        """Left at GitHub's default of 30, the window is narrower than the union can grow."""
        self._run(reply(200, list(RULES)))
        self.assertEqual(self.github.requests, [Sent("GET", _PATH)])

    def test_a_dropped_required_check_fails(self):
        """The case the guard exists for, driven all the way through main()."""
        rules = json.loads(json.dumps(list(RULES)))
        for rule in rules:
            if rule["type"] == "required_status_checks":
                dropped = rule["parameters"]["required_status_checks"].pop()["context"]
                break
        code, out = self._run(reply(200, rules))
        self.assertEqual(code, 1)
        self.assertIn(dropped, out)

    def test_a_finding_is_anchored_at_the_manifest(self):
        """The `file:line:start-end:` shape .vscode/tasks.json's problem matcher parses."""
        code, out = self._run(reply(404))
        self.assertEqual(code, 1)
        self.assertTrue(
            out.startswith(f"{check_repository_constraints.MANIFEST}:3:1-6: "),
            out,
        )


class ManifestPathTest(unittest.TestCase):
    def test_findings_name_the_manifest_module_itself(self):
        """The fixtures above are written wherever `MANIFEST` says, so only this sees it go stale:
        live, a stale path is a FileNotFoundError in place of the finding."""
        self.assertTrue(
            (RUNFILES_ROOT / check_repository_constraints.MANIFEST).samefile(
                ci_enforcement_manifest.__file__
            )
        )


if __name__ == "__main__":
    unittest.main()
