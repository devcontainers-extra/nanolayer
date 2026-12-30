import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "packages,ppas,test_command,image,expected_result,docker_platform",
    [
        (
            "neovim",
            "",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/python:3.14-bookworm",
            0,
            "linux/amd64",
        ),
    ],
)
def test_aptitude_install(
    packages: str,
    ppas: str,
    test_command: str,
    image: str,
    expected_result: int,
    docker_platform: str,
) -> None:
    ppas_cmd = f" --ppas {ppas} " if ppas else ""
    ppa_purge_assert = (
        '( [ "$HAD_SPC" = "1" ] || ! dpkg -s software-properties-common >/dev/null 2>&1 ) && '
        if ppas
        else ""
    )
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f'PYTHON_BIN="$(command -v python3)" && '
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f'if dpkg -s software-properties-common >/dev/null 2>&1; then HAD_SPC=1; else HAD_SPC=0; fi && '
        f'BEFORE_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'$SUDO env PATH="$PATH" GITHUB_TOKEN="${{GITHUB_TOKEN:-}}" PYTHONPATH={pythonpath} '
        f'"$PYTHON_BIN" -m nanolayer install aptitude {packages} {ppas_cmd} && '
        f'AFTER_LISTS="$(ls -A /var/lib/apt/lists 2>/dev/null || true)" && '
        f'[ "$BEFORE_LISTS" = "$AFTER_LISTS" ] && {ppa_purge_assert}{test_command}'
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )
