"""Tests for in_memory_github.py: what it was told to answer, and what it does when it wasn't."""

import unittest

from meta.scripts.common.github import Unavailable
from meta.scripts.common.in_memory_github import InMemoryGitHub, Sent, reply


class _Case(unittest.TestCase):
    """A test for InMemoryGitHub to fail, run by hand so that its result can be read."""

    def runTest(self):
        pass

    def outcome(self) -> unittest.TestResult:
        result = unittest.TestResult()
        self.run(result)
        return result


class InMemoryGitHubTest(unittest.TestCase):
    def test_outcomes_answer_in_turn_and_by_method_and_path(self):
        github = InMemoryGitHub(self)
        github.on("GET", "/a?page=1", reply(200, 1), reply(200, 2))
        github.on("GET", "/b", reply(200, "b"))
        github.on("POST", "/b", reply(201, "made"))
        client = github.connect()
        self.assertEqual(client.read("/a?page=1").body, 1)
        self.assertEqual(client.read("/b").body, "b")
        self.assertEqual(client.write("POST", "/b", {"x": 1}).body, "made")
        self.assertEqual(client.read("/a?page=1").body, 2)

    def test_the_clients_own_rules_run(self):
        github = InMemoryGitHub(self)
        github.on("GET", "/a", reply(503), TimeoutError(), reply(200, "up"))
        self.assertEqual(github.connect().read("/a").body, "up")
        self.assertEqual(github.requests, [Sent("GET", "/a")] * 3)

    def test_a_write_is_recorded_whether_or_not_it_worked(self):
        github = InMemoryGitHub(self)
        github.on("GET", "/a", reply(200, {}))
        github.on("PATCH", "/a", reply(200, {}), reply(502))
        github.on("DELETE", "/a", reply(204))
        client = github.connect()
        client.read("/a")
        client.write("PATCH", "/a", {"body": "one"})
        with self.assertRaises(Unavailable):
            client.write("PATCH", "/a", {"body": "two"})
        client.write("DELETE", "/a")
        self.assertEqual(
            github.writes,
            [
                Sent("PATCH", "/a", {"body": "one"}),
                Sent("PATCH", "/a", {"body": "two"}),
                Sent("DELETE", "/a", None),
            ],
        )

    def test_an_unexpected_request_fails_the_test_even_if_the_caller_swallows_it(self):
        scripts = {
            "never scripted": ("GET", "/b"),
            "another method": ("POST", "/a"),
            "another query": ("GET", "/a?page=2"),
        }
        for name, (method, path) in scripts.items():
            with self.subTest(name):
                case = _Case()
                github = InMemoryGitHub(case)
                github.on(method, path, reply(200, {}))
                with self.assertRaisesRegex(AssertionError, "unexpected request: GET /a"):
                    github.connect().read("/a")
                self.assertEqual(len(case.outcome().failures), 1)

    def test_an_outcome_answers_only_once(self):
        case = _Case()
        github = InMemoryGitHub(case)
        github.on("GET", "/a", reply(200, {}))
        client = github.connect()
        client.read("/a")
        with self.assertRaises(AssertionError):
            client.read("/a")
        self.assertEqual(len(case.outcome().failures), 1)

    def test_a_test_that_makes_only_expected_requests_passes(self):
        case = _Case()
        github = InMemoryGitHub(case)
        github.on("GET", "/a", reply(200, {}))
        github.connect().read("/a")
        self.assertTrue(case.outcome().wasSuccessful())


if __name__ == "__main__":
    unittest.main()
