# Nanolayer Architecture

This document describes the architecture of the `nanolayer` repository, how the CLI and its installers work internally, how the 4-tier test harness validates behavior across Linux distributions and architectures, how CI/CD workflows are structured, and the design rationale behind these choices.

---

## 1. High-Level Overview & Design Goals

`nanolayer` is a Linux-focused CLI tool designed to keep OCI/Docker container image layers small. Because container image layers are immutable, deleting package caches or temporary helper packages in a subsequent `RUN` instruction does not reclaim space. `nanolayer` solves this by wrapping package installation, cache preservation/restoration, and temporary dependency cleanup inside a single command execution.

### Core Architectural Principles

| Principle | Implementation | Why It Matters |
|---|---|---|
| **Single-layer hygiene** | Snapshot/restore package caches and purge temporary helpers (e.g., PPA tools) within one `RUN` step, including on failure. | Prevents bloated image layers without requiring brittle hand-written shell cleanup in every Dockerfile. |
| **Zero-runtime-dependency distribution** | Standalone PyInstaller `--onefile` Linux binaries for `x86_64` and `aarch64` across `glibc` (`gnu`) and `musl`. | Target base images (e.g., `alpine`, `debian:bookworm-slim`) often lack Python 3.12+ or any Python runtime at all. |
| **Offline-testable core logic** | Pure-Python resolvers (`ReleaseResolver`, `AssetResolver`, `BinaryResolver`) and `os-release`/HTTP abstractions decoupled from container execution. | Enables a fast unit-test feedback loop across Python 3.12–3.14 without Docker or network access. |
| **Single source of truth for dependencies** | `pyproject.toml` defines runtime deps, `[binary]` (PyInstaller), and `[dev]` extras. | Keeps Dependabot updates centralized while preventing dev tools from leaking into release binary builds. |
| **Supply-chain & release guardrails** | SHA-pinned GitHub Actions (`pinact.yaml`), static readiness tests (`test_release_readiness.py`), clean-tag version checks, and bare-container smoke tests before publishing releases. | Prevents unverified or dirty-versioned binaries from reaching GitHub Releases. |

---

## 2. Repository Hierarchy

```mermaid
flowchart TB
    Repo["nanolayer repository"]

    Repo --> Pkg["nanolayer/ (Core Python Package)"]
    Repo --> Scripts["scripts/ (Binary Build Automation)"]
    Repo --> Tests["tests/ (4-Tier Pytest Suite)"]
    Repo --> GH[".github/ (CI/CD & Governance)"]
    Repo --> Meta["pyproject.toml / docs/ / README.md"]

    Pkg --> Entry["__main__.py (Typer CLI entry point)"]
    Pkg --> CLI["cli/install.py (7 install subcommands)"]
    Pkg --> Inst["installers/"]
    Pkg --> Utils["utils/"]

    Inst --> AptGrp["apt_common.py + apt/ + apt_get/ + aptitude/"]
    Inst --> Apk["apk/ (Alpine)"]
    Inst --> Dnf["dnf/ (RHEL / Fedora)"]
    Inst --> GhRel["gh_release/ (resolvers/ + utils/)"]
    Inst --> Feat["devcontainer_feature/ (oci_feature + installer)"]

    Utils --> U1["invoker.py (subprocess wrapper)"]
    Utils --> U2["linux_information_desk.py (/etc/os-release, /proc)"]
    Utils --> U3["http.py & github.py (retries + 401 fallback)"]
    Utils --> U4["oci_registry.py (OCI Bearer auth + SHA-256)"]
    Utils --> U5["version.py (package & release version)"]

    Scripts --> BuildSh["build_binary.sh (Containerized PyInstaller)"]

    Tests --> Unit["Offline Unit Tests"]
    Tests --> Harness["helpers.py (Devcontainer CLI Harness)"]
    Tests --> PackTest["test_packaging.py (Local pypiserver)"]
    Tests --> SmokeTest["test_binary_smoke.py (Bare-container binary test)"]
    Tests --> ReadyTest["test_release_readiness.py (Static release guards)"]

    GH --> WFTests["workflows/run-tests.yaml"]
    GH --> WFRel["workflows/release-binaries.yaml"]
    GH --> WFPin["workflows/pinact.yaml"]
    GH --> Dep["dependabot.yml"]
```

---

## 3. Core `nanolayer` Package Architecture

