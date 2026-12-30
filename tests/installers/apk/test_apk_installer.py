import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "packages,test_command,image,expected_result,docker_platform",
    [
        (
            "jq,curl",
            "jq --version && curl --version",
            "python:3.14-alpine",
            0,
            "linux/amd64",
        ),
        (
            "bash",
            "which bash",
            "python:3.14-alpine",
            0,
            "linux/arm64",
        ),
    ],
)
def test_apk_install(
    packages: str,
    test_command: str,
    image: str,
    expected_result: int,
    docker_platform: str,
) -> None:
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f'BEFORE_CACHE="$(ls -A /var/cache/apk 2>/dev/null || true)" && '
        f"PYTHONPATH={pythonpath} python3 -m nanolayer install apk {packages} && "
        f'AFTER_CACHE="$(ls -A /var/cache/apk 2>/dev/null || true)" && '
        f'[ "$BEFORE_CACHE" = "$AFTER_CACHE" ] && '
        f"{test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )
