import json
import logging
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

import nanolayer.installers.devcontainer_feature.oci_feature_installer as installer_mod
from nanolayer.cli.install import app as install_app
from nanolayer.installers.devcontainer_feature.models.devcontainer_feature import (
    Feature,
)
from nanolayer.installers.devcontainer_feature.oci_feature import OCIFeature
from nanolayer.installers.devcontainer_feature.oci_feature_installer import (
    OCIFeatureInstaller,
)
from nanolayer.utils.oci_registry import OCIRegistry
from nanolayer.utils.settings import (
    ENV_CLI_LOCATION,
    ENV_FORCE_CLI_INSTALLATION,
    ENV_PROPAGATE_CLI_LOCATION,
    ENV_VERBOSE,
)


def test_load_metadata_and_option_coercion(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    metadata = {
        "id": "demo-feature",
        "version": "1.2.3",
        "options": {
            "flag": {"type": "boolean", "default": True},
            "sdk": {"type": "string", "enum": ["a", "b"], "default": None},
            "greeting": {
                "type": "string",
                "proposals": ["hi", "hello"],
                "default": "hello",
            },
        },
        "containerEnv": {"DEMO_HOME": "/opt/demo"},
        "entrypoint": "/usr/local/share/demo-init.sh",
        "undocumentedField": "warn-me",
    }
    (tmp_path / OCIFeature.DEVCONTAINER_JSON_FILENAME).write_text(
        json.dumps(metadata), encoding="utf-8"
    )

    with caplog.at_level(logging.WARNING):
        feature = OCIFeature.load_metadata(tmp_path)

    assert feature.id == "demo-feature"
    assert feature.version == "1.2.3"
    assert feature.containerEnv == {"DEMO_HOME": "/opt/demo"}
    assert feature.entrypoint == "/usr/local/share/demo-init.sh"
    assert "extra undocumented fields were found" in caplog.text

    defaults = OCIFeatureInstaller._resolve_options(
        feature_obj=feature,
        options=MappingProxyType({"greeting": ""}),
    )
    assert defaults == {"flag": True, "sdk": "", "greeting": "hello"}

    overrides = OCIFeatureInstaller._resolve_options(
        feature_obj=feature,
        options=MappingProxyType({"flag": False, "sdk": "b", "custom": "value"}),
    )
    assert overrides == {
        "flag": False,
        "sdk": "b",
        "greeting": "hello",
        "custom": "value",
    }


def test_oci_feature_download_validates_target_and_single_layer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    existing_file = tmp_path / "not_a_dir"
    existing_file.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="output_dir is a file"):
        OCIFeature.download("ghcr.io/example/feature:1", existing_file)

    monkeypatch.setattr(
        OCIRegistry,
        "get_manifest",
        staticmethod(lambda _ref: {"layers": []}),
    )
    with pytest.raises(AssertionError, match="1 layer only"):
        OCIFeature.download("ghcr.io/example/feature:1", tmp_path / "out")

    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        OCIRegistry,
        "get_manifest",
        staticmethod(
            lambda _ref: {
                "layers": [
                    {
                        "annotations": {
                            OCIFeature.DEVCONTAINER_FILE_NAME_ANNOTATION: "devcontainer-feature-demo.tgz"
                        }
                    }
                ]
            }
        ),
    )

    def fake_download_layer(
        oci_input: str, layer_num: int, output_file: str | Path
    ) -> None:
        captured["oci_input"] = oci_input
        captured["layer_num"] = layer_num
        captured["output_file"] = Path(output_file)

    monkeypatch.setattr(
        OCIRegistry, "download_layer", staticmethod(fake_download_layer)
    )

    out_dir = tmp_path / "nested" / "feature"
    result = OCIFeature.download("ghcr.io/example/feature:1", out_dir)
    assert result.endswith("nested/feature/devcontainer-feature-demo.tgz")
    assert captured == {
        "oci_input": "ghcr.io/example/feature:1",
        "layer_num": 0,
        "output_file": out_dir / "devcontainer-feature-demo.tgz",
    }


