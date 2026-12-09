# meta/scripts/scan_completeness

`codeql_extraction_report.py` is the CodeQL extraction report; see its docstring, and
`.claude/CLAUDE.md`'s "CodeQL runs as advanced setup".

`semgrep_scan_report.py` is the Semgrep scan-coverage report; see its docstring.

`coverage_report_check.py` is the `Coverage` job's check that every language with tests was
measured; see its docstring.

`test_codeql_toolchain.py` has no script half. It asserts that `security.yml`'s CodeQL job
installs the toolchain `go.work` names before extraction starts — the `actions/setup-go` step ahead
of `codeql-action/init`, plus the matrix entries that decide which languages need one at all, and
the extraction report's position after `analyze`. It rides `bazel test //...` because the
couplings are between checked-in files, and nothing fails while they drift — not until `go.work`
outruns the runner image's Go. The `codeql-all` fan-in is
[`enforcement/test_ci_enforcement_manifest.py`](../enforcement/test_ci_enforcement_manifest.py)'s.

`test_semgrep_budget.py` has no script half either. It holds `security.yml`'s Semgrep job to the
per-rule `--timeout` it was measured to need, and holds `MODULE.bazel.lock` to a size that budget
still covers. Over budget, semgrep drops the whole file rather than the rule, reports success and
exits 0 — so the regression is a green job that scanned less than it says. It rides
`bazel test //...` for the usual reason, and for a sharper one: `semgrep ci` diff-scans on pull
requests, so the Semgrep job itself is green on any PR that does not touch the file at issue, and
only push-to-main and the weekly schedule would ever notice.

`test_pip_audit_coverage.py` has no script half either; what it holds is its docstring.
