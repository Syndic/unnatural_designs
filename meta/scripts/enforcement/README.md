# meta/scripts/enforcement

`test_commit_file_via_app_selftest.py` has no script half. `Action self-test` is a required status
check, and what every required check needs is the manifest test's, below; this holds what is
particular to the self-test: that the classification emits the set the gate reads, that it is a
step of the reporting job rather than a `changes` job the rest `needs:` — a failed dependency skips
its dependents, and a skipped required check reads as a pass — and that a fork PR touching the
action is refused rather than skipped.

`test_devcontainer_required_checks.py` has no script half either; what it holds is its docstring.

`test_ci_metadata_gate.py` has no script half either, and is the scheduling companion to the
paragraph below: it classifies every ci.yml job as metadata or content, and holds the content jobs
behind every metadata job and behind nothing else, bar recorded fan-in and artifact edges. The rule
and what it costs are `.claude/CLAUDE.md`'s, under "Enforcement lives in the ruleset, not in
`needs`".

`test_ci_enforcement_manifest.py` has no script half either, and is the one home for what every
required check, and every fan-in on a required path, needs across every workflow that runs on
`pull_request`. Its data sits beside it in `ci_enforcement_manifest.py` — every rule the repository
is required to enforce on `main`, and the five jobs that deliberately gate nothing with a reason
each — as a library rather than constants in the test, because `check_repository_constraints.py`
holds the repository to the same data and is a second consumer by construction. The test fails a job
in neither list, a blocking job that `needs:` a non-blocking one (enforcement moved by a scheduling
edit, in either direction), a required check that cannot report on every PR or reports without
having run, a matrix with no fan-in or no rows, a fan-in on a required path accepting a result no
recorded exemption covers, and an exemption that lets a fan-in wave through another upstream's
failure alongside the exempted result. A matrix job is requirable only through a fan-in, since its
own check name carries the row that produced it — the gap
[#311](https://github.com/Syndic/unnatural_designs/issues/311) closed. It cannot read the rules
itself; the guard below is what does.

`runner_never_assigned.py` is what ci.yml's `build-and-test-all` pipes the jobs API's answer into
when `darwin_arm64` reports `abandoned`: it exits 0 only if that answer shows GitHub never assigned
the job a runner. It exists for one temporary exemption, which
[#455](https://github.com/Syndic/unnatural_designs/issues/455) tracks removing.

`check_repository_constraints.py` is the one guard in `meta/scripts` with a script half that reads
outside the tree, and so the only one that cannot ride `bazel test //...` — its verdict moves with
repo settings rather than with the commit, which is why it runs as `security.yml`'s
`Repository constraint enforcement manifest consistency check` and on that workflow's Monday cron.
It compares the manifest against the rules GitHub reports for `main` and fails on any disagreement
in either direction, naming the contexts that moved rather than printing two lists. Every
unreadable answer fails too: a `4xx` at once, a `5xx` or timeout after a bounded retry, and a `200`
of unexpected shape without retrying — a guard that could not check has not passed. Its own test
exercises that policy with an injected opener rather than trusting the comment. It never writes the
manifest, because bringing the demand into line with the repository is a change like any other
and goes through review; see
[ADR 0003](../../docs/adr/0003-the-enforcement-manifest-is-a-demand-not-a-mirror.md).