def test_resolve_remote_user_precedence_and_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users_by_name: dict[str, SimpleNamespace] = {}
    users_by_uid: dict[int, SimpleNamespace] = {}

    class FakePwd:
        @staticmethod
        def getpwnam(name: str) -> SimpleNamespace:
            if name not in users_by_name:
                raise KeyError(name)
            return users_by_name[name]

        @staticmethod
        def getpwuid(uid: int) -> SimpleNamespace:
            if uid not in users_by_uid:
                raise KeyError(uid)
            return users_by_uid[uid]

    monkeypatch.setattr(installer_mod, "pwd", FakePwd)

    users_by_name["custom"] = SimpleNamespace(pw_name="custom", pw_dir="/home/custom")
    users_by_name["node"] = SimpleNamespace(pw_name="node", pw_dir="/home/node")
    users_by_uid[1000] = SimpleNamespace(pw_name="ubuntu", pw_dir="/home/ubuntu")
    users_by_uid[0] = SimpleNamespace(pw_name="root", pw_dir="/root")

    explicit: Any = OCIFeatureInstaller._resolve_remote_user("custom")
    assert (explicit.pw_name, explicit.pw_dir) == ("custom", "/home/custom")

    fallback_named: Any = OCIFeatureInstaller._resolve_remote_user("missing-user")
    assert (fallback_named.pw_name, fallback_named.pw_dir) == ("node", "/home/node")

    users_by_name.clear()
    fallback_uid_1000: Any = OCIFeatureInstaller._resolve_remote_user(None)
    assert (fallback_uid_1000.pw_name, fallback_uid_1000.pw_dir) == (
        "ubuntu",
        "/home/ubuntu",
    )

    del users_by_uid[1000]
    fallback_root: Any = OCIFeatureInstaller._resolve_remote_user(None)
    assert (fallback_root.pw_name, fallback_root.pw_dir) == ("root", "/root")


