import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

pytestmark = pytest.mark.integration

DEBIAN_IMAGE = "mcr.microsoft.com/devcontainers/python:3.14-bookworm"
ALPINE_IMAGE = "python:3.14-alpine"


@pytest.mark.parametrize(
    "test_command,expected_result,image,repo,target,flags,docker_platform",
    [
        (  # Debian amd64 standard tar.gz
            "gh --version",
            0,
            DEBIAN_IMAGE,
            "cli/cli",
            "gh",
            "",
            "linux/amd64",
        ),
        (  # Alpine amd64 musl
            "argocd --help",
            0,
            ALPINE_IMAGE,
            "argoproj/argo-cd",
            "argocd",
            "",
            "linux/amd64",
        ),
        (  # Debian arm64 QEMU cross-arch
            "argocd --help",
            0,
            DEBIAN_IMAGE,
            "argoproj/argo-cd",
            "argocd",
            "",
            "linux/arm64",
        ),
        (  # Non-tar .gz extraction
            "chisel --version",
            0,
            DEBIAN_IMAGE,
            "jpillora/chisel",
            "chisel",
            "",
            "linux/amd64",
        ),
        (  # --release-tag-regex + --asset-regex
            "bw --version",
            0,
            DEBIAN_IMAGE,
            "bitwarden/clients",
            "bw",
            r"--release-tag-regex 'cli\-' --asset-regex '^bw-oss-'",
            "linux/amd64",
        ),
    ],
)
def test_gh_release_install(
    test_command: str,
    expected_result: int,
    image: str,
    repo: str,
    target: str,
    flags: str,
    docker_platform: str,
) -> None:
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f'PYTHON_BIN="$(command -v python3)" && '
        f"if command -v sudo >/dev/null 2>&1; then SUDO=sudo; else SUDO=; fi && "
        f'$SUDO env PATH="$PATH" GITHUB_TOKEN="${{GITHUB_TOKEN:-}}" PYTHONPATH={pythonpath} '
        f'"$PYTHON_BIN" -m nanolayer install gh-release {repo} {target} {flags} '
        f"&& {test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )
