from typing import Any

import pytest
from typer.testing import CliRunner

from nanolayer.__main__ import app
from nanolayer.installers.apt.apt_installer import AptInstaller
from nanolayer.installers.apt_get.apt_get_installer import AptGetInstaller
from nanolayer.installers.aptitude.aptitude_installer import AptitudeInstaller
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
