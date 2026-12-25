#!/usr/bin/env bash
set -euo pipefail

# Lifecycle note: postCreateCommand runs BEFORE the Dev Containers extension copies the host
# ~/.gitconfig into the container. The copy happens between postCreate and postStart, so any
# logic that reads git config — user.email, user.signingkey, gpg.* settings, etc. — will see
# an empty config here and must live in a postStartCommand script instead.

# Must come first: everything below runs git against the worktree, whose .git file only
# resolves once the host-absolute common-dir symlink exists.
#
# The command ships in the base image this Dockerfile FROMs. The env vars are passed
# explicitly because it lives outside the workspace and so can't derive them from its own
# location — see meta/devcontainer-base/README.md.
_dc_here="$(cd "$(dirname "$0")" && pwd)"
PLUMBING_WORKSPACE="$(cd "$_dc_here/.." && pwd)" \
  PLUMBING_DIR="$_dc_here/.git-plumbing" \
  /usr/local/bin/devcontainer-plumbing post-create

# Make the volume mounts writable by the non-root user: Docker attaches a volume root-owned
# unless the image has a directory at the target for it to seed ownership from, and it has one
# at none of these, so each arrives root-owned on a fresh volume. Every volume target in
# devcontainer.json needs an entry here — one without comes up unwritable — which
# test_devcontainer_config.py asserts. If chown fails loudly here (it needs sudo), recover with
# `docker volume rm ud-cache ud-go-pkg-cache`; the output base's volume goes with its container.
#
# Guarded rather than unconditional: warm, the named volumes hold tens of GB, and recursing them
# on every rebuild spends minutes re-asserting ownership that is already correct. The guard reads
# the mount root only, so what it heals is a volume that arrives wholly root-owned — a fresh one,
# or one outliving a remoteUser change. It does NOT heal a root-owned entry left *inside* an
# otherwise-correct tree (a tool run under sudo in here, or an interrupted chown -R, which
# visits pre-order and so fixes the root first); recover from that by hand with
# `sudo chown -R "$(id -u):$(id -g)" <path>`.
for volume_target in "$HOME/.cache" /go/pkg /bazel-output-base; do
  if [ "$(stat -c '%u:%g' "$volume_target")" != "$(id -u):$(id -g)" ]; then
    sudo chown -R "$(id -u):$(id -g)" "$volume_target"
  fi
done

# Install golangci-lint. Version is pinned and tracked by Renovate (see renovate.json).
# renovate: datasource=github-releases depName=golangci/golangci-lint
GOLANGCI_LINT_VERSION=v2.16.0
go install "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@${GOLANGCI_LINT_VERSION}"

# Install gopls (Go language server) for hover, jump-to-definition, refactor.
# renovate: datasource=go depName=golang.org/x/tools/gopls
GOPLS_VERSION=v0.25.0
go install "golang.org/x/tools/gopls@${GOPLS_VERSION}"

# Install delve (Go debugger) — wires up the VS Code "Run & Debug" pane.
# renovate: datasource=go depName=github.com/go-delve/delve
DLV_VERSION=v1.28.0
go install "github.com/go-delve/delve/cmd/dlv@${DLV_VERSION}"

# Install gotests — generates table-driven test scaffolds from a function.
# renovate: datasource=go depName=github.com/cweill/gotests
GOTESTS_VERSION=v1.10.0
go install "github.com/cweill/gotests/gotests@${GOTESTS_VERSION}"

# Install gomodifytags — add/remove/edit struct field tags from the editor.
# renovate: datasource=go depName=github.com/fatih/gomodifytags
GOMODIFYTAGS_VERSION=v1.17.0
go install "github.com/fatih/gomodifytags@${GOMODIFYTAGS_VERSION}"

# Install impl — generates method stubs to satisfy an interface for a receiver.
# renovate: datasource=go depName=github.com/josharian/impl
IMPL_VERSION=v1.5.0
go install "github.com/josharian/impl@${IMPL_VERSION}"

# Install gremlins — Go mutation testing.
# renovate: datasource=go depName=github.com/go-gremlins/gremlins
GREMLINS_VERSION=v0.10.0
go install "github.com/go-gremlins/gremlins/cmd/gremlins@${GREMLINS_VERSION}"

# Wire up the pre-commit hooks. pre-commit itself is installed at image build
# time via `uv tool install` (Dockerfile), so it's on PATH here — no pip,
# no $HOME/.local/bin dance.
#
# pre-commit refuses to `install` when core.hooksPath is set. Clear it when
# redundant (equals git's default); leave + warn otherwise (might be a custom
# hooks dir the user wants). Scope the unset to --worktree if available so
# global config is never touched.
hooks_path="$(git config --get core.hooksPath || true)"
if [ -n "$hooks_path" ]; then
  default_hooks_path="$(git rev-parse --path-format=absolute --git-common-dir)/hooks"

  # `-ef` (same-inode) not string-equality: the worktree-fix symlink layer
  # (initialize.sh + devcontainer-plumbing) makes the two paths name the same dir via a
  # symlink, so they compare unequal as text but resolve to the same inode.
  if [ "$hooks_path" -ef "$default_hooks_path" ]; then
    if [ "$(git config --get extensions.worktreeConfig || true)" = "true" ]; then
      git config --worktree --unset core.hooksPath
    else
      git config --unset core.hooksPath
    fi
    echo "post-create: unset redundant core.hooksPath (equalled git's default $default_hooks_path)" >&2
  else
    echo "post-create: core.hooksPath is set to a non-default path ($hooks_path) - leaving it alone" >&2
    echo "post-create: 'pre-commit install' may fail; clear it manually if that's not intended" >&2
  fi
fi

pre-commit install

# Materialize the uv workspace's .venv so the ty editor extension (and any
# CLI `ty check` run) can resolve third-party imports. Without it, ty has no
# search path beyond first-party + stdlib and every non-stdlib import is
# flagged. Idempotent; subsequent rebuilds are no-ops if the lockfile is
# unchanged.
uv sync

# Warm Bazel: fetches the registered Go SDK, rules_go, gazelle, etc.
bazel version

# Verify buildifier is available. Version is pinned and tracked by Renovate (in Dockerfile).
buildifier --version
