# Setting it up, once

1. Make a **public** repository and upload this folder. In `registry.json` set `repo` ("owner/name").
2. Settings > Actions > General > Workflow permissions: **Read and write**.
3. Settings > Rules or Branches: for `main`, block force pushes and deletions. Do **not** require pull requests: the workflow has to push `index.json`.
4. The app behind `ppm login`: the organization's Settings > Developer settings > GitHub Apps > New. Homepage: this repository. Tick **Enable Device Flow**, untick **Webhook: Active**. Repository permissions: **Issues: Read and write**. Account permissions: **Gists: Read and write**. Nothing else. Where can it be installed: **Any account** (otherwise only members of the organization can log in). Create it, then **Install App** on the organization, for this repository only. Copy the Client ID into `registry.json` (`github_client_id`). It is public. A client secret is not needed, so never make or share one.
5. Turn on two-factor authentication for the owner's account.
6. Run `python tools/build_index.py` and commit `index.json` and `PACKAGES.md`.
7. Build PineCone with this address in `PPM_DEFAULT_REGISTRY` (`src/package_manager/PncPackageManager.cpp`): `https://raw.githubusercontent.com/EverGreen-PineCone/ppm-packages/main`.

# From then on

Publishing is fully automatic: `.github/workflows/publish.yml` checks every issue that `ppm publish` opens, and answers in it.

- To take a harmful package away: delete its folder in `packages/` and commit.
- To add an owner or hand a package over: edit `packages/<name>/owners.json`. `id` is GitHub's number for the account (`https://api.github.com/users/<name>` shows it) and is what counts, because names can change hands.

Tests: `python tests/test_check.py` and `python tests/test_end_to_end.py <PineCone.exe>`.
