# Nanolayer CLI

`nanolayer` helps keep container layers as small as possible by automatically cleaning up package manager caches, temporary PPA dependencies, and installation leftovers within a single `RUN` layer.

## Installation

### Standalone Binary (Recommended for Dockerfiles & Devcontainer Features)

Prebuilt standalone Linux binaries are published on [GitHub Releases](https://github.com/mamanakis/nanolayer/releases) for both `glibc` (Debian, Ubuntu, RHEL/Fedora, etc.) and `musl` (Alpine) across `x86_64` and `aarch64`:

| Target Triple | Architecture | Libc / Distro |
|:---|:---|:---|
| `nanolayer-x86_64-unknown-linux-gnu.tgz` | `x86_64` (`amd64`) | `glibc` (Debian, Ubuntu, RHEL, etc.) |
| `nanolayer-x86_64-unknown-linux-musl.tgz` | `x86_64` (`amd64`) | `musl` (Alpine) |
| `nanolayer-aarch64-unknown-linux-gnu.tgz` | `aarch64` (`arm64`) | `glibc` (Debian, Ubuntu, RHEL, etc.) |
| `nanolayer-aarch64-unknown-linux-musl.tgz` | `aarch64` (`arm64`) | `musl` (Alpine) |

## Why Nanolayer?

Standard `apt-get` commands leave package index lists in `/var/lib/apt/lists` unless manually cleaned:

```dockerfile
FROM python:3.14-slim-bookworm

RUN apt-get -y update && apt-get install -y --no-install-recommends htop
```
Layer size: **~22 MB**

With `nanolayer`, previous cache states are preserved and restored automatically, and temporary PPA packages (such as `software-properties-common`) are purged once installation finishes:

```dockerfile
FROM python:3.14-slim-bookworm

RUN uname_m="$(uname -m)" && \
    case "$uname_m" in \
      x86_64) arch="x86_64" ;; \
      aarch64|arm64) arch="aarch64" ;; \
      *) echo "Unsupported arch: $uname_m" >&2; exit 1 ;; \
    esac && \
    curl -sfL "https://github.com/mamanakis/nanolayer/releases/latest/download/nanolayer-${arch}-unknown-linux-gnu.tgz" | tar fxvz - -C /tmp && \
    chmod 755 /tmp/nanolayer && \
    /tmp/nanolayer install apt-get htop && \
    rm /tmp/nanolayer
```
Layer size: **~1.6 MB**

## Supported Installers & CLI Usage

### 1. GitHub Releases (`gh-release`)

Automatically resolves the latest (or specified) release tag, selects the matching Linux architecture/libc asset, extracts archives or compressed binaries, and installs executables to `/usr/local/bin` (and multi-file libraries to `/usr/local/lib`):

```shell
# Install a single binary from the latest stable GitHub release
nanolayer install gh-release cli/cli gh

# Install multiple binaries from a single release archive
nanolayer install gh-release bufbuild/buf buf,protoc-gen-buf-lint

# Pin version, allow prereleases, or filter tags/assets via regex
nanolayer install gh-release bitwarden/clients bw \
  --release-tag-regex 'cli\-' \
  --asset-regex '^bw-oss-' \
  --version latest \
  --force
```

Key options:
- `--version TEXT`: Release version to install (default: `latest`).
- `--prerelease / --no-prerelease`: Allow pre-release versions when resolving `latest` (default: `--no-prerelease`).
- `--release-tag-regex TEXT`: Filter Git tags / release names by regex.
- `--asset-regex TEXT`: Filter release asset filenames by regex.
- `--bin-location TEXT`: Target binary directory (default: `/usr/local/bin`).
- `--lib-location TEXT`: Target library directory for multi-file archives (default: `/usr/local/lib`).
- `--lib-name TEXT`: Subdirectory name under `--lib-location` (defaults to the first binary name).
- `--force`: Overwrite existing target binaries/libraries.
- `--no-filter-assets-by-architecture` / `--no-filter-assets-by-platform` / `--no-filter-assets-by-misc` / `--no-filter-assets-by-bitness`: Disable specific built-in asset filters.

`latest` looks only in the requested tag family. By default it selects the latest
stable candidate, and only falls back to a prerelease when no stable release has
ever been published in that tag family. `--prerelease` includes prereleases in
the candidates even when stable releases exist; an explicit prerelease version pin
does not require it. Git tags can only be checked by name; GitHub release
metadata is used to exclude drafts and, for stable `latest`, prereleases.

`--asset-regex` narrows filenames; even a unique match must pass enabled checks.
`--no-filter-assets-by-architecture` disables architecture checks and preferences;
`--no-filter-assets-by-bitness` disables explicit bitness checks;
`--no-filter-assets-by-platform` disables OS and ABI checks and platform, ABI, and
distro preferences; `--no-filter-assets-by-misc` disables sidecar and package
exclusions (it does not add support for installing packages). Use these switches
only if you have independently verified the selected asset.

Bare `arm` is not treated as ARM64. Explicit GNU/glibc names are rejected on
known musl targets, including Alpine. On glibc, a musl label alone does not prove
a dynamic musl dependency, so such builds remain eligible but rank behind
matching glibc or ABI-neutral names. Unmarked Linux payloads and portable scripts
remain eligible when no marker rules them out; absence of a marker is not proof
of compatibility or static linking. Selection uses filenames, not an ELF or
archive-content compatibility check.

On format-only ties for the same target stem, `.tar.gz`/`.tgz` is preferred,
followed by `.zip`, `.tar.xz`/`.txz`, and `.tar.bz2`/`.tbz2`. Variants (for
example baseline, profiling, or FIPS) are not ranked. If multiple variants
survive, use `--asset-regex` to name the intended asset. Multiple executable names in one command must come
from a single archive; nanolayer checks the archive for those members. If
filenames indicate separate components, install them in separate commands, or
use `--asset-regex` to point to a verified shared archive if one exists.

### 2. Debian / Ubuntu Packages (`apt-get`, `apt`, `aptitude`)

Installs packages with `--no-install-recommends` (for `apt-get` and `apt`), cleans archives, removes temporary PPAs and PPA helper packages, and restores `/var/lib/apt/lists` to its pre-run state by default:

```shell
nanolayer install apt-get jq,curl
nanolayer install apt neovim --ppas ppa:neovim-ppa/stable
nanolayer install aptitude neovim --ppas ppa:neovim-ppa/stable --force-ppas-on-non-ubuntu
```

Key options:
- `--ppas TEXT`: Comma-separated list of PPAs to add before installing.
- `--force-ppas-on-non-ubuntu / --no-force-ppas-on-non-ubuntu`: Allow PPA installation on non-Ubuntu Debian derivatives (default: `--no-force-ppas-on-non-ubuntu`).
- `--clean-ppas / --no-clean-ppas`: Remove added PPAs after installation completes (default: `--clean-ppas`; temporary PPA helper packages are always purged).
- `--clean-cache / --no-clean-cache`: Clean downloaded package archives during session cleanup (default: `--clean-cache`).
- `--preserve-apt-list / --no-preserve-apt-list`: Snapshot and restore `/var/lib/apt/lists` to its pre-run state (default: `--preserve-apt-list`).

### 3. Alpine Packages (`apk`)

Installs packages cleanly on Alpine Linux while preserving and restoring `/var/cache/apk`:

```shell
nanolayer install apk bash,jq,ca-certificates
```

### 4. RHEL / Fedora Packages (`dnf`)

Installs packages cleanly on RHEL/Fedora-like Linux distributions (RHEL, Fedora, CentOS, Rocky Linux, AlmaLinux, Universal Blue, etc.) and always cleans caches via `dnf clean all`:

```shell
nanolayer install dnf jq,curl
```

### 5. Dev Container Features (`devcontainer-feature`)

Downloads, configures, and runs any OCI-published [Dev Container Feature](https://containers.dev/features) directly inside a Dockerfile or container:

```shell
nanolayer install devcontainer-feature ghcr.io/devcontainers-extra/features/bash-command:1.0.0 \
  --option command="echo hello" \
  --remote-user vscode \
  --env CUSTOM_ENV="value" \
  --verbose
```

Key options:
- `--option key=value`: Feature option override (repeatable; defaults from `devcontainer-feature.json` are applied automatically).
- `--env key=value`: Extra environment variable passed to `install.sh` (repeatable).
- `--remote-user TEXT`: Target non-root user (auto-detects `vscode`, `node`, `codespace`, UID `1000`, or `root` if omitted).
- `--invoke-entrypoint`: Execute the feature's `entrypoint` script immediately after installation.
- `--verbose`: Run feature `install.sh` with `bash -x`.

### Version Flags

```shell
nanolayer --version          # Installed package version
nanolayer --release-version  # Corresponding GitHub release tag (e.g. v0.6.0)
```

## Environment Variables

| Variable | Description |
|:---|:---|
| `GITHUB_TOKEN` / `GH_TOKEN` | Optional GitHub token used to authenticate GitHub API and asset download requests (avoids unauthenticated rate limits). `GITHUB_TOKEN` takes precedence over `GH_TOKEN`. |
| `NANOLAYER_VERBOSE` | Set to `1` to enable verbose `bash -x` execution during `devcontainer-feature` installations. |
| `NANOLAYER_PROPAGATE_CLI_LOCATION` | Propagate `NANOLAYER_CLI_LOCATION` to child feature scripts so nested features reuse the existing binary (default: `1`). |
| `NANOLAYER_CLI_LOCATION` | Explicit path to a `nanolayer` binary to expose to nested feature scripts. |
| `NANOLAYER_FORCE_CLI_INSTALLATION` | Force nested feature scripts to download a fresh `nanolayer` binary even if one is already present. |

## Development & Testing

For an in-depth overview of the package structure, installer internals, test harness, and CI/CD workflows, see [docs/architecture.md](docs/architecture.md).

Use the provided `.devcontainer` or a Linux host with Python 3.12+. The unit suite needs neither Docker nor network access after dependency installation. The Docker-backed checks also need Docker, Buildx/QEMU, and `@devcontainers/cli`.

```shell
# Install in editable mode with dev dependencies
python3 -m pip install --no-build-isolation -e '.[dev]'

# Run the offline unit suite (after dependencies are installed)
python3 -m pytest -m 'not (integration or packaging or binary)'

# Run live registry and Docker-backed installer checks
python3 -m pytest -m integration

# Run packaging validation (build + twine check + local pypiserver install)
python3 -m pytest -m packaging -v tests/test_packaging.py

# Build & smoke-test the standalone PyInstaller binary in a bare container
python3 -m pytest -m binary -v tests/test_binary_smoke.py
```
