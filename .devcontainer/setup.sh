#!/usr/bin/env bash
set -euo pipefail
set -x

# 1. Install Dev Container CLI
npm install -g @devcontainers/cli

# 2. Install nanolayer in editable mode with dev & PyInstaller tooling
python3 -m pip install --upgrade pip
python3 -m pip install setuptools wheel packaging setuptools-scm pyinstaller
python3 -m pip install --no-build-isolation -e '.[dev]'

# 3. Register multi-arch binfmt handlers via tonistiigi/binfmt only if missing
if command -v docker >/dev/null 2>&1; then
  if [ ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]; then
    docker run --privileged --rm tonistiigi/binfmt --install all
  fi
  docker buildx inspect --bootstrap >/dev/null 2>&1 || true
fi