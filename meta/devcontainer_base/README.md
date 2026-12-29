# Shared devcontainer base image

Builds `ghcr.io/syndic/unnatural_designs-devcontainer-base`, which carries the container-side
devcontainer host-plumbing that Syndic repos would otherwise hand-port between each other
(this repo and [Syndic/.dotfiles](https://github.com/Syndic/.dotfiles) had already done that
round trip once). Consumers `FROM` it, digest-pinned, and layer their own toolchain on top.

This file is the canonical home for *why* the plumbing exists and what it guarantees, for every
consumer. Consumer repos keep only what is theirs: their host stub, their Dockerfile, and the
repo-local facts in their own CLAUDE.md.

## What the plumbing solves

**Worktree git resolution.** A devcontainer is brought up either by VS Code's Dev Containers
extension or by the `devcontainer` CLI (which is what Claude agents use). The CLI does NOT
special-case git worktrees the way the extension does: a worktree's `.git` is a file pointing at
`<main-repo>/.git/worktrees/<name>`, a host-absolute path the CLI does not mount, so in-container
`git` would fail in any worktree.

The fix makes the git common dir reachable in-container at **the same absolute path it has on the
host**, so the `.git` file resolves natively — no `GIT_*` overrides — for any checkout layout: a
full clone, the main worktree, or a linked worktree anywhere on disk. It has three pieces, two of
them per-consumer:

- The consumer's `initialize.sh` (wired as `initializeCommand`) — host-side, runs on every `up`.
  Reads host state and drops it in `.git-plumbing/`: `host-git-common-path` (absolute path of the
  git common dir), `host-timezone` (host's IANA zone), `host-gitconfig`. Also drops
  `.host-git-common`, a symlink to the real common dir. All gitignored, rewritten every `up`, so
  they cannot go stale and concurrent worktrees don't collide.
- The consumer's `devcontainer.json` — binds that symlink to a static `/host-git-common`, and sets
  `workspaceFolder`/`workspaceMount` to `${localWorkspaceFolder}` so the workspace lives at its
  real host path in the container.
- **This image** — recreates the host-absolute git path as a symlink to `/host-git-common`, points
  `/etc/localtime` at the host zone, and writes the shared-common-dir config below. At `postStart`
  it also runs the signing bridge (see "Signed commits under the devcontainer CLI").

Each host-fact step guards on `[ -s ... ]`, so a missing or empty file is a clean no-op: no git
checkout means no symlink and no shared-common-dir config, no zone means the container keeps its
default. The signing bridge is the exception: at `postStart` its `~/.ssh` repair runs
unconditionally, a privileged `install -d` on every start, and the socket step keys on the socket
itself rather than on a `.git-plumbing` file.

**The host timezone.** Without it the container defaults to `Etc/UTC` and every timestamp drifts
hours off the host.

**A shared git index across two stat domains.** A consequence of the shared-common-dir design:
host git and in-container git read and write the **same index file**, but the bind mount reports
different uid/gid, inode, ctime, and sub-second mtime for the same files. Under git's default
`core.checkStat`, an index written on one side reads as "everything modified" on the other without
any content comparison (`diff-index` flags every tracked file), so checkout-type operations —
rebase, merge, branch switch — refuse with "your local changes would be overwritten" on a clean
tree. Plain commits never hit this (no checkout involved), which is why the breakage first surfaced
on an in-container rebase.

The library therefore narrows git's stat comparison, in the repo-local config, to the fields a
bind mount actually preserves — whole-second mtime and file size — and stops it trusting ctime,
which diverges when one side observes a metadata change the other doesn't. That config lives in
the common dir, so one write covers both sides and every worktree, which is also why it can be
written from the container side at all. Known trade-off: a same-size edit landing in the same
second as the last index refresh can evade stat detection; git's racy-index protection covers the
realistic window.

**Sibling worktrees and in-container gc.** Sharing the common dir also shares `.git/worktrees/`,
but a container mounts only its own worktree, so from inside it every sibling's directory is
missing. An in-container `git commit` can trigger `git gc --auto`, which runs `git worktree prune
--expire <gc.worktreePruneExpire>` (default three months) and silently unregisters every sibling
idle longer than that. Their files survive, but the main repo loses track of them. The library
sets `gc.worktreePruneExpire = never` in the repo-local config, written from the container like the
index pair and for the same reason: it lands in the common dir, so one write covers the host and
every worktree. It runs only when a common dir was recorded, and fails loud.

The cost: `never` stops the automatic prune on the host too, so stale entries persist until
someone removes them one at a time. Don't reach for `git worktree prune` to do it: inside a
container every sibling looks stale, and it drops them all. #299 tracks the missing tooling.

## Why the application is at runtime, not baked

Nothing forces it to build time — the workspace isn't even mounted then — and baking the two
per-host facts is the only thing that would stop the image being shared at all. Three consequences
to keep in mind:

- The timezone lands *after* container start, so a process launched before `postCreate` (the VS
  Code server, notably) keeps UTC timestamps until restarted.
- The `/etc` writes live in the container's writable layer, so any future prebuild mechanism would
  re-bake host facts and undo this. `onCreateCommand` is the wrong home for the same reason — it
  runs during prebuilds.
- The shared-index config is written by in-container `git` against a bind-mounted repo, so on any
  engine where uid mapping doesn't line up, git's dubious-ownership check would abort `postCreate`
  — a failure mode that didn't exist while this ran host-side. Docker Desktop and `devcontainers/ci`
  both map correctly (CI asserts it); rootless-Docker and colima are unsupported.

## Interface

```
devcontainer-plumbing <post-create|post-start>
```

Installed at `/usr/local/bin/devcontainer-plumbing`, with `host-state-bridge.sh` at
`/usr/local/share/devcontainer-plumbing/host-state-bridge.sh`. Consuming repos call the
dispatcher from the top of their `postCreateCommand` and `postStartCommand` hooks, then do their
own work.

The dispatcher — rather than a library each consumer composes itself — is what retires
hand-porting: a *new* shared step ships in the image and reaches every consumer on its next
digest bump with no edit on their side. A library alone would put a hook edit in every repo
for every new step, which is the problem this replaces one level up.

| env var | default | meaning |
| --- | --- | --- |
| `PLUMBING_DIR` | `$PWD/.devcontainer/.git-plumbing` | where the host stub dropped its files |
| `PLUMBING_WORKSPACE` | `$PWD` | the workspace mount root |
| `PLUMBING_REQUIRE_GIT_CHECKOUT` | `0` | `1` to fail when no git common dir was recorded |

The defaults assume the cwd is the workspace folder, which the devcontainer CLI guarantees for
lifecycle commands. This script lives outside the workspace, so it cannot derive them from
`$0` — callers that know their own location should pass them explicitly instead of relying on
cwd.

`PLUMBING_REQUIRE_GIT_CHECKOUT` exists so the one genuine policy difference between the repos
stays *shared code*: .dotfiles treats a non-git workspace as a bootstrap failure, this repo
keeps a graceful else-branch. An env flag, not two divergent copies.

Two ordering facts the callers must honour. The dispatcher runs at the **top** of `post-create.sh`,
because everything below it runs git against the worktree. And it re-runs at `postStart`, which
fires on every container start, while `postCreate` fires only on the first. Re-application happens
on container start, not on every `up`: `devcontainer up` re-runs `initializeCommand` each time, but
against an already-running container it runs no container hook, so host facts that `up` rewrites
reach the container at its next start. Every step is idempotent, so the double application is
free — including the `/etc/environment` `TZ=` line, which is rewritten rather than appended.

The verb selects steps, not just the stamp name: the host facts above are applied at both phases,
the signing bridge below at `postStart` only. `plumbing_apply_all` therefore takes the phase as a
required argument rather than defaulting it — a default would silently run privileged steps for a
caller that never named a phase.

### What the host side still owns

Each consumer keeps its own `initialize.sh`. Its job is to *present* host state in the shape
this library consumes — reads dropped into `.git-plumbing/`, plus symlinks at fixed
workspace-relative names for the host paths only it can discover. It does not constrain where
the host keeps anything. That stub is small and stable, so it stays hand-copied; keeping it
out of the image also means shared code never runs elevated on a developer's host.

## Consuming the image

A consumer's Dockerfile `FROM`s the published image at a pinned digest, through a three-line shape
that also lets CI substitute a locally built base:

```dockerfile
ARG BASE_IMAGE=pinned-base
FROM ghcr.io/syndic/unnatural_designs-devcontainer-base:latest@sha256:<digest> AS pinned-base
FROM ${BASE_IMAGE}
```

with the selector in `devcontainer.json`:

```jsonc
"build": { "args": { "BASE_IMAGE": "${localEnv:DEVCONTAINER_BASE_IMAGE:pinned-base}" } }
```

Every line of that is load-bearing, and the shapes it rules out fail quietly:

- **The override has to travel through `build.args`.** `devcontainers/ci` has no build-arg input,
  so an env var is the only channel, and `${localEnv:}` is the only thing `devcontainer.json` can
  interpolate.
- **The substitution needs a default.** A bare `"${localEnv:…}"` passes `--build-arg BASE_IMAGE=`
  when the variable is unset, and an explicitly empty build arg overrides the Dockerfile's `ARG`
  default — breaking `FROM` for every local `devcontainer up`.
- **The default cannot be a reference.** The CLI splits the substitution on `:` and takes field 2,
  so `"${localEnv:…:ghcr.io/…@sha256:…}"` silently truncates. A digest can never be a substitution
  default; a colon-free stage alias can.
- **The host variable is namespaced, the build arg is not.** Its value reaches `FROM` unvalidated,
  so a developer with a stray `BASE_IMAGE` exported would silently build against it;
  `DEVCONTAINER_BASE_IMAGE` is specific enough not to collide. The build arg keeps the short name
  because it is scoped to the build, not read from the environment.
- **`AS pinned-base` must precede the consuming `FROM`.** That is what makes Renovate read
  `FROM ${BASE_IMAGE}` as an internal stage reference and skip it. Drop the alias and Renovate
  emits a bogus `pinned-base` dependency instead.
- **The reference carries a tag *and* a digest**, for the same reason `oci.pull` does below: the
  digest pins the build, the tag is what Renovate compares against.

This repo is the first consumer, so its `.devcontainer/` is the worked example, and it asserts
every coupling above from the files themselves — worth copying, since each wrong shape fails at
container-build time or not at all.

**Inside this repo the pin is a derived file, not a dependency.** The digest is a pure function of
the source — reproducible layers, and `oci_push` publishes the exact index Bazel built — so the
value a merge will publish is knowable in the PR that changes the image. So the pin is written
from the build, checked for staleness, and re-derived whenever the upstream base moves — and
Renovate is told to leave it alone, since a bump PR would only ever restate what the tree already
determines, one publish later.

That does not transfer to a consumer outside this repo. `Syndic/.dotfiles` doesn't build the image,
so for it the pin is a genuine dependency: pin the digest, let Renovate's `docker` manager bump it,
and gate the bump on its own devcontainer check. The derived treatment is available only to the
repo that assembles the artifact.

CI sets `DEVCONTAINER_BASE_IMAGE=devcontainer-base:ci` — the tag `bazel run :load` produces —
whenever a PR touches the base, so a base change is smoke-tested against a real consumer *before*
it publishes. It does the same whenever GHCR does not serve the pinned digest, which covers a
branch that inherited a pin `publish` has not pushed yet. One consequence for a consumer
that caches its built image: a push to `main` built against `devcontainer-base:ci` seeds the cache
from it, while every later PR builds against `pinned-base`, so the `FROM` reference string differs
and the layer cache misses from that line down. It re-seeds on the next `main` push built against
the pin.

Two freshness facts to keep in mind. `devcontainer up` reuses an existing container, so a base
bump lands on the next rebuild, not the next `up`. And because this repo's pin is derived, on any
branch that edits the base — and on `main`, and every branch based on it, until the publish job
for that merge finishes — the pinned digest names an image the registry does not have yet. Point
the override at the last published one to get a working container meanwhile:

```
DEVCONTAINER_BASE_IMAGE=ghcr.io/syndic/unnatural_designs-devcontainer-base:latest \
  devcontainer up --workspace-folder .
```

That runs the previous plumbing, which is the right trade for getting work done: validating the
candidate is CI's job, and `bazel run :load` needs a Docker daemon the devcontainer doesn't have.

### Signed commits under the devcontainer CLI

The scripted half of this is in the library, applied at `postStart`. What stays per-consumer is
the `devcontainer.json` half — the bind mounts and `SSH_AUTH_SOCK` — which is configuration the
image cannot carry, plus the `initialize.sh` reads that feed it.

The host signs with **SSH** (`gpg.format = ssh`, `commit.gpgsign = true`, no explicit
`user.signingkey` — `gpg.ssh.defaultKeyCommand` shells out to `ssh-add -L`). That makes two things
load-bearing inside the container: a usable ssh-agent socket the in-container `git` can reach, and
the host's `~/.gitconfig`. Pushing the resulting signed commit then needs a third — the host's
`~/.ssh/known_hosts`, or SSH refuses the unknown github.com fingerprint. *Verifying* it locally
needs a fourth — the allowed-signers file named by `gpg.ssh.allowedSignersFile`, or
`git verify-commit` reports a good-but-untrusted signature (`%G?` → `U`). VS Code's Dev Containers
extension supplies the first three automatically — it forwards the host ssh-agent through the VS
Code Server's own SSH tunnel (a per-user socket published by the server process, *not* Docker
Desktop's magic socket — that mount isn't even present in extension-launched containers), and
bridges the host gitconfig + known_hosts between `postCreate` and `postStart`. It does not bridge
the allowed-signers file. The `devcontainer` CLI does none of it. The fix is five additive pieces —
two bind mounts and three scripted steps:

- **SSH agent** — `devcontainer.json` binds Docker Desktop's magic socket
  `/run/host-services/ssh-auth.sock` (Desktop's documented mechanism for exposing the host's
  `ssh-agent` to any container on macOS) and sets `SSH_AUTH_SOCK` via `containerEnv`. The macOS
  launchd path is *not* used: it's unreachable inside the container and rotates across reboots.
  Trade-off: the mount is Docker-Desktop-specific and would dangle under colima / OrbStack /
  podman. A socat-based engine-agnostic relay is the known alternative; not worth the setup until
  a non-DD engine is on the table. Docker Desktop intercepts that path even though it isn't
  physically on the host; on other engines it isn't intercepted *and* doesn't exist, so the bind
  would fail at container start. `initialize.sh` checks `docker info` for "Docker Desktop"; if
  absent it `sudo touch`es a placeholder at the magic path so the bind succeeds (agent forwarding
  won't be functional there, which is fine — CI's smoke job just needs the container to start).
- **SSH agent socket ownership** — Docker Desktop bind-mounts the magic socket root-owned mode
  660. The remoteUser is `vscode` (uid 1000), so it can't connect to a root-owned socket. The
  library `chown`s it to the current user (vscode has passwordless sudo in the
  `devcontainers/base:debian` image). Has to happen on every container start, because the
  bind-mounted socket is re-created root-owned each time. Harmless under VS Code, which uses its
  own tunneled socket and ignores the magic one entirely.
- **`~/.gitconfig`** — `initialize.sh` writes a snapshot to `.git-plumbing/host-gitconfig`.
  The library copies it to `$HOME/.gitconfig` *only if that file is missing or empty*.
  `postStartCommand` runs after the Dev Containers extension's own gitconfig copy, so the
  empty-check naturally lets VS Code win when it's involved. It stays a snapshot rather than
  becoming a bind mount like the two below, because the container *rewrites* it (see the
  allowed-signers repoint): a read-only mount would break the repoint and a read-write one would
  leak container edits back to the host.
- **`~/.ssh/known_hosts`** — bound from `.host-known-hosts`, a symlink `initialize.sh` points at
  the file ssh itself would write. Without it, `git push` from inside the CLI-launched container
  fails with "Host key verification failed" on first contact with github.com — the base image's
  `~/.ssh` is empty and SSH refuses unknown fingerprints by default. Deliberately **writable**:
  Docker resolves the symlink host-side, so accepting a new host inside any container writes
  through to the host's real file and every later container starts with it. Without that, an
  unknown-but-legitimate host would have to be re-accepted in every container forever. The target
  is discovered from `ssh -G` (`UserKnownHostsFile`, first entry — the only one ssh appends to),
  falling back to `~/.ssh/known_hosts`. An empty target is created if absent, which ssh would do
  itself. If the directory holding that file has to be created, it gets mode 700; an existing
  one keeps its mode.
- **`~/.ssh/allowed_signers`** — the trust set `git verify-commit` checks a signature against,
  bound the same way from `.host-allowed-signers` but **read-only**: nothing should ever write the
  trust set. Git reads it only for verification, never for signing, which is why commits signed
  fine before this piece existed while `git log --show-signature` printed "Unable to open allowed
  keys file…" / "No principal matched". The symlink follows `gpg.ssh.allowedSignersFile` wherever
  it points, so that setting stays authoritative; when it's unset or unreadable the link falls back
  to an empty file under `.git-plumbing/`, which keeps the bind from dangling without creating
  anything in the user's `~/.ssh`. Contents are public keys and principal emails — no secret
  material.

**Why symlinks rather than `${localEnv:HOME}` paths.** Same reason as `.host-git-common`: `mounts`
are resolved at config-parse time and can only interpolate `${localEnv:}` /
`${localWorkspaceFolder}`, so naming the host's real path would hardcode a layout no shared
artifact has any business dictating. Presenting a fixed *shape* — a symlink at a known
workspace-relative name, whose target the host stub chooses — keeps the host free to store these
files anywhere. Known limitation: a single-file bind means whole-file *replacement* on the host
(e.g. `ssh-keygen -R`) is only picked up because Docker Desktop re-resolves the path; a plain Linux
bind mount pins the inode and would show stale content until restart.

One consequence of these being mounts: Docker creates the mount parent root-owned 0755 before any
hook runs, and SSH ignores a `~/.ssh` it considers unsafe, so the library `install -d`s the
directory back to the user at mode 700 — without touching the binds inside it.

The repoint the mounts don't remove: the copied gitconfig still points
`gpg.ssh.allowedSignersFile` at the *host-absolute* path (`/Users/...`), which doesn't exist in the
container, so the library rewrites it (`git config --global`) to the mounted path whenever that
file is non-empty. Keying the rewrite on the *destination* rather than on "did we just copy" makes
it fire under VS Code too — the extension bridges the gitconfig, stale path and all, but not the
file it names — and honours an allowed_signers a user provisioned some other way.

Three notes on how these four steps sit in the library:

- **`postStart` only**, and the gitconfig install is the reason: at `postCreate` the extension has
  not made its copy yet, so the empty-check would always read "install" and this side would win a
  race it is meant to lose. The other three keep it company: the allowed-signers repoint has to
  follow the install, since it rewrites the file the install wrote, and the `~/.ssh` repair and the
  socket chown are needed on every start anyway.
- **The magic socket path is a constant, not a `PLUMBING_*` input.** It is Docker Desktop's, not a
  per-consumer choice: the same literal appears in every consumer's `devcontainer.json` mount and
  `SSH_AUTH_SOCK`, so an env input would only let the library disagree with the mount that puts
  the socket there. The functions take it as an argument so the tests can point elsewhere.
- **Double application is safe**, which matters while a consumer's hook still carries its own copy
  of these steps: it finds the gitconfig already installed, the socket already owned, and the
  directory already at mode 700. That is what lets the image ship ahead of the consumer edit
  rather than in lockstep with it.

## Conventions

- **RUN-free, structurally.** With nothing executed at build time, producing both
  `linux/amd64` and `linux/arm64` needs no QEMU — which matters because developer hosts are
  Apple Silicon and CI runners are amd64. This used to be a convention a comment asked people
  to honour; since the image is assembled by `rules_oci`, which cannot execute a build step at
  all, it is now a property of the toolchain. Reaching for a `RUN` means leaving Bazel.
- **No baked features.** The devcontainer CLI applies each consumer's `features` block on top
  of this image and does not dedupe against it, so baking them would either waste build time
  or pull the feature pins and `devcontainer-lock.json` out of the repos that consume them.
- **The plumbing stays shell, and is tested from Python.** It can't be Python: the Debian base
  ships no interpreter, and adding one costs the RUN-free property above. So the decision logic is
  factored into side-effect-free `plumbing_*` / `initialize_*` functions and the tests source the
  scripts to exercise them under `bazel test //...` — `test_plumbing.py` here for the library,
  `.devcontainer/test_initialize.py` for this repo's host stub, each next to the code it covers.
  `shellcheck` covers the rest, wired as a CI job in `unnatural_designs` and surfaced inline in
  the editor there.
- **`host-state-bridge.sh` sets no shell options.** It is sourced into callers that own their
  own; the dispatcher sets `-euo pipefail`.
- **Failure policy is per step.** The git-common bridge fails loud — the consumer's postCreate
  runs git immediately after — and so does the signing bridge, since the alternative is
  discovering it at `git commit`. Timezone and the other conveniences warn and continue, so a
  cosmetic problem never aborts container creation.
- **Decisions are pure functions.** Effects live at the call site. That is what lets
  `test_plumbing.py` source `host-state-bridge.sh` and exercise the logic without privileged
  writes. When adding logic here, put the decision in a pure function and leave only the effect
  at the call site.

## Build and publish

The image is assembled by Bazel, not a Dockerfile, so it rides `bazel build //...` like
everything else — one command, exercised locally and in CI. That also means no Docker daemon is
needed to build it, which is what makes it work inside this repo's own devcontainer (which has
neither a docker client nor a mounted socket).

