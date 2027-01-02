"""Tests for github.py.

The rules are tested against an in-memory GitHub. `send`, which that replaces, is tested against a
server on this machine, because what it does with a redirect or a dropped connection is `urllib`'s
doing and a stand-in would only repeat what we believe about it.
"""

import http.server
import threading
import traceback
import unittest
import urllib.request
from unittest import mock

from meta.scripts.common import github as github_module
from meta.scripts.common.github import (
    Answer,
    GitHub,
    GitHubError,
    Refused,
    Response,
    Unavailable,
    Unusable,
    send,
)
from meta.scripts.common.in_memory_github import InMemoryGitHub, Sent, reply

_NEXT = (
    '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=9>; rel="last"'
)
_LAST = (
    '<https://api.github.com/x?page=1>; rel="prev", <https://api.github.com/x?page=1>; rel="first"'
)
_TOKEN = "ghs_0123456789"


class _GitHubCase(unittest.TestCase):
    def setUp(self):
        self.github = InMemoryGitHub(self)
        self.waits = []
        self.client = GitHub(_TOKEN, transport=self.github.send, sleep=self.waits.append)


class ReadTest(_GitHubCase):
    def _read(self, *outcomes, **kwargs):
        self.github.on("GET", "/x", *outcomes)
        return self.client.read("/x", **kwargs)

    def test_an_answer_is_its_status_and_parsed_body(self):
        self.assertEqual(self._read(reply(200, [{"a": 1}])), Answer(200, [{"a": 1}]))
        self.assertEqual(self.github.requests, [Sent("GET", "/x")])
        self.assertEqual(self.waits, [])

    def test_a_4xx_fails_at_once_with_what_github_said(self):
        for status in (400, 401, 403, 404, 422, 429):
            with self.subTest(status):
                with self.assertRaises(Refused) as caught:
                    self._read(reply(status, {"message": "the reason"}))
                self.assertEqual(caught.exception.status, status)
                self.assertIn(f"{status} to GET /x: the reason", str(caught.exception))
        self.assertEqual(self.waits, [])

    def test_an_accepted_404_is_an_answer(self):
        body = {"message": "Not Found"}
        self.assertEqual(self._read(reply(404, body), accept={404}), Answer(404, body))

    def test_accepting_one_status_accepts_no_other(self):
        with self.assertRaises(Refused):
            self._read(reply(403), accept={404})

    def test_only_a_4xx_can_be_accepted(self):
        for status in (200, 302, 500):
            with self.subTest(status), self.assertRaises(ValueError):
                self.client.read("/x", accept={404, status})

    def test_a_5xx_that_recovers_is_absorbed(self):
        self.assertEqual(self._read(reply(503), reply(200, "up")).body, "up")
        self.assertEqual(self.waits, [2.0])

    def test_an_outage_fails_after_three_attempts(self):
        outages = {
            "5xx": [reply(500), reply(502), reply(503)],
            "no answer": [TimeoutError("timed out"), ConnectionResetError(), OSError("down")],
        }
        for name, outcomes in outages.items():
            with self.subTest(name):
                self.waits.clear()
                self.github.requests.clear()
                with self.assertRaisesRegex(Unavailable, "last of 3 attempts"):
                    self._read(*outcomes)
                self.assertEqual(len(self.github.requests), 3)
                self.assertEqual(self.waits, [2.0, 4.0])

    def test_a_refusal_after_a_blip_is_still_a_refusal(self):
        with self.assertRaises(Refused):
            self._read(reply(503), reply(404))

    def test_a_redirect_is_refused(self):
        for status in (301, 302, 303, 304, 307, 308):
            with self.subTest(status), self.assertRaisesRegex(Refused, "redirect"):
                self._read(reply(status, {"message": "Moved Permanently"}))
        self.assertEqual(self.waits, [])

    def test_one_page_of_several_is_unusable(self):
        with self.assertRaisesRegex(Unusable, "one page of several"):
            self._read(reply(200, [1], link=_NEXT))

    def test_the_last_page_is_an_answer(self):
        self.assertEqual(self._read(reply(200, [1], link=_LAST)).body, [1])

    def test_a_body_that_is_not_json_is_unusable_and_not_retried(self):
        for body in (b"<html>maintenance</html>", b"", b"\xff"):
            with self.subTest(body), self.assertRaisesRegex(Unusable, "not JSON"):
                self._read(Response(200, body))
        self.assertEqual(self.waits, [])

    def test_no_content_has_no_body_to_parse(self):
        self.assertEqual(self._read(reply(204)), Answer(204, None))

    def test_a_path_that_could_reach_elsewhere_is_refused_unsent(self):
        for path in ("x", "@evil.example/x", "https://evil.example/", "/a b", "/a\r\nb", "/a#b"):
            with self.subTest(path), self.assertRaises(ValueError):
                self.client.read(path)
        self.assertEqual(self.github.requests, [])


