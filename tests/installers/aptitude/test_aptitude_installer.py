import pytest
from helpers import execute_current_python_in_container, get_container_repo_dir


@pytest.mark.parametrize(
    "packages,ppas,test_command,image,expected_result,docker_platform",
    [
        (
            "neovim",
            "ppa:neovim-ppa/stable",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/base:ubuntu-24.04",
            0,
            "linux/amd64",
        ),
        (
            "neovim",
            "ppa:neovim-ppa/stable",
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
def test_aptitude_install(
    packages: str,
    ppas: str,
    test_command: str,
    image: str,
    expected_result: int,
    docker_platform: str,
) -> None:
    ppas_cmd = f" --ppas {ppas} " if ppas else ""
    container_repo_dir = get_container_repo_dir()
    full_test_command = (
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f"$SUDO env PYTHONPATH={container_repo_dir} python3 -m nanolayer install aptitude "
        f"{packages} {ppas_cmd} && {test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )