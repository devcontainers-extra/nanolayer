import json
import shlex
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Union

import pytest

from nanolayer.installers.devcontainer_feature.models.devcontainer_feature import (
    Feature,
)
from nanolayer.installers.devcontainer_feature.oci_feature import OCIFeature
from nanolayer.installers.devcontainer_feature.oci_feature_installer import (
    OCIFeatureInstaller,
)
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

SAMPLE_FEATURE_JSON = {
    "id": "sample-feature",
    "version": "1.2.3",
    "name": "Sample Feature",
    "options": {
        "greeting": {
            "type": "string",
            "default": "hello",
            "proposals": ["hello", "hi"],
        },
        "choice": {
            "type": "string",
            "default": "alpha",
            "enum": ["alpha", "beta"],
        },
        "enabled": {
            "type": "boolean",
            "default": True,
        },
    },
    "containerEnv": {
        "SAMPLE_ENV": "sample_val",
    },
    "entrypoint": "/usr/local/share/sample-init.sh",
}


def test_installer_reads_and_runs_the_same_staged_feature(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    feature_ref = "registry.example.invalid/example/features/demo:1.0.0"
    calls: list[Path] = []
    profile_dir = tmp_path / "profile.d"
    script = "#!/bin/sh\necho stored artifact\n"

    def download_and_extract(oci_feature_ref: str, output_dir: str) -> None:
        assert oci_feature_ref == feature_ref
        stage = Path(output_dir)
        calls.append(stage)
        assert len(calls) == 1, "The feature must not be fetched again after parsing"
        (stage / "devcontainer-feature.json").write_text(
            json.dumps(
                {
                    "id": "demo",
                    "version": "1.0.0",
                    "options": {"enabled": {"type": "boolean", "default": True}},
                    "containerEnv": {"NANOLAYER_FIXTURE": "staged"},
                    "entrypoint": "echo fixture-entrypoint",
                }
            ),
            encoding="utf-8",
        )
        (stage / "install.sh").write_text(script, encoding="utf-8")

    invoked: list[str] = []

    def invoke(command: str, envs: Optional[dict[str, str]] = None) -> int:
        if not invoked:
            assert shlex.split(command)[:2] == ["cd", str(calls[0])]
            assert (calls[0] / "install.sh").read_text(encoding="utf-8") == script
            assert 'ENABLED="true"' in command and command.endswith("./install.sh")
        invoked.append(command)
        return 0

    monkeypatch.setattr(
        OCIFeature, "download_and_extract", staticmethod(download_and_extract)
    )
    monkeypatch.setattr(
        LinuxInformationDesk, "has_root_privileges", staticmethod(lambda: True)
    )
    monkeypatch.setattr(
        OCIFeatureInstaller,
        "_resolve_remote_user",
        classmethod(lambda cls, name: SimpleNamespace(pw_name="root", pw_dir="/root")),
    )
    monkeypatch.setattr(OCIFeatureInstaller, "_PROFILE_DIR", profile_dir)
    monkeypatch.setattr(Invoker, "invoke", staticmethod(invoke))

    OCIFeatureInstaller.install(feature_ref, invoke_entrypoint=True)

    assert len(calls) == 1 and not calls[0].exists()
    assert len(invoked) == 2 and invoked[1] == "echo fixture-entrypoint"
    assert "export NANOLAYER_FIXTURE=staged" in (
        profile_dir / "nanolayer-demo.sh"
    ).read_text(encoding="utf-8")


def test_oci_feature_loads_json_and_resolves_default_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fake_extract(oci_feature_ref: str, output_dir: Union[str, Path]) -> None:
        Path(output_dir, OCIFeature.DEVCONTAINER_JSON_FILENAME).write_text(
            json.dumps(SAMPLE_FEATURE_JSON), encoding="utf-8"
        )

    monkeypatch.setattr(OCIFeature, "download_and_extract", staticmethod(_fake_extract))

    feature_obj = OCIFeature.get_devcontainer_feature_obj(
        "ghcr.io/example/features/sample-feature:1"
    )
    assert isinstance(feature_obj, Feature)
    assert feature_obj.id == "sample-feature"

    resolved = OCIFeatureInstaller._resolve_options(
        feature_obj=feature_obj,
        options={"choice": "beta", "greeting": ""},
    )
    assert resolved == {
        "greeting": "hello",
        "choice": "beta",
        "enabled": True,
    }


def test_oci_feature_installer_writes_profile_env_and_invokes_entrypoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile_dir = tmp_path / "profile.d"
    invoked_commands: list[str] = []
    invoked_envs: list[Optional[dict[str, str]]] = []

    def _fake_extract(oci_feature_ref: str, output_dir: Union[str, Path]) -> None:
        stage = Path(output_dir)
        (stage / OCIFeature.DEVCONTAINER_JSON_FILENAME).write_text(
            json.dumps(SAMPLE_FEATURE_JSON), encoding="utf-8"
        )
        (stage / "install.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    def _fake_invoke(command: str, envs: Optional[dict[str, str]] = None) -> int:
        invoked_commands.append(command)
        invoked_envs.append(envs)
        return 0

    monkeypatch.setenv("GITHUB_TOKEN", "tok-secret")
    monkeypatch.setattr(OCIFeatureInstaller, "_PROFILE_DIR", str(profile_dir))
    monkeypatch.setattr(
        LinuxInformationDesk, "has_root_privileges", staticmethod(lambda: True)
    )
    monkeypatch.setattr(OCIFeature, "download_and_extract", staticmethod(_fake_extract))
    monkeypatch.setattr(
        OCIFeatureInstaller,
        "_resolve_remote_user",
        classmethod(
            lambda cls, remote_user_name=None: SimpleNamespace(
                pw_name="vscode", pw_dir="/home/vscode"
            )
        ),
    )
    monkeypatch.setattr(Invoker, "invoke", staticmethod(_fake_invoke))

    OCIFeatureInstaller.install(
        feature_ref="ghcr.io/example/features/sample-feature:1",
        options={},
        remote_user="vscode",
        invoke_entrypoint=True,
    )

    assert len(invoked_commands) == 2
    assert 'GREETING="hello"' in invoked_commands[0]
    assert 'ENABLED="true"' in invoked_commands[0]
    assert '_REMOTE_USER="vscode"' in invoked_commands[0]
    assert invoked_envs[0] == {"GITHUB_TOKEN": "tok-secret", "GH_TOKEN": "tok-secret"}
    assert invoked_commands[1] == "/usr/local/share/sample-init.sh"

    profile_script = profile_dir / "nanolayer-sample-feature.sh"
    assert profile_script.is_file()
    assert "export SAMPLE_ENV=sample_val" in profile_script.read_text(encoding="utf-8")