### 3.1 CLI Layer (`nanolayer/__main__.py` & `nanolayer/cli/install.py`)

- **`__main__.py`** defines the root `typer.Typer` application (`pretty_exceptions_show_locals=False, pretty_exceptions_short=False`) and mounts `install_app` under `nanolayer install`.
- When running inside a frozen PyInstaller binary (`sys.frozen` or missing `__file__`), it sets `_TYPER_STANDARD_TRACEBACK=1` so tracebacks render cleanly without inspecting missing source files.
- Eager options `--version` and `--release-version` delegate to `nanolayer/utils/version.py` (`importlib.metadata.version` and GitHub tag/release lookup against `mamanakis/nanolayer`).
- **`cli/install.py`** maps each subcommand (`apt-get`, `apt`, `aptitude`, `apk`, `dnf`, `gh-release`, `devcontainer-feature`) directly to its installer class:
  - Package and binary arguments are comma-separated strings split with `.split(",")`.
  - `devcontainer-feature` validates repeatable `--option` and `--env` flags via `_validate_args` (`key=value` required) and strips surrounding matching double quotes via `_key_val_arg_to_dict`.

### 3.2 Installer Modules (`nanolayer/installers/`)

| Installer | Target Environment | Key Mechanism | Why Structured This Way |
|---|---|---|---|
| **`apt`, `apt_get`, `aptitude`** | Debian / Ubuntu | Shares `apt_install_session()` / `AptInstallSession` (`apt_common.py`) to snapshot `/var/lib/apt/lists`, track temporary packages and PPAs, and roll back in `finally`. | All three Debian frontends share identical cache and PPA lifecycle hazards; centralizing session state avoids drift and guarantees rollback on error. |
| **`apk`** | Alpine Linux | Preserves and restores `/var/cache/apk` around `apk add`. | Keeps Alpine layers minimal without breaking pre-existing cache state if the base image already had one. |
| **`dnf`** | RHEL / Fedora / Alma / Rocky / CentOS / Universal Blue | Validates distro via `DnfInstaller.is_rhel_or_fedora_like()` (`/etc/os-release` `ID` / `ID_LIKE`), runs `dnf install -y`, and always executes `dnf clean all` (including on failure). | Prevents silent mis-execution on non-RPM distros and ensures failed installs do not leave behind DNF metadata caches. |
| **`gh_release`** | Any Linux (`glibc` or `musl`) | Three-stage pipeline: `ReleaseResolver` -> `AssetResolver` -> `BinaryResolver` + `Archive` / `CompressedFile` utilities. | Separating tag resolution, filename filtering, and archive extraction makes complex heuristics independently testable offline. |
| **`devcontainer_feature`** | Any Linux container | `OCIFeature` downloads/extracts the OCI layer via `OCIRegistry`; `OCIFeatureInstaller` merges option defaults, resolves `_REMOTE_USER`, propagates `NANOLAYER_*` settings, runs `install.sh`, and writes `/etc/profile.d/nanolayer-<id>.sh`. | Allows Dev Container Features to be consumed standalone inside plain Dockerfiles without requiring the Node-based `@devcontainers/cli` at image build time. |

### 3.3 Key Installer Internals

#### APT Session & Rollback (`nanolayer/installers/apt_common.py`)

- **Snapshot before mutation**: When `preserve_apt_list=True` (default), `apt_install_session()` backs up `/var/lib/apt/lists` (`cp -p -R`) into a `TemporaryDirectory` before yielding `AptInstallSession`. Restore is never attempted unless the backup succeeded, and is skipped when `--no-preserve-apt-list` is passed.
- **Idempotent temporary packages**: `ensure_temporary_package()` checks `dpkg -s` first so pre-installed packages are never purged during cleanup.
- **Safe PPA lifecycle**: `add_ppas()` warns and skips on non-Ubuntu distros unless `--force-ppas-on-non-ubuntu` is set; installs `software-properties-common` (plus `python3-launchpadlib` on Debian) as temporary packages; adds each PPA with `add-apt-repository -y --no-update`; and runs a single `apt-get update -y` afterward so a failed index refresh cannot lose tracked additions.
- **Reverse-order cleanup & error preservation**: `cleanup()` runs in `finally` to remove added PPAs in reverse order (unless `--no-clean-ppas`), execute `clean_command` (unless `--no-clean-cache`), always purge temporary helper packages (`apt-get -y purge ... --auto-remove`), and restore `/var/lib/apt/lists` (unless `--no-preserve-apt-list`). If installation succeeded and cleanup failed, it raises `ExceptionGroup("APT cleanup failed", failures)`; if installation failed and cleanup also failed, each cleanup error is attached via `install_error.add_note(...)` so the root cause is never masked.

