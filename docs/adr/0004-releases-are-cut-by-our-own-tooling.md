# Releases are cut by our own tooling, not release-please

Every ware is released by jobs this repository owns, with their decisions made by tested pure
functions under `meta/scripts/` and the workflows holding only the API calls. A normal release has
two jobs, **Publish** and **Abandon**; an EBF has three, **Prepare EBF Release Branch**, **Publish
EBF Release** and **Abandon EBF Release Branch**. All of them act as the `Release` GitHub App.

The model those jobs implement:

- **A release is a commit on a release branch, not on main.** Publish cuts a release branch from
  main's head, commits the exact versions and changelogs of the wares being released, and
  publishes from that commit once its checks pass. The versions are baked into what it builds.
- **Main carries snapshot versions.** Between releases a ware's version file reads
  `X.Y.Z+snapshot`, naming the release main builds on. After publishing, the Release app opens a
  PR that sets each released ware's next snapshot and records its changelog, and enables
  auto-merge on it.
- **The release branch lives until that PR merges**, so its existence is the one signal that a
  ware's release is in progress, and Publish refuses a ware that already has one.
- **The minimum bump comes from conventional PR titles.** A ware's minimum is the highest level
  among PRs merged since its last release that touched its source file pattern set. Publish takes
  a level per ware and refuses one below that minimum.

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
`meta/scripts/path_classification_pattern_sets.py`, and signed commits from an App are what
`commit-file-via-app` does. What remains is the model itself, which is ours whichever tool hosts
it.

## Consequences

- We maintain the release logic. Its decisions are pure functions so that they are tested without
  a GitHub to talk to, in the shape `meta/scripts/renovate_manual_job.py` already uses.
- One PR carries one level. A PR touching two wares bumps both by that level, so the error is
  always a bump too large, never one too small.
- Renovate PRs need conventional titles, which a packageRule sets with `semanticCommitType` and
  `semanticCommitScope`; how the base image's upstream maps to levels is in ADR-0006.
- The Release app bypasses the rulesets it releases through, so it checks the preconditions those
  rulesets would have enforced before each operation that uses the bypass.
- Commits authored by the Release app are skipped when computing a ware's minimum bump, its
  unreleased changes and its changelog, since they record a release rather than change a ware.
