from typing import Any

import pytest
from typer.testing import CliRunner

from nanolayer.__main__ import app
from nanolayer.installers.devcontainer_feature.oci_feature_installer import (
    OCIFeatureInstaller,
)
from nanolayer.installers.gh_release.gh_release_installer import GHReleaseInstaller

runner = CliRunner()


def test_cli_devcontainer_feature_accepts_remote_user_options_and_envs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def _fake_install(**kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(OCIFeatureInstaller, "install", _fake_install)

    result = runner.invoke(
        app,
        [
            "install",
            "devcontainer-feature",
            "ghcr.io/devcontainers/features/common-utils:2",
            "--remote-user",
            "vscode",
            "--option",
            "installZsh=true",
            "--env",
            "MY_VAR=hello=world",
            "--verbose",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured == {
        "feature_ref": "ghcr.io/devcontainers/features/common-utils:2",
        "options": {"installZsh": "true"},
        "envs": {"MY_VAR": "hello=world"},
        "remote_user": "vscode",
        "verbose": True,
        "invoke_entrypoint": False,
    }


def test_cli_devcontainer_feature_rejects_malformed_option() -> None:
    result = runner.invoke(
        app,
        [
            "install",
            "devcontainer-feature",
            "ghcr.io/devcontainers/features/common-utils:2",
            "--option",
            "not-a-key-value-pair",
        ],
    )
    assert result.exit_code != 0
    assert "Must be formatted as 'key=value'" in result.output


def test_cli_gh_release_rejects_empty_binary_names() -> None:
    result = runner.invoke(app, ["install", "gh-release", "cli/cli", ""])
    assert result.exit_code != 0
    assert "binary names cannot be empty string" in result.output


def test_cli_gh_release_passes_prerelease_and_splits_binaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def _fake_install(**kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(GHReleaseInstaller, "install", _fake_install)

    result = runner.invoke(
        app,
        [
            "install",
            "gh-release",
            "bufbuild/buf",
            "buf,protoc-gen-buf-lint",
            "--prerelease",
            "--force",
        ],
    )
    assert result.exit_code == 0, result.output
    assert captured["repo"] == "bufbuild/buf"
    assert captured["binary_names"] == ["buf", "protoc-gen-buf-lint"]
    assert captured["prerelease"] is True
    assert captured["force"] is True


def test_cli_version_and_release_version_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "nanolayer.__main__.resolve_own_package_version", lambda: "0.6.0"
    )
    monkeypatch.setattr(
        "nanolayer.__main__.resolve_own_release_version", lambda: "v0.6.0"
    )

    res_ver = runner.invoke(app, ["--version"])
    assert res_ver.exit_code == 0
    assert res_ver.output.strip() == "0.6.0"

    res_rel = runner.invoke(app, ["--release-version"])
    assert res_rel.exit_code == 0
    assert res_rel.output.strip() == "v0.6.0"
