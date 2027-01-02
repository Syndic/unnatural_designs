"""Reads and writes GitHub's REST API, for every module that needs it.

The interface is generic: `read` a path, or `write` to one. Callers know their own paths and the
fields of their own answers. An operation that three or more modules need gets a named helper on
top of these two; until then it stays with its callers.

GraphQL is not one more path to `write` to. It reports errors inside a 200, which `write` would
return as an answer, so it needs an operation of its own.

What either does with an answer:

- **A 4xx fails at once**, 403 and 429 included, as `Refused`. A caller for whom one is an answer,
  such as a 404 to "does this tag exist?", lists it in `accept` and gets its status and body back.
- **A redirect fails at once**, as `Refused`. `urllib` would send the token to whatever host the
  redirect names.
- **A 5xx, a timeout or a connection failure** is `Unavailable`. A read is attempted three times
  before it fails that way. A write is sent once, because GitHub may have applied it.
- **An answer that can't be taken at face value** is `Unusable`: one with a next page, since one
  page must not pass for all of them, or one whose body should be JSON and isn't. Only a 204 or a
  205 has no body to parse.

The token appears in no exception raised here.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Collection
from typing import Any, Final, Literal, NamedTuple

API_ROOT: Final = "https://api.github.com"
_API_VERSION = "2022-11-28"

# The waits between a read's attempts. They absorb a blip rather than wait out an outage: a longer
# budget would hold a required check open and tell its reader nothing new.
_WAITS: Final = (2.0, 4.0)
_ATTEMPTS: Final = len(_WAITS) + 1
_TIMEOUT_SECONDS = 30

_NO_CONTENT: Final = frozenset({204, 205})


class GitHubError(Exception):
    """GitHub gave no answer the caller can use. Always one of the three below."""


class Unavailable(GitHubError):
    """GitHub did not answer, or answered that it could not: a 5xx, a timeout, no connection."""


class Refused(GitHubError):
    """GitHub answered that it will not do this, or redirected it elsewhere."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class Unusable(GitHubError):
    """GitHub answered, with one page of several or with something that is not JSON."""


class Answer(NamedTuple):
    status: int
    # The parsed JSON, or None where GitHub sends no body.
    body: Any


class Response(NamedTuple):
    """What came back over HTTP, before any of the rules above are applied to it."""

    status: int
    # None if the connection failed before all of it arrived. The status still stands.
    body: bytes | None = b""
    link: str = ""


# Sends one request and returns whatever status came back, raising `OSError` or `HTTPException`
# if none did. The one thing `in_memory_github` replaces.
Transport = Callable[[urllib.request.Request], Response]


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        """Declines, which makes `urllib` raise the redirect as an `HTTPError`."""


_OPENER = urllib.request.build_opener(_NoRedirects)


def send(request: urllib.request.Request) -> Response:
    """The `Transport` that reaches the network."""
    try:
        reply = _OPENER.open(request, timeout=_TIMEOUT_SECONDS)
        status = reply.status
    except urllib.error.HTTPError as error:
        reply, status = error, error.code
    with reply:
        links = reply.headers.get_all("Link") or []
        try:
            body = reply.read()
        except OSError, http.client.HTTPException:
            body = None
        return Response(status, body, ", ".join(links))


class GitHub:
    """GitHub's REST API, as whoever `token` belongs to."""

    def __init__(
        self,
        token: str,
        transport: Transport = send,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # `http.client` quotes a header value it rejects, so a bad token has to be caught here.
        if not re.fullmatch(r"[!-~]+", token):
            raise ValueError(
                "the GitHub token is empty, or holds whitespace or a character no token has"
            )
        self._token = token
        self._transport = transport
        self._sleep = sleep

    def read(self, path: str, *, accept: Collection[int] = ()) -> Answer:
        """GET `path`, which starts with a slash and is already percent-encoded."""
        for wait in _WAITS:
            try:
                return self._request("GET", path, None, accept)
            except Unavailable:
                self._sleep(wait)
        try:
            return self._request("GET", path, None, accept)
        except Unavailable as error:
            raise Unavailable(f"{error}. That was the last of {_ATTEMPTS} attempts") from None

    def write(
        self,
        method: Literal["POST", "PUT", "PATCH", "DELETE"],
        path: str,
        payload: Any = None,
        *,
        accept: Collection[int] = (),
    ) -> Answer:
        """Send `payload` to `path` as JSON, or no body at all if it is None."""
        try:
            return self._request(method, path, payload, accept)
        except Unavailable as error:
            raise Unavailable(
                f"{error}. GitHub may have applied this write, so it was not retried"
            ) from None

    def _request(self, method: str, path: str, payload: Any, accept: Collection[int]) -> Answer:
        """`_exchange`, with the token kept out of whatever it raises."""
        try:
            return self._exchange(method, path, payload, accept)
        except (GitHubError, ValueError) as error:
            error.args = (str(error).replace(self._token, "***"),)
            # `from None`, because a traceback would print the cause unredacted.
            raise error from None

    def _exchange(self, method: str, path: str, payload: Any, accept: Collection[int]) -> Answer:
        # Without the leading slash, a path could extend the host name it is appended to.
        if not re.fullmatch(r"/[!-~]*", path) or "#" in path:
            raise ValueError(f"not a percent-encoded path that starts with a slash: {path!r}")
        if not all(400 <= status < 500 for status in accept):
            raise ValueError(f"only a 4xx can be accepted as an answer, not all of {accept}")

        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": _API_VERSION,
        }
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        # The scheme is fixed in `API_ROOT`, which is what S310 asks about.
        request = urllib.request.Request(  # noqa: S310
            API_ROOT + path, data=data, headers=headers, method=method
        )

        asked = f"{method} {path}"
        try:
            response = self._transport(request)
        except (OSError, http.client.HTTPException) as error:
            raise Unavailable(
                f"no answer from GitHub to {asked}: {error or type(error).__name__}"
            ) from error

        status = response.status
        answered = f"GitHub answered {status} to {asked}"
        if status >= 500:
            raise Unavailable(answered + _explanation(response.body))
        if 300 <= status < 400:
            raise Refused(f"{answered}, a redirect, which would take the token elsewhere", status)
        if status >= 400 and status not in accept:
            raise Refused(answered + _explanation(response.body), status)
        if response.body is None:
            raise Unavailable(f"{answered}, but the connection failed partway through the body")

        if 'rel="next"' in response.link:
            raise Unusable(f"{answered} with one page of several")
        if status in _NO_CONTENT:
            return Answer(status, None)
        try:
            return Answer(status, json.loads(response.body))
        except ValueError as error:
            raise Unusable(f"{answered} with a body that is not JSON: {error}") from error


def _explanation(body: bytes | None) -> str:
    """What GitHub says is wrong, where an error's body arrived and says so."""
    if body is None:
        return ""
    try:
        message = json.loads(body)["message"]
    except ValueError, KeyError, TypeError:
        return ""
    return f": {message}"
