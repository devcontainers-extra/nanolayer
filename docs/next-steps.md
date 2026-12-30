# Nanolayer Modernization Handoff & Incremental Bring-Up Guide


## 1. Pickup Playbook After Next `run-tests` / `online-tests` Runs

### If the Next Test Runs PASS
1. **Verify job coverage & clean logs**:
   - Confirm no expected job in `run-tests.yaml` was skipped by `needs.changes.outputs.*` conditions, and inspect Python `3.14` test logs for any new deprecation warnings.
2. **Tidy repo & merge `ci` into `main`**:
   - Decide whether to keep the committed `uv.lock` (standardizing on `uv` lockfile management) or remove it (`git rm uv.lock`) if staying on `pip` / `pyproject.toml` bounds only.
   - Merge `ci` into `main` (now the default branch, with all prior branches already consolidated) and continue into **Milestone 2** (live `devcontainer-feature` integration test + installer resilience).

### If the Next Test Runs FAIL
1. **Jobs unexpectedly skipped in `run-tests.yaml`**:
   - Inspect `changes` job logs. Remember `dorny/paths-filter` compares against the PR base on `pull_request`, against the previous push on `push`, and is bypassed on `workflow_dispatch`. Note that `.github/workflows/online-tests.yaml` and `.md` files are intentionally excluded from `relevant_files` in `run-tests.yaml`.
2. **Docker / GitHub API / distro mirror failures in `run-tests` or `stage-3-installers`**:
   - **GitHub `403`/`429` rate limit**: Verify `GITHUB_TOKEN` is populated and forwarded into the container environment.
   - **Transient `apt-get` / `apk` mirror `5xx` or connection reset**: Re-run just the affected slice via `gh workflow run online-tests.yaml -f stage=stage-3-integration` or `gh workflow run run-tests.yaml -f stage=integration`; if recurring, add `Acquire::Retries "3"` / `--retries` in the installer layer.
   - **QEMU `linux/arm64` hang or timeout**: Isolate `arm64` tests (`-k "arm64"`) and consider moving `arm64` jobs to native `ubuntu-24.04-arm` runners (already proven in `release-binaries.yaml`).
3. **Packaging or binary smoke failure (`packaging-test` / `binary-smoke-test`)**:
   - Check the resolved versions of `setuptools`, `wheel`, `pyinstaller`, `pydantic`, and `typer` in the workflow's `pip install` output against `pyproject.toml` bounds; reproduce fast via `gh workflow run run-tests.yaml -f stage=binary` or `stage=packaging-registry`.

---

## 2. Rough Development Path Forward

### Milestone 1: CI Sign-Off & Fork Baseline Merge (In Progress)
- [x] Consolidate and merge all prior feature/modernization branches into `main` and set `main` as the repository default branch.
- [x] Create the active `ci` development branch for ongoing CI and test iteration.
- [x] Commit `uv.lock` (keep if adopting `uv`, or remove with `git rm uv.lock` if not needed).
- [x] Open PR `ci` → `main` to trigger `run-tests.yaml` via `on: pull_request`, apply Section 1 triage if anything fails, merge once green, and run `online-tests.yaml` (`stage=all`) via `workflow_dispatch` from `main`.

### Milestone 2: Coverage Completion & Installer Resilience (In Progress)
- [x] Add offline unit tests for `devcontainer-feature` (`tests/installers/devcontainer_feature/test_oci_feature_installer.py`).
- [x] Add Python `"3.13"` to `unit-tests` in `.github/workflows/run-tests.yaml` for full `3.12`–`3.14` parity.
- [ ] Add a live container integration test for `devcontainer-feature` (`OCIFeatureInstaller`).
- [ ] Add container-level rollback/401-fallback integration assertions and APT/APK network retry flags if cloud runs show mirror flakiness.

### Milestone 3: Standalone Fork Binary Release Rehearsal (Pre-Release)
- [x] **Step 1 — Strip PyPI workflow & configure direct tag releases**: `.github/workflows/python-publish.yaml` is removed, `.github/workflows/release-binaries.yaml` triggers directly on `v*` tags across all 4 GNU/musl targets, and `tests/test_release_readiness.py` guards this configuration.
- [ ] **Step 2 — Cut & push `v0.0.0-rc1` rehearsal tag**: Run `git tag v0.0.0-rc1` and `git push origin v0.0.0-rc1`, and verify `release-binaries.yaml` builds all 4 GNU/musl `.tgz` binaries with clean `0.0.0rc1` version output, passes all 4 bare-container smoke tests, and publishes a GitHub **Pre-release**.
- [ ] **Step 3 — Clean up rehearsal tag & cut fork releases directly**: Run `gh release delete v0.0.0-rc1 --yes --cleanup-tag && git tag -d v0.0.0-rc1` after verifying `v0.0.0-rc1`. Because upstream is unmaintained, maintain this fork directly as the canonical source and cut versioned `v*` tags straight from the fork without PyPI uploads or upstream PR staging.

