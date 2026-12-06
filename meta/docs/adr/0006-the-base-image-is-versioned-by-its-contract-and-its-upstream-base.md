# The base image is versioned by its contract and its upstream base

The base image is a ware with a semver version line, released through the repository's release
process (ADR-0004). It starts at `1.0.0`, under the name
`ghcr.io/syndic/unnatural_designs/devcontainer-base`, which is public. Each release is pushed as
an immutable `X.Y.Z` tag and a `sha-<gitsha>` tag, and moves `latest` only when it is the highest
version released. The version is baked into the image.

A consumer's change can come from two sources, so the minimum bump is the **higher of what each
requires**:

- **The contract**, which is what the plumbing itself requires of a consumer and promises to it. A
  breaking change to it is one after which any possible conforming consumer must edit something,
  whether or not an existing one is affected; that is a major.
- **The upstream base**, which reaches every consumer although the contract does not cover it.
  A Debian release change or an upstream major is a major, an upstream minor a minor, and an
  upstream patch or digest refresh a patch.

The upstream is pinned to an exact `X.Y.Z-debianNN` tag, and Renovate reads it with

```
^(?<minor>\d+)\.(?<patch>\d+)\.(?<build>\d+)-debian(?<major>\d+)$
```

so that a Debian release change is Renovate's major and gets a PR of its own. Renovate's labels
only decide how PRs split; the level reaches the release process through the PR's title, set by a
packageRule. Renovate's major and minor (a Debian release, an upstream major) are titled
`feat(devcontainer-base)!:`, and its patch (an upstream minor or patch, which Renovate does not
tell apart under this regex) `feat(devcontainer-base):`, over-bumping an upstream patch to a minor
rather than under-bumping an upstream minor to a patch. The base image is the only ware that takes
a dependency's major as its own, because it is the only one that ships its dependency to
consumers.

## Considered options

### The digest alone — rejected

It is what ADR-0002 recorded. A consumer pinned to a digest can move only to another digest: there
is no way to refer to "the previous patch", Renovate offers nothing but digest bumps with no
release notes, and a breaking change looks like any other bump.

### Promoting main's build instead of rebuilding — rejected

Retagging the digest main already built would keep the released bits identical to tested ones, at
the price of keeping the version out of the image. It rests on a main commit being more trustworthy
than a release-branch commit, which it is not: not every main commit is meant for release, and a
release branch runs the same checks on the tree it publishes.

## Consequences

- Supersedes ADR-0002's consequence that the contract is versioned by the image digest. Widening
  the contract is still a base image change, and now also a version bump of the level the change
  requires.
- Because the version is in the image, a release changes the digest. Every commit that changes a
  version also regenerates the derived files that change makes stale, among them
  `.devcontainer/Dockerfile`'s pin.
- This repository's own devcontainer tracks main rather than releases, through the tree-derived
  pin written as a bare `@sha256:` digest. `Syndic/.dotfiles` tracks releases by `X.Y.Z`.
- The previous name, `ghcr.io/syndic/unnatural_designs-devcontainer-base`, takes no new tags after
  `1.0.0`.
