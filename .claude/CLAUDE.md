# Project Instructions

## Run all tooling in the devcontainer

Every build, test, linter, formatter, code generator, language tool, and `git commit` runs via
`devcontainer exec --workspace-folder . <cmd>`. The host is only for editing files, read-side `git`
(`status`/`log`/`diff`/`rev-parse`/`branch`), and `gh`.

Spin the container up on the first task that could run in it, independent of any cost assessment —
**treat spin-up as free.** This is a standing user preference, not a trade-off to weigh: the user
wants the container up. Bring it up once, reuse it for everything after:

```
devcontainer up --workspace-folder .          # once, at first tool need
devcontainer exec --workspace-folder . <cmd>  # every tool invocation after
```

A missing host tool is a signal to use the container, never to provision it on the host: no
`pip`/`brew`/`go install`, no `uvx`/`npx` to dodge the container (host-version drift, and it won't
satisfy the `language: unsupported` pre-commit hooks anyway). Commits especially — hooks resolve
tools from PATH and signing needs the bridged SSH agent; see "Signed commits under the devcontainer
CLI" in [`meta/devcontainer_base/README.md`](../meta/devcontainer_base/README.md).

**`gh` is a host command, and the image deliberately does not carry it.** None of those reasons
reach it: it talks to the GitHub API and never reads, builds or tests the tree, no pre-commit hook
calls it, and it signs nothing, so its version cannot move a build or check result. Running it in
the container would instead mean forwarding a GitHub credential there (`GH_TOKEN` or a
`~/.config/gh` mount), which gives the token a new home and buys no reproducibility. Leaving it out
makes an in-container call fail as "not found" rather than run logged out, and `devcontainer.yml`'s
smoke test fails if `gh` reaches the image's PATH.

**A tool that needs something only the macOS host has runs on the host.** The container is a Linux
VM, so it cannot reach the Bluetooth radio, the camera, macOS's privacy permissions, or Xcode and
Apple's SDKs. Running or building such a tool happens on the host; everything else about it — its
lint, any tests that don't touch the resource, its commit — stays in the container. That is not a
licence to install on the host: host-only tools use what macOS and Xcode already ship.

## Workbench

[`workbench/`](../workbench/README.md) holds development aids kept for later investigations —
disassemblers, firmware converters, Bluetooth probes, a camera light meter. Look there before
writing a one-off tool, and add one there when it is worth keeping; the directory's README is its
contract, and the one rule that matters elsewhere is that nothing released depends on it.

## New logic is Python, not shell

`Shell allowlist check` fails on any shell that
[`shell_allowlist.py`](../meta/scripts/tree_checks/shell_allowlist.py) doesn't name. What it scans,
and what it can't see, is `check_shell_allowlist.py`'s docstring.

- **Acceptable shell is one command**, in a `run:`, a `runCmd` or a `devcontainer.json` lifecycle
  command. A redirect or a `\` continuation is still one command. A second line, `&&`, `|`, `;`,
  `$(…)` or a comment line is not, and neither is one command that hands a script to a shell, like
  `bash -c '…'`. Multi-line `shell: python` is refused too, because inline Python can't be tested.
- **Logic goes in a tested Python module** under `meta/scripts/`, which the step runs as
  `python3 -m …`. Two commands with no logic between them are two steps. Python runs other programs
  from an argv list, never through a shell.
- **A CI job that runs Python installs the version `//:.python-version` pins**, with `setup-python`
  and `python-version-file`. What would have to run on a runner's own Python stays shell. `semgrep`
  is the standing exception: it runs in Semgrep's pinned image and uses the Python there.
- **The allowlist is for shell that has to be shell.** A new entry goes in `PERMANENT` with its
  reason, and is a decision for review. `PENDING` holds what predates the rule and only shrinks:
  porting an entry's shell means deleting the entry, which the check enforces. A step is listed by
  its job and its name, or its `id` if it has no name, so renaming one renames its entry. One with
  neither has to be named before it can be listed.

## Documentation and test hygiene

Documentation and tests are part of every task, not a separate follow-up step.

Before declaring any task complete:

1. **Tests** — new behaviour needs new tests; changed behaviour needs updated tests. If a method
   signature, flag, config field, or observable output changed, the relevant test files change too.

2. **Docs** — after any change to a CLI flag, environment variable, config schema, output format,
   dependency, or CI/workflow structure, grep for markdown files that reference the affected
   component and update them in the same commit.

3. **Tracker items** — if an open issue described something that has now been done, close it with a
   comment pointing at the change. If the condition under a `blocked` issue's
   `## Trigger to revisit` heading has fired, say so on the issue rather than silently acting on it.

## Reminder tags — use only the documented set

Reminder tags (`TODO`, `FIXME`, `HACK`, `NOTE`, `TEND(<task-type>)`) are a closed, greppable
vocabulary defined in `docs/reminder-tags.md`. Don't invent new ones — an ad-hoc tag like
`TRANSIENT:` or `DEFERRED:` is invisible to the per-category grep the system exists for. Pick the
closest documented tag (context/rationale → `NOTE`; correct-now-but-will-change → `TEND`); if none
fits, add the tag to `docs/reminder-tags.md` first, then use it. Watch for accidental tag shapes
too: a leading `Word:` in a comment reads like a tag even when it's just prose — reword it (e.g. to
a parenthetical) so a tag sweep doesn't trip on it.

## commit-file-via-app is a public contract

`.github/actions/commit-file-via-app/` has external consumers referencing it at `@main` — read
[its README](../.github/actions/commit-file-via-app/README.md) before changing its inputs or its
no-op-when-no-diff behavior.

## Which workflow a check belongs in

`ci.yml` and `security.yml` are split on **what makes a check's result change**, not on subject
matter, because that is what decides when a check is worth running:

- **A check that reads only the tree belongs in `ci.yml`.** Same commit, same answer, forever — so
  re-running it tells you nothing you did not already know.
- **A check whose verdict moves with an input we don't pin belongs in `security.yml`**, whose
  Monday cron re-runs it against an unchanged tree. Four fetch a database at run time —
  govulncheck the Go vuln DB, pip-audit PyPI advisories, Semgrep the registry rule packs, Trivy its
  own DB — so an advisory landing turns them red on an untouched commit. `codeql` qualifies by a
  different route: the SHA pin fixes the *action*, not the analysis engine, which GitHub selects
  per run (see "CodeQL runs as advanced setup"). Either way the Monday cron is what surfaces it.

Read the criterion as "does anything reach this check from outside the tree", not as "is there an
advisory database" — the narrower reading misses CodeQL, and a pinned `uses:` is not evidence that
a check is tree-only.

That split is between the two general-purpose workflows. A workflow scoped to one subject, like
`devcontainer.yml`, keeps that subject's checks together whichever kind they are, and the axis only
asks whether its out-of-tree checks deserve a schedule of their own. `Base image pin published` is
one: it reads GHCR, and sits beside the probe whose answer the workflow's required jobs act on. It
needs no schedule, since a publish can only fail on a push to `main` and the next PR or push runs
the check.

