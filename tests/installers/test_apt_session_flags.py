import subprocess
import sys
from typing import Any

import pytest
from typer.testing import CliRunner

from nanolayer.__main__ import app
from nanolayer.installers.apt.apt_installer import AptInstaller
from nanolayer.installers.apt_get.apt_get_installer import AptGetInstaller
from nanolayer.installers.aptitude.aptitude_installer import AptitudeInstaller
from nanolayer.utils import invoker as invoker_mod
from nanolayer.utils.invoker import Invoker

runner = CliRunner()


@pytest.mark.parametrize(
    ("subcommand", "installer_cls"),
    [
        ("apt", AptInstaller),
        ("apt-get", AptGetInstaller),
        ("aptitude", AptitudeInstaller),
    ],
)
def test_cli_apt_family_accepts_legacy_cleanup_flags(
    monkeypatch: pytest.MonkeyPatch,
    subcommand: str,
    installer_cls: Any,
) -> None:
    calls: list[dict[str, Any]] = []

    def _fake_install(cls: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(installer_cls, "install", classmethod(_fake_install))

    res_explicit_true = runner.invoke(
        app,
        [
            "install",
            subcommand,
            "neovim",
            "--ppas",
            "ppa:neovim-ppa/stable",
            "--clean-ppas",
            "--clean-cache",
            "--preserve-apt-list",
        ],
    )
    assert res_explicit_true.exit_code == 0, res_explicit_true.output
    assert calls[-1] == {
        "packages": ["neovim"],
        "ppas": ["ppa:neovim-ppa/stable"],
        "force_ppas_on_non_ubuntu": False,
        "clean_ppas": True,
        "clean_cache": True,
        "preserve_apt_list": True,
    }

    res_explicit_false = runner.invoke(
        app,
        [
            "install",
            subcommand,
            "neovim,jq",
            "--ppas",
            "ppa:neovim-ppa/stable",
            "--no-clean-ppas",
            "--no-clean-cache",
            "--no-preserve-apt-list",
        ],
    )
    assert res_explicit_false.exit_code == 0, res_explicit_false.output
    assert calls[-1] == {
        "packages": ["neovim", "jq"],
        "ppas": ["ppa:neovim-ppa/stable"],
        "force_ppas_on_non_ubuntu": False,
        "clean_ppas": False,
        "clean_cache": False,
        "preserve_apt_list": False,
    }


def test_apt_installers_honor_clean_ppas_clean_cache_and_preserve_apt_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AptInstaller, "is_debian_like", classmethod(lambda cls: True))
    monkeypatch.setattr(AptGetInstaller, "is_ubuntu", classmethod(lambda cls: True))
    monkeypatch.setattr(
        AptitudeInstaller, "is_debian_like", classmethod(lambda cls: True)
    )

    commands: list[str] = []

    def _fake_invoke(command: str, raise_on_failure: bool = True, **kwargs: Any) -> int:
        commands.append(command)
        if command.startswith("dpkg -s "):
            return 1
        return 0

    monkeypatch.setattr(Invoker, "invoke", staticmethod(_fake_invoke))

    AptInstaller.install(
        packages=["neovim"],
        ppas=["ppa:neovim-ppa/stable"],
        clean_ppas=False,
        clean_cache=False,
        preserve_apt_list=False,
    )
    assert not any(cmd.startswith("cp -p -R /var/lib/apt/lists") for cmd in commands)
    assert "add-apt-repository -y --no-update ppa:neovim-ppa/stable" in commands
    assert not any("--remove" in cmd for cmd in commands)
    assert "apt clean" not in commands
    assert "apt-get -y purge software-properties-common --auto-remove" in commands
    assert not any(cmd.startswith("rm -rf -- /var/lib/apt/lists") for cmd in commands)

    commands.clear()
    AptInstaller.install(
        packages=["neovim"],
        ppas=["ppa:neovim-ppa/stable"],
    )
    assert any(cmd.startswith("cp -p -R /var/lib/apt/lists") for cmd in commands)
    assert "add-apt-repository -y --no-update --remove ppa:neovim-ppa/stable" in commands
    assert "apt clean" in commands
    assert "apt-get -y purge software-properties-common --auto-remove" in commands
    assert any(cmd.startswith("rm -rf -- /var/lib/apt/lists") for cmd in commands)

    commands.clear()
    AptitudeInstaller.install(
        packages=["jq"],
        clean_cache=False,
        preserve_apt_list=False,
    )
    assert "aptitude clean" not in commands
    assert "apt-get -y purge aptitude --auto-remove" in commands


def test_invoker_streams_and_surfaces_stderr_lines_in_exception(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(Invoker, "check_root_privileges", staticmethod(lambda: None))
    real_popen = subprocess.Popen

    def _python_popen(command: str, **kwargs: Any) -> subprocess.Popen[bytes]:
        return real_popen(
            [sys.executable, "-c", command],
            stderr=kwargs["stderr"],
            env=kwargs["env"],
        )

    monkeypatch.setattr(invoker_mod.subprocess, "Popen", _python_popen)

    script = (
        "import sys\n"
        "for i in range(30):\n"
        "    sys.stderr.write(f'W: preliminary line {i}\\n')\n"
        "sys.stderr.write(\n"
        "    \"E: The repository 'https://ppa.launchpadcontent.net/neovim-ppa/stable/ubuntu noble Release' \"\n"
        "    \"does not have a Release file.\\n\"\n"
        ")\n"
        "sys.exit(100)\n"
    )

    with pytest.raises(Invoker.InvokerException) as exc_info:
        Invoker.invoke(script)

    captured_err = capsys.readouterr().err
    assert "W: preliminary line 0" in captured_err
    assert "does not have a Release file." in captured_err

    stderr_lines = exc_info.value.stderr.splitlines()
    assert len(stderr_lines) == invoker_mod.MAX_CAPTURED_STDERR_LINES
    assert "does not have a Release file." in stderr_lines[-1]
    assert "Return Code: 100" in str(exc_info.value)
    assert "does not have a Release file." in str(exc_info.value)


def test_apt_get_ppa_update_failure_preserves_stderr_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AptGetInstaller, "is_debian_like", classmethod(lambda cls: True))
    monkeypatch.setattr(AptGetInstaller, "is_ubuntu", classmethod(lambda cls: True))

    commands: list[str] = []
    update_calls = 0
    ppa_release_err = (
        "E: The repository 'https://ppa.launchpadcontent.net/neovim-ppa/stable/ubuntu "
        "noble Release' does not have a Release file."
    )

    def _fake_invoke(command: str, raise_on_failure: bool = True, **kwargs: Any) -> int:
        nonlocal update_calls
        commands.append(command)
        if command.startswith("dpkg -s "):
            return 1
        if command == "apt-get update -y":
            update_calls += 1
            if update_calls == 2:
                raise Invoker.InvokerException(
                    command=command,
                    error=f"Return Code: 100\nstderr:\n{ppa_release_err}",
                    stderr=ppa_release_err,
                )
        return 0

    monkeypatch.setattr(Invoker, "invoke", staticmethod(_fake_invoke))

    with pytest.raises(Invoker.InvokerException, match="does not have a Release file"):
        AptGetInstaller.install(
            packages=["neovim"],
            ppas=["ppa:neovim-ppa/stable"],
        )

    assert "add-apt-repository -y --no-update --remove ppa:neovim-ppa/stable" in commands
    assert "apt-get clean" in commands
    assert "apt-get -y purge software-properties-common --auto-remove" in commands
    assert any(cmd.startswith("rm -rf -- /var/lib/apt/lists") for cmd in commands)
