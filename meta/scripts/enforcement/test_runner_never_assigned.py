"""What counts as evidence that GitHub never assigned a job a runner, and what does not.

How ci.yml's fan-in acts on the answer is `test_ci_enforcement_manifest.py`'s.
"""

import contextlib
import io
import json
import unittest
from unittest import mock

from meta.scripts.enforcement.runner_never_assigned import main, objection

_NAME = "Build and test (darwin_arm64)"

# The fields the API returned for a job GitHub gave up on placing, and for one that had started.
_UNPLACED = {
    "name": _NAME,
    "status": "completed",
    "conclusion": "cancelled",
    "runner_id": 0,
    "runner_name": "",
    "steps": [],
}
_STARTED = _UNPLACED | {
    "runner_id": 1000061738,
    "runner_name": "GitHub Actions 1000061738",
    "steps": [{"name": "Set up job"}],
}
_OTHER = _STARTED | {"name": "Build and test (linux_arm64)", "conclusion": "success"}


def listing(*jobs: object) -> dict:
    return {"total_count": len(jobs), "jobs": list(jobs)}


class ObjectionTest(unittest.TestCase):
    def test_an_unplaced_job_is_accepted(self):
        self.assertIsNone(objection(listing(_OTHER, _UNPLACED), _NAME))

    def test_a_job_that_started_is_refused(self):
        self.assertIsNotNone(objection(listing(_OTHER, _STARTED), _NAME))

    def test_any_one_sign_of_a_runner_is_refused(self):
        for field in ("runner_id", "runner_name", "steps"):
            with self.subTest(field=field):
                job = _UNPLACED | {field: _STARTED[field]}
                self.assertIsNotNone(objection(listing(job), _NAME))

    def test_a_job_that_has_not_finished_is_refused(self):
        self.assertIsNotNone(objection(listing(_UNPLACED | {"status": "queued"}), _NAME))

    def test_a_missing_or_null_field_is_refused(self):
        for field in ("status", "runner_id", "runner_name", "steps"):
            missing = {key: value for key, value in _UNPLACED.items() if key != field}
            for job in (missing, _UNPLACED | {field: None}):
                with self.subTest(field=field, job=job):
                    self.assertIsNotNone(objection(listing(job), _NAME))

    def test_anything_but_one_job_of_that_name_is_refused(self):
        for jobs in ((), (_OTHER,), (_UNPLACED, _UNPLACED), (_UNPLACED, _STARTED)):
            with self.subTest(jobs=len(jobs)):
                self.assertIsNotNone(objection(listing(*jobs), _NAME))

    def test_a_partial_listing_is_refused(self):
        """The job that is missing could be a second one of the same name."""
        self.assertIsNotNone(objection({"total_count": 2, "jobs": [_UNPLACED]}, _NAME))
        self.assertIsNotNone(objection({"jobs": [_UNPLACED]}, _NAME))

    def test_a_response_of_another_shape_is_refused(self):
        for response in (None, [], [_UNPLACED], {}, {"message": "Not Found"}, {"jobs": None}):
            with self.subTest(response=response):
                self.assertIsNotNone(objection(response, _NAME))


class MainTest(unittest.TestCase):
    def run_main(self, stdin: str, *argv: str) -> int:
        with (
            mock.patch("sys.argv", ["runner_never_assigned", *argv]),
            mock.patch("sys.stdin", io.StringIO(stdin)),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return main()

    def test_the_exit_code_carries_the_answer(self):
        self.assertEqual(self.run_main(json.dumps(listing(_UNPLACED)), _NAME), 0)
        self.assertNotEqual(self.run_main(json.dumps(listing(_STARTED)), _NAME), 0)

    def test_unreadable_input_fails(self):
        for stdin in ("", "<html>", '{"jobs": ['):
            with self.subTest(stdin=stdin):
                self.assertNotEqual(self.run_main(stdin, _NAME), 0)

    def test_a_missing_job_name_fails(self):
        self.assertNotEqual(self.run_main(json.dumps(listing(_UNPLACED))), 0)


if __name__ == "__main__":
    unittest.main()
