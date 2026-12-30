import logging
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from shlex import quote

from nanolayer.installers.devcontainer_feature.models.devcontainer_feature import (
    Feature,
)

if sys.platform != "win32":
    import pwd
else:
    pwd = None
from nanolayer.installers.devcontainer_feature.oci_feature import OCIFeature
from nanolayer.utils.github import resolve_github_token
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk
from nanolayer.utils.settings import (
    ENV_CLI_LOCATION,
    ENV_FORCE_CLI_INSTALLATION,
    ENV_PROPAGATE_CLI_LOCATION,
    ENV_VERBOSE,
    NanolayerSettings,
)

logger = logging.getLogger(__name__)


class OCIFeatureInstaller:
    class NoPremissions(PermissionError):
        pass

    class OCIFeatureInstallerError(Exception):
        pass

    _ORDERED_BASE_REMOTE_USERS = ("vscode", "node", "codespace")
    _FALLBACK_USER_ID_A = (
        1000  # user 1000 (mostly the base user of the contianer eg. "ubuntu" etc)
    )
    _FALLBACK_USER_ID_B = 0  # user 0 (root)

    _REMOTE_USER_ENV = "_REMOTE_USER"
    _REMOTE_USER_HOME_ENV = "_REMOTE_USER_HOME"

    _FEATURE_ENTRYPOINT = "install.sh"

    _PROFILE_DIR = "/etc/profile.d"

    @classmethod
    def install(
        cls,
        feature_ref: str,
        options: Mapping[str, str | bool] | None = None,
        envs: Mapping[str, str] | None = None,
        remote_user: str | None = None,
        verbose: bool = False,
        invoke_entrypoint: bool = False,
    ) -> None:
        if not LinuxInformationDesk.has_root_privileges():
            raise cls.NoPremissions(
                "Installer must be run as root. Use sudo, su, or add 'USER root' to your Dockerfile before running this command."
            )

        with tempfile.TemporaryDirectory() as tempdir:
            OCIFeature.download_and_extract(
                oci_feature_ref=feature_ref, output_dir=tempdir
            )
            feature_obj = OCIFeature.load_metadata(tempdir)
            cls._install_staged_feature(
                tempdir, feature_obj, options, envs, remote_user, verbose
            )

        if invoke_entrypoint and feature_obj.entrypoint is not None:
            Invoker.invoke(feature_obj.entrypoint)

    @classmethod
    def _install_staged_feature(
        cls,
        tempdir: str,
        feature_obj: Feature,
        options: Mapping[str, str | bool] | None,
        envs: Mapping[str, str] | None,
        remote_user: str | None,
        verbose: bool,
    ) -> None:
        resolved_options = cls._resolve_options(
            feature_obj=feature_obj, options=options or {}
        )
        env_vars: dict[str, str] = dict(envs) if envs is not None else {}
        logger.info("resolved options: %s", str(resolved_options))

        remote_user_struct = cls._resolve_remote_user(remote_user)
        remote_user_name = remote_user_struct.pw_name
        remote_user_home = remote_user_struct.pw_dir
        logger.info("resolved remote user: %s", remote_user)

        env_vars[cls._REMOTE_USER_ENV] = remote_user_name
        env_vars[cls._REMOTE_USER_HOME_ENV] = remote_user_home
        for option_name, option_value in resolved_options.items():
            if isinstance(option_value, bool):
                option_value = "true" if option_value else "false"
            env_vars[option_name.upper()] = option_value

        try:
            settings = NanolayerSettings()

            if settings.verbose == "1":
                verbose = True

            env_vars[ENV_VERBOSE] = settings.verbose
            env_vars[ENV_FORCE_CLI_INSTALLATION] = settings.force_cli_installation
            env_vars[ENV_PROPAGATE_CLI_LOCATION] = settings.propagate_cli_location

            if settings.propagate_cli_location == "1":
                if settings.cli_location != "":
                    env_vars[ENV_CLI_LOCATION] = settings.cli_location
                elif getattr(sys, "frozen", False):
                    env_vars[ENV_CLI_LOCATION] = sys.executable
            else:
                # override it with empty string in case it already exists
                env_vars[ENV_CLI_LOCATION] = ""

        except Exception as e:
            logger.warning(f"could not create settings: {str(e)}")

        env_variables_cmd = " ".join(
            [
                f'{env_name}="{cls._escape_quotes(env_value)}"'
                for env_name, env_value in env_vars.items()
            ]
        )

        command = f"cd {quote(tempdir)} && chmod +x -R . && {env_variables_cmd} bash "

        # will make sure it will get the env variable that are
        # defined in various rc files
        command += " -i "

        # most scripts assume non interactive (plain #!/bin/bash shebang),
        # disabling history expansion will make scripts behave closer to non-interactive way
        command += " +H "

        command += " -x " if verbose else ""

        command += f"./{cls._FEATURE_ENTRYPOINT}"

        secret_envs: dict[str, str] = {}
        github_token = resolve_github_token()
        if github_token:
            secret_envs.setdefault("GITHUB_TOKEN", github_token)
            secret_envs.setdefault("GH_TOKEN", github_token)

        Invoker.invoke(command, envs=secret_envs or None)

        cls._set_envs(feature_obj)

    @classmethod
    def _set_envs(cls, feature: Feature) -> None:
        if feature.containerEnv is None and feature.entrypoint is None:
            return

        feature_profile_dir = Path(cls._PROFILE_DIR)
        feature_profile_dir.mkdir(exist_ok=True, parents=True)
        feature_profile_file = feature_profile_dir.joinpath(
            f"nanolayer-{feature.id}.sh"
        )

        if not feature_profile_file.exists():
            feature_profile_file.touch()

        with open(feature_profile_file, "r") as f:
            current_content = f.read()

        modified = False

        if feature.containerEnv is not None:
            for env_name, env_value in feature.containerEnv.items():
                statement = f"export {env_name}={env_value}"
                if statement not in current_content:
                    current_content += f"\n{statement}"
                    modified = True

        if modified:
            with open(feature_profile_file, "w") as f:
                f.write(current_content)

    @classmethod
    def _escape_quotes(cls, value: str) -> str:
        return value.replace('"', '\\"')

    @classmethod
    def _resolve_options(
        cls, feature_obj: Feature, options: Mapping[str, str | bool]
    ) -> dict[str, str | bool]:
        options_definitions = feature_obj.options or {}
        resolved: dict[str, str | bool] = dict(options)

        for option_name, option_obj in options_definitions.items():
            if (option_name not in resolved) or (resolved[option_name] == ""):
                default_val = option_obj.root.default
                resolved[option_name] = "" if default_val is None else default_val
        return resolved

    @classmethod
    def _resolve_remote_user(
        cls, remote_user_name: str | None = None
    ) -> "pwd.struct_passwd":
        if remote_user_name is not None:
            try:
                main_user = pwd.getpwnam(remote_user_name)
                return main_user
            except KeyError:
                logger.warning(
                    "The user name '%s' was not found, attempting fallback",
                    remote_user_name,
                )

        for user_name in cls._ORDERED_BASE_REMOTE_USERS:
            try:
                main_user = pwd.getpwnam(user_name)
                return main_user
            except KeyError:
                pass

        try:
            main_user = pwd.getpwuid(cls._FALLBACK_USER_ID_A)
            return main_user
        except KeyError:
            pass

        try:
            main_user = pwd.getpwuid(cls._FALLBACK_USER_ID_B)
            return main_user
        except KeyError:
            pass

        return pwd.getpwuid(os.getuid())