#### `gh-release` Resolution Pipeline (`nanolayer/installers/gh_release/`)

1. **`ReleaseResolver` (`resolvers/release_resolver.py`)**: Resolves `latest` within the requested tag family (`--release-tag-regex`), excludes drafts and prereleases by default (unless `--prerelease` is passed or no stable release exists in that family), and uses GitHub API metadata via `github_urlopen`.
2. **`AssetResolver` (`resolvers/asset_resolver.py`)**: Filters release asset filenames using `LinuxInformationDesk` architecture/platform detection (`ARCH_REGEX_MAP`, bitness, OS/ABI rules). Rejects explicit GNU/glibc assets on musl targets (Alpine), ranks glibc/neutral assets ahead of musl on glibc hosts, excludes sidecar/package files, and breaks format-only ties in order: `.tar.gz`/`.tgz` > `.zip` > `.tar.xz`/`.txz` > `.tar.bz2`/`.tbz2`.
3. **`BinaryResolver` (`resolvers/binary_resolver.py`) & `utils/`**: Uses `Archive` (`TarArchive`, `ZipArchive`) and magic-byte `CompressedFile` (`ZIPFile`, `BZ2File`, `GZFile`) to inspect archive members, exclude non-binary paths (`etc`, `completions`, `man`, `docs`, `share`), and install executables into `--bin-location` (and multi-file libraries into `--lib-location`).

#### Dev Container Feature Execution (`nanolayer/installers/devcontainer_feature/oci_feature_installer.py`)

- **Privilege & staging**: Checks `LinuxInformationDesk.has_root_privileges()` (raising `NoPremissions` if non-root), downloads and extracts the OCI feature into a `TemporaryDirectory`, and loads `devcontainer-feature.json` via `OCIFeature.load_metadata()`.
- **Remote user resolution**: Resolves `_REMOTE_USER` and `_REMOTE_USER_HOME` in priority order: explicit `--remote-user` -> `vscode` -> `node` -> `codespace` -> UID `1000` -> UID `0` -> current UID.
- **Settings & secret propagation**: Reads `NanolayerSettings` to forward `NANOLAYER_VERBOSE`, `NANOLAYER_FORCE_CLI_INSTALLATION`, `NANOLAYER_PROPAGATE_CLI_LOCATION`, and `NANOLAYER_CLI_LOCATION` (defaulting to `sys.executable` when running as a frozen PyInstaller binary so nested features reuse it). Passes `GITHUB_TOKEN`/`GH_TOKEN` via `Invoker.invoke(..., envs=secret_envs)` so tokens are not printed in the command line.
- **Shell execution & profile persistence**: Runs `./install.sh` via `bash -i +H` (interactive so rc environment variables load, `+H` to disable history expansion, `-x` when verbose). Persists `feature.containerEnv` exports idempotently to `/etc/profile.d/nanolayer-<feature.id>.sh` and optionally executes `feature.entrypoint` when `--invoke-entrypoint` is set.

### 3.4 Shared Utilities (`nanolayer/utils/`)

