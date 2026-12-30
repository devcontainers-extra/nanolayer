#!/usr/bin/env bash
set -euo pipefail

CONTAINER_IMAGE="${CONTAINER_IMAGE:-python:3.14-slim-bookworm}"
BINARY_NAME="${BINARY_NAME:-nanolayer}"
TRIPLE_TARGET="${TRIPLE_TARGET:-}"
WORKSPACE="${GITHUB_WORKSPACE:-$PWD}"

docker run --rm \
  -v "${WORKSPACE}:/work" \
  -w /work \
  -e BINARY_NAME="${BINARY_NAME}" \
  -e TRIPLE_TARGET="${TRIPLE_TARGET}" \
  -e GITHUB_REF_TYPE="${GITHUB_REF_TYPE:-}" \
  "${CONTAINER_IMAGE}" sh -eu -c '
    if [ -x /opt/python/cp314-cp314/bin/python ]; then
      /opt/python/cp314-cp314/bin/pip install --no-cache-dir uv
      /opt/python/cp314-cp314/bin/uv venv --python 3.14 --python-preference only-managed --seed /tmp/py-venv
      export PATH="/tmp/py-venv/bin:$PATH"
    fi
    if command -v apk >/dev/null 2>&1; then
      apk add --no-cache git binutils build-base
    elif command -v apt-get >/dev/null 2>&1; then
      apt-get update
      apt-get install -y --no-install-recommends git binutils
    fi

    git config --global --add safe.directory /work

    python -m pip install --upgrade pip build

    rm -rf dist build
    python -m build --wheel
    for whl in dist/*.whl; do python -m pip install "${whl}[binary]"; done
    pyinstaller \
      --onefile \
      --name "$BINARY_NAME" \
      --collect-all nanolayer \
      --copy-metadata nanolayer \
      --specpath build \
      --clean \
      nanolayer/__main__.py

    BUILT_VERSION="$("./dist/$BINARY_NAME" --version)"
    echo "Built $BINARY_NAME version: $BUILT_VERSION"
    if [ "$GITHUB_REF_TYPE" = "tag" ]; then
      case "$BUILT_VERSION" in
        *.dev*|*+*)
          echo "Error: tag build produced non-clean version: $BUILT_VERSION" >&2
          exit 1
          ;;
      esac
    fi
    if [ -n "$TRIPLE_TARGET" ]; then
      tar -zcvf "dist/${BINARY_NAME}-${TRIPLE_TARGET}.tgz" -C dist "$BINARY_NAME"
    fi
  '