class WriteTest(_GitHubCase):
    def _write(self, *outcomes, method="POST", payload=None, **kwargs):
        self.github.on(method, "/x", *outcomes)
        return self.client.write(method, "/x", payload, **kwargs)

    def test_the_payload_is_sent_as_json(self):
        payload = {"body": 'quotes " and a trailing newline\n'}
        self.assertEqual(
            self._write(reply(201, {"id": 1}), payload=payload), Answer(201, {"id": 1})
        )
        self.assertEqual(self.github.writes, [Sent("POST", "/x", payload)])

    def test_a_delete_answers_with_no_body(self):
        self.assertEqual(self._write(reply(204), method="DELETE"), Answer(204, None))

    def test_a_failed_write_is_sent_once_and_may_have_been_applied(self):
        for outcome in (reply(500), reply(503), TimeoutError(), ConnectionResetError()):
            with self.subTest(outcome):
                self.github.requests.clear()
                with self.assertRaisesRegex(Unavailable, "may have applied"):
                    self._write(outcome)
                self.assertEqual(self.github.writes, [Sent("POST", "/x")])
        self.assertEqual(self.waits, [])

    def test_a_refused_write_was_not_applied(self):
        for status in (302, 307, 403, 404, 422, 429):
            with self.subTest(status):
                self.github.requests.clear()
                with self.assertRaises(Refused) as caught:
                    self._write(reply(status))
                self.assertNotIn("may have applied", str(caught.exception))
                self.assertEqual(len(self.github.writes), 1)

    def test_an_accepted_status_is_an_answer(self):
        body = {"message": "Reference does not exist"}
        self.assertEqual(
            self._write(reply(422, body), method="DELETE", accept={422}), Answer(422, body)
        )

    def test_an_answer_that_is_not_json_is_unusable(self):
        for body in (b"<html>", b""):
            with self.subTest(body), self.assertRaisesRegex(Unusable, "not JSON"):
                self._write(Response(201, body))


class TokenTest(_GitHubCase):
    def test_no_error_shows_the_token(self):
        """Each answer and each failed connection says the token, as a proxy or a bug might."""
        told = {"message": f"bad credentials: {_TOKEN}"}
        outcomes = {
            "refused": reply(401, told),
            "redirected": reply(302, told),
            "server error": reply(500, told),
            "no answer": OSError(f"could not send Bearer {_TOKEN}"),
            "not JSON": Response(200, _TOKEN.encode()),
            "one page": reply(200, told, link=_NEXT),
        }
        path = f"/x?leak={_TOKEN}"
        for name, outcome in outcomes.items():
            for method in ("GET", "POST"):
                with self.subTest(name, method=method):
                    self.github = InMemoryGitHub(self)
                    self.github.on(method, path, *[outcome] * 3)
                    client = self.github.connect(_TOKEN)
                    with self.assertRaises(GitHubError) as caught:
                        client.read(path) if method == "GET" else client.write("POST", path)
                    shown = "".join(traceback.format_exception(caught.exception))
                    self.assertNotIn(_TOKEN, shown)
                    self.assertIn("***", shown)

    def test_a_refused_path_does_not_show_the_token(self):
        with self.assertRaises(ValueError) as caught:
            self.client.read(f"no-slash/{_TOKEN}")
        self.assertNotIn(_TOKEN, str(caught.exception))

    def test_a_malformed_token_is_refused_unshown(self):
        """`http.client` would refuse the newline itself, in an error that quotes the header."""
        for bad in (f"{_TOKEN}\n", f" {_TOKEN}", f"{_TOKEN}\u2026", ""):
            with self.subTest(bad), self.assertRaises(ValueError) as caught:
                GitHub(bad)
            self.assertNotIn(_TOKEN, str(caught.exception))