| Module | Responsibility | Key Design Details |
|---|---|---|
| **`invoker.py`** | Shell command execution | Reconfigures `sys.stdout`/`sys.stderr` to UTF-8 (preventing `UnicodeEncodeError` in ASCII container locales), enforces root privileges (`SUDO_UID` or `os.geteuid() == 0`), sets `HISTFILE=/dev/null` and `DEBIAN_FRONTEND=noninteractive`, invokes `bash` (falling back to `/bin/sh`), and streams `stderr` live while attaching tail `stderr` lines to `InvokerException` on failure. |
| **`linux_information_desk.py`** | Host OS & hardware probing | Parses `/etc/os-release` (`EnvFile`) and `/proc` files (`ProcFile`) without requiring root; normalizes `Architecture`, `Bitness`, and `LinuxReleaseID` (`ID` and `ID_LIKE`). |
| **`http.py` & `github.py`** | Resilient HTTP & GitHub auth | `urlopen_with_retry()` restricts schemes to `http://`/`https://`, retries HTTP `429, 500, 502, 503, 504` and transient network errors with exponential backoff (`0.5 * 2**attempt`, respecting `Retry-After` up to 5s). `github.py` resolves tokens from `GITHUB_TOKEN`/`GH_TOKEN` or `/run/secrets/*` and retries unauthenticated on HTTP `401`. |
| **`oci_registry.py`** | OCI Registry v2 client | Parses OCI refs (`parse_oci`), handles `401` `WWW-Authenticate: Bearer` token exchange (`_attempt_request` / `_generate_token`), verifies downloaded layer blobs against their `sha256:` manifest digest (`HashException` on mismatch), and extracts tarballs safely with `filter="tar"`. |
| **`version.py`** | Self-version reporting | Resolves package version via `importlib.metadata.version("nanolayer")` and release tag against `mamanakis/nanolayer`. |

### 3.5 Runtime Execution Sequence

```mermaid
sequenceDiagram
    actor User as Dockerfile / Shell
    participant CLI as nanolayer/__main__.py
    participant Inst as Installer (apt / dnf / gh_release / feature)
    participant Desk as LinuxInformationDesk
    participant Net as github.py / http.py / oci_registry.py
    participant Sys as Invoker / Filesystem

    User->>CLI: nanolayer install <installer> <args>
    CLI->>Inst: Dispatch subcommand

    alt Package Manager (apt-get / apt / aptitude / apk / dnf)
        Inst->>Desk: Detect distro (OS_RELEASE_PATH)
        Inst->>Sys: Snapshot cache state (e.g., AptInstallSession)
        Inst->>Sys: Execute package install via Invoker
        Inst->>Sys: Restore cache, purge temp PPAs/packages, clean all
    else GitHub Release (gh-release)
        Inst->>Desk: Detect arch, bitness, libc/platform
        Inst->>Net: ReleaseResolver -> resolve tag (retry + 401 fallback)
        Inst->>Net: AssetResolver -> filter & rank release assets
        Inst->>Net: Download selected asset
        Inst->>Sys: BinaryResolver + Archive -> extract & install binaries
    else Dev Container Feature (devcontainer-feature)
        Inst->>Net: OCIRegistry -> Bearer auth, manifest, SHA-256 layer
        Inst->>Sys: Parse devcontainer-feature.json, resolve user & options
        Inst->>Sys: Run install.sh (bash -i +H) & write /etc/profile.d
    end

    Inst-->>CLI: Exit status
    CLI-->>User: Clean container layer
```

---

## 4. Test Harness Architecture (`tests/`)

The repository uses a **four-tier pytest strategy** controlled by explicit markers in `pyproject.toml`:

| Tier | Pytest Marker / Command | Docker? | Network? | Purpose |
|---|---|---|---|---|
| **1. Offline Unit & Readiness** | `-m "not (integration or packaging or binary)"` | No | No | Fast logic tests for CLI, resolvers, HTTP retries, `AptInstallSession`, `DnfInstaller`, `OCIFeatureInstaller`, and `test_release_readiness.py` static guards. |
| **2. Packaging** | `-m packaging` (`tests/test_packaging.py`) | No | PyPI extra index | Builds wheel + sdist into `tmp_path`, verifies `LICENSE` bundling, runs `twine check`, uploads to an ephemeral local `pypiserver`, installs into a fresh venv, and runs `nanolayer --version`. Also verifies clean prerelease tag versions (`0.0.0rc1`). |
| **3. Live & Container Integration** | `-m integration` (`tests/installers/**`, `tests/utils`) | Yes (installers) | Yes | Runs real installers inside target Linux images (`debian`, `ubuntu`, `alpine`, `almalinux`, `rockylinux`) across `linux/amd64` and `linux/arm64`, plus live OCI registry and GitHub `401` fallback checks. |
| **4. Standalone Binary Smoke** | `-m binary` (`tests/test_binary_smoke.py`) | Yes | Yes | Mounts the frozen PyInstaller binary read-only into a bare container (no Python installed) and runs `--version`, distro package install (`apk`/`dnf`/`apt`), `gh-release` (`upx/upx`), and `devcontainer-feature` (`bash-command`). |

### 4.1 Why the Container Harness Uses `@devcontainers/cli` (`tests/helpers.py`)

