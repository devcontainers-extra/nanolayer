import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

pytestmark = pytest.mark.integration

DEBIAN_IMAGE = "mcr.microsoft.com/devcontainers/python:3.14-bookworm"


def test_devcontainer_feature_install() -> None:
    pythonpath = get_container_pythonpath(
        image=DEBIAN_IMAGE, docker_platform="linux/amd64"
    )
    marker_file = "/tmp/nanolayer-feature-check.txt"
    feature_ref = "ghcr.io/devcontainers-extra/features/bash-command:1.0.0"
    full_test_command = (
        f'PYTHON_BIN="$(command -v python3)" && '
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f"$SUDO rm -f {marker_file} && "
        f'$SUDO env PATH="$PATH" GITHUB_TOKEN="${{GITHUB_TOKEN:-}}" PYTHONPATH={pythonpath} '
        f'"$PYTHON_BIN" -m nanolayer install devcontainer-feature {feature_ref} '
        f"--remote-user vscode --env GREETING=hello-nanolayer "
        f'--option "command=printenv _REMOTE_USER GREETING > {marker_file}" && '
        f'grep -qx "vscode" {marker_file} && '
        f'grep -qx "hello-nanolayer" {marker_file} && '
        f"$SUDO rm -f {marker_file} && "
        f"! find /tmp -maxdepth 2 -name devcontainer-feature.json 2>/dev/null | grep -q ."
    )

    assert 0 == execute_current_python_in_container(
        test_command=full_test_command,
        image=DEBIAN_IMAGE,
        docker_platform="linux/amd64",
    )
