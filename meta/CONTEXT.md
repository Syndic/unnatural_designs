# Repo meta

The shared devcontainer base image that Syndic repos build their development environments on, and
the scripts that operate on this repository rather than shipping anything a user runs. Terms about
the repository itself — checks, derived files, marker comments — are in the root
[`CONTEXT.md`](../CONTEXT.md).

## Language

### Devcontainer base image

**Base image**:
The devcontainer image this context assembles and publishes for Syndic repos to build on. It
carries the container half of the plumbing and nothing else — no language toolchains, no features.
_Avoid_: shared image, common image

**Consumer**:
A repo whose devcontainer Dockerfile `FROM`s the base image. This repo is one; `Syndic/.dotfiles`
is the other.
_Avoid_: client, downstream, dependent

**Plumbing**:
The bridging of host state into a container — the git common directory, the host timezone, the
material a signed commit needs. Not git's plumbing/porcelain sense: nothing here is a low-level git
command.
_Avoid_: bootstrap, host integration

**Host stub**:
The `initializeCommand` script a consumer keeps, which runs on the developer's host before any
container exists. Its job is to present host state in the shape the container consumes, without
dictating where the host keeps anything.
_Avoid_: initialize script, host script

**Dispatcher**:
The single command a consumer's lifecycle hooks call to apply every shared plumbing step for a
phase. Being one command rather than a library is what lets a new step reach every consumer on its
next base image bump, with no edit on their side.

**Contract**:
Everything the plumbing requires of a consumer and promises to it: how the dispatcher is invoked and
configured, where the plumbing is installed, the file names, symlink names and values the host stub
must present, and the destinations the plumbing writes to. It covers only what the plumbing itself
imposes, not what the upstream base brings. Conforming to it is what adoption means.

**Upstream base**:
The image the base image is assembled over, and through it the Debian release. It is the base
image's only dependency, and what it brings is not part of the contract.
_Avoid_: parent image, base of the base

**Breaking change**:
A change to the contract after which any possible conforming consumer must edit something to keep
working, whether or not an existing consumer is affected.