`pr-title.yml` is scoped the same way, to one input instead of one subject: `Conventional PR
title check` reads a pull request's title and base branch and nothing in the tree, so it is not a
tree check and has no `push` trigger. It lists `edited` among its `pull_request` types so a
retitle re-runs it, and it is the only workflow that does, so a retitle re-runs nothing else.
`//meta/scripts/releases:test_conventional_titles` holds both.

By that axis `golangci-lint` and `modules-check` belong in `ci.yml`: a completeness gate over
hand-listed matrices is a pure function of the tree, so its one run there is the whole of it. Note
`check_modules.py` globs *every* file in `.github/workflows/`, so that single run validates
`security.yml`'s own `govulncheck` matrix and names it by path.

The temptation the split has to survive is a tree-only gate re-added to `security.yml` so that
workflow's green is self-certifying. It buys nothing: on a PR both workflows run and `ci.yml` blocks
the merge through `build-and-test-all`, and on the schedule the tree being scanned is one that
already passed the gate at merge. What it costs is a job that re-derives a settled answer every
Monday. The accepted consequence is that a stale matrix shows `ci.yml` red while `security.yml`
reports green — the merge is still blocked, but security.yml's green answers a narrower question
than it looks like it does.

## Enforcement lives in the ruleset, not in `needs`

Two questions, deliberately decoupled:

- **What must pass** is the `main` ruleset's required-status-check list — id 14538709, readable
  with `gh api repos/Syndic/unnatural_designs/rulesets/14538709` and writable nowhere in this tree.
- **What runs when** is `needs:`. It expresses ordering only, and is chosen for cost and speed —
  no real work starts on a tree whose metadata is already known to be broken.

A ruleset that relies on checks being reachable through some required job's `needs` makes it easy
to add a check that binds nothing: declaring it is not the same as making it a prereq of a required
check.

- **Name every check that must pass, including one something already `needs`.** The redundancy is
  accepted: a list that omits what is transitively reachable puts enforcement back in the
  dependency graph, where reordering jobs moves it. Nothing here rewards a minimal list.
- **Reordering is therefore free.** Unhooking a fast check from `needs` to parallelise it, or
  adding an edge to save a runner, is a scheduling change and never an enforcement change. That
  freedom is what the split buys.
- **`ci.yml` gates content checks on metadata checks, and on nothing else.** A *metadata* check
  verifies that the tree's declarations — manifests, lock files, workspace registration, layout —
  agree with each other and with whatever generates them, and never parses source. A *content*
  check reads code (source, scripts, the programs in workflow files) or builds and tests it. "Does
  it parse source" is the line, and it splits jobs reading the same file: `modules-check` reads
  workflow YAML for which modules are listed, `actionlint` reads it for whether its shell is
  correct. `gazelle-check` is content — it parses every import, and its answer moves with the
  module metadata the gate checks.

  Every content job waits on `&metadata-gate`, directly or through the job it fans in or consumes,
  and carries no `if:` — any condition, `!cancelled()` included, can run it past a failed metadata
  check. The two fan-ins are the exception: their `always()` is what lets them refuse a skipped
  matrix, so they run anyway and go red. Metadata jobs carry no `needs:`, so one cannot skip and
  hide another's answer, and call Bazel only for `bazel mod`. Content jobs wait on each other only
  for a fan-in's own matrix or `coverage-upload`'s artifact.
  `//meta/scripts/enforcement:test_ci_metadata_gate` holds all of it, and the classification of
  every job.

  The gate means *this tree cannot be released, so do no real work on it*. Content checks are
  peers: a lint failure does not stop the build, every content failure shows in one push, and
  builds start once the ~30s of metadata checks pass. The costs, accepted: builds run on a push
  whose lint failed; and a metadata failure leaves the required content checks `skipped`, which
  reads as a pass while the failing metadata check blocks the merge and the matrix fan-ins go red.
  A cheap-content tier ahead of the builds is deliberately absent — membership by cost drifts,
  which is how `shellcheck` came to sit outside a gate `ruff` was in, and a check that fails often
  in CI wants a pre-commit hook instead. #366 has the measurement.

  The gate is `ci.yml`-local. `needs:` cannot cross workflows, so `security.yml`'s scans and
  `devcontainer.yml`'s build still run on a tree whose metadata is broken.
- **A matrix job is requirable only through a fan-in**, since its own check name carries the row
  that produced it. The fan-in carries `if: always()` for the reason the section below gives: a
  failed matrix would otherwise skip it, and a skipped required check reads as a pass.
  `//meta/scripts/enforcement:test_ci_enforcement_manifest` holds every fan-in on a required path,
  in every workflow that runs on `pull_request`, to that shape, and fails a matrix job added with no
  fan-in at all — the state `golangci-lint` was in, which is what blocked requiring it. It is the
  one home for that shape: a per-workflow test earns a place beside it only for what it cannot see,
  and says so in its docstring.
