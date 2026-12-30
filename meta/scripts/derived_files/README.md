# meta/scripts/derived_files

The regeneration itself is the composite action
[`regenerate-derived-files`](../../../.github/actions/regenerate-derived-files/action.yml), which
runs the scripts here. `test_regenerate_derived_files_action.py` plays it and holds what each change
regenerates, and in what order. `test_renovate_derived_files_workflow.py` holds
`renovate-derived-files.yml`, its caller, to what it passes in and commits.

`go_derived_files.py` tidies each Go module and syncs the workspace, and defines which files that
may rewrite; see its docstring.

`changed_derived_files.py` lists the derived files that moved, for the action to return. A derived
file the action starts regenerating is added to its list.

`sync_base_image_pin.py` rewrites the devcontainer base-image pin from the built image; see its
docstring.

`base_image_pin_hook.py` is the `base-image-pin` pre-commit entry; see its docstring, and
[`path_classification/`](../path_classification/README.md) for the set it gates on.

`base_image_served.py` is the one definition of "GHCR serves the pinned base image", shared by
`devcontainer.yml`'s pin probe, the advisory `Base image pin published` check, and `publish`'s
verify step. Its exit status is the contract all three branch on: 0 served, 3 not served for any
reason, anything else an error none may read as an answer. `test_base_image_served.py` covers it.

`test_devcontainer_base_choice.py` runs the pin probe, `publish`'s verify step and the advisory
`Base image pin published` check, using the real helper against a stub `docker`, and holds the
base matrix, the consumer's `:load` and its `BASE_IMAGE` to the probe's answer: the tree's own base
whenever the pin is not the published image.
