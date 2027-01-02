# Unnatural Designs

Joshua Yanchar's personal projects monorepo.

## Repository Organization

| Directory      | Purpose                                                                        |
| -------------- | ------------------------------------------------------------------------------ |
| `//apps/`      | End-user-facing applications with persistent UIs (desktop, mobile)             |
| `//docs/`      | Documentation not tightly coupled to a specific project                        |
| `//infra/`     | Infrastructure-as-code: Terraform, Helm, Pulumi, etc.                          |
| `//libs/`      | Shared libraries consumed by other packages in this repo                       |
| `//meta/`      | Monorepo-level configuration, automation, and tooling (CI/CD, etc.)            |
| `//services/`  | Long-running processes: background daemons and server-side applications        |
| `//tools/`     | Developer and operator-facing CLI tools: short-lived, task-focused executables |
| `//workbench/` | Development aids kept for later work; nothing released depends on them         |

## Dev Environment

The repo ships a
[VS Code Dev Container](https://code.visualstudio.com/docs/devcontainers/containers) at
[`.devcontainer/`](.devcontainer/) so every contributor gets the same toolchain without installing
anything on the host.

**Prerequisites**: [Docker Desktop](https://www.docker.com/products/docker-desktop/) or
[OrbStack](https://orbstack.dev) running on the host, and the VS Code
[Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers).

**To open**: clone the repo, open the folder in VS Code, and run _Dev Containers: Reopen in
Container_ from the Command Palette. First build takes a few minutes; subsequent opens are fast.

**What's inside**: [bazelisk](https://github.com/bazelbuild/bazelisk) (driven by `.bazelversion`),
[`buildifier`](https://github.com/bazelbuild/buildtools/tree/main/buildifier), Go, Python,
[`uv`](https://docs.astral.sh/uv/) (Python package manager),
[`ruff`](https://docs.astral.sh/ruff/) (Python format + lint),
[`ty`](https://docs.astral.sh/ty/) (Python type checker, alpha),
[pre-commit](https://pre-commit.com), [`golangci-lint`](https://golangci-lint.run),
[`shellcheck`](https://www.shellcheck.net) (shell lint),
[`actionlint`](https://github.com/rhysd/actionlint) (workflow lint),
[`yq`](https://github.com/mikefarah/yq) and `jq` (YAML/JSON on the command line),
[`check-jsonschema`](https://check-jsonschema.readthedocs.io) (validate configs against
SchemaStore), and mutation testers [`gremlins`](https://gremlins.dev) (Go) and
[`cosmic-ray`](https://cosmic-ray.readthedocs.io) (Python). [`gh`](https://cli.github.com) is
deliberately not inside: it runs on the host, for the reasons under "Run all tooling in the
devcontainer" in [`.claude/CLAUDE.md`](.claude/CLAUDE.md). All Python tools (`ruff`, `ty`,
`pre-commit`, `cosmic-ray`, `check-jsonschema`) are installed via `uv tool install` at image
build time, so the devcontainer has a single Python package manager (uv) and no
`pip install --user` in post-create. Named volumes preserve the two cache roots across container
rebuilds: `ud-cache` (`~/.cache` — Bazel, bazelisk, `go build`, uv, pre-commit) and
`ud-go-pkg-cache` (`$GOPATH/pkg` — the Go module and checksum-db caches, i.e. `/go/pkg`).

**Base image**: all of that is layered on top of
[`meta/devcontainer_base/`](meta/devcontainer_base/README.md)'s published image, which this repo
builds and shares with [Syndic/.dotfiles](https://github.com/Syndic/.dotfiles). It carries the
container-side git/host plumbing (worktree resolution, host timezone, shared-index config). The
Dockerfile pins it by digest, and that pin is a *derived file*: the digest is reproducible from
source, so a pre-commit hook writes it with
[`sync_base_image_pin.py`](meta/scripts/derived_files/sync_base_image_pin.py) and `bazel test //...`
fails when it drifts — see [Automation](#automation).

**Image references**: every other image the Dockerfile pulls (today, uv's `COPY --from=`) is pinned
as `<image>:<tag>@sha256:<index digest>`. The digest is what gets pulled, so an upstream tag moved
onto different content changes nothing here. The tag gives Renovate a version to compare: its
docker manager updates tag and digest together on a bump, and raises a moved tag as a `digest`
update in its own PR (see "Dependency updates" under [Automation](#automation)). Pin the multi-arch
index digest, not one platform's, because the image builds for amd64 and arm64.
[`test_devcontainer_config.py`](.devcontainer/test_devcontainer_config.py) fails any `FROM`,
`COPY --from=` or `RUN --mount=…,from=` image that lacks either half, after resolving ARG defaults.
Whether the two halves agree only a built image can show, so the devcontainer smoke test fails when
`uv --version` is not the version uv's tag names.

**Feature pinning**: the `ghcr.io/devcontainers/features/*` references in
[`devcontainer.json`](.devcontainer/devcontainer.json) are pinned to **full semver**
(`features/go:X.Y.Z`), not the floating major tags (`:1`) the devcontainer templates emit, and
carry no digests. Both are load-bearing and both have non-obvious reasons — see
[`.claude/CLAUDE.md`](.claude/CLAUDE.md), "plumbing and feature pins". The short version: exact
tags are what make the features Renovate-visible, and that bump is what triggers the
[`devcontainer-lock.json`](.devcontainer/devcontainer-lock.json) regeneration under
[Automation](#automation), which CI then verifies.

**Release binaries**: bazelisk, buildifier, shellcheck, actionlint and yq are downloaded from their
projects' GitHub releases, and the Dockerfile checks each download against a sha512 pinned in the
repo before installing it. There is one `ARG <TOOL>_SHA512_<ARCH>` per architecture, directly under
the tool's `<TOOL>_VERSION`, and a mismatch fails the image build. The digest is pinned here rather
than read from a checksums file in the same release because that file only catches corruption:
anyone who can replace an asset can replace its checksums too, and buildtools and shellcheck publish
none. A pin makes a changed asset under an unchanged tag fail the build. It is still
trust-on-first-use: a new version's pin is only as good as the release was when Renovate read it.
Each pin carries a `# renovate: datasource=github-release-attachments depName=<repo>
digestVersion=<version>` marker. On a version bump Renovate finds the asset that matches the old
digest, hashes the new release's equivalent, and commits both in the same PR. The digest is sha512
rather than sha256 because Renovate first looks for the old digest in any release asset under 5 KiB,
as the first field of a line. It misreads bazelisk's filename-less `.sha256` files there and would
pin the checksum file's own hash. No release here has a small sha512 file in that form (yq lists
sha512 as one column of a 110 KB file), so Renovate always hashes the asset itself.
[`test_devcontainer_config.py`](.devcontainer/test_devcontainer_config.py) holds the shape,
including that `renovate.json` still reads every pin and that the Dockerfile fetches nothing else.
To add a tool, copy an existing block.

**Known limitations**: the Docker and Kubernetes VS Code extensions install but aren't wired to a
daemon or `kubectl` inside the container
([#242](https://github.com/Syndic/unnatural_designs/issues/242)); BuildBuddy credentials still need
host-side setup ([#238](https://github.com/Syndic/unnatural_designs/issues/238)). Deferred work
lives on the issue tracker: the
[`blocked` label](https://github.com/Syndic/unnatural_designs/labels/blocked) collects the items
waiting on a condition.

**Commit signing**: VS Code's Dev Containers extension copies your host `~/.gitconfig` into the
container verbatim and does not rewrite filesystem paths inside it. If your host `user.signingkey`
points at a `.pub` file under `/Users/...` or `/home/...`, that path won't resolve inside the
container and `git commit` will fail to sign. The agent itself is forwarded automatically, and
`allowed_signers` is copied and its path rewritten — only `user.signingkey` is left untouched.
[vscode-remote-release #7796](https://github.com/microsoft/vscode-remote-release/issues/7796) tracks
this gap.

Two host-side configurations work cleanly inside the container, in order of preference:

1. **Dynamic key resolution via `gpg.ssh.defaultKeyCommand` (recommended).** Git asks the forwarded
   ssh-agent for the signing key at sign time, so the same gitconfig works on the host and in any
   devcontainer, and survives key rotation without edits. The one-liner below prefers a key whose
   comment matches your `user.email` and falls back to the first key in the agent. The script must
   be inlined in the gitconfig (rather than referenced as a file) because no single host path is
   guaranteed to exist inside every devcontainer that copies your gitconfig.

   ```bash
   git config --global --unset user.signingkey
   git config --global gpg.ssh.defaultKeyCommand "$(cat <<'CMD'
   sh -c 'KEYS=$(ssh-add -L 2>/dev/null); [ -z "$KEYS" ] && exit 1; EMAIL=$(git config user.email); SEL=$(echo "$KEYS" | awk -v e="$EMAIL" "\$NF==e{print;exit}"); [ -z "$SEL" ] && SEL=$(echo "$KEYS" | head -n1); [ -z "$SEL" ] && exit 1; printf "key:: %s\n" "$SEL"'
   CMD
   )"
   ```

2. **Inline the public key literal in `user.signingkey`.** Replace the `.pub` path with the literal
   key bytes. The copied gitconfig is then valid in the container without any indirection. Simpler
   than option 1, but you must update this value if you rotate your signing key.

   ```bash
   git config --global user.signingkey "$(ssh-add -L | head -n1)"
   ```

## Build System

This repo uses [Bazel](https://bazel.build) with [Bzlmod](https://bazel.build/extern/bzlmod) for
dependency management. The Bazel version is pinned in `.bazelversion` and managed via
[Bazelisk](https://github.com/bazelbuild/bazelisk).

Go build files are generated and maintained by
[Gazelle](https://github.com/bazelbuild/bazel-gazelle). After modifying Go source files, run:

```
bazel run //:gazelle
```

After adding new external Go dependencies, run:

```
go get github.com/example/pkg
bazel mod tidy
bazel run //:gazelle
```

### Remote Cache and Execution

Builds use [Buildbuddy](https://buildbuddy.io) for both remote caching and remote execution (on
Linux x86_64 and arm64). CI is configured automatically.

For local use, add your API key to `.bazelrc.user` (gitignored):

```
common --remote_header=x-buildbuddy-api-key=YOUR_KEY
```

The remote cache is enabled by default on every Bazel invocation. Additional configs:

| Config               | Use when                                                                            |
| -------------------- | ----------------------------------------------------------------------------------- |
| _(default)_          | Normal local/IDE/pre-commit usage - remote cache reads and writes, local execution. |
| `--config=remote_bb` | Offload builds to BuildBuddy's remote executors (linux_x86_64 and linux_arm64).     |
| `--config=ci`        | Used by GitHub Actions: remote executors (via `:remote_bb`) + BES reporting.        |
| `--config=local`     | Disable all remote features (offline, or debugging cache issues).                   |

Remote-executor configs are suffixed with the backend they target (`_bb` = BuildBuddy). Additional
backends in the future would follow the same naming pattern. `darwin_arm64` has no remote executor;
its platform config marks every action `no-remote-exec`, so actions always execute locally while
still reading and writing the remote cache.

Target platform shortcuts are also available: `--config=linux_x86_64`, `--config=linux_arm64`,
`--config=darwin_arm64`. See [`//platforms`](platforms/BUILD.bazel) for the platform definitions.

### Pure-Go policy

The build is **pure-Go by policy**.
[`meta/scripts/tree_checks/check_no_cgo.py`](meta/scripts/tree_checks/check_no_cgo.py) runs as the
`no-cgo-check` CI job and rejects both direct `import "C"` and any transitive dependency that
compiles native code. The rationale is hermeticity and build simplicity: no LLVM toolchain, no
sysroots, no Apple SDK handling, and Linux outputs are statically linked (no glibc dependency) so
they drop into `FROM scratch` containers directly.

CI builds and tests every PR against each supported platform (`linux_x86_64`, `linux_arm64`,
`darwin_arm64`) — each row of the matrix runs on a host of the matching arch (`ubuntu-latest`,
`ubuntu-24.04-arm`, `macos-latest`) so the build host always equals the target. Linux rows
register their matching BuildBuddy executor as an exec candidate via `--config=<platform>`;
darwin executes on the runner because BB has no macOS executors. No emulation layer (qemu,
Rosetta) anywhere in the build. A change that breaks any platform fails CI before it can land, with
one temporary exception: if GitHub never assigns the `darwin_arm64` job a runner, a change can land
without having been tested on darwin (see [What makes a check
binding](#what-makes-a-check-binding)).

Local builds default to the host platform. To build for a different target, use the
platform-shortcut config:

```
bazel build //tools/... --config=linux_arm64
```

Building locally for a non-host target works today because the toolchain is pure-Go, but this is not
a guaranteed property of the repo - it is a side effect of the current policy and may not survive
future toolchain changes.

## CI

Three GitHub Actions workflows run on every push to `main` and on every pull request, whatever
branch it targets, so a PR stacked on another PR is checked too; two more run on pull requests
only. What makes any of their jobs binding is the ruleset, not the `needs:` edges
between them — see [What makes a check binding](#what-makes-a-check-binding) below.

**CI** - code-change-driven checks:

| Job                                    | What it checks                                                              |
| -------------------------------------- | --------------------------------------------------------------------------- |
| Gazelle BUILD file check               | BUILD files match source                                                    |
| MODULE.bazel.lock freshness            | `bazel mod tidy` leaves MODULE.bazel and its lock unchanged                 |
| Module completeness check              | Go module matrix/config and Python workspace/lock invariants                |
| go.work consistency/completeness check | every Go module in the repo is registered in `go.work`                      |
| ADR number uniqueness check            | ADR numbers are unique repo-wide and filenames are `NNNN-kebab-slug.md`     |
| Python version consistency check       | every Python language-level declaration agrees with `//:.python-version`    |
| Secrets check                          | `secrets/` contains no committed files other than `secrets.md`              |
| Ware registry check                    | every ware has an importable name, a version that parses and a pattern set  |
| Version file check                     | every ware's version file holds the version its branch calls for            |
| File classification check              | every tracked file is some ware's or the repository's, never both           |
| No-cgo policy check                    | rejects `import "C"` and transitive deps that compile C/C++/cgo/SWIG        |
| Unregistered publishing target check   | every `oci_push` in the build is a registered ware's publishing target      |
| Source coverage check                  | each ware's source file pattern set covers its publishing target's inputs   |
| `golangci-lint (<module>)`             | Go lint - one job per Go module                                             |
| `golangci-lint (all modules)`          | Fan-in over the per-module jobs - the name to require in the ruleset        |
| ruff                                   | `ruff format --check` and `ruff check` over all Python                      |
| shellcheck                             | lints every tracked `*.sh`                                                  |
| actionlint                             | lints every workflow; shellcheck over each `run:` in workflows and actions  |
| Shell allowlist check                  | no shell its allowlist doesn't name, and no entry whose shell is gone       |
| ty                                     | `uvx ty@<pin> check` (Astral's static type checker, alpha) over all Python  |
| `Build and test (<platform>)`          | `bazel test //...` - one job per supported platform                         |
| `Build and test (all targets)`         | Fan-in over the per-platform jobs - the name to require in the ruleset      |
| Coverage                               | `bazel coverage //...`; fails if a language with tests reported no coverage |
| Coverage upload                        | uploads the merged lcov to Codecov - advisory                               |

**Security** - also runs on a weekly schedule (Mondays at 02:00 UTC):

| Job                                                            | Purpose                                                                         |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| Semgrep                                                        | SAST - scans for injection flaws, insecure API usage, and hardcoded secrets     |
| `CodeQL Analysis (<language>)`                                 | SAST - one job per language: actions, Go, Python                                |
| `CodeQL Analysis (all languages)`                              | Fan-in over the per-language jobs - the name to require in the ruleset          |
| `govulncheck (<module>)`                                       | Dependency CVE scanning - reachable call paths against the Go vuln DB           |
| `govulncheck (all modules)`                                    | Fan-in over the per-module jobs - the name to require in the ruleset            |
| pip-audit                                                      | Dependency CVE scanning for Python - manifest-based scan over the uv resolution |
| Trivy                                                          | Supply chain and filesystem scanning - secrets, CVEs across all ecosystems      |
| `Repository constraint enforcement manifest consistency check` | Holds the enforcement manifest to the rules GitHub enforces on `main`           |

**PR title** - runs on pull requests only, and again whenever a PR is edited:

| Job                         | What it checks                                                           |
| --------------------------- | ------------------------------------------------------------------------ |
| Conventional PR title check | the title is `type(scope)!: description`; see [Releases](#releases)      |

**Devcontainer** - builds the devcontainer image and smoke-tests the toolchain it ships (`bazel
--version`, `go version`, `python3 --version`). The job is gated on a path diff against the PR base:
it runs the build when the PR touched anything that can change what the devcontainer builds, and
reports success otherwise so the status check always reports. That covers its own definition, the
shared base image beneath it, the Bazel manifests that assemble that image, and the module defining
the set itself; membership asks whether a path *can* reach the built image rather than whether a
given commit did, so it errs wide by design, and the `CHANGED` set in
[`path_classification_pattern_sets.py`](meta/scripts/path_classification/path_classification_pattern_sets.py)
is the list - composed by union over `BASE`, itself over `BAZEL`, with the members that cost
something argued beside them. `BASE` holds the base image's whole source file pattern set, and the
module defining the gate besides; see [Releases](#releases). The path diff is its own job and a
required check in its own right,
and the two jobs that hang off it fail when *it* fails: an unevaluated gate skips its consumers
exactly the way a gate that ran and said no does, and GitHub counts a skipped required check as
passed. Both guards are wanted - one blocks the merge, the other keeps a green check from claiming
to have verified something it never looked at. The same workflow builds the shared base image on its
own narrower path gate - one job per architecture, behind the `Base image (all platforms)` fan-in,
where a skipped row passes because most PRs legitimately do not touch the image.

**Self-test - commit-file-via-app** (`Action self-test`) - exercises the
[`commit-file-via-app`](.github/actions/commit-file-via-app/README.md) composite action end-to-end
against a scratch branch, because repos outside this one reference it at `@main` and get no other
review gate. Gated on the same kind of in-job path diff as Devcontainer, and for the same reason:
a workflow filtered at its trigger never reports, and a required check that never reports blocks
every PR, and `Action self-test` is required in the ruleset. Fork PRs cannot read the app
credentials, so they cannot run the exercise - and therefore cannot propose a change to the
action: one that touches it fails the check, while one that touches nothing there passes normally.

### What makes a check binding

A check blocks a merge because the `main` ruleset names it in its required-status-check list.
Nothing else does: the `needs:` edges above decide what *runs*, never what must *pass*. In `ci.yml`
they hold every content check until every metadata check has passed, so no real work starts on a
tree whose declarations are already known to be broken - the two classes and the rule are in
[`.claude/CLAUDE.md`](.claude/CLAUDE.md), under "Enforcement lives in the ruleset, not in `needs`".
A check
unhooked from `needs` to parallelise it keeps gating; a check absent from the ruleset gates nothing
however many jobs wait on it.

[`meta/scripts/enforcement/ci_enforcement_manifest.py`](meta/scripts/enforcement/ci_enforcement_manifest.py)
is that list written down where something can read it, and
`//meta/scripts/enforcement:test_ci_enforcement_manifest` fails a job classified as neither required
nor deliberately not. The manifest is a demand, and `Repository constraint enforcement manifest
consistency check` in `security.yml` is what holds the repository to it: it reads what GitHub
enforces on `main` and fails when the two disagree either way. Changing the demand goes through
review like any other change - see [ADR
0003](meta/docs/adr/0003-the-enforcement-manifest-is-a-demand-not-a-mirror.md).

Every job in the three tables above is required except `Coverage upload`, which is advisory
deliberately: Codecov is a service outside the tree, so its outage, or a fork PR without the token,
must not block a merge. `Coverage` itself blocks, because it only fails when coverage could not run
or measured nothing for a language that has tests. Whether coverage is *high enough* is Codecov's
own `project`/`patch` statuses, which no ruleset names. Required too, from the two paragraphs before
this section: `Build devcontainer and smoke test`, `Base image (all platforms)`, `Action self-test`,
and the path-diff job the first two hang off, `Detect devcontainer changes` - both of those carry it
in `needs:`, so leaving it unrequired would put two merge gates downstream of an unguarded job.

`Base image pin published` is advisory as well. It goes red while GHCR does not serve the base
image the tree pins, so a failed publish shows on every PR. It does not block because the
registry's state is not the PR's to fix, and blocking on it would also block a fix that has to
merge before it can republish. What blocks instead is evidence: while the pin is unpublished, `Base
image (all platforms)` and `Build devcontainer and smoke test` build and test the base from the
tree. To republish, run the `Devcontainer` workflow on `main` from the Actions tab. The check asks
GHCR itself rather than reusing the probe's answer, so once a publish lands, re-running just the
check turns it green.

Three jobs gate nothing for a different reason: they are automated tasks rather than checks, acting
on the repo's behalf instead of verifying it. That is not what makes them non-blocking - an
automated task can be required - it is that each one is gated to a situation no ordinary PR is in.
`Publish the shared base image` pushes the image to GHCR where `Syndic/.dotfiles` expects it,
`Re-derive lock files` settles the derived files a Renovate PR leaves behind and commits them back,
and `Request a Renovate run` ticks the Dependency Dashboard box after an automerge. That is also
why `renovate-derived-files.yml` may keep a trigger-level `paths:` where a required check's
workflow may not.

A matrix job is required through its fan-in - `Build and test (all targets)`,
`golangci-lint (all modules)`, `govulncheck (all modules)`, `CodeQL Analysis (all languages)`,
`Base image (all platforms)` - because its own check name carries the row that produced it and so
moves with the matrix. Each fan-in depends on every row and runs `if: always()`, so requiring the
one stable name requires them all, and adding a row needs no ruleset edit. A fan-in fails on any
result but `success`, except where `FAN_IN_EXEMPTIONS` in the manifest records an exemption and its
reason. One of those is temporary: while GitHub is short of macOS arm64 runners, `Build and test
(all targets)` passes with a warning when the `darwin_arm64` job was never assigned one.
[#455](https://github.com/Syndic/unnatural_designs/issues/455) tracks removing it.

The list itself is repo settings, invisible from this tree. The manifest catches the half that is
visible - a new job in neither list, and a rename that leaves an entry naming a check no job
reports - but it cannot see the ruleset move underneath it. So renaming a job, or adding one
outside an existing matrix, still needs a settings edit that only the manifest's own staleness will
hint at.

## Releases

Each thing this repository publishes is a *ware*, released on its own semver line. The model is
[ADR-0004](docs/adr/0004-releases-are-cut-by-our-own-tooling.md) and the vocabulary is
[`CONTEXT.md`](CONTEXT.md)'s, under "Releases".
[`meta/scripts/releases/`](meta/scripts/releases/README.md) holds the registration the release
process reads, and the checks that keep it true.

- **The ware registry**,
  [`ware_registry.py`](meta/scripts/releases/ware_registry.py), lists every ware: its directory,
  which is its name; its version file; its source file pattern set, by name; and the Bazel target
  that publishes it. The shared devcontainer base image is the only entry.
- **A ware's version** is in `pyproject.toml` for a Python ware and in a `VERSION` file otherwise.
  On `main` it is a snapshot version, `X.Y.Z+snapshot`, naming the highest release `main` has
  taken, or `0.0.0` before the first.
- **Every tracked file is a ware's or the repository's.** A ware's source file pattern set matches
  what it is built from: the common file pattern set, which every ware has, and the ware's own
  patterns. The repository file pattern set matches the files that belong to no ware. A ware's
  own patterns are defined in its directory, and
  [`meta/scripts/path_classification/`](meta/scripts/path_classification/README.md) has the other
  two and how they fit together.
  A new top-level directory or root file fails `File classification check` until it is added to
  one of them.
- **A PR's title is conventional**: `type(scope)!: description`, with the scope and `!` optional
  and the type one of `TYPES` in
  [`conventional_titles.py`](meta/scripts/releases/conventional_titles.py), which a refused title's
  error also lists. PRs land by squash, so the title is the commit `main` records, and a ware's
  next release may not bump by less than the titles since its last one call for: `!` is a breaking
  change, `feat` a feature, anything else an other change. `renovate.json` sets
  `semanticCommits` so Renovate's titles pass.

## Automation

**Pre-commit hooks** (via [pre-commit](https://pre-commit.com)) run a narrow set of checks before
each commit. To install:

```
pre-commit install
```

Hooks that fix the problem they detect (`bazel-mod-tidy`, `uv-lock-fresh`, `base-image-pin`,
`ruff-check`, `ruff-format`, `gazelle`) or prevent unsafe content from entering the repo
(`check-secrets-dir`) run here. Verification-only checks live in the editor instead (see **Editor
integration** below) so they can surface findings without blocking a commit when you want to switch
contexts. `//meta/scripts/tree_checks:test_precommit_config` keeps this list and the table below
honest against [`.pre-commit-config.yaml`](.pre-commit-config.yaml).

| Hook                | Triggers on                                  |
| ------------------- | -------------------------------------------- |
| `bazel-mod-tidy`    | `go.mod`, `go.work`, `go.sum`                |
| `uv-lock-fresh`     | `pyproject.toml`, `uv.lock`                  |
| `base-image-pin`    | every commit; acts on the base-image inputs in [`path_classification_pattern_sets.py`](meta/scripts/path_classification/path_classification_pattern_sets.py) |
| `ruff-check`        | `*.py` files                                 |
| `ruff-format`       | `*.py` files                                 |
| `gazelle`           | `*.go` files                                 |
| `check-secrets-dir` | files under `secrets/`                       |

**Editor integration** (via `.vscode/`) - runs the checks listed below on save, so findings surface
inline rather than at commit time or in CI. Works in VS Code and VS Code-derived editors (e.g.
Google Antigravity). These extensions are installed automatically in the devcontainer, via
`customizations.vscode.extensions` in [`devcontainer.json`](.devcontainer/devcontainer.json);
[`.vscode/extensions.json`](.vscode/extensions.json) recommends the subset meant for host-window
editing. The rest are container-side: most because their tooling lives there, and `ruff` and
`shellcheck` — which ship bundled binaries and would run on a host — by choice, so the versions
match CI:

- [`golang.go`](https://marketplace.visualstudio.com/items?itemName=golang.go) - runs
  `golangci-lint` on save at package scope, surfacing inline findings that match what CI enforces.
- [`charliermarsh.ruff`](https://marketplace.visualstudio.com/items?itemName=charliermarsh.ruff) -
  surfaces `ruff check` diagnostics inline and applies `ruff format` on save, matching what the CI
  `ruff` job and the pre-commit hooks enforce.
- [`astral-sh.ty`](https://marketplace.visualstudio.com/items?itemName=astral-sh.ty) - surfaces
  `ty check` diagnostics inline, matching what the CI `ty` job enforces. Config lives in
  `[tool.ty]` in `//:pyproject.toml`.
- [`gruntfuggly.triggertaskonsave`](https://marketplace.visualstudio.com/items?itemName=Gruntfuggly.triggertaskonsave) -
  triggers the repo-health scripts on save (wired via `triggerTaskOnSave.tasks` in
  `.vscode/settings.json`).
- [`ryanluker.vscode-coverage-gutters`](https://marketplace.visualstudio.com/items?itemName=ryanluker.vscode-coverage-gutters) -
  paints gutter marks in Go files from a local `bazel coverage //...` run.
- [`timonwong.shellcheck`](https://marketplace.visualstudio.com/items?itemName=timonwong.shellcheck) -
  surfaces `shellcheck` diagnostics inline on save, matching what the CI `shellcheck` job enforces.
  Config lives in [`.shellcheckrc`](.shellcheckrc), shared with that job, and the extension is
  pointed at the container's own `shellcheck` by `devcontainer.json`. Its version is pinned once, as
  `SHELLCHECK_VERSION` in the Dockerfile, which the CI `shellcheck` and `actionlint` jobs read
  via [`install-pinned-release-binary`](.github/actions/install-pinned-release-binary/action.yml)
  (actionlint's own pin is read the same way) — so the editor and the gates run the same binary.
  Container-side only: shell is edited in the devcontainer, so a host window gets no shell lint.

| On-save check        | Triggers on                                |
| -------------------- | ------------------------------------------ |
| `golangci-lint`      | `*.go` files                               |
| `ruff` (diagnostics + format) | `*.py` files                      |
| `ty` (type diagnostics)       | `*.py` files                      |
| `check-modules`      | `go.mod`, `pyproject.toml`, `uv.lock`, workflow `.yml`, `.golangci.yml` |
| `check-go-work`      | `go.mod`, `go.work`                        |
| `shellcheck`         | `*.sh` files                               |

**Viewing coverage locally**: run `bazel coverage //...` from the repo root, then open the Command
Palette and pick _Coverage Gutters: Display Coverage_ (or _Watch_ for live updates). The merged lcov
lives at `bazel-out/_coverage/_coverage_report.dat`; the extension is pre-configured in
[`.vscode/settings.json`](.vscode/settings.json) to find it there. CI uploads the same file to
Codecov, so local gutters and the Codecov dashboard reflect the same data.

**Dependency updates** are managed automatically by [Renovate](https://docs.renovatebot.com). Minor
and patch bumps, across every manager, land in a single recurring `all non-major dependencies` PR —
with two exceptions, the Go and Python **minor** bumps, which get their own `Go language version`
and `Python language version` PRs (see below). Every other update type gets its own PR, so it is
reviewed on its own terms: `major` (breaking), `replacement` (a package renamed out from under us —
`config:recommended` pulls in `replacements:all`), `rollback`, and `digest`.

`digest` is the one worth calling out. Renovate raises it when a SHA-pinned reference's version
tag resolves to a *different* commit — same version string, different content, i.e. the author
force-moved the tag. That is the single event this repo's SHA pinning exists to catch, so it is
deliberately kept out of the batch where it would be one line of a fifteen-dependency diff.

Every GitHub Action is SHA-pinned, via the `helpers:pinGitHubActionDigestsToSemver` preset in
`extends`. It pins each `uses:` reference to a commit SHA annotated with the full-semver tag that
SHA resolves to (e.g. `actions/checkout@<sha> # v7.0.1`). The *full* version in the comment is what
makes routine upgrades land as `minor`/`patch` and batch: Renovate advances the SHA and rewrites the
version. A bare-major comment like `# v7` would instead track the floating `v7` tag, so every `v7.x`
release would move the SHA under a fixed version string — a `digest` update on its own PR. The
preset's `extractVersion`/`versioning` rules keep the comment on a full-semver tag *through*
updates, but they cannot expand the comment a pin starts from: `pinDigest` copies whatever version
string the `uses:` referenced, so a source tag written as bare `@v7` pins to `# v7` and stays there
(it will not self-heal — under the preset's versioning `v7` and `v7.0.0` compare equal, so Renovate
sees no update to offer). **Always reference a full three-component tag when adding or bumping a
`uses:` entry** (`actions/checkout@v7.0.0`, not `@v7`), so the resulting pin carries a full-semver
comment. Semgrep is the one action that could not join this scheme: `semgrep/semgrep-action` was deprecated
and frozen at `v0.58.0`, so the SAST job runs the SHA-pinned `semgrep/semgrep` container image
directly instead.

Versions that live in a plain string rather than a manifest Renovate understands are picked up by the
`customManagers` regexes in [`renovate.json`](renovate.json). They come in two flavours, and the
difference matters when adding one:

- **Marker-driven** — a Dockerfile `ARG`, a shell assignment in `post-create.sh`, a
  `with:`/`env:` value in a workflow or composite action. Each expects a
  `# renovate: datasource=<ds> depName=<name>` comment on the line **immediately above** the value,
  and the value must be quoted in the YAML case (`key: "1.2.3"`). The key name is not constrained,
  so both `version:` and `TY_VERSION:` are tracked.
  A Dockerfile digest pin is the one variant: its marker adds `digestVersion=<version>` and the
  `ARG` holds a sha512 (see "Release binaries" under [Dev Environment](#dev-environment)).
- **Structural** — three patterns, which carry `datasourceTemplate`/`depNameTemplate` in the config
  and match the pin site directly: `go_sdk.download(… version = "…")` in `MODULE.bazel`, any
  `python_version = "…"` in `MODULE.bazel`, and the `go` directive in `go.work`. There is no marker
  comment to grep for, so these are easy to forget when auditing coverage. The `go` pattern also
  selects every `go.mod` but reads nothing there: its `^` matches only at the start of the file,
  where a `go.mod` has its `module` line. Nothing is lost by that, since a module's `go` directive
  declares a minimum rather than a pin.

Either flavour fails **silently** when the regex stops matching: the pin never moves and Renovate
says nothing. Both have happened here. The workflow clause used to be `[A-Za-z_-]*[Vv]ersion:`, which
no SCREAMING_SNAKE key could satisfy, so the CI `ty` pin sat at an alpha while the devcontainer's
advanced. The `MODULE.bazel` patterns used to require the version to be the *first* argument, which
no real call site satisfied — and the `go_sdk` one matched an explanatory comment instead, yielding a
phantom dependency that looked like coverage. Both are now written to tolerate argument order.

When adding or editing a pattern, confirm it claims the sites you expect **and nothing else** before
relying on it.

The same dependency pinned in several files is one dependency to Renovate: one branch, one PR,
every site edited together — but only while the sites agree. Divergent current values are two
separate updates and drift apart independently, so **keep duplicate pins of a tool byte-identical**
(`ruff` and `ty` are each pinned in both the devcontainer Dockerfile and the CI workflow).

### The Python language level

[`.python-version`](.python-version) is the canonical pin. Two files derive from it by being
*read*, and two more carry a copy because they cannot read it:

| Site | Relationship | Consumers |
| --- | --- | --- |
| `.python-version` | canonical | `setup-python` (every workflow), `uv` |
| `pyproject.toml` `requires-python` | copy, as `==<minor>.*` | `ruff`, `ty` — both infer their target from it |
| `MODULE.bazel` `python_version` ×2 | copy | `rules_python` |
| `.devcontainer/Dockerfile` `ARG` | copy | the image build, which never `COPY`s the workspace |

`ruff` and `ty` are pinned **nowhere else**: neither `[tool.ruff] target-version` nor
`[tool.ty.environment] python-version` is set, because each tool falls back to `requires-python`.
Re-adding either reintroduces a site that Renovate cannot maintain — `target-version` takes a
`py314`-shaped value no datasource emits and no Handlebars template can render.

Three traps make this worth a guard rather than a convention:

- **A floor is never bumped, and admits the next minor meanwhile.** Renovate's `replace` strategy
  "[replaces] the range with a newer one if the new version falls outside it, and updates nothing
  otherwise" — 3.15 falls *inside* `>=3.14`, so that form would never move. It also lets any 3.15
  interpreter satisfy the project. `==3.14.*` fixes both: 3.15 falls outside it, and pep440's
  range handler preserves the wildcard (`// keep the .* suffix`) to write `==3.15.*`.
- **`==3.14` without the wildcard is not the same thing.** It matches **only** 3.14.0, so it would
  reject both the devcontainer's interpreter and Bazel's. `uv sync` fails outright on it.
- **Full semver is a scheduled break.** `rules_python` ships exactly one patch per minor in
  `TOOL_VERSIONS` (2.3.2 maps `3.14` → `3.14.4`) while the version datasources offer newer ones,
  so a three-segment pin plus Renovate would propose a patch Bazel cannot resolve. The pin stays
  `<major>.<minor>`, and the three resolvers land on different patches of the same minor by
  design — `uv` on the newest available, `rules_python` and `setup-python` on their own tables'.

Also note `setup-python` accepts `python-version-file: pyproject.toml` but resolves the value as a
semver range and takes the newest match. Workflows read `.python-version`, never `pyproject.toml`;
the guard enforces it independently of which range form the root happens to carry.

#### A published member must not copy the root's shape

`==<minor>.*` is right *here* because the root is `package = false` and has no consumers. On a
published library it would be actively harmful: `Requires-Python` ships in the wheel metadata, and
a resolver facing an unsatisfiable cap does not error — it **silently installs an older release**
that does match. The user gets stale code and no warning.

The two concerns are separable, and uv already keeps them apart. A member declares its real
support range while the workspace still develops and locks on the pin:

```
root   requires-python = "==3.14.*"   ->  uv.lock resolves at ==3.14.*   (dev + CI)
member requires-python = ">=3.12"     ->  wheel carries Requires-Python: >=3.12   (consumers)
```

Both coexist in one `uv lock` — verified, not assumed. The member's published metadata is its own.

The catch is that the lock proves nothing about the floor: dependencies are resolved for 3.14
only, so a `>=3.12` claim is unverified until something actually exercises 3.12. A support range
you never test is a guess — give such a member a test matrix over the range, or narrow the claim.

Every copy above fails **silently** when it drifts, since a stale level is still a valid one.
[`meta/scripts/tree_checks/check_python_version.py`](meta/scripts/tree_checks/check_python_version.py)
is what turns that into a red check; it discovers workflows by glob, so a new one is covered without
an edit.

Three grouping exceptions in [`renovate.json`](renovate.json)'s `packageRules` keep *major* bumps
atomic. Each is scoped with `matchUpdateTypes: ["major"]` so it cannot overlap the minor/patch
catch-all, and the order those three appear in does not matter.

- **Language toolchain SDKs** — the Go and Python version pins, tracked across `MODULE.bazel`,
  `go.work`, [`.python-version`](.python-version), the devcontainer Dockerfile's `PYTHON_VERSION`
  arg, and the Go toolchain `version` *option* on the `go` feature in `devcontainer.json`. Note the
  option is a different dependency from the feature reference that carries it:
  `matchDepNames: ["go", "python"]` matches the toolchain option, not
  `ghcr.io/devcontainers/features/go`, so a feature-package major lands ungrouped on its own PR.
  Two Python sites are reached by *stock* managers rather than custom regexes, and both are named
  in the rule's `matchManagers` for that reason: **`pyenv`** reads `.python-version`, and
  **`pep621`** reads `pyproject.toml`'s `requires-python`. Omitting either splits a Python major
  into two PRs — and because `check_python_version.py` compares those sites against each other, it
  then fails *both*: the group PR on the site left behind, the solo PR on the sites that moved
  without it. Neither merges without a hand edit.
- **`ruff`** — pinned in both the devcontainer Dockerfile and the CI workflow. (`pyproject.toml`
  holds ruff's *config*, not its version.)
- **Bazel toolchains and rulesets** — `bazel_dep` majors. Rulesets that must advance in lockstep
  (`rules_go` with `bazel-gazelle`, say) resolve against one another, so splitting their majors
  into separate PRs yields a `MODULE.bazel.lock` that cannot be regenerated until both land.

Two more, `Go language version` and `Python language version`, **do** overlap the catch-all, and are
the deliberate exception to keeping groups from overlapping it. Renovate merges every matching rule
in order and the last writer wins, so each has to sit *after* the catch-all or its minors fall back
into the batch. The overlap is unavoidable rather than sloppy: a toolchain's
*patch* bumps stay batched while its *minor* bumps leave it, and no single rule expresses
"minor-or-patch except a toolchain's minor". Why each is worth the overlap is a tool that lags a new
minor:

- **Go** - CodeQL's Go extractor is built against a Go release and lags a new one by roughly a
  week, during which extraction fails and the CodeQL job is red — see
  [`.claude/CLAUDE.md`](.claude/CLAUDE.md), "CodeQL runs as advanced setup".
- **Python** - rules_python's coverage tool keys its coverage.py wheels by minor (`cp314`), and
  has taken from two days (3.13) to seven months (3.14) to add a new one. Until it does, `bazel
  coverage` fails or measures no Python, and `Coverage` is red.

Isolating the minor means that wait blocks one PR rather than every dependency update. Because the
ordering is load-bearing and its failure is silent — a reordered file just quietly re-batches the
minors —
[`//meta/scripts/renovate:test_renovate_grouping`](meta/scripts/renovate/test_renovate_grouping.py)
holds it, selecting every grouping rule that can match a minor or patch update rather than a list of
names.

The last group, `devcontainer base image`, overlaps nothing: it matches only `digest` updates of the
upstream Debian image that `MODULE.bazel` pulls with `oci.pull`, and the catch-all matches no digest
updates. That base is pinned to a rolling tag, so a moved tag is its routine update rather than the
warning sign it is for an action. Why it stays out of the batch is in
[`meta/devcontainer_base/README.md`](meta/devcontainer_base/README.md), under "Build and publish".

Three rules set no `groupName` at all. `matchManagers: ["devcontainer"]` with `pinDigests: false`
turns off digest pinning for devcontainer features (the reason is in
[`.claude/CLAUDE.md`](.claude/CLAUDE.md), under "plumbing and feature pins"). `ruff` carries
`minimumReleaseAge: "1 hour"`, because the version Renovate reads and the binary CI installs come
from two channels that publish minutes apart: Renovate tracks PyPI, while `astral-sh/ruff-action`
resolves the binary through Astral's `versions` manifest, which trails PyPI by about two and a half
minutes usually and by fifteen on the release that prompted this. A bump adopted inside that window
pins a version the action cannot find, and the `ruff` job fails before it lints anything — as it
did on the 0.16.4 bump, 35 seconds before the manifest caught up. An hour is a wide margin over the
observed lag and still lands the bump the same day. Under the default `internalChecksFilter` of
`strict`, a too-new ruff is left out of the group PR entirely rather than holding the rest of it
back, and joins on the next run once it has aged in. The third sets `enabled: false` on
`ghcr.io/syndic/unnatural_designs-devcontainer-base`, the image the devcontainer Dockerfile `FROM`s,
so Renovate never proposes a bump for that pin. It is a derived file here, not a dependency; see
"Consuming the image" in the same README.

These three can match a dependency that a grouping rule also matches, which is harmless because each
is the only rule that sets its field: Renovate merges matching rules field by field. Keep that true,
or make the order deliberate — as the two language-version groups above do.
[`//meta/scripts/renovate:test_renovate_grouping`](meta/scripts/renovate/test_renovate_grouping.py)
fails when another rule sets one of those fields.

The catch-all matches the stock `group:allNonMajor` preset, but is written out rather than pulled
in via `extends`, because a preset's `packageRules` merge in *ahead* of the repo's own and the
grouping should not depend on that detail.

One workflow settles the derived files a Renovate PR leaves behind. Renovate does not run
`bazel mod deps` (Mend-hosted Renovate's `allowedUnsafeExecutions` allowlist blocks it),
`go mod tidy`, `go work sync` or `devcontainer upgrade`; it does update `uv.lock`, but only for the
package it is bumping:

| Workflow | Trigger paths | Re-runs | Commits |
| --- | --- | --- | --- |
| [`renovate-derived-files.yml`](.github/workflows/renovate-derived-files.yml) | `pyproject.toml`, `uv.lock`, `MODULE.bazel`, `.bazelversion`, `**/go.mod`, `go.work`, `.devcontainer/devcontainer.json` | `uv lock --upgrade`, then `go mod tidy` + `go work sync`, `bazel mod deps --lockfile_mode=update`, the base-image pin, and `devcontainer upgrade` | `uv.lock`, `MODULE.bazel.lock`, `.devcontainer/Dockerfile` (the base-image pin), the touched `go.mod`/`go.sum` + `go.work.sum`, `.devcontainer/devcontainer-lock.json` |

What it re-runs is the composite action
[`.github/actions/regenerate-derived-files/`](.github/actions/regenerate-derived-files/action.yml),
which takes the changed paths, regenerates what they made stale in the checked-out tree, and returns
the files that moved. It commits nothing, so any job that changes a manifest can call it before its
own commit. Upgrading Python's transitive dependencies is opt-in there, and this workflow opts in;
the default is a plain `uv lock`.

The Go step runs before the Bazel step, because `MODULE.bazel.lock` records what the Go module files
resolve to. The Bazel step runs when `MODULE.bazel`, `.bazelversion`, a `go.mod` or `go.work`
changes. A Python change does not run it: Bazel reads `uv.lock` directly and records nothing about
it in its own lock. The base-image pin is re-derived after the Bazel step, when `MODULE.bazel`,
`.bazelversion` or the base image's own source changed; Renovate moves only the first two. Every
refresh lands in a single commit, and a step that fails — a bump uv cannot resolve, a `go mod tidy`
that cannot settle — fails the job with nothing committed. "Renovate auto-commit helper" in
[`.claude/CLAUDE.md`](.claude/CLAUDE.md) has the reasoning.

A devcontainer feature bump gets built twice by design: the helper's commit adds
`devcontainer-lock.json`, which matches the `^\.devcontainer/` filter in
[`devcontainer.yml`](.github/workflows/devcontainer.yml), so that workflow runs again on the settled
state rather than only on Renovate's un-regenerated first push. It also re-runs the lock freshness
check, which is what closes the loop: if the refresh step failed, the drifted lock fails the build
instead of merging quietly.

**Python dependencies move by two paths**, and they overlap on purpose:

- **Direct dependencies are pinned exactly** in the root [`pyproject.toml`](pyproject.toml): `==`
  and a full version. Renovate rewrites a specifier only when a release falls outside it, so under
  a `>=` range it proposes nothing and the dependency moves only when something happens to re-lock.
  Under an exact pin every release becomes a Renovate proposal that carries its changelog and
  bumps `pyproject.toml` and `uv.lock` together — in the batched non-major PR for a minor or
  patch, on its own for a major. A pin uv cannot resolve fails `Module completeness check`, whose
  `uv lock --check` is what keeps it out of `main`.
- **Transitive dependencies are not pinned there.** uv picks them and `uv.lock` records them, so
  they move only when the lock is re-resolved. The helper's `uv lock --upgrade` does that on every
  Renovate PR touching a Python manifest, so a direct bump arrives with the transitive releases
  current at the time. Renovate's lock maintenance — enabled for the `pep621` manager only, on an
  explicit `at any time` schedule in place of its weekly default — does it between those PRs, so a
  transitive fix does not wait for an unrelated direct bump.
  [`//meta/scripts/renovate:test_renovate_lock_maintenance`](meta/scripts/renovate/test_renovate_lock_maintenance.py)
  holds both halves of that setting. It is Python-only because `uv.lock` is the lock a re-resolve
  can move; Bazel's version selection does not pick up a newer release on its own, so maintaining
  `MODULE.bazel.lock` would find nothing.

The cost of the second path is that a transitive bump arrives as a lock diff, with no changelog link
in the PR description.

The workflow delegates the actual commit to the shared composite action
[`.github/actions/commit-file-via-app/`](.github/actions/commit-file-via-app/action.yml), which
calls the GitHub GraphQL `createCommitOnBranch` mutation (signed by GitHub's web-flow key) using
an installation token from a dedicated GitHub App rather than the default `GITHUB_TOKEN` — so
required status checks retrigger on the new head. See
[`.claude/CLAUDE.md`](.claude/CLAUDE.md) "Renovate auto-commit helper" for the app mechanism,
its required permissions, and the recovery procedure if the app is recreated.
The action also has consumers outside this repo; its
[README](.github/actions/commit-file-via-app/README.md) documents the compatibility contract,
the consumer list, and the self-test workflow that exercises it on PRs.

A second workflow closes a gap on the other side of the merge. A PR that Renovate automerges
produces no Renovate job, so nothing tells it that `main` moved: every other open Renovate PR then
sits `BEHIND` the new base — unmergeable, since the `main` ruleset requires up-to-date branches —
until the next scheduled run, a window measured at a 6.7 hour median.

| Workflow | Trigger | Does |
| --- | --- | --- |
| [`renovate-run-after-automerge.yml`](.github/workflows/renovate-run-after-automerge.yml) | a PR closed as merged by `renovate[bot]`, `workflow_dispatch`, or a monthly schedule | ticks the "manual job" checkbox on the Dependency Dashboard, which requests a Renovate run |

No `packageRule` currently sets `automerge`, so the `pull_request` half of that trigger is dormant
and the workflow is reached by `workflow_dispatch` and the monthly probe below. It stays wired
because the gap belongs to automerge itself rather than to any one rule: re-enable automerge
anywhere and it starts closing that gap again with no edit. Re-enabling — which rule deserves it,
and what to watch the first time it fires — is tracked in
[#286](https://github.com/Syndic/unnatural_designs/issues/286).

Because it is dormant, nothing would otherwise notice it breaking: the dashboard's discoverability,
the checkbox's existence, and Mend's willingness to act on an edit from `github-actions[bot]` are
all outside this repo, and none of them changes a file here when it stops being true. A monthly
scheduled run therefore exercises the real path — ticking the box and waiting for Renovate to clear
it, failing if it never does — rather than a dry run that could pass while the live path was broken.
A request already in flight when it wakes is waited out rather than failed, so unlucky timing is not
mistaken for rot. It costs one extra Renovate job a month.

That checkbox is Mend's own, not OSS Renovate's, and on the Community tier it is the only way to
request a run — there is no public trigger API. Renovate unticks it during the run it starts, so the
lever re-arms itself. The body edit lives in
[`meta/scripts/renovate/renovate_manual_job.py`](meta/scripts/renovate/renovate_manual_job.py) under
unit tests (`bazel test //meta/scripts/renovate:test_renovate_manual_job`); the workflow handles
only the API calls. See [`.claude/CLAUDE.md`](.claude/CLAUDE.md) "Renovate run after automerge" for
the evidence and for the `platformAutomerge: false` alternative that was considered and rejected.
