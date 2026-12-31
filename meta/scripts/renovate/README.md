# meta/scripts/renovate

`renovate_manual_job.py` ticks and reads the Dependency Dashboard's manual-job checkbox for
`renovate-run-after-automerge.yml`; see its docstring.

`custom_managers.py` reads what `renovate.json`'s custom managers extract from a file, for the tests
that hold a pin to being tracked. `test_custom_managers.py` holds every marker comment in a
composite action to a manager that reads it.

`test_renovate_grouping.py` and `test_renovate_lock_maintenance.py` have no script half; what each
holds is its docstring.