def test_install_mapping_envs_secret_token_profile_and_entrypoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    feature_ref = "registry.example.invalid/features/demo:1.0.0"
    profile_dir = tmp_path / "profile.d"

    monkeypatch.setattr(
        installer_mod.LinuxInformationDesk,
        "has_root_privileges",
        classmethod(lambda _cls: True),
    )
    monkeypatch.setattr(OCIFeatureInstaller, "_PROFILE_DIR", str(profile_dir))
    monkeypatch.setattr(
        installer_mod,
        "pwd",
        SimpleNamespace(
            getpwnam=lambda _name: SimpleNamespace(
                pw_name="vscode", pw_dir="/home/vscode"
            )
        ),
    )
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_secret_token_value")
    monkeypatch.setenv(ENV_VERBOSE, "1")
    monkeypatch.setenv(ENV_FORCE_CLI_INSTALLATION, "1")
    monkeypatch.setenv(ENV_PROPAGATE_CLI_LOCATION, "1")
    monkeypatch.setenv(ENV_CLI_LOCATION, "/usr/local/bin/nanolayer")

    def fake_download_and_extract(oci_feature_ref: str, output_dir: str | Path) -> None:
        assert oci_feature_ref == feature_ref
        out = Path(output_dir)
        (out / "install.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        (out / OCIFeature.DEVCONTAINER_JSON_FILENAME).write_text(
            json.dumps(
                {
                    "id": "demo",
                    "version": "1.0.0",
                    "options": {
                        "enable_foo": {"type": "boolean", "default": True},
                        "message": {"type": "string", "default": "default"},
                    },
                    "containerEnv": {"MY_FEATURE_DIR": "/opt/demo"},
                    "entrypoint": "/usr/local/share/demo-entrypoint.sh",
                }
            ),
            encoding="utf-8",
        )

    invocations: list[tuple[str, dict[str, str] | None]] = []

    def fake_invoke(
        command: str,
        envs: dict[str, str] | None = None,
        **_kwargs: Any,
    ) -> int:
        invocations.append((command, envs))
        return 0

    monkeypatch.setattr(
        OCIFeature, "download_and_extract", staticmethod(fake_download_and_extract)
    )
    monkeypatch.setattr(installer_mod.Invoker, "invoke", staticmethod(fake_invoke))

    OCIFeatureInstaller.install(
        feature_ref=feature_ref,
        options=MappingProxyType({"enable_foo": True, "message": 'say "hi"'}),
        envs=MappingProxyType({"EXTRA_ENV": "val"}),
        remote_user="vscode",
        verbose=False,
        invoke_entrypoint=True,
    )

    assert len(invocations) == 2
    install_cmd, secret_envs = invocations[0]
    assert '_REMOTE_USER="vscode"' in install_cmd
    assert '_REMOTE_USER_HOME="/home/vscode"' in install_cmd
    assert 'ENABLE_FOO="true"' in install_cmd
    assert 'MESSAGE="say \\"hi\\""' in install_cmd
    assert 'EXTRA_ENV="val"' in install_cmd
    assert f'{ENV_VERBOSE}="1"' in install_cmd
    assert f'{ENV_FORCE_CLI_INSTALLATION}="1"' in install_cmd
    assert f'{ENV_PROPAGATE_CLI_LOCATION}="1"' in install_cmd
    assert f'{ENV_CLI_LOCATION}="/usr/local/bin/nanolayer"' in install_cmd
    assert " -x " in install_cmd
    assert "./install.sh" in install_cmd
    assert "ghs_secret_token_value" not in install_cmd
    assert secret_envs == {
        "GITHUB_TOKEN": "ghs_secret_token_value",
        "GH_TOKEN": "ghs_secret_token_value",
    }
    assert invocations[1] == ("/usr/local/share/demo-entrypoint.sh", None)

    # Verify _set_envs idempotency when invoked a second time
    OCIFeatureInstaller._set_envs(
        Feature.model_validate(
            {
                "id": "demo",
                "version": "1.0.0",
                "containerEnv": {"MY_FEATURE_DIR": "/opt/demo"},
            }
        )
    )
    profile_content = (profile_dir / "nanolayer-demo.sh").read_text(encoding="utf-8")
    assert profile_content.count("export MY_FEATURE_DIR=/opt/demo") == 1


def test_install_raises_without_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        installer_mod.LinuxInformationDesk,
        "has_root_privileges",
        classmethod(lambda _cls: False),
    )
    with pytest.raises(OCIFeatureInstaller.NoPremissions):
        OCIFeatureInstaller.install("ghcr.io/example/feature:1.0.0")


def test_cli_devcontainer_feature_parses_options_and_validates_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_install(**kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(OCIFeatureInstaller, "install", fake_install)
    runner = CliRunner()

    result = runner.invoke(
        install_app,
        [
            "devcontainer-feature",
            "ghcr.io/example/demo:1.0.0",
            "--option",
            '"greeting=hello=world"',
            "--option",
            'flag="true"',
            "--env",
            'CUSTOM="bar"',
            "--remote-user",
            "vscode",
            "--verbose",
            "--invoke-entrypoint",
        ],
    )
    assert result.exit_code == 0, result.output
    assert captured == {
        "feature_ref": "ghcr.io/example/demo:1.0.0",
        "options": {"greeting": "hello=world", "flag": "true"},
        "envs": {"CUSTOM": "bar"},
        "remote_user": "vscode",
        "verbose": True,
        "invoke_entrypoint": True,
    }

    bad_result = runner.invoke(
        install_app,
        [
            "devcontainer-feature",
            "ghcr.io/example/demo:1.0.0",
            "--option",
            "missing_equals",
        ],
    )
    assert bad_result.exit_code != 0
    assert "Must be formatted as 'key=value'" in bad_result.output
