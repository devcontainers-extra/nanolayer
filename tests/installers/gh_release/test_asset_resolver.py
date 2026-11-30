from types import SimpleNamespace

import pytest

from nanolayer.installers.gh_release.resolvers.asset_resolver import AssetResolver
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

STARSHIP_ASSETS = [
    "starship-aarch64-unknown-linux-musl.tar.gz",
    "starship-aarch64-unknown-linux-musl.tar.gz.sha256",
    "starship-arm-unknown-linux-musleabihf.tar.gz",
    "starship-arm-unknown-linux-musleabihf.tar.gz.sha256",
    "starship-x86_64-unknown-linux-gnu.tar.gz",
    "starship-x86_64-unknown-linux-musl.tar.gz",
    "starship-x86_64-apple-darwin.tar.gz",
]


def _mock_env(
    monkeypatch: pytest.MonkeyPatch,
    arch: LinuxInformationDesk.Architecture,
    asset_names: list[str],
) -> None:
    monkeypatch.setattr(
        LinuxInformationDesk, "get_architecture", classmethod(lambda cls: arch)
    )
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_release_id",
        classmethod(lambda cls, id_like=False: "debian"),
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(
            lambda cls, repo, release_version: [
                SimpleNamespace(name=n) for n in asset_names
            ]
        ),
    )


def test_arm64_prefers_aarch64_over_32bit_arm_eabihf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.ARM64, STARSHIP_ASSETS)

    resolved = AssetResolver.resolve(
        repo="starship/starship",
        release_version="v1.27.0",
        binary_names=["starship"],
    )
    assert resolved.name == "starship-aarch64-unknown-linux-musl.tar.gz"


def test_x86_64_excludes_aarch64_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "starship-aarch64-unknown-linux-musl.tar.gz",
            "starship-x86_64-unknown-linux-gnu.tar.gz",
        ],
    )

    resolved = AssetResolver.resolve(
        repo="starship/starship",
        release_version="v1.27.0",
        binary_names=["starship"],
    )
    assert resolved.name == "starship-x86_64-unknown-linux-gnu.tar.gz"


def test_arm64_falls_back_to_generic_arm_when_no_arm64_asset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.ARM64,
        [
            "tool-linux-arm.tar.gz",
            "tool-linux-amd64.tar.gz",
        ],
    )

    resolved = AssetResolver.resolve(
        repo="example/tool",
        release_version="v1.0.0",
        binary_names=["tool"],
    )
    assert resolved.name == "tool-linux-arm.tar.gz"