### Milestone 4: Native ARM64 CI & Caching Optimization (Follow-Up)
- Split `linux/arm64` integration test cases onto native `ubuntu-24.04-arm` GitHub runners instead of QEMU on `ubuntu-latest` to eliminate cross-arch emulation overhead.
- Add `actions/setup-python` pip caching and Docker layer caching across `run-tests.yaml` and `online-tests.yaml` to shave setup time off every run.

---

### Local / Devcontainer Commands Reference (Online Linux Environment)

### Stage 0: Fast Local/Devcontainer Setup & Static Gates (Seconds, No Docker)
1. In an online Python 3.12+ environment (or GitHub Codespace / devcontainer), install dev dependencies:
   ```bash
   python -m pip install -e ".[dev]"
   ```
2. Run lint and static type checks:
   ```bash
   ruff check nanolayer tests
   mypy nanolayer tests
   ```

### Stage 1: Full Offline Unit Test Suite (Seconds, No Docker)
Verify all mocked/offline logic (`cli`, `apt` rollback, `gh_release` resolvers, `oci_registry`, `http`, `archive`):
```bash
python -m pytest -m "not (integration or packaging or binary)" -v
```

### Stage 2: Packaging Sanity Check (~15–30s, No Docker)
Verify wheel build and CLI entry point installation:
```bash
python -m pytest -m packaging -v tests/test_packaging.py
```

### Stage 3: Incremental Live Integration Bring-Up (One Package at a Time)
Requires Docker + `@devcontainers/cli` (and `GITHUB_TOKEN` recommended to avoid GitHub API rate limits). Start with the smallest `amd64` container and add one installer at a time:

1. **`apk` (fastest — Alpine `amd64` first, then `arm64`)**:
   ```bash
   python -m pytest -m integration -v tests/installers/apk -k "amd64"
   python -m pytest -m integration -v tests/installers/apk -k "arm64"
   ```
2. **`apt` (single Debian `amd64` container)**:
   ```bash
   python -m pytest -m integration -v tests/installers/apt
   ```
3. **`apt_get` (Debian `amd64` → Ubuntu PPA → Debian `arm64` → rollback)**:
   ```bash
   python -m pytest -m integration -v tests/installers/apt_get -k "bookworm and amd64"
   python -m pytest -m integration -v tests/installers/apt_get -k "ubuntu"
   python -m pytest -m integration -v tests/installers/apt_get -k "arm64"
   python -m pytest -m integration -v tests/installers/apt_get -k "rollback"
   ```
4. **`aptitude` (single Debian `amd64` container)**:
   ```bash
   python -m pytest -m integration -v tests/installers/aptitude
   ```
5. **`gh_release` (one release pattern at a time)**:
   ```bash
   python -m pytest -m integration -v tests/installers/gh_release -k "cli/cli"
   python -m pytest -m integration -v tests/installers/gh_release -k "chisel"
   python -m pytest -m integration -v tests/installers/gh_release -k "bitwarden"
   python -m pytest -m integration -v tests/installers/gh_release -k "alpine"
   python -m pytest -m integration -v tests/installers/gh_release -k "arm64"
   ```
6. **`devcontainer_feature` (Debian `amd64` OCI feature & cleanup)**:
   ```bash
   python -m pytest -m integration -v tests/installers/devcontainer_feature
   ```
7. **Live OCI Registry & GitHub `401` fallback check**:
   ```bash
   python -m pytest -m integration -v tests/utils
   ```

### Stage 4: Standalone Binary Build & Smoke Test
Once installers pass, verify the unified PyInstaller build script and bare-container smoke test:
```bash
CONTAINER_IMAGE=python:3.14-slim-bookworm BINARY_NAME=nanolayer bash scripts/build_binary.sh
NANOLAYER_BINARY="$PWD/dist/nanolayer" python -m pytest -m binary -s -v tests/test_binary_smoke.py
```

### Stage 5: Push & Cloud CI Verification
- Review `git diff` / `git status`, stage workflow and documentation updates, commit on `ci`, and push to GitHub.
- Open a PR `ci` → `main` (or dispatch workflows from `main`) so `.github/workflows/run-tests.yaml` runs the path-filtered Python 3.12–3.14 + QEMU `arm64` suite and `.github/workflows/online-tests.yaml` runs the Stage 0–4 reference checks in the cloud.
