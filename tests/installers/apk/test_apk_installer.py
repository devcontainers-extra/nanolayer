import pytest
from helpers import execute_current_python_in_container, get_container_repo_dir


@pytest.mark.parametrize(
    "packages,test_command,image,expected_result,docker_platform",
    [
        (
            "bash",
            "which bash",
            "python:3.14-alpine",
            0,
            "linux/amd64",
        ),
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
    container_repo_dir = get_container_repo_dir()
    full_test_command = (
        f"PYTHONPATH={container_repo_dir} python3 -m nanolayer install apk {packages} "
        f"&& {test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )