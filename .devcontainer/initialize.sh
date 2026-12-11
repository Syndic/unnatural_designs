#!/usr/bin/env bash
set -euo pipefail

# devcontainer.json `initializeCommand` — runs ON THE HOST on every `devcontainer
# up`, before the container exists. Its job is to *present* host state in the fixed
# shape the container consumes: reads land in .git-plumbing/, and the host paths only
# it can discover are exposed as symlinks at fixed, workspace-relative names that
# devcontainer.json can bind. Nothing here constrains where the host keeps its files.
#
# Everything it writes is gitignored and regenerated every `up`, so the values can
# never go stale and concurrent worktrees don't collide. Full rationale lives in
# "What the plumbing solves" in meta/devcontainer-base/README.md.
#
# The `initialize_*` functions take everything they act on as arguments, so test_initialize.py
# can source this file and exercise them on values and paths of its own, never the host's.

# /etc/localtime's symlink target -> IANA zone name, or empty if it isn't a zoneinfo link.
initialize_zone_from_link() {
  case "$1" in
    *zoneinfo/*) printf '%s' "${1##*zoneinfo/}" ;;
    *) printf '' ;;
  esac
}

# Reject absolute paths and traversal: the shared plumbing builds /usr/share/zoneinfo/$tz
# from this and feeds it to a privileged `ln`, so a hostile or broken /etc/localtime target
# must not point that elsewhere. Empty is a safe answer — the apply step then no-ops.
initialize_sanitize_tz() {
  case "$1" in
    /* | *..*) printf '' ;;
    *) printf '%s' "$1" ;;
  esac
}

# First path out of an `ssh -G` list value, or empty unless it is absolute. ssh appends
# newly-accepted hosts to the FIRST UserKnownHostsFile, so that's the one the container should
# write through to. Values arrive space-separated, which means a path containing a space isn't
# representable — ssh has the same limitation here.
#
# The absoluteness check is load-bearing: OpenSSH expands `~` and `%d` before printing, but an
# older or patched ssh that returned them literally would have the caller `mkdir -p` a literal
# `~` directory in the workspace and then dangle the symlink, which surfaces as a Docker mount
# error pointing nowhere near the cause. Empty instead lets the caller fall back. Unlike the
# container-side path check this doesn't reject `..`: it runs unprivileged as the user against
# their own filesystem, so a traversing-but-absolute path is no worse than any other, and
# rejecting it would silently ignore a legitimate config.
initialize_first_abs_path() {
  local first=""
  read -r first _ <<<"${1:-}" || true
  case "$first" in
    /*) printf '%s' "$first" ;;
    *) printf '' ;;
  esac
}

# Whether `docker info` output ($1) comes from Docker Desktop. A here-string, not a pipe: under
# pipefail `grep -q` exiting at the first match can SIGPIPE the writer and fail a true match.
initialize_is_docker_desktop() {
  grep -q "Docker Desktop" <<<"$1"
}

# Make known_hosts file $1 exist, so the bind has a real target. Creating it empty is what ssh
# itself does on first use. If the directory holding the file is created here, it gets 0700, the
# mode ssh gives a `~/.ssh` it creates; any parents created on the way get the umask's mode. An
# existing directory keeps its mode, as ssh leaves it: it may be $HOME, or shared or synced, and
# its mode is the user's.
initialize_ensure_known_hosts() {
  # -m reaches only the last directory, and only if -p creates it: an existing one keeps its mode
  # (`install -d -m 700` would chmod it). That is what SC2174 warns about, and what this wants.
  # shellcheck disable=SC2174
  mkdir -p -m 700 "$(dirname "$1")"
  : >>"$1"
}

# Sourcing (the tests) stops here; only direct execution runs the imperative body below.
[ "${BASH_SOURCE[0]}" = "${0}" ] || return 0

here="$(cd "$(dirname "$0")" && pwd)"        # the .devcontainer dir (host abs)
workspace="$(cd "$here/.." && pwd)"          # repo/worktree root (host abs)
link="$here/.host-git-common"
khlink="$here/.host-known-hosts"
signerslink="$here/.host-allowed-signers"
pathfile="$here/.git-plumbing/host-git-common-path"
tzfile="$here/.git-plumbing/host-timezone"
gitconfigfile="$here/.git-plumbing/host-gitconfig"
signersfallback="$here/.git-plumbing/empty-allowed-signers"

# The .git-plumbing dir is tracked (via its README), so it normally exists
# already; mkdir -p covers stray cases like a manual deletion without
# changing behavior.
mkdir -p "$(dirname "$pathfile")"

cd "$workspace"

if common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"; then
  # ln -sfn: replace any existing symlink in place (don't nest a new link inside
  # an old one) so re-runs after the main repo moves point at the new location.
  ln -sfn "$common" "$link"
  printf '%s\n' "$common" >"$pathfile"
else
  # Not a git checkout (shouldn't happen for this repo, but stay safe): make the
  # mount source a real-but-empty dir so Docker doesn't auto-create a stray path,
  # and leave the path file empty so the symlink step no-ops. git then
  # falls back to normal discovery (which no-ops), and post-create.sh's guarded
  # `pre-commit install` skips.
  rm -rf "$link"
  mkdir -p "$link"
  : >"$pathfile"
fi

# Host timezone — discover the IANA zone name (e.g. "America/Los_Angeles") and
# persist it so the shared plumbing can apply it in-container. Without this, the
# container defaults to Etc/UTC and timestamps drift hours off the host.
#
# Two host shapes:
#   - /etc/localtime is a symlink into the zoneinfo db (macOS, most modern
#     Linux). Strip everything up to and including `zoneinfo/` to get the zone.
#   - /etc/timezone exists as a plain text file (Debian/Ubuntu, some others).
# An empty result is fine — the apply step guards on `[ -s ]` and falls back to the
# container's default zone.
tz=""
if target="$(readlink /etc/localtime 2>/dev/null)"; then
  tz="$(initialize_zone_from_link "$target")"
fi
if [ -z "$tz" ] && [ -r /etc/timezone ]; then
  tz="$(tr -d '[:space:]' </etc/timezone)"
fi
printf '%s\n' "$(initialize_sanitize_tz "$tz")" >"$tzfile"

# Snapshot host ~/.gitconfig for the shared plumbing to install at postStart when
# the Dev Containers extension hasn't already done so. Empty file if absent.
if [ -r "$HOME/.gitconfig" ]; then
  cp "$HOME/.gitconfig" "$gitconfigfile"
else
  : >"$gitconfigfile"
fi

# known_hosts: link to the file ssh itself would write, so a host accepted inside a container
# lands on the HOST and every later container starts with it. Discover it rather than assume
# ~/.ssh/known_hosts — this repo presents a shape for the container, it doesn't dictate the
# host's layout. `github.com` because that's the host this repo actually talks to, and a
# Match block could give a different answer per host.
khfile="$(initialize_first_abs_path \
  "$(ssh -G github.com 2>/dev/null | sed -n 's/^userknownhostsfile //p')")"
[ -n "$khfile" ] || khfile="$HOME/.ssh/known_hosts"
initialize_ensure_known_hosts "$khfile"
ln -sfn "$khfile" "$khlink"

# allowed_signers: link to whatever `gpg.ssh.allowedSignersFile` names, so the setting stays
# authoritative. When it's unset or unreadable, fall back to an empty file we own — that keeps
# the bind from dangling without creating anything in the user's ~/.ssh.
signers="$(git config --type=path --get gpg.ssh.allowedSignersFile 2>/dev/null || true)"
if [ -n "$signers" ] && [ -r "$signers" ]; then
  ln -sfn "$signers" "$signerslink"
else
  : >>"$signersfallback"
  ln -sfn "$signersfallback" "$signerslink"
fi

# Pre-create the magic ssh-agent socket placeholder on hosts where Docker
# Desktop isn't intercepting it (CI runners, plain Docker on Linux). Docker
# Desktop auto-forwards the host ssh-agent at /run/host-services/ssh-auth.sock
# even though that path isn't physically present on the host; elsewhere the
# bind declared in devcontainer.json fails before the container starts.
# Placeholder makes the bind succeed; SSH forwarding won't be functional
# there but the container can start (CI smoke jobs don't sign commits).
docker_info="$(docker info 2>/dev/null || true)"
if ! initialize_is_docker_desktop "$docker_info"; then
  if [ ! -e /run/host-services/ssh-auth.sock ]; then
    sudo mkdir -p /run/host-services
    sudo touch /run/host-services/ssh-auth.sock
  fi
fi
