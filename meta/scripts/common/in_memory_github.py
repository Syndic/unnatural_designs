"""A GitHub for tests, which answers only what it has been told to.

It stands in for the HTTP layer alone, so a test that uses it still runs `github.py`'s own rules
for retries, refusals and paging.

    github = InMemoryGitHub(self)
    github.on("GET", "/repos/o/r/issues/1", reply(503), reply(200, {"body": "x"}))
    with mock.patch.object(module_under_test, "GitHub", github.connect):
        ...
    self.assertEqual(github.writes, [])
"""

import json
import unittest
import urllib.request
from typing import Any, NamedTuple

from meta.scripts.common.github import API_ROOT, GitHub, Response


class Sent(NamedTuple):
    method: str
    path: str
    # The parsed JSON that was sent, or None if there was no body.
    payload: Any = None


def reply(status: int, body: Any = None, *, link: str = "") -> Response:
    """A response carrying `body` as JSON, or an empty one if it is None."""
    return Response(status, b"" if body is None else json.dumps(body).encode(), link)


class InMemoryGitHub:
    """Scripted by method and path, and fails `test` on a request it has no answer left for."""

    def __init__(self, test: unittest.TestCase):
        self._script: dict[tuple[str, str], list[Response | Exception]] = {}
        self._unexpected: list[str] = []
        # Every request, in order, whatever became of it. A retried read is here once per attempt.
        self.requests: list[Sent] = []
        # Raising in `send` is not enough: the code under test may catch it.
        test.addCleanup(lambda: test.assertEqual(self._unexpected, [], "unexpected requests"))

    @property
    def writes(self) -> list[Sent]:
        return [sent for sent in self.requests if sent.method != "GET"]

    def on(self, method: str, path: str, *outcomes: Response | Exception) -> None:
        """Answer the next requests for `path`, query string included, with `outcomes` in turn.

        Each answers one request. An exception is raised, as a transport that got no answer does.
        """
        self._script.setdefault((method, path), []).extend(outcomes)

    def connect(self, token: str = "a-token") -> GitHub:  # noqa: S107
        """A client of this GitHub, which does not wait between attempts."""
        return GitHub(token, transport=self.send, sleep=lambda _: None)

    def send(self, request: urllib.request.Request) -> Response:
        """The `Transport` that reaches the script."""
        method, path = request.get_method(), request.full_url.removeprefix(API_ROOT)
        data = request.data
        payload = json.loads(data) if isinstance(data, bytes) else None
        self.requests.append(Sent(method, path, payload))
        outcomes = self._script.get((method, path))
        if not outcomes:
            self._unexpected.append(f"{method} {path}")
            raise AssertionError(f"unexpected request: {method} {path}")
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
