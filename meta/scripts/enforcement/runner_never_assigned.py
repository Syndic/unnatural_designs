#!/usr/bin/env python3
"""Exit 0 only if the jobs API shows that GitHub never assigned the named job a runner.

ci.yml's `build-and-test-all` asks this when `darwin_arm64` reports `abandoned`. That result alone
does not settle it: GitHub's runner also reports a job as abandoned when it started and then lost
contact, which a change under test can cause by starving the machine.

Reads the "list jobs for a workflow run attempt" response on stdin. Anything it cannot read as
exactly one such job is a failure: an unclear answer is not evidence that the job never ran.

Usage:
  gh api repos/<owner>/<repo>/actions/runs/<id>/attempts/<n>/jobs?per_page=100 \
    | python3 -m meta.scripts.enforcement.runner_never_assigned "<job name>"
"""

from __future__ import annotations

import json
import sys
from typing import Final

# What the API reports for a job GitHub gave up on placing, with `steps` as a count. `status` is
# here because a job still waiting for a runner has not been given up on.
_NEVER_ASSIGNED: Final = {"status": "completed", "runner_id": 0, "runner_name": "", "steps": 0}


def objection(response: object, job_name: str) -> str | None:
    """Why `response` does not show that `job_name` was never assigned a runner; None if it does."""
    if not isinstance(response, dict) or not isinstance(response.get("jobs"), list):
        return "the response is not a jobs listing"
    jobs = response["jobs"]
    if response.get("total_count") != len(jobs):
        return f"the listing holds {len(jobs)} of {response.get('total_count')} jobs"
    found = [job for job in jobs if isinstance(job, dict) and job.get("name") == job_name]
    if len(found) != 1:
        return f"the listing holds {len(found)} jobs with that name, not one"
    steps = found[0].get("steps")
    reported = {field: found[0].get(field) for field in _NEVER_ASSIGNED}
    reported["steps"] = len(steps) if isinstance(steps, list) else None
    if reported != _NEVER_ASSIGNED:
        return f"the API reports {reported}"
    return None


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <job name> < jobs.json", file=sys.stderr)
        return 2
    job_name = sys.argv[1]
    try:
        problem = objection(json.load(sys.stdin), job_name)
    except ValueError as exc:
        problem = f"the response is not JSON ({exc})"
    if problem is not None:
        print(f"::error::Cannot show that `{job_name}` was never assigned a runner: {problem}.")
        return 1
    print(f"`{job_name}` was never assigned a runner.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
