# Setting it up, once

1. Make a **public** repository and upload this folder. In `registry.json` set `repo` ("owner/name").
2. Settings > Actions > Policies: a policy for the workflow `.github/workflows/check-pr.yml` alone that allows the event `pull_request_target`. GitHub blocks it in public repositories otherwise, and nothing can be published. It is safe here because the workflow never runs anything from a pull request; keep it that way.
3. Settings > Actions > General > Workflow permissions: **Read and write**.
4. Settings > Rules or Branches: for `main`, block force pushes and deletions. Do **not** require pull requests: the workflow has to push `index.json`.
5. The app behind `ppm login`: Settings > Developer settings > OAuth Apps > New. Homepage: this repository. Callback address: `http://localhost`. Tick **Enable Device Flow**. Copy the Client ID into `registry.json` (`github_client_id`). It is public. A client secret is not needed, so never make or share one.
6. Turn on two-factor authentication for the owner's account.
7. Run `python tools/build_index.py` and commit `index.json` and `PACKAGES.md`.
8. Build PineCone with this address in `PPM_DEFAULT_REGISTRY` (`src/package_manager/PncPackageManager.cpp`): `https://raw.githubusercontent.com/EverGreen-PineCone/ppm-packages/main`.

# From then on

Publishing is fully automatic (`"review": "none"` in `registry.json`).

To take a harmful package away: delete its folder in `packages/` and commit. To look at packages before they appear, set `"review"` to `"new"` (first versions only) or `"all"`: they then wait as open pull requests until you press **Merge** (which shows the publisher's email address in the history, unless they keep it private on GitHub). GitHub names in `maintainers` never wait.

Tests: `python tests/test_validate.py` and `python tests/test_end_to_end.py <PineCone.exe>`.