class _Server(http.server.ThreadingHTTPServer):
    """Answers every request by calling `handle_with`, and keeps the headers each one carried."""

    def __init__(self, test, handle_with):
        self.seen = []
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                server.seen.append((self.command, dict(self.headers), self.rfile.read(length)))
                handle_with(self)

            do_GET = do_POST = do_PATCH = do_DELETE = _handle

            def log_message(self, format, *args):
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        # How often it looks for `shutdown`, which the default of half a second makes slow.
        thread = threading.Thread(target=self.serve_forever, args=(0.01,))
        thread.start()
        test.addCleanup(self.server_close)
        test.addCleanup(thread.join)
        test.addCleanup(self.shutdown)


def _answering(status, body=b"", **headers):
    def handle(handler):
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name, value)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    return handle


def _cut_off(status):
    def handle(handler):
        handler.send_response(status)
        handler.send_header("Content-Length", "100")
        handler.end_headers()
        handler.wfile.write(b"[1,")

    return handle


class SendTest(unittest.TestCase):
    """The HTTP layer, against a real server."""

    def _serve(self, handle_with):
        server = _Server(self, handle_with)
        patcher = mock.patch.object(github_module, "API_ROOT", server.url)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = GitHub(_TOKEN, sleep=lambda _: None)
        return server

    def test_any_status_comes_back_with_its_body_and_links(self):
        for status in (200, 404, 503):
            with self.subTest(status):
                server = _Server(self, _answering(status, b'"hi"', Link=_NEXT))
                request = urllib.request.Request(server.url)  # noqa: S310
                self.assertEqual(send(request), Response(status, b'"hi"', _NEXT))

    def test_a_request_carries_the_token_and_the_payload(self):
        server = self._serve(_answering(200, b"{}"))
        self.client.read("/x")
        self.client.write("PATCH", "/x", {"a": 1})
        (read, read_headers, _), (write, write_headers, sent) = server.seen
        self.assertEqual((read, write), ("GET", "PATCH"))
        self.assertEqual(read_headers["Authorization"], f"Bearer {_TOKEN}")
        self.assertEqual(write_headers["Content-Type"], "application/json")
        self.assertEqual(sent, b'{"a": 1}')

    def test_a_redirect_is_never_followed(self):
        elsewhere = _Server(self, _answering(200, b"{}"))
        for status in (301, 302, 303, 307, 308):
            for method in ("GET", "POST", "PATCH", "DELETE"):
                with self.subTest(status=status, method=method):
                    self._serve(_answering(status, Location=elsewhere.url))
                    with self.assertRaises(Refused) as caught:
                        if method == "GET":
                            self.client.read("/x")
                        else:
                            self.client.write(method, "/x", {})
                    self.assertEqual(caught.exception.status, status)
        self.assertEqual(elsewhere.seen, [])

    def test_a_connection_that_fails_is_unavailable(self):
        def drop(handler):
            handler.close_connection = True

        def garble(handler):
            handler.wfile.write(b"not http\r\n\r\n")

        for failure in (drop, _cut_off(200), garble):
            with self.subTest(failure.__name__):
                server = self._serve(failure)
                with self.assertRaises(Unavailable):
                    self.client.read("/x")
                self.assertEqual(len(server.seen), 3)
                with self.assertRaisesRegex(Unavailable, "may have applied"):
                    self.client.write("POST", "/x", {})
                self.assertEqual(len(server.seen), 4)

    def test_a_refusal_whose_body_is_cut_off_is_still_a_refusal(self):
        """The body only explains it. A caller that accepts the status does need the body."""
        for status in (302, 403):
            with self.subTest(status):
                server = self._serve(_cut_off(status))
                with self.assertRaises(Refused):
                    self.client.read("/x")
                with self.assertRaises(Refused):
                    self.client.write("POST", "/x", {})
                self.assertEqual(len(server.seen), 2)
        self._serve(_cut_off(404))
        with self.assertRaisesRegex(Unavailable, "404 .* partway"):
            self.client.read("/x", accept={404})

    def test_a_server_that_is_not_there_is_unavailable(self):
        with (
            mock.patch.object(github_module, "API_ROOT", "http://127.0.0.1:1"),
            self.assertRaises(Unavailable),
        ):
            GitHub(_TOKEN, sleep=lambda _: None).read("/x")

    def test_a_server_that_never_answers_times_out(self):
        done = threading.Event()
        self._serve(lambda handler: done.wait(30))
        self.addCleanup(done.set)
        with (
            mock.patch.object(github_module, "_TIMEOUT_SECONDS", 0.1),
            self.assertRaisesRegex(Unavailable, "timed out"),
        ):
            self.client.read("/x")


if __name__ == "__main__":
    unittest.main()