Instead of maintaining static Dockerfiles for every test case, `execute_current_python_in_container()` dynamically synthesizes a temporary Dev Container Feature (`nanolayer-test-harness`) in a `TemporaryDirectory` and invokes `devcontainer features test`:

1. **Fast path (host site-packages bind mount)**: When the target container image matches the host's Python minor version, host architecture, and is not Alpine (`_needs_native_deps() == False`), the harness bind-mounts both the repo working tree and the host's `site-packages` into `/mnt/<hostname>/...` and sets `PYTHONPATH`. Tests run immediately against local edits with zero `pip install` overhead.
2. **Native/cross-arch path (`_needs_native_deps() == True`)**: For Alpine (musl), non-matching Python images (e.g., `almalinux:9`, `rockylinux:9`), or cross-architecture runs (`linux/arm64` on `amd64`), host binary wheels are incompatible. The generated `install.sh` automatically bootstraps Python 3.12+ and `pip` using the container's native package manager (`apk`, `apt-get`, or `dnf`) and installs runtime dependencies directly from `pyproject.toml`.
3. **Safe `GITHUB_TOKEN` forwarding**: To prevent GitHub API rate limits without baking tokens into Docker layers, the harness writes `GITHUB_TOKEN` to a temporary `.github_token` file in the bind-mounted repo, exports it inside the container's `test_.sh`, and removes it in a `finally` block.

```mermaid
sequenceDiagram
    participant Pytest as pytest (Host)
    participant Helper as tests/helpers.py
    participant Temp as Temp Feature Dir
    participant DevCLI as @devcontainers/cli
    participant Docker as Target Container (amd64 / arm64)

    Pytest->>Helper: execute_current_python_in_container(cmd, image, platform)
    Helper->>Helper: _needs_native_deps(image, platform)
    Helper->>Temp: Generate devcontainer-feature.json, install.sh, scenarios.json, test_.sh
    opt GITHUB_TOKEN present
        Helper->>Helper: Write temporary .github_token in repo mount
    end
    Helper->>DevCLI: DOCKER_DEFAULT_PLATFORM=<plat> devcontainer features test
    DevCLI->>Docker: Start image & bind-mount repo (+ host site-packages if compatible)
    opt Native deps required (Alpine / mismatched Python / cross-arch)
        Docker->>Docker: install.sh bootstraps Python 3.12+ & pip installs pyproject.toml deps
    end
    Docker->>Docker: Execute test_.sh (python3 -m nanolayer install ... && assertions)
    Docker-->>DevCLI: Exit code
    DevCLI-->>Helper: Return code
    Helper->>Helper: finally: unlink .github_token & delete Temp Dir
    Helper-->>Pytest: Assert returncode == 0
```

---

## 5. Standalone Binary Build Architecture (`scripts/build_binary.sh`)

`scripts/build_binary.sh` is the single entry point used by local developers, `run-tests.yaml`, and `release-binaries.yaml` to build standalone binaries inside a clean container:

- **Target compatibility**:
  - `glibc` targets build inside `quay.io/pypa/manylinux_2_28_{x86_64,aarch64}` (using `uv` to provision a managed Python 3.14 venv) so the resulting binary links against an older `glibc` baseline and runs across modern Debian, Ubuntu, and RHEL/Fedora distros.
  - `musl` targets build inside `python:3.14-alpine` for native Alpine compatibility.
- **Isolated PyInstaller install**: Builds the wheel (`python -m build --wheel`), installs `"${whl}[binary]"` (pulling only runtime deps + `pyinstaller` from `pyproject.toml`), and runs `pyinstaller --onefile --collect-all nanolayer --copy-metadata nanolayer --specpath build`.
- **Clean-tag guard**: When `GITHUB_REF_TYPE=tag`, the script executes `./dist/$BINARY_NAME --version` and aborts if the version contains `.dev` or `+` (preventing dirty or untagged builds from being published).

---

## 6. GitHub Actions Workflows & CI/CD Architecture

The repository consolidates automation into three focused workflows under `.github/workflows/`, plus `.github/dependabot.yml`.

### 6.1 Workflow Responsibilities

