# meta/scripts/devcontainer_smoke

What [`devcontainer.yml`](../../../.github/workflows/devcontainer.yml) runs on the images it builds.
Each checks what only a running container shows, and reports every failure in one run. An edit here
rebuilds the devcontainer: the directory is in the `CHANGED`
[pattern set](../path_classification/path_classification_pattern_sets.py), whose comment has which
of the two that exercises.

`smoke_test_devcontainer.py` runs inside this repository's own devcontainer, on that image's Python.
It passes only in CI: some of its checks need a full clone and a host with no `allowed_signers`, so
a healthy local container fails those. `test_smoke_test_devcontainer.py` breaks each check in turn in
a scratch tree.

`smoke_test_base_image.py` runs on the runner and asks the shared base image through `docker run`,
because that image has no Python. To run it locally, use the host, since the devcontainer has no
Docker daemon. `test_smoke_test_base_image.py` covers it against a stub `docker`.
