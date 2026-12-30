from pathlib import Path
from unittest.mock import patch

import pytest
from helpers import execute_current_python_in_container, get_container_pythonpath

from nanolayer.installers.dnf.dnf_installer import DnfInstaller
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


@pytest.mark.parametrize(
    "os_release_content,expected",
    [
        ('ID=fedora\nVERSION_ID=41\n', True),
        ('ID="rhel"\nID_LIKE="fedora"\n', True),
        ('ID="rhel"\n', True),
        ('ID="centos"\nID_LIKE="rhel fedora"\n', True),
        ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', True),
        ('ID="almalinux"\nID_LIKE="rhel centos fedora"\n', True),
        ('ID="bluefin"\nID_LIKE="fedora"\n', True),
        ('ID=ubuntu\nID_LIKE=debian\n', False),
        ('ID=debian\n', False),
        ('ID=alpine\n', False),
        ('ID=arch\n', False),
    ],
)
def test_is_rhel_or_fedora_like(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    os_release_content: str,
    expected: bool,
) -> None:
    os_release_file = tmp_path / "os-release"
    os_release_file.write_text(os_release_content, encoding="utf-8")
    monkeypatch.setattr(LinuxInformationDesk, "OS_RELEASE_PATH", str(os_release_file))

    assert DnfInstaller.is_rhel_or_fedora_like() is expected


def test_dnf_install_invokes_install_and_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(DnfInstaller, "is_rhel_or_fedora_like", classmethod(lambda cls: True))
    invoked_commands: list[str] = []

    def fake_invoke(command: str, **kwargs: object) -> str:
        invoked_commands.append(command)
        return ""

    monkeypatch.setattr(Invoker, "invoke", staticmethod(fake_invoke))

    DnfInstaller.install(["jq", " curl "])

    assert invoked_commands == [
        "dnf install -y jq curl",
        "dnf clean all",
    ]


def test_dnf_install_cleans_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(DnfInstaller, "is_rhel_or_fedora_like", classmethod(lambda cls: True))
    invoked_commands: list[str] = []

    def fake_invoke(command: str, **kwargs: object) -> str:
        invoked_commands.append(command)
        if command.startswith("dnf install"):
            raise Invoker.InvokerException(command=command, error="boom")
        return ""

    monkeypatch.setattr(Invoker, "invoke", staticmethod(fake_invoke))

    with pytest.raises(Invoker.InvokerException):
        DnfInstaller.install(["nonexistent-pkg"])

    assert invoked_commands == [
        "dnf install -y nonexistent-pkg",
        "dnf clean all",
    ]


def test_dnf_install_rejects_unsupported_distro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        DnfInstaller, "is_rhel_or_fedora_like", classmethod(lambda cls: False)
    )

    with pytest.raises(AssertionError, match="RHEL/Fedora-like"):
        DnfInstaller.install(["jq"])


def test_dnf_install_rejects_empty_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(DnfInstaller, "is_rhel_or_fedora_like", classmethod(lambda cls: True))

    with pytest.raises(ValueError, match="packages cannot be empty"):
        DnfInstaller.install(["", "  "])


def test_cli_install_dnf_command() -> None:
    pytest.importorskip("typer")
    pytest.importorskip("pydantic_settings")
    from typer.testing import CliRunner

    from nanolayer.cli.install import app as install_app

    runner = CliRunner()
    with patch.object(DnfInstaller, "install") as mock_install:
        result = runner.invoke(install_app, ["dnf", "jq,curl"])

    assert result.exit_code == 0
    mock_install.assert_called_once_with(packages=["jq", "curl"])


@pytest.mark.integration
@pytest.mark.parametrize(
    "packages,test_command,image,expected_result,docker_platform",
    [
        (
            "jq,which",
            "jq --version && which jq",
            "almalinux:9",
            0,
            "linux/amd64",
        ),
        (
            "jq",
            "jq --version",
            "rockylinux:9",
            0,
            "linux/amd64",
        ),
    ],
)
def test_dnf_install_integration(
    packages: str,
    test_command: str,
    image: str,
    expected_result: int,
    docker_platform: str,
) -> None:
    pythonpath = get_container_pythonpath(image=image, docker_platform=docker_platform)
    full_test_command = (
        f"PYTHONPATH={pythonpath} python3 -m nanolayer install dnf {packages} && "
        f"{test_command}"
    )

    assert expected_result == execute_current_python_in_container(
        test_command=full_test_command,
        image=image,
        docker_platform=docker_platform,
    )