| command | needs |
| --- | --- |
| `bazel build //meta/devcontainer_base:image` | nothing — runs in the devcontainer |
| `bazel test //meta/devcontainer_base/...` | nothing — layer layout and modes are asserted from the tars |
| `bazel run //meta/devcontainer_base:load` | a Docker daemon; loads `devcontainer-base:ci` |
| `bazel run //meta/devcontainer_base:push` | credentials; pushes the index, no daemon |

The image is a ware in the repository's
[ware registry](../scripts/releases/ware_registry.py). [`VERSION`](VERSION) is its version file,
and reads a snapshot version, `X.Y.Z+snapshot`, on `main`. The file is not an input to the image,
so editing it does not move the digest.

Because `pkg_tar` pins timestamps, rebuilds are byte-identical and the image digest is stable —
so the same source produces the same digest on any machine. A `docker build` never did: it bakes
fresh timestamps into the image config, which is why an equivalent rebuild still looked different.

CI rebuilds this whenever the [devcontainer workflow](https://github.com/Syndic/unnatural_designs/blob/main/.github/workflows/devcontainer.yml)
detects that one of the image's inputs changed, and runs the dispatcher inside it on **both**
architectures: native `ubuntu-latest` and `ubuntu-24.04-arm` runners, so no QEMU is involved. Both
are smoke-tested because `oci_load` can only materialise one image per Docker tag; on an amd64
runner alone, the arm64 manifest would ship having only ever been assembled, and arm64 is what
developer hosts actually run. The same classification runs this repo's own devcontainer build
against the candidate image, which is the consumer-side half of the gate.

Publishing happens on pushes to `main` only, in a job gated on both smoke jobs, so a base that
failed on either architecture never reaches the registry. `oci_push` publishes the exact index
Bazel built rather than rebuilding it.

The image's *own* base is a dependency, and Renovate bumps it: its `bazel-module` manager reads
`oci.pull` as a `docker` dependency, which is why that base is declared with both a tag and a
digest — a digest alone would be pinned forever with nothing to compare against. (Not to be
confused with the consumer pin above, which is derived here.)

- **The bump has to trigger a rebuild and a republish**, or it moves the pin and reaches no
  image at all.
- **It is deliberately not folded into the `all non-major dependencies` group.** Grouped, a base
  bump would be blocked whenever anything else in that group was red — exactly when you want the
  base moving on its own.

The GHCR repository is declared once, on the `oci_push` target in `BUILD.bazel`; it is a
property of the artifact rather than of the runner, so it does not appear in the workflow.

The GHCR package must be **public** for Mend-hosted Renovate to read its digests; a private
package makes Renovate silently stop producing updates. That is safe here because the image
contains no host-specific content — two shell scripts and a Debian base.
