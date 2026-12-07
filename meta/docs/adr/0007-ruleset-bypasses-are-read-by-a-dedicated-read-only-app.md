# Ruleset bypasses are read by a dedicated read-only app

`Repository constraint enforcement manifest consistency check` holds every ruleset reaching
`main`, `release/**`, `ebf/**` and tags to the enforcement manifest, bypass actors included. It
reads them as the `Ruleset reader` GitHub App, whose only permission is `Administration: read` and
which nothing else uses.

ADR-0003 left two blind spots, because the rules endpoint it reads needs only `Metadata: read`:
it returns no `bypass_actors`, and no branch endpoint reaches the tag ruleset. That was tolerable
while no actor bypassed anything. The release process (ADR-0004) makes bypass the mechanism: the
`Release` app bypasses the release-branch rulesets to cut, commit to and delete release branches,
and the tag ruleset to create release tags. A bypass list that can widen unseen is the drift
ADR-0003 exists to stop.

## Considered options

### Accepting the blind spots — rejected

The release design is only as narrow as its bypass lists. If a second actor could be added to one
with nothing going red, "only the Release app may bypass, and only after checking its own
preconditions" would be a convention, not a rule.

### Lending the Release app's token to the check — rejected

The `Release` app holds the bypass. Giving its key to a check job widens who can exercise that
power to every job that can read the secret, to read something that needs no write access at all.

### A dedicated read-only app — accepted

`Administration: read` reads rulesets and cannot change them. A separate app keeps the credential's
reach to exactly what the check needs.

## Consequences

- The check still asks about the effective rules rather than one named ruleset: it lists every
  ruleset whose conditions reach each branch pattern or tags, inherited ones included, then reads
  each one the listing returned, and fails on any it does not expect. It never names an id, so
  ADR-0003's rejection of reading by id stands.
- The `Release` app is the only bypass actor on any ruleset reaching release branches or tags.
  The tag ruleset's always-bypass for the admin role is removed: nothing has used it, since the
  repository has no tags, and an admin can still edit a ruleset in an emergency, which this check
  then reports.
- Release branches do not require this check. Its answer is about the repository's rulesets
  rather than the tree, and an EBF tree's manifest predates the rulesets it would be compared
  against. Main's runs and the Monday cron already ask the question.
- Supersedes ADR-0003's consequence naming `bypass_actors` and the tag ruleset as blind spots.
- The check now needs a secret, so it cannot run on a fork PR. Like `Action self-test`, it fails
  there rather than skipping, since a skipped required check reads as a pass.
