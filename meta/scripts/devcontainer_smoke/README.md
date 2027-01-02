# meta/scripts/devcontainer_smoke

What [`devcontainer.yml`](../../../.github/workflows/devcontainer.yml) runs on the images it builds;
each module's docstring says what it checks and where it runs. An edit here rebuilds the
devcontainer, which runs `smoke_test_devcontainer.py`. An edit to `smoke_test_base_image.py` alone
does not run that test on the PR while the pinned base image is published; the comment on the
`CHANGED` [pattern set](../path_classification/path_classification_pattern_sets.py) has why.

`smoke_test_devcontainer.py` passes only in CI: some of its checks need a full clone and a host with
no [`~/.ssh/allowed_signers`](../../devcontainer_base/README.md#signed-commits-under-the-devcontainer-cli),
so a healthy local container fails those.

To run `smoke_test_base_image.py` locally, use the host, since the devcontainer has no Docker
daemon, and name an image, such as the published one:

```
python3 -m meta.scripts.devcontainer_smoke.smoke_test_base_image \
  ghcr.io/syndic/unnatural_designs-devcontainer-base:latest
```
