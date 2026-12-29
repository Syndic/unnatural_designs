# Repository

Vocabulary for the repository as a whole. [`CONTEXT-MAP.md`](CONTEXT-MAP.md) lists the contexts,
each of which keeps its own terms in its own `CONTEXT.md`, and states which glossary a term belongs
in.

## Language

### Repo health

**Check**:
Logic that verifies an invariant about the repository, and has no side effects. A check is
_blocking_ or _non-blocking_; blocking is much the commoner, so an unqualified "check" means a
blocking one, and "blocking check" is the explicit form where the contrast needs saying.

Blocking is relative to the gate of the context the check runs in: a pre-commit hook blocks the
commit, a CI job blocks the merge. What differs between those contexts is not whether a check can
block but whether it can be side-stepped — `--no-verify` skips a hook, and nothing skips a
required status check. So a check may live in a hook or on save in the editor for the fast
feedback, but it must also run in CI, the only place enforcement does not rely on good faith.
`check_secrets_dir.py` is the same invariant in two contexts: the `check-secrets-dir` hook and the
`Secrets check` CI job.
_Avoid_: gate, guard, linter, validator

**Advisory check**:
A check deliberately not named in the ruleset, so its failure does not block a merge. Its verdict
is a judgement call rather than a defect, or concerns state outside the PR's tree, which the PR
could not fix and should not be blocked on. The distinction is recorded in
`meta/scripts/enforcement/ci_enforcement_manifest.py`, because a check that gates nothing by
decision and one that gates nothing by omission are indistinguishable from the workflow.
_Avoid_: soft check, warning, non-required check

**Automated task**:
A job that acts on the repo's behalf through side effects. Six of the seven pre-commit hooks are
automated tasks — they rewrite files that don't satisfy project standards — as are
`Publish the shared base image`, `Re-derive lock files` and `Request a Renovate run`. Automated
Tasks may be required or advisory. Blocking or non-blocking.
_Avoid_: action, automation, fixer

**Fan-in**:
The single non-matrix job that aggregates every row of a matrix job, and the only name a ruleset
can require on that matrix's behalf — a row's own check name carries the row that produced it, so
it moves with the matrix. A matrix job with no fan-in is a check nothing can require, and nothing
about it looks wrong.
_Avoid_: aggregator, rollup, gate job

**Derived file**:
A checked-in file that is reproducible from other checked-in sources, so it is regenerated rather
than hand-edited and its staleness is a defect a check can find. Distinct from a dependency, whose
value comes from outside the repo and is bumped rather than derived — the same file can be one in
this repo and the other in a consumer.
_Avoid_: generated file, lockfile

**Marker comment**:
A comment that tells Renovate which version string a line carries, where the file's own syntax
can't. A marker no pattern claims is invisible rather than broken, which is the failure mode it is
prone to.

### Releases

**Ware**:
Something this repository publishes on its own version line, independent of every other ware. Each
release of a ware produces artifacts.
_Avoid_: artifact, component, product, project, publication, package

**Artifact**:
One output of a build from a ware's sources: a binary, an image, a test report, generated docs.
_Avoid_: deliverable

**Release**:
One published, immutable version of one ware.

**Source file pattern set**:
The named set of path patterns matching every checked-in file a ware is built from, so a change
under it is a change to that ware. It is the common file pattern set and the ware's own patterns.
_Avoid_: input pattern set, input set

**Common file pattern set**:
The named set of path patterns matching the checked-in files every ware is built from. It is part
of every ware's source file pattern set, so a change under it is a change to every ware.
_Avoid_: shared set, global set

**Repository file pattern set**:
The named set of path patterns matching every tracked file that belongs to no ware: CI, repo
tooling, docs, this repository's own devcontainer. It is disjoint from every ware's source file
pattern set, so a change under it is a change to no ware.
_Avoid_: common set, meta set, default set, catch-all

**Snapshot version**:
The version a ware carries on main and on any branch cut from it, except a release branch that
releases that ware. It names the highest release main has taken, or `0.0.0` before the first, not
the one the commit will become, and is not expected to be unique.

**Emergency break-fix (EBF)**:
Patching a released minor line of a ware other than its newest, for consumers who need a fix now
without first adopting a newer minor or major. The newest line is fixed through ordinary development
instead. "EBF" is the modifier: the EBF release branch, the EBF process.
_Avoid_: hotfix, emergency bug fix

**EBFix**:
The change that fixes the problem on an EBF release branch, or an artifact built from its release.

**Release branch**:
A branch a release is built and published from, cut by the release process. It lives until main has
taken the release's changelog, and for one cut from main its next snapshot versions, so while it
exists the release is still in progress. Unqualified, it means one cut from main, which can release
several wares at once and takes no commits but the release process's own; an EBF release branch is
the other kind.

**EBF release branch**:
A release branch cut from the newest patch of a minor line other than a ware's newest, releasing one
patch of one ware. Unlike a release branch cut from main it takes pull requests, since the EBFix is
developed on it.