| Workflow | Triggers | Purpose & Key Design Choices |
|---|---|---|
| **`run-tests.yaml`** (`Tests`) | `pull_request`, `push` (`main`), `workflow_dispatch` (`stage`) | Primary CI gate. Uses `dorny/paths-filter` (`changes` job) so docs-only PRs skip expensive test runs, while `workflow_dispatch` bypasses path filtering and lets maintainers re-run individual stages (`all`, `lint-unit`, `packaging-registry`, `integration`, `binary`). |
| **`release-binaries.yaml`** (`Release Binaries`) | `push` (`tags: v*`), `workflow_dispatch` | Builds all 4 Linux target triples on **native** `ubuntu-24.04` (`x86_64`) and `ubuntu-24.04-arm` (`aarch64`) runners (avoiding QEMU emulation overhead), smoke-tests every archive in a matching bare container (`ubuntu:24.04`, `debian:bookworm-slim`, `alpine:3.21`), and publishes a GitHub Release via `softprops/action-gh-release` (auto-flagging prereleases when the tag contains `-`). No PyPI upload is performed; this fork distributes binaries directly via GitHub Releases. |
| **`pinact.yaml`** (`Pin GitHub Actions`) | `pull_request` (`.github/workflows/**`), monthly `schedule`, `workflow_dispatch` | Enforces SHA-pinned actions (`pinact run --check`) on PRs and opens/updates an automated `chore/pinact-update` PR monthly (`pinact run -u`) using `PINACT_TOKEN`. |
| **`dependabot.yml`** | Monthly schedule | Opens PRs for `pip` (`pyproject.toml`) and `github-actions` updates. |

### 6.2 CI & Release Pipeline Flow

```mermaid
flowchart TB
    subgraph CI ["run-tests.yaml (PR / push main / manual stage)"]
        direction TB
        TrigCI["Trigger: PR / push main / workflow_dispatch"] --> Filter["changes (dorny/paths-filter)"]
        Filter -->|"relevant_files or stage=lint-unit"| Lint["lint-and-typecheck (Py 3.12: ruff + mypy)"]
        Filter -->|"relevant_files or stage=lint-unit"| UnitJ["unit-tests (Py 3.12, 3.13, 3.14)"]
        Filter -->|"relevant_files or stage=packaging-registry"| PackJ["packaging-test (Py 3.12, 3.14)"]
        Filter -->|"relevant_files or stage=packaging-registry"| RegJ["registry-integration (tests/utils)"]
        Filter -->|"relevant_files or stage=integration"| IntJ["run-tests (Docker + QEMU arm64:<br/>pkg-managers & gh-release-and-feature)"]
        Filter -->|"main / packaging_files / stage=binary"| BinJ["binary-smoke-test (Bookworm build + bare-container smoke)"]
    end

    subgraph REL ["release-binaries.yaml (v* tag / manual)"]
        direction TB
        TrigRel["Trigger: push tag v* / workflow_dispatch"] --> BuildM["build matrix (4 native runners:<br/>x86_64 & aarch64 x gnu & musl)"]
        BuildM -->|"upload binary-*.tgz"| SmokeM["smoke-test matrix (4 bare containers:<br/>ubuntu, debian, alpine x2)"]
        SmokeM -->|"all 4 pass & refs/tags/*"| PubRel["publish-release (softprops/action-gh-release)<br/>prerelease if tag contains '-'"]
    end

    subgraph SEC ["pinact.yaml (Supply-Chain Guard)"]
        direction TB
        TrigPin["PR on .github/workflows/**"] --> CheckPin["check-pinned (pinact run --check)"]
        SchedPin["Monthly cron / manual"] --> UpdPin["update-pinned (pinact run -u -> PR)"]
    end
```

---

## 7. Versioning, Packaging & Cross-Platform Conventions

- **Dynamic versioning**: `pyproject.toml` declares `dynamic = ["version"]` backed by `setuptools-scm`. Clean Git tags (e.g., `v0.6.0`, `v0.0.0-rc1`) resolve to PEP 440 versions (`0.6.0`, `0.0.0rc1`) without hardcoding version strings in source files.
- **Type safety & packaging**: `nanolayer/py.typed` is included via `[tool.setuptools.package-data]` and verified by `tests/test_release_readiness.py`.
- **Line-ending discipline**: Because contributors may work on Windows, `tests/test_release_readiness.py` explicitly asserts that `scripts/build_binary.sh` and `.devcontainer/setup.sh` retain LF (`\n`) line endings so Linux containers never fail with `CRLF` shebang errors.
