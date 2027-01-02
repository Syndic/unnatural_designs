# Context Map

This repo is multi-context. A context is a Bazel package tree under one of the top-level
directories in the [README](README.md), not a directory under `src/`. See
[`docs/agents/domain.md`](docs/agents/domain.md) for how the engineering skills consume this file.

Each context owns its own `CONTEXT.md` (its glossary) and its own `docs/adr/` (decisions scoped to
it). Repo-wide decisions live in `docs/adr/`. ADR *numbers* are unique across all of those
directories rather than per directory — see [`docs/agents/domain.md`](docs/agents/domain.md).

Repo-wide vocabulary lives in the root [`CONTEXT.md`](CONTEXT.md). Which glossary a term belongs
in is decided by its subject, not by where it's implemented: a term about the repository itself —
its checks, its CI, its checked-in files — belongs at the root even when one context's code is
what enforces it, and a term about a context's domain belongs in that context's glossary. A word
defined at the root is defined in no context's glossary. Two contexts may each define the same word
in their own sense, since each context's vocabulary is its own.

## Contexts

- **Infrastructure** — `infra/` ([`CONTEXT.md`](infra/CONTEXT.md))

  The homelab's two Kubernetes clusters — a dev cluster and a prod cluster — on diskless Raspberry
  Pi CM5 nodes that boot from, and store their data on, the NAS.

  **Built:** nothing yet; `infra/BUILD.bazel` is still a placeholder. The context is registered
  ahead of its code because its vocabulary was settled while charting the cluster build, and the
  tickets that build it use those terms from the start.

- **Network infrastructure maintenance** — `tools/network_infrastructure_maintenance/`
  _(`CONTEXT.md` not yet written)_

  A home network modelled in [NetBox](https://netboxlabs.com/products/netbox/) and controlled by
  [UniFi Network](https://unifi.ui.com/). This is the only context with a domain in the modelling
  sense — devices, cables, IP addressing, VRFs, PoE budgets, DHCP reservations.

  **Built:** `cmd/netbox_audit`, which validates the NetBox model for internal consistency. It is
  the context's only binary.

  **Planned, not built:** drift detection between NetBox's intended state and the live UniFi
  controller, and a NetBox → UniFi sync. The tool's README describes both with their command names
  still elided, so neither has a name yet, let alone code.

  The vocabulary above describes the modelled network, not the set of tools that exist against it.
  Treat a request for anything under "planned" as unimplemented: a redundancy check that matched a
  request against this domain language would otherwise close a real one as already-done.

- **Repo meta** — `meta/` ([`CONTEXT.md`](meta/CONTEXT.md))

  The monorepo's own automation: `meta/scripts/`, one package per subject — `common/` (shared
  helpers), `path_classification/` (changed-path classification), `tree_checks/` (repo-health
  checks), `enforcement/` (what `main` requires, and the guards holding the repo to it),
  `scan_completeness/` (scan and coverage reports), `derived_files/` (Go module lists, base-image
  pin sync), `renovate/` (manual-job triggering, and guards on `renovate.json`) and `releases/`
  (the ware registry and the checks holding the tree to it) — and
  `meta/devcontainer_base/` (the shared devcontainer base image, whose README is the canonical home
  for the container plumbing this repo and `Syndic/.dotfiles` both consume).

## Relationships

- **Repo meta → every other context**: build-time and CI-time only. `meta/` operates on the
  repository itself — its files, its lockfiles, its container — and shares no domain
  language with what the code inside those contexts is about. A change in one is not expected to
  move the vocabulary of the other.
- **Infrastructure → Network infrastructure maintenance**: every node is a device on the modelled
  network, so its addressing, switch port and PoE draw are that context's to record. The cluster
  consumes the network; it does not define it.

## Not yet contexts

`//apps/`, `//libs/`, and `//services/` are scaffolding: each carries a `BUILD.bazel`
holding nothing but a one-line comment. Add a `CONTEXT.md` under one when it gains code, and
register it above in the same change.

**Sunset projector control** — `libs/sunset_projector/`, `tools/sunset_projector/`,
`apps/sunset_projector/` — holds documentation only: the device's Bluetooth protocol
([`PROTOCOL.md`](libs/sunset_projector/PROTOCOL.md)) and a README per package, with the research
behind the protocol in [`docs/sunset_projector/`](docs/sunset_projector/README.md). It becomes a
context with its first code.

## Not a context

`//platforms/` does hold code — the three `platform()` definitions `.bazelrc` selects with
`--config=linux_x86_64`, `--config=linux_arm64`, and `--config=darwin_arm64` — but it is build
configuration rather than a domain. Three constraint tuples carry no vocabulary to model and no
decisions to record, so it gets no `CONTEXT.md` and is not expected to grow one.

`//workbench/` holds code too — development aids such as disassemblers and device probes, kept for
later investigations ([its README](workbench/README.md)). Each tool serves whichever context is
being developed, and none models a domain of its own, so it gets no `CONTEXT.md` either.

`//docs/` holds documentation that belongs to the repo as a whole or to no single package. Its terms
are the root glossary's or those of the context a document is about, and its `docs/adr/` is the
repo-wide set, so it gets no `CONTEXT.md` of its own.
