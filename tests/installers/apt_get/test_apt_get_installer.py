import pytest
from helpers import execute_current_python_in_container, get_container_repo_dir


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
            "--ppas ppa:neovim-ppa/stable",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/python:3.14-bookworm",  # debian based
            0,
            "linux/amd64",
        ),
        (
            "neovim",
            "--ppas ppa:neovim-ppa/stable --force-ppas-on-non-ubuntu",
            "nvim --version",
            "mcr.microsoft.com/devcontainers/python:3.14-bookworm",  # debian based
            1,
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
    container_repo_dir = get_container_repo_dir()
    full_test_command = (
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f"$SUDO env PYTHONPATH={container_repo_dir} python3 -m nanolayer install apt-get "
        f"{packages} {additional_flags} && {test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )