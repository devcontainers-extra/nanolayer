import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "packages,additional_flags,test_command,image,expected_result,docker_platform",
    [
        (
            "neovim",
            "--ppas ppa:neovim-ppa/stable",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/base:ubuntu-24.04",
            0,
            "linux/amd64",
        ),
        (
            "neovim",
            "",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/python:3.14-bookworm",
            0,
            "linux/amd64",
        ),
        (
            "neovim",
            "",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/python:3.14-bookworm",
            0,
            "linux/arm64",
        ),
    ],
)
def test_apt_get_install(
    packages: str,
    additional_flags: str,
    test_command: str,
    image: str,
    expected_result: int,
    docker_platform: str,
) -> None:
    ppa_purge_assert = (
        '( [ "$HAD_SPC" = "1" ] || ! dpkg -s software-properties-common >/dev/null 2>&1 ) && '
        if "--ppas" in additional_flags
        else ""
    )
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f'PYTHON_BIN="$(command -v python3)" && '
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f'if dpkg -s software-properties-common >/dev/null 2>&1; then HAD_SPC=1; else HAD_SPC=0; fi && '
        f'BEFORE_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'$SUDO env PATH="$PATH" GITHUB_TOKEN="${{GITHUB_TOKEN:-}}" PYTHONPATH={pythonpath} '
        f'"$PYTHON_BIN" -m nanolayer install apt-get {packages} {additional_flags} && '
        f'AFTER_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'[ "$BEFORE_LISTS" = "$AFTER_LISTS" ] && {ppa_purge_assert}{test_command}'
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )


def test_apt_get_rollback_on_failure() -> None:
    image = "mcr.microsoft.com/devcontainers/python:3.14-bookworm"
    docker_platform = "linux/amd64"
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f'PYTHON_BIN="$(command -v python3)" && '
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f'BEFORE_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'BEFORE_SOURCES="$(ls -A /etc/apt/sources.list.d 2>/dev/null || true)" && '
        f'if $SUDO env PATH="$PATH" PYTHONPATH={pythonpath} '
        f'"$PYTHON_BIN" -m nanolayer install apt-get nanolayer-nonexistent-pkg-xyz987; then exit 1; fi && '
        f'AFTER_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'AFTER_SOURCES="$(ls -A /etc/apt/sources.list.d 2>/dev/null || true)" && '
        f'[ "$BEFORE_LISTS" = "$AFTER_LISTS" ] && '
        f'[ "$BEFORE_SOURCES" = "$AFTER_SOURCES" ]'
    )

    assert 0 == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )
