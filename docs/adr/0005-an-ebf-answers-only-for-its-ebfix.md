# An EBF answers only for its EBFix

An emergency break-fix exists for consumers of an older minor line who need a fix now, without
first adopting a newer minor or major. Its scope is that fix and nothing else, and the rules below
all follow from refusing to let anything outside the EBFix block it.

- **Only minor lines older than a ware's newest.** The newest line is fixed through ordinary
  development on main and released from it. Prepare EBF Release Branch refuses the newest line, so
  main and an EBF release branch can never claim the same patch version.
- **Built from the newest patch of its line**, which may itself have come from main or from an
  earlier EBF. The next EBF of a line therefore always contains the previous one.
- **Pure semver.** An EBF release is the next patch of its line, with no marker in its version.
- **Main is fixed first, through ordinary development, and no EBF check enforces it.** Whether
  main has the fix is outside the EBFix, so it must not be able to hold the EBF.
- **Fixes are developed on the EBF release branch**, as pull requests into it. Cherry-picking from
  main is welcome where it applies and not assumed; in practice an older line has usually diverged
  too far for it to.

## Considered options

### Requiring each EBF PR to point at main's fix — rejected

A check that refused an EBF PR unless it named the main PR, an open issue, or a statement that main
is unaffected would close the gap of main quietly lacking the fix. It also makes the EBF wait on
paperwork about another branch, at the moment the EBF is an emergency. Main's fix is owned by
ordinary development, and the EBF does not answer for it.

### Marking EBF releases in the version — rejected

Each spelling breaks something a consumer relies on. `X.Y.Z+ebfN` is semver build metadata, which
is ignored for precedence, so Renovate would see `1.2.3+ebf1` as `1.2.3` and never offer it; Docker
tags cannot contain `+`; PyPI rejects local versions; Go modules reject build metadata. `X.Y.Z.N`
is not semver and Go rejects four parts; `X.Y.ZebfN` is not semver either. Against those costs the
marker would tell a consumer nothing they need: an EBF release is a patch on its line, which is
what its version already says.

### EBF on the newest line — rejected

Main and the EBF release branch would both be able to claim the line's next patch, and whichever
released second would ship a patch that does not contain the other's.

## Consequences

- EBF release branches are as strict as main: their ruleset requires what main's does, except the
  replacement ADR-0004 describes and the check ADR-0007 drops, and loosens further only where
  that is forced. The known way it will be forced is an EBF release branch
  cut from a tree older than a check main has since started to require. That check does not exist
  on the branch, never reports, and holds every PR at Pending, which is something outside the
  EBFix blocking it. Scans whose verdict moves with an advisory database can do the same to an old
  line. Each is a trigger to loosen the EBF side for that check, not to weaken it on main.
- PR titles into an EBF release branch must be conventional, with no `feat` and no `!`. An EBF
  release is always a patch, so a title claiming more is a claim about the EBFix that its release
  cannot honour, and refusing it is within the EBFix's scope. `feat` is refused even on a `0.y`
  line, where ADR-0004 would count it as a patch: an EBF exists to carry a fix, and a feature is
  not one whatever level it earns.
- The newest line has no emergency path apart from main. A fix needed now on the newest line is a
  release from main, which may carry other unreleased changes with it.
- A minor line can have at most one EBF in progress, because Prepare EBF Release Branch names the
  branch after the patch it will release and refuses a name that exists.