- **A fan-in refuses every result but `success`, bar what `FAN_IN_EXEMPTIONS` in
  `ci_enforcement_manifest.py` records**, one upstream job and one result at a time. An exemption
  covers every row of the matrix job it names, so a row that needs one of its own gets its own
  matrix job. That is why `build-and-test-darwin` is separate, while its exemption lasts (#455).
- **`meta/scripts/enforcement/ci_enforcement_manifest.py` records the list**, and
  `//meta/scripts/enforcement:test_ci_enforcement_manifest` fails when it finds a job that is in
  neither of its two lists — so a job added here cannot go un-enforced silently. Two axes cross in
  that file and the lists divide on only one: *check vs. automated task* (side effects) is
  vocabulary, while *blocking vs. not* is what the lists are. A matrix job is in neither list,
  because a row-carrying check name is one no ruleset can hold; its status is derived from its
  fan-in.
- **The manifest is a demand, and `Repository constraint enforcement manifest consistency check`
  is what holds the repository to it.** Every other guard here is tree-local and assumes the
  demand; that one asks GitHub, on every PR and on the Monday cron, and fails when the two
  disagree in either direction. It reads the *effective* rules on `main` rather than a ruleset
  named by id, so a second ruleset reaching the branch cannot move the gate unseen.
  `meta/docs/adr/0003-the-enforcement-manifest-is-a-demand-not-a-mirror.md` has that reasoning and
  the two blind spots it accepts (`bypass_actors`, and the tag ruleset). **A change to the demand
  goes through review**, which is what separates a decision from a drift; nothing merges such a
  change without one. Drafting it is unconstrained — #329 is about generating the PR.
- **A blocking job must require only blocking jobs**, which is the one rule covering both
  directions: a required check unhooked from `needs` to parallelise it, and a non-required job
  pulled *into* a required job's `needs` so its failure now takes a merge gate down. Direction is
  easy to invert when reading a workflow — `Coverage upload` sitting *downstream* of a required
  check is fine, and what the rule forbids is `Coverage upload` appearing inside one's `needs:`.

## A required check cannot be filtered at the trigger

GitHub counts a job skipped by an `if:` condition or by a failed `needs:` as **passing**. A
*workflow* skipped by trigger-level filtering (`paths:`, `branches:`, a commit message) is the
opposite: it never reports, so a required check naming it sits `Pending` and blocks the merge
indefinitely. So a check named in the `main` ruleset has to belong to a workflow that runs on every
PR, and the path filter moves inside the job — where skipping the work still lets the job report
success.

Multiple workflows are shaped by this. They classify changed files with
`meta/scripts/path_classification/classify_changed_paths.py` to determine if they should take action
rather than using a filter GitHub applies before the run:

- `devcontainer.yml` — `Build devcontainer and smoke test`, `Base image (all platforms)` and the
  `Detect devcontainer changes` job they hang off, all three named in the ruleset.
- `commit-file-via-app-selftest.yml` — `Action self-test`, which is what the action's external
  `@main` consumers get instead of a review gate.

  A fork PR cannot read the app credentials, so it cannot run that exercise — and the rule is that
  it therefore cannot propose the change either: a fork PR touching the action **fails** the gate
  step rather than skipping it. The tempting shape is a job-level `if:` that skips on forks, but
  forks should not be more free to propose sensitive changes with less validation. A fork PR that
  touches nothing here still passes, so this refuses one change rather than blocking forks.

*Where* the classification sits inside the workflow is a second decision, and the two answer it
differently because they have different numbers of consumers. devcontainer.yml has four jobs
hanging off one `changes` job, so it pays for that job — and the two that *report* a required check
then ask about its result as a question separate from what it classified, since a failed dependency
*skips* them and skipped reads as passed (#316). The other two are covered through a fan-in rather
than each asking. The self-test has one consumer, so the classification is a step inside the job
that reports the check: a classification that fails takes the check down with it, with nothing left
to remember.

`renovate-derived-files.yml` keeps its trigger-level `paths:` deliberately — nothing requires it,
and it gates on `github.actor == 'renovate[bot]'` besides. That is now machine-checked rather than
merely true: `//meta/scripts/enforcement:test_ci_enforcement_manifest` fails a required check whose
workflow filters `pull_request` on `paths:` or on base branch at all (`branches:` or
`branches-ignore:`), or narrows `types:` past `opened`/`synchronize`. Any base-branch filter is
refused, because one naming only `main` leaves a PR stacked on another PR unchecked until it is
retargeted; where a check binds is the ruleset's question, not the trigger's.

**A job's own gate reaches the same place from the other side**, and is the half worth watching: a
required job carrying `if: github.event_name == 'push'` reports `skipped` on every PR, and skipped
counts as a pass, so the check gates nothing while looking green. The trigger failure blocks every
merge and is impossible to miss; this one blocks none and is invisible. The same test therefore
allows a required job only `always()` or `!cancelled()` — the two that always run — and refuses
`continue-on-error`, which buys a green report whatever the job did. A job that genuinely should
not always run belongs in the manifest's not-required list, and work it should sometimes skip
belongs behind a step-level condition. A check whose rule differs by branch needs neither: it
picks the rule itself, as `Version file check` does (`meta/scripts/releases/README.md`).

## Path-classification pattern sets CI gates on live in one module

`meta/scripts/path_classification/path_classification_pattern_sets.py` defines every named pattern
set CI and the pre-commit hooks classify paths against. They are module-level constants composed
by set union, so composition is the language's rather than something this repo implements.
Consumers of the classifier name a set rather than restating a pattern. Two other pre-commit
hooks — `uv-lock-fresh`
and `bazel-mod-tidy` — still carry their own overlapping `files:` regexes, deliberately: neither has
a second consumer to agree with, so neither earns the cost of self-gating, which is a run on every
commit. The rationale for each set lives beside it — this section carries only what is invisible
from there:

- **`BASE` is both the publish gate and what re-derives the pin.** `devcontainer.yml` gates
  publishing a new base image on it. The pin is re-derived on it by whichever caller matches the
  source of the change: the `base-image-pin` pre-commit hook for a human edit, so it re-pins in the
  same commit, and the `regenerate-derived-files` action for automation. A commit that ran neither
  fails `//.devcontainer:test_base_image_pin`. One set, because a path that re-derives the pin must
  also trigger a publish, or the bump writes a digest no job pushes. Renovate moves only the
  `BAZEL` part of it: `renovate-derived-files.yml`'s `paths:` trigger does not include the image
  source, and the pin itself is `enabled: false` in `renovate.json`. The action's
  `MODULE.bazel.lock` refresh stays on `BAZEL` or `GO`, since nothing else in `BASE` restales that
  lock.
- **A set covers the module that defines it, because a check's effective domain is part of its
  logic.** Dropping a pattern leaves the subject of the check untouched and changes the check's
  *answer*: the run that would have failed stands down instead, and the PR goes green having
  verified nothing. So an edit to these patterns should be seen as an edit to every check that
  reads them.
- **pre-commit cannot read the file, so the `base-image-pin` hook carries no `files:` filter.** It
  runs on every commit and gates internally in `meta/scripts/derived_files/base_image_pin_hook.py`.
  It carries `require_serial: true`, which is load-bearing rather than tidiness: pre-commit
  partitions the filename list at more than four staged files — not just at the arg-length limit —
  and runs the partitions in a thread pool, so two partitions each holding a base input would reach
  the pin rewrite concurrently, where a read can catch the other's truncating write mid-flight.
  Serial makes any split sequential, and both halves of the hook's work are idempotent under
  repetition, so a repeat costs a process spawn against a warm Bazel cache.
- **The sets that say which ware a file counts toward are not in that module.** `COMMON` (every
  ware), each ware's own `SOURCES` (one ware) and `REPO` (no ware) each have a module of their
  own, so an edit to one counts toward exactly the wares it describes;
  `meta/scripts/path_classification/README.md` has the layout. `BAZEL` and `BASE` are built from
  them, so the base image's publish gate cannot miss a file that counts toward its version.
  `File classification check` holds each tracked file to a ware's set or `REPO`, and to never
  both, and `Source coverage check` fails a build input of a ware's publishing target that its
  set misses.
- **`//meta/scripts/path_classification:test_classify_changed_paths` deliberately does not test the
  sets.** It covers the classifier only — `TestSelect` reads `SETS` because resolving a caller's
  name against them is what `select` does, but asserts nothing about their contents.
  `:test_path_classification_pattern_sets` covers the sets. What a workflow's `--emit` names is
  `:test_classify_changed_paths_callers`'s, which finds every caller by glob.

## Superseding CI runs

Every workflow except `renovate-derived-files.yml` carries the same block, and the shape of the
group key is the load-bearing part:

```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: true
```

- **PRs group by number**, so a fast-follow push cancels the previous run. The motivating case is a
  Renovate PR: the helper's derived-files commit lands a minute or two after Renovate's push
  (timings in #351), so the first devcontainer build spent most of its run building a tree —
  bumped manifest, un-regenerated lock — that never merges. Required status checks are evaluated
  against the PR's head SHA, so cancelling a superseded SHA's run never leaves a requirement unmet.

  For the cheap jobs the supersession is a coin flip rather than a win: ci.yml concluded in
  80–106s over that window, which overlaps the helper's distribution almost entirely — 15 of the
  20 runs were cancelled and 5 concluded first, red against a tree that was stale on purpose. In
  all five `Module completeness check` was red too, so the expensive jobs had already been held
  back by the gate under "Enforcement lives in the ruleset, not in `needs`".
- **Everything else keys on `run_id`**, which is unique per run, so non-PR runs are always alone in
  their group: nothing cancels them and — the subtler half — nothing *queues* behind them either.
  A shared non-PR group would have made a push to main wait on an in-progress weekly security scan
  (`cancel-in-progress: false` semantics), and a third run in that group would be dropped outright.
  Keeping them ungrouped matters because those runs produce artifacts nothing else will: the GHCR
  devcontainer build cache (`push: filter`), the Codecov upload, and the main-branch security
  baseline.

`renovate-derived-files.yml` is the deliberate exception; the reason is at that file's own
`concurrency` note, since it is a property of that workflow rather than of the convention.

That cancellation is also what picks a job's `if:`. A job that has to survive a *failed* dependency
takes `if: ${{ !cancelled() }}`, never `if: always()`: `always()` runs through cancellation too, so
it would start work on the run this group just superseded — which for devcontainer.yml's
`build-and-smoke-test` is a five-minute container build for a tree that will never merge. The cheap
fan-ins are the exception, and `always()` there is load-bearing: it is what lets one see a
`cancelled` result and refuse it, so a cancelled run still blocks the merge even though the
`!cancelled()` job beside it reported a passing `skipped`.
//meta/scripts/enforcement:test_ci_enforcement_manifest holds the fan-ins to `always()`; it accepts
either condition on a required job, so //meta/scripts/enforcement:test_devcontainer_required_checks
is what holds `build-and-smoke-test` to `!cancelled()`.

## CodeQL runs as advanced setup

The `codeql` job in `security.yml` replaced GitHub's **default setup** — the managed
configuration that runs CodeQL with no workflow file in the repo. Load-bearing facts:

- **Why the switch.** Default setup analyses Go with autobuild under the runner image's own Go and
  `GOTOOLCHAIN=local`, and offers nowhere to put a step, so nothing could point it at `go.work`. The
  first bump past the image's version therefore failed extraction outright: Renovate's Go 1.27.0 PR
  (#233) died on `go.work requires go >= 1.27.0 (running go 1.26.6)` while every other Go job
  passed, because those resolve the toolchain from `setup-go`'s `go-version-file: go.work`. A
  workflow can run that step ahead of `codeql-action/init`; the managed configuration cannot.
  `//meta/scripts/scan_completeness:test_codeql_toolchain` keeps the step and its position.
- **The two setups are mutually exclusive, and default setup wins.** Re-enabling it (Settings →
  Advanced Security → CodeQL analysis) does not merge with the workflow, it displaces it: the
  job still runs, and its upload is rejected with "Upload was rejected because CodeQL default
  setup is enabled". So the settings flip comes *before* the workflow lands, not after — in the
  other order every PR run fails on the upload step.
- **The job reproduces what default setup had configured**: languages `actions`, `go`, `python`;
  the `default` query suite and `remote` threat model (both are codeql-action defaults, so
  neither is spelled out); `ubuntu-latest`; categories `/language:<lang>`. The weekly cadence is
  now `security.yml`'s own Monday cron rather than a separate schedule.
- **The SHA pin does not pin the analysis, and nothing here should.** With no `tools:` input,
  `codeql-action/init` resolves the CLI — and the query packs in the bundle it carries — per run
  from GitHub's `default_codeql_version_*_enabled` feature flags; `defaults.json` is the
  *override*, reached only via `tools: linked` (the action's own `getCodeQLSource` comment says it
  in those words). So a bundle GitHub rolls out server-side brings new default-suite queries to an
  untouched commit, which is what earns this job its place on the cron. Leave `tools:` unset:
  `tools: linked` is the one input that would pin the analysis to the action release and strand it
  on older queries. The `uses:` pin itself is unrelated and stays — it is repo-wide policy
  (README's "Dependency updates"), it guards the code running with `security-events: write` and
  `autobuild` over our source, and Renovate keeps it current in the routine batch.
- **The bundle's Go extractor is built against a Go release, and can lag the one this repo
  pins.** While it lags, the autobuilder logs `Autobuilder was built with go<old>, environment has
  go<new>` and gives up on standard-library packages it cannot type-check — I/O, network and
  text-normalisation primitives, i.e. what taint tracking wants to follow — so the analysis covers
  less than it looks like it does (#276 has the Go 1.27.0 case). It clears on GitHub's schedule for
  the same reason the previous bullet gives, and `tools:` would pin an *older* extractor rather
  than a newer one. This repo's own Go code is unaffected — every non-test `.go` file extracts.
- **`meta/scripts/scan_completeness/codeql_extraction_report.py` is what makes that legible**, run
  after `analyze` on every matrix row. The failures were not *unannotated*: the runner turns the
  extractor's `##[error]` lines into nine `failure`-level check-run annotations. They were
  unreadable — no title, attached to paths the runner mis-parsed out of the log text (`.github:5`,
  `.github:237`), and sitting under a check that concludes success, which is what made them read as
  noise for 55 runs. The report adds one titled annotation and a step summary naming what is
  degraded, read out of the SARIF the CLI wrote rather than the uploaded copy, which has the
  diagnostics stripped.
- **The report gates on three things, and all of them fail the job.** *Extraction problems* are
  error- or warning-level diagnostics — the extractor gave up on something. They carry no location
  at all, so nothing can attribute them to a file; worth knowing before trying to gate on "is it
  our code", which is why coverage is a separate signal rather than a filter over them. *File
  coverage* compares `<lang>/diagnostics/successfully-extracted-files` against what the tree says
  should have been built. *No diagnostics at all* is a report that could not check, which is not a
  pass. There is no tolerance count in any of the three, and no path that reports "skipped".
- **Coverage asks `go list`, and is Go-only.** CodeQL's own `cli/expected-extracted-files`
  baseline is *not* used: the Action stopped computing file coverage on pull requests in April
  2026 (`--no-calculate-baseline`), so depending on it would mean depending on a deprecated
  opt-in. `expected_files()` runs `go list -f '{{range .GoFiles}}…'` per `go.work` module
  instead — the compiler's own file list, so there is nothing left to model. The tempting
  alternative, "every non-test `.go` file", is wrong in a way that matters: `go build` also skips
  `testdata/` trees, `_`- and `.`-prefixed directories, and files excluded by build constraints,
  so a hand-rolled filter grows an exclusion per convention and each new one is indistinguishable
  from widening the gate to quiet a red run. Go-only because Go is the only language that builds:
  `build-mode: none` offers the extractor every matching file, so nothing can be silently left
  out. The nine `_test.go` files here are unextracted on every run and raise no error at all,
  which is why extraction errors alone cannot answer "was all of it read".
- **Extraction errors fail the job, not warn.** A partly-extracted analysis is indistinguishable
  from a clean one, so a warning would be a security control failing open. The cost — this repo
  cannot hasten an upstream fix, so a hard gate ties merges to GitHub's bundle release schedule —
  is contained by removing the cause rather than tolerating it: `renovate.json` groups Go
  **minor** bumps into their own `go-minor` PR (after the `all-minor-patch` catch-all, since later
  matching rules win; `//meta/scripts/renovate:test_renovate_grouping` holds the order), so a Go
  release that outruns the extractor is blocked in its own PR instead of degrading main. Go *patch*
  bumps stay in the batch — the language-version gate the extractor trips on moves on minors —
  though a patch touching stdlib internals could in principle trip it too, which the same failure
  now catches. The lag from a Go minor's tag to the CodeQL release supporting it has run about a
  week to ten days, plus GitHub's rollout to runners (#276 has the measurements).
- **Two feature overrides are pinned on the job, and they are load-bearing.**
  `CODEQL_ACTION_OVERLAY_ANALYSIS: "false"` and `CODEQL_ACTION_EXPORT_DIAGNOSTICS: "true"`. Both are
  CodeQL Action *features*, whose `envVar` takes precedence over GitHub's feature-flag API, so each
  pins an input the report reads rather than letting a server-side default move it.
  `//meta/scripts/scan_completeness:test_codeql_toolchain` holds both. Overlay is the one with a
  measured failure behind it: it reuses a database built from another commit and re-extracts only
  *changed source files*, so a base built while Go 1.27 was pinned carried its seven extraction
  errors into a PR that had already reverted to 1.26 — failing a commit that was clean, on evidence
  belonging to a different tree. Re-running the same commit once the cache expired passed. Overlay
  bought about 8–10s per language here, which is not worth a signal that depends on which runs
  preceded it. The symmetric risk — a stale base *masking* new errors, letting a Go bump pass the
  gate written to block it — is untested, and does not arise while overlay is off.
- **`build-mode: none` is not available for Go** (nor Swift or Kotlin), so Go is the one language
  whose analysis has to build, and so the one that needs a toolchain on PATH.
- **`CodeQL Analysis (all languages)` is the name for the ruleset to require**, not the per-language
  jobs — the rule and its reasoning are under "Enforcement lives in the ruleset, not in `needs`".
  What is local to this job: an added language needs no ruleset edit.
  `//meta/scripts/enforcement:test_ci_enforcement_manifest` holds the workflow and README to the one
  string, and `//meta/scripts/scan_completeness:test_codeql_toolchain` holds this file's copy.
- **What the analysis *found* is gated by a second, separate rule.** Requiring `CodeQL Analysis
  (all languages)` gates on the analysis running and succeeding, not on its results. Those are
  gated by the `code_scanning` ruleset rule, where `CodeQL` sits alongside `Trivy` at
  `alerts_threshold: errors` and `security_alerts_threshold: high_or_higher`. It keys on the tool
  name the upload carries, and every category uploads under `CodeQL` — so a language added to the
  matrix is covered with no ruleset edit. Both rules are required for the desired behavior to be
  enforced. With only the status check, a run that finds something still merges; with only the
  alert gate, a run whose extractor read only half the tree reports green. The alert gate
  is confirmed to fire — #279 injected two `security-severity 7.5` findings and the `CodeQL` check
  run concluded `failure` with the PR `BLOCKED`. The `code_scanning` rule is mirrored in the
  enforcement manifest and held there by `Repository constraint enforcement manifest consistency
  check`, so both thresholds moving is a red rather than a silent widening — which is part of why
  that manifest mirrors every rule and not just the check-name list. What no test holds is the
  tool name it matches on, which comes from the action's upload rather than from anything this
  repo writes.

## Renovate auto-commit helper (`Renovate helper` app)

`.github/workflows/renovate-derived-files.yml` settles the derived files a Renovate PR leaves
behind — Renovate does not run `bazel mod deps` (Mend-hosted Renovate's `allowedUnsafeExecutions`
gate), `go mod tidy`/`go work sync` or `devcontainer upgrade`, and updates `uv.lock` only for the
package it is bumping — and commits them back to the PR via a dedicated GitHub App, the
`Renovate helper`. The regeneration itself is the composite action
`.github/actions/regenerate-derived-files`, which knows nothing about Renovate, so any job that
changes a manifest can call it. Load-bearing facts:

- **The action regenerates; its caller says what changed and commits.** The caller passes the
  changed paths rather than a base ref, because a caller that regenerates before it commits has no
  committed diff to read. The workflow passes its PR's three-dot diff. The action returns the
  derived files that moved, and a step that fails fails it, so its caller commits nothing.
  `//meta/scripts/derived_files:test_regenerate_derived_files_action` plays the action and holds
  what each change runs and in what order;
  `//meta/scripts/derived_files:test_renovate_derived_files_workflow` holds the workflow's half.
- **Why an app, not `GITHUB_TOKEN`.** The commit goes through the `commit-file-via-app` action
  (see the section above), whose `createCommitOnBranch` mutation is web-flow-signed — satisfying
  branch protection — and is attributed to the app, so the push retriggers required status checks.
  A `GITHUB_TOKEN`-authored push suppresses downstream check runs; don't switch to it.
- **Go before Bazel, one commit.** `MODULE.bazel.lock`'s `facts` record the version and `.mod` hash
  of each Go module gazelle's `go_deps` needs. So the action settles the Go files (tidy/sync)
  before regenerating `MODULE.bazel.lock` (`bazel mod deps`), and the workflow commits every derived
  file in one mutation — separate workflows couldn't order the steps and would race on
  `expectedHeadOid`. A `go.mod` or `go.work` change always triggers the Bazel refresh.
- **Python is independent of the Bazel lock.** `pip.parse` reads `uv.lock` directly — every
  artifact's URL and hash come from it — so `MODULE.bazel.lock` records nothing about this repo's
  Python packages, and a Python change neither needs nor triggers the Bazel refresh. The pip
  `facts` that lock still holds (`twine`, `keyring`, `cryptography` and the rest) are
  `rules_python`'s own `rules_python_publish_deps` hub, declared in its `MODULE.bazel`; they move
  with a `rules_python` bump, which is a `MODULE.bazel` change. Some names there match ours
  (`requests`, `certifi`) only because twine depends on them too. The uv step shares the job only
  so a grouped PR settles in one commit.
- **The helper opts in to `uv lock --upgrade`; the action's default is a plain `uv lock`.** An
  upgrade ships transitive releases `main` never tested, which is right for a dependency PR and
  wrong for a caller that only changed a project's version. A plain `uv lock` still records that
  version.
- **The upgrade overlaps lock maintenance on purpose.** Direct dependencies are
  pinned exactly in the root `pyproject.toml`, so an upgrade can move only the transitive set: a
  direct bump arrives with the transitive releases current when it is made. Renovate's lock
  maintenance (`pep621` only, in `renovate.json`) re-resolves between those PRs, so a transitive
  release does not wait for one. A bump uv cannot resolve fails the step and so the job, with
  nothing committed. README's "Dependency updates" has why the pins are exact.
- **`.bazelversion` invalidates the lock too.** `MODULE.bazel.lock`'s `lockFileVersion` (and the
  shape of its recorded extensions) tracks the bazel release, so a Renovate bazel bump leaves the
  committed lock stale. Builds don't notice — `--lockfile_mode=update` rewrites in memory and stays
  green — so the staleness surfaces either as a blocked local commit (`.bazelversion` is in the
  shared `base` set `base-image-pin` gates on, so the hook rewrites the lock as a side effect of
  its `bazel build`; `bazel mod tidy` does the same, but only on a `go.mod`/`go.work`/`go.sum`
  change) or as ci.yml's `MODULE.bazel.lock freshness` job, which is the backstop for commits that
  ran no hook. The workflow therefore triggers on `.bazelversion`, which is in the same
  `bazel` set as `MODULE.bazel`: one output, one `bazel mod deps` refresh. bazelisk reads the
  checked-out `.bazelversion`, so the regenerated lock is in the bumped version's format.
- **Go tidy/sync rides the same commit.** Renovate's `go get` bumps `go.mod`/`go.sum` but never runs
  `go mod tidy` (opt-in) or `go work sync` (Renovate does it only when vendoring, which this repo
  doesn't) — so the indirect block and `go.work.sum` are left stale. The action runs `go mod tidy`
  in each `go.work` member, then `go work sync`, and reports the touched go.mod/go.sum plus
  `go.work.sum` with the rest. `meta/scripts/derived_files/go_derived_files.py` does both and reads
  the members from `go.work`'s `use` directives — so a module added to the workspace is picked up
  with no action edit. A bump
  `go mod tidy` can't settle fails the job.
  `MODULE.bazel` is *not* in this set — its `use_repo` tracks only direct imports, which a version
  bump leaves unchanged.
- **The devcontainer base-image pin rides it too.** `.devcontainer/Dockerfile`'s `FROM` digest is
  derived from `//meta/devcontainer_base:image`, which is assembled over the
  `devcontainers_base_debian` pull — so a `MODULE.bazel` bump restales it. The action rebuilds the
  image and rewrites the pin (`meta/scripts/derived_files/sync_base_image_pin.py`) *after* `bazel
  mod deps`, so the image is built against the settled lock. Runs `--config=local`, since the
  action takes no BuildBuddy key.
- **Devcontainer feature lock rides it too.** `devcontainer upgrade` reruns when
  `devcontainer.json` moves. It is *independent* of the ordering above and shares the job only so a
  grouped PR settles in one `expectedHeadOid` mutation. Needs no Docker (OCI metadata only), so the
  cost is an npm install of the CLI. The lock's derived-file contract, and why the references must
  be full semver and carry no digests, live in the devcontainer plumbing section.
- **App permissions.** `Contents: read & write` (commit). Set in the app's GitHub settings; no
  code.
- **`gitIgnoredAuthors` is an exact-string match.** `renovate.json` lists the helper bot's
  commit-author email so Renovate doesn't treat the auto-commit as a user edit — which would
  suppress its own follow-up rebases/bumps on that branch. Renovate matches by exact string (a
  `Set.delete`, no wildcard); the email is `<numeric-id>+<app-slug>[bot]@users.noreply.github.com`,
  and both halves change if the app is recreated.

**If the app is recreated:** wait for the next Renovate PR where the auto-commit fires, read the new
author email
(`gh api repos/Syndic/unnatural_designs/pulls/<n>/commits --jq '.[].commit.author.email'`), update
`gitIgnoredAuthors` in `renovate.json`, and re-grant the permission above. Until that lands
Renovate reacts to the helper's commits as user edits — visible, not load-bearing.

## Renovate run after automerge

`.github/workflows/renovate-run-after-automerge.yml` exists because **a merge attributed to
`renovate[bot]` does not produce a Renovate job.** When Renovate automerges one of its own PRs,
nothing tells it that `main` moved, so every other open Renovate PR sits `BEHIND` — and this
repo's ruleset requires up-to-date branches, so those PRs are unmergeable — until the next
scheduled run.

**Currently dormant.** No `packageRule` sets `automerge` — #226 removed the one that had it — so the
`pull_request` half of the trigger never fires; `workflow_dispatch` and the monthly `schedule` below
are the only paths that reach the job. The wiring stays because the gap belongs to automerge itself
rather than to any one rule: re-enable it anywhere and this starts closing the gap again with no
edit. One consequence to carry into that day — the guard's *positive* path has never run in
production. Every human merge since #223 has produced a `skipped` run, but no Renovate merge has
ever reached this workflow, because #221 predates it and #226 landed before another could happen.
Tracked in #286.

The observations behind the missing job are recorded in #223, from the Mend job log and the repo's
event history. Every human push that left a Renovate branch behind got a `requested` job within
minutes; the one push by `renovate[bot]` got **no job at all**, and the branch waited for the
schedule. It was not a rate limit, and GitHub delivers an app the events its own actions cause, so
the suppression is on Mend's side. The schedule-only cadence has a **median of 6.7 h** (Mend
documents 4 h for the Community tier) — the window a stale PR stays unmergeable.

The *mechanism* is inference, not measurement: sender-based filtering is the natural explanation
(Renovate pushes to its own branches constantly, so a handler that didn't ignore itself would loop),
but Mend's scheduling layer is not in the OSS image and nothing here proves which rule fired. Treat
the observation as established and the cause as likely.

The lever is the Mend-only `<!-- manual job -->` checkbox on the Dependency Dashboard — Mend's, not
OSS Renovate's (`manual job` appears nowhere in the `renovate/renovate` dist), so it can move or
vanish without a Renovate release. Ticking it as a different sender emits an `issues.edited` webhook
Mend *does* enqueue. The decision logic is a pure function in
`meta/scripts/renovate/renovate_manual_job.py` (tested at
`//meta/scripts/renovate:test_renovate_manual_job`); the workflow holds only the API calls.

Two things worth knowing before changing this:

- **`merged_by.login` is `renovate[bot]`, not `app/renovate`.** GraphQL (`gh pr view --json
  mergedBy`) reports the latter; the REST payload the workflow gates on reports the former.
  Matching the GraphQL spelling would make the workflow silently never fire.
- **A `github-actions[bot]` edit does reach Mend, and that half is measured.** The design needs
  Mend's filtering to be specific to `renovate[bot]` rather than blanket-bot; unlike the mechanism
  above, this is not inference. On 2026-08-01 ticking the box enqueued Mend job `63afb1d5`
  (`Reason: requested`) 37 seconds later, on a clean trial with no other job in flight to confound
  it. So the `Renovate helper` app fallback is not needed — it would only be if Mend's filtering
  widened, and it would need `Issues: read & write`. If a run stops appearing after an automerge,
  re-test with `workflow_dispatch`, which now answers that question itself rather than leaving it
  to a reading of the job log.

**The alternative, deliberately not taken:** `platformAutomerge: false` on the automerge
packageRule. Renovate would then merge the PR itself inside a run, and `writeUpdates` returning
`"automerged"` makes the repository job restart once and rebase the remaining branches in-process
— no webhook needed, and one line instead of a whole workflow. It was rejected because Renovate
only merges a branch whose status is *already* green (`pr/automerge.js` → `BranchNotGreen`), so the
PR cannot merge in the run that creates it and the bump waits for the next scheduled run. That
trade was judged badly when the automerged thing was a base image digest wanted within minutes of
going green; it may read differently for whatever gets automerged next, so #286 reconsiders it.

### Proving a dormant control still works

The workflow above guards something that only happens on a day nobody has scheduled, and between
now and that day it can rot with no commit in this repo and no signal. Its three load-bearing
facts all belong to Mend or GitHub: the Dependency Dashboard is discoverable by title and author,
the `<!-- manual job -->` marker exists in its body, and an edit from `github-actions[bot]` still
makes Mend enqueue a job. Nothing in the tree changes when any of those stop being true.

A dormant control that has quietly stopped working is indistinguishable from a working one, which
is the failure this repo refuses elsewhere: it fails open. So the monthly `schedule` **exercises
the real path** — it ticks the box for real and requests a real Renovate run. There is no dry-run
mode, deliberately: a probe that verified less than the live path could pass while the live path
was broken, which is the thing being guarded against.

**It waits to be answered rather than stopping at the write.** Ticking the box only proves we can
edit an issue; the assumption the design rests on is that Mend *acts* on our sender, and the only
observable for that is Renovate clearing the box on the run it starts. The job polls for it, and
fails if it never comes. Renovate cleared the box in under a minute in both measured runs (#287,
#289), one of them with no open Renovate PRs at all, which establishes that it still rewrites the
dashboard when it has nothing else to do. The ten-minute timeout is a wide margin.

**A box already ticked when the probe wakes is waited out, not failed.** Someone ticking it by hand
a minute before the cron is a working system, and reporting a failure there would be a false alarm
against exactly the thing the probe exists to reassure us about. So it holds until the box is free
and then takes its own turn, on the same interval and budget as the verify loop. What still fails
is a box that *never* clears, which is the stuck state worth knowing about. This does not soften
the rule that makes the probe meaningful: it only ever verifies a transition it caused, because it
waits for a clear box rather than adopting someone else's request as evidence.

**Why it is not in `ci.yml` or `security.yml`.** By the axis in "Which workflow a check belongs
in" this is not a tree-only check, so `ci.yml` is wrong; and `security.yml` would fit the letter of
the rule while making that workflow's green mean something muddier than it does today. The probe
also has to *be* the workflow it tests — a copy living elsewhere would verify a copy. It rides its
own `schedule` for the same reason the checks in `security.yml` ride theirs.

The cost is one extra Renovate job a month, against a repo that runs them several times a day.

## .devcontainer plumbing and feature pins

The container-side host plumbing — worktree git resolution, the host timezone, the shared git index
across two stat domains, and signed commits under the `devcontainer` CLI — is **not documented
here**. It ships as a shared base image, and its canonical home is
[`meta/devcontainer_base/README.md`](../meta/devcontainer_base/README.md), so `Syndic/.dotfiles`
reads one copy instead of a fork of this file that drifts.

What is local to this repo:

- **`.devcontainer/Dockerfile` `FROM`s that image at a pinned digest** and layers go/bazel/uv on
  top. The `BASE_IMAGE` override and the exact three-line shape it needs are under "Consuming the
  image" in that README; `.devcontainer/test_devcontainer_config.py` asserts the couplings, because
  every wrong shape fails at container-build time or not at all.
- **That pin is a derived file, not a dependency.** The digest is reproducible from source, so the
  PR that changes the image carries the new pin. `meta/scripts/derived_files/sync_base_image_pin.py`
  rewrites it; its docstring lists the callers. Renovate is configured to ignore the dep. The cost
  is that a pin can name an image the registry doesn't have yet: on a base-editing branch, and on
  any branch that inherits the pin between a base-changing merge and `publish` pushing it, or
  after a publish that failed. CI answers it with a blocking base build and an advisory red (see
  README.md "What makes a check binding"). Locally, set `DEVCONTAINER_BASE_IMAGE` to the published
  `:latest` to keep working. Don't reach for `bazel run :load` locally — it needs a Docker daemon
  the devcontainer doesn't have, which is why that path is CI's.
- **`.devcontainer/initialize.sh` is the host stub** — the read-and-drop half the image cannot
  carry, since it runs on the host before any container exists. It writes `.git-plumbing/` and the
  `.host-*` symlinks `devcontainer.json` binds.
- **The hooks call `/usr/local/bin/devcontainer-plumbing` first, then do repo work.**
  `post-start.sh` is only that call: the signing bridge (host gitconfig, `allowedSignersFile`,
  agent socket, `~/.ssh` mode) is the image's, applied at the `post-start` verb.
- **`.git-plumbing/` is tracked via its README**; the files inside are gitignored and rewritten on
  every `up`.

`.devcontainer/devcontainer-lock.json` pins a resolved version + digest for each
`ghcr.io/devcontainers/features/*` feature referenced from `devcontainer.json`. It is a **derived
file** in exactly the sense `MODULE.bazel.lock` is: `renovate-derived-files.yml` regenerates it with
`devcontainer upgrade` whenever a PR moves `devcontainer.json`, and commits it in that workflow's
single commit, and `devcontainer.yml` fails the build if the committed copy doesn't match what
`upgrade --dry-run` would write. That check is in CI rather than pre-commit — unlike `bazel mod tidy`
or `uv lock`, the devcontainer CLI is a host/runner tool and is deliberately absent from the image,
so a `language: unsupported` hook running *inside* the container could not invoke it.

To re-resolve the lock by hand: `devcontainer upgrade --workspace-folder .` (`--dry-run` prints
instead of writing). Note that under exact pins `upgrade` can no longer *advance* anything — it only
makes the lock agree with the references. Moving a feature version means editing the tag in
`devcontainer.json`; `devcontainer outdated` will report Wanted/Latest equal to the pin, not the
newest release.

Two conventions make that work, and both are load-bearing:

- **Feature references are pinned to full semver** (`features/go:X.Y.Z`), not the floating major
  tags (`:1`) the devcontainer templates emit. Renovate's `devcontainer` manager tracks features as
  `docker` deps, so an exact tag is a version it can bump — and that bump is the event the derived
  file regenerates from. Under a floating `:1` there is nothing for Renovate to propose, no PR, and
  therefore no trigger; the lock then drifts with nothing to notice.
- **Digests are not pinned in the reference.** The devcontainer spec supports `@sha256:` on `image`
  but not on features. Renovate's `pinDigests` output — `features/go:X.Y.Z@sha256:…` — makes the
  CLI **silently drop the feature**: no error, it simply stops being installed. (The tagless
  `features/go@sha256:…` form does resolve, but carries no version for Renovate to compare, so it
  would be pinned forever and invisible.) `renovate.json` therefore sets `pinDigests: false` for the
  `devcontainer` manager. Digest pinning is not lost — the lock records
  `resolved: …@sha256:…` per feature, which is where the digest belongs.

Note the lock is keyed by the *reference string*, so a version bump restales every entry rather than
just the one field — which is why the regeneration is a full `devcontainer upgrade` and not a patch.

Python is deliberately **not** a devcontainer feature: that feature compiles CPython from source (~2
min per build). The Dockerfile installs a prebuilt uv-managed interpreter instead — `ARG
PYTHON_VERSION` (Renovate-tracked via the Dockerfile custom manager, `depName=python`, so it moves
with `//:.python-version`, `MODULE.bazel`, and `pyproject.toml`'s `requires-python` — minors in the
"Python language version" group, majors in "Language toolchain SDKs") — and symlinks
`python3`/`python` onto PATH. The CI `Devcontainer` job caches the built image in GHCR
(`imageName`/`cacheFrom`, `push: filter` seeds it on pushes to main), so the feature layers are
reused across runs rather than rebuilt cold; this needs the workflow's `packages: write`.

## Devcontainer cache volumes

Two named volumes carry derived state across a container rebuild, and both are mounted at a
cache **root** rather than at a per-tool directory:

- `ud-cache` → `/home/vscode/.cache`
- `ud-go-pkg-cache` → `/go/pkg` (`$GOPATH/pkg`; `features/go` bakes `GOPATH=/go` into the image
  ENV, so this is not under `$HOME` at all)

**A mount too narrow loses caches silently.** It only persists the tools someone remembered to
enumerate, and nothing fails when one is missed — the container just rebuilds that cache every
time, which reads as "devcontainers are slow" rather than as a bug (#234 has the caches that went
unpersisted). Narrow mounts also break outright when the omitted sibling is not optional: mounting
`/go/pkg/mod` rather than `/go/pkg` leaves
the checksum-db cache (`/go/pkg/sumdb`) out, and Docker creates the `/go/pkg` mountpoint parent
root-owned, so the first `go install` fails on `open /go/pkg/sumdb/…: no such file or
directory`.

**A mount too wide shadows image content, also silently.** Docker seeds a named volume from the
image only while the volume is empty; after that the volume wins. So a volume over all of `/go`
would freeze `/go/bin` at whatever the image held on first mount, and a later `features/go` bump
would install tools nobody ever sees. `/go/bin` is image content — the feature builds ten tools
there at image-build time — while `/go/pkg` does not exist in the image at all, because the
feature purges the module cache afterwards. So `pkg/` is the derived half of GOPATH and `bin/`
is the artifact half, and only `pkg/` is mounted. `post-create.sh` reinstalls its pinned Go
tools on every create (all but gremlins over the image's own copies), which is why persisting
`/go/bin` would buy nothing even without the shadowing.

Nothing under either named volume should stay ephemeral: every entry is content-addressed or
key-validated by its own tool, and CI builds cold, so a stale local cache can't reach `main`.

**Bazel's output base is per-container, so it is not in `ud-cache`.** Bazel keys an output base
by workspace path, so in a volume every checkout shares, each deleted worktree leaves a few GB
behind that nothing reaps — and since the volume is in use, `docker system df` never counts it as
reclaimable. Instead the Dockerfile writes a system rc (`/etc/bazel.bazelrc`, which neither the
host's nor a CI runner's Bazel reads) fixing the output base at `/bazel-output-base`, and
devcontainer.json mounts an **anonymous** volume there. Its lifetime is the container's: once the
container is removed nothing references the volume, and `docker volume prune` reclaims it. That
includes every rebuild, which removes the old container without its volumes, so each one leaves a
dangling output base behind for `/agent-tools:dev-cleanup` (Syndic/.dotfiles) or a prune to take.
A rebuild therefore starts a fresh output base. The repository cache and install base live under
`output_user_root`, so they stay in `ud-cache` and external repos unpack from it without a
download; action outputs come back from BuildBuddy only with a key in `.bazelrc.user`, and are
rebuilt without one.

Three couplings, all asserted by `.devcontainer/test_devcontainer_config.py`:

- **post-create.sh must chown every volume target.** Docker attaches a volume root-owned unless
  the image has a directory at the target to seed ownership from, and it has one at none of
  them — so a mount added without a chown entry is unwritable by `remoteUser`. The
  chown is guarded on current ownership: warm, `~/.cache` is tens of GB, and recursing it on
  every rebuild is minutes of re-asserting what is already right.
- **`$GOPATH/pkg` is not derivable from anything in this repo** — `GOPATH` is the go feature's
  own value, baked into the image ENV — so the test pins it as a constant.
- **The system rc's output base is the one anonymous volume's target.** A mismatch fails
  nowhere: Bazel writes the output base into the container's own filesystem instead. The same
  happens if a later rc sets `startup --output_base`, since the last one read wins; the test
  holds the workspace `.bazelrc` to that, and `.bazelrc.user` is untracked and unchecked.

The named volumes are per-host, not per-worktree, and shared by every checkout of this repo. That
is fine for both: what Bazel keeps in `ud-cache` — the repository cache and install base — is
content-addressed or keyed by Bazel release, and so is the module cache. It does mean a
mount-target change is visible from other worktrees' running containers, which still mount the
old volume at the old path — a volume's content is shared, its mount point is per-container.

## Agent skills

### Issue tracker

Issues live in GitHub Issues on `Syndic/unnatural_designs`, driven via the `gh` CLI. See
`docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles, each label string equal to its name. See
`docs/agents/triage-labels.md`.

### Domain docs

Multi-context, with two glossary levels: a root `CONTEXT.md` for repo-wide vocabulary, and a root
`CONTEXT-MAP.md` pointing at a per-context `CONTEXT.md`, one per Bazel package tree. See
`docs/agents/domain.md`.
