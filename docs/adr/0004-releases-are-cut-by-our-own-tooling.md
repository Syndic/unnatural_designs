# Releases are cut by our own tooling, not release-please

Every ware is released by jobs this repository owns. Their logic is tested Python under
`meta/scripts/`, which reaches GitHub's API only through the shared GitHub access module, and each
workflow step runs one command. A normal release has two jobs, **Publish** and **Abandon**; an EBF
has three, **Prepare EBF Release Branch**, **Publish EBF Release** and **Abandon EBF Release
Branch**. All of them make their git and GitHub API writes as the `Release` GitHub App, whose pushes
start workflows where `GITHUB_TOKEN`'s would not. They push images with the job's own
`GITHUB_TOKEN` under `packages: write`, as the base image is pushed today.

The model those jobs implement:

- **A release is a commit on a release branch, not on main.** Publish cuts a release branch from
  main's head, commits the exact versions and changelogs of the wares being released, and
  publishes from that commit once its checks pass. The versions are baked into what it builds.
- **Main carries snapshot versions.** Between releases a ware's version file reads
  `X.Y.Z+snapshot`, naming the highest release main has taken, or `0.0.0` before the first. After
  publishing, the Release app opens a PR that sets each released ware's next snapshot and records
  its changelog, and enables auto-merge on it.
- **A branch's version files declare what it releases.** On a release branch, the wares whose
  version files read an exact version are the ones it releases, and every other ware reads a
  snapshot. No manifest or job input lists them a second time, so what a branch says it releases
  and what it builds cannot disagree. An EBF release branch's name gives its one ware and version,
  and that ware's version file agrees with it.
- **The release branch lives until that PR merges**, so its existence is the one signal that a
  ware's release is in progress, and Publish refuses a ware on any existing release branch cut
  from main. An EBF release branch does not block it.
- **The minimum bump comes from conventional PR titles.** A ware's minimum is the highest level
  among PRs merged since its last release that touched its source file pattern set. Publish takes
  a level per ware and refuses one below that minimum. A ware with no release yet counts from the
  commit that registered it.
- **Before `1.0.0`, every level shifts down one.** While a ware's major is 0, a breaking change
  is a minor and anything else a patch, as Cargo's and npm's caret ranges read a `0.y` line.
  `1.0.0` is reached only by choosing `major`, so leaving `0.y` is always a decision.

## Considered options

### release-please — rejected

It does natively what is easiest to build: `<ware-dir>/vX.Y.Z` tags (a `component` plus
`tag-separator: "/"`), bump levels from conventional titles attributed to wares by path, GitHub
releases with `make-latest: false`, and signed commits through an App token. It is actively
maintained; v17.12.0 shipped on 2026-12-03.

What it does not do is the model above. Its release is a release PR merged into main, so the
released commit is a main commit, and there is no release branch to bake versions into or to
abandon. It has snapshot versions only for Java. Its only override is an exact version
(`Release-As`), with no "at least this level". An EBF branch would need its own committed config,
one per branch, in a workflow nothing documents.

### release-please plus glue — rejected

A dispatch job writing `Release-As` footers and custom snapshot updaters would recover the inputs,
but not the release branch, which is the part of the model everything else rests on. The glue
would fight the release-PR model rather than extend it, and we would own that glue and still track
upstream's behaviour under it.

### Our own jobs — accepted

The parts release-please would have supplied already have homes here: path-to-ware attribution is
`meta/scripts/path_classification/path_classification_pattern_sets.py`, and signed commits from an
App are what `commit-file-via-app` does. What remains is the model itself, which is ours whichever
tool hosts it.

## Consequences

- We maintain the release logic, and all of it is tested without a GitHub to talk to. A decision
  that needs only its inputs is a pure function, as the `Release` app's preconditions are. One that
  depends on what GitHub answers over time is tested against the access module's in-memory GitHub.
- One PR carries one level. A PR touching two wares bumps both by that level, so the error is
  always a bump too large, never one too small.
- Renovate PRs need conventional titles, which a packageRule sets with `semanticCommitType` and
  `semanticCommitScope`; how the base image's upstream maps to levels is in ADR-0006.
- The Release app bypasses the rulesets it releases through, so it checks the preconditions those
  rulesets would have enforced before each operation that uses the bypass.
- Commits authored by the Release app are skipped when computing a ware's minimum bump, its
  unreleased changes and its changelog, since they record a release rather than change a ware.
- A version tag never moves. A re-run reuses a git tag, package tag or GitHub release only where
  it already names the same commit or digest, and fails where it names another.
- A release branch is checked the way main is. Every workflow carrying a required check also runs
  on `push` to `release/**` and `ebf/**`, and the release-branch ruleset requires what main's
  does. A check whose rule cannot hold on a release tree keeps its name and picks its rule by the
  run's target branch, which is a pull request's base branch or else the branch pushed to:
  `Version file check` holds a release branch to at least one exact version, each higher than any
  that ware has released, with the rest snapshots, and holds any other branch to snapshots
  throughout. A check per kind of branch would have to skip on the other kinds, and a skipped
  required check reads as a pass. ADR-0007 records the one check dropped outright. Checks that read
  only a PR's metadata never report on a release branch's own pushes, so Publish waits on the
  others.
- Off a release branch, a pull request's snapshots must each name the ware's highest release, and a
  push is held only to the snapshot shape. Between a release's tag and the merge of the PR that
  records it, main's version files name the release before. Holding pushes to the value would turn
  main red for that window. Holding pull requests to it fails any other pull request checked in
  that window, until it carries the same update.
