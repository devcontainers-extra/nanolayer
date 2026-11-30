import json
import os
import platform
import shutil
import site
import stat
import sys
import tempfile
from pathlib import Path
from typing import Optional

import git

import invoke
from nanolayer.utils.invoker_patch import apply_invoke_bytes_to_read_patch
apply_invoke_bytes_to_read_patch()

def get_container_pythonpath() -> str:
    container_repo_dir = get_container_repo_dir()
    mount_prefix = f"/mnt/{platform.node()}"
    paths = [container_repo_dir]

    for site_dir in site.getsitepackages() + [site.getusersitepackages()]:
        if site_dir and os.path.isdir(site_dir):
            mapped = os.path.join(mount_prefix, site_dir.lstrip("/"))
            if mapped not in paths:
                paths.append(mapped)

    return ":".join(paths)

def get_container_repo_dir() -> str:
    repo = git.Repo(".", search_parent_directories=True)
    if repo.working_tree_dir is None:
        raise RuntimeError("Could not determine git working tree directory")
    working_tree_dir = str(repo.working_tree_dir)
    target_mounts_location = f"/mnt/{platform.node()}"
    return os.path.join(target_mounts_location, working_tree_dir.strip("/"))

def _host_docker_platform() -> str:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "linux/amd64"
    if machine in ("aarch64", "arm64"):
        return "linux/arm64"
    return f"linux/{machine}"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _generate_test_feature(
    output_dir: Path,
    feature_id: str,
    mounts: list[dict[str, str]],
    container_env: dict[str, str],
    setup_command: str,
    image: str,
    test_command: str,
    requirements_file: Optional[Path] = None,
) -> None:
    src_dir = output_dir / "src" / feature_id
    test_dir = output_dir / "test" / feature_id
    src_dir.mkdir(parents=True, exist_ok=True)
    test_dir.mkdir(parents=True, exist_ok=True)

    feature_json = {
        "id": feature_id,
        "version": "0.0.0",
        "name": feature_id,
        "mounts": mounts,
        "containerEnv": container_env,
    }
    (src_dir / "devcontainer-feature.json").write_text(
        json.dumps(feature_json, indent=4), encoding="utf-8"
    )

    install_lines = ["#!/bin/sh", "set -e"]
    if requirements_file is not None:
        shutil.copyfile(requirements_file, src_dir / "requirements.txt")
        install_lines.append(
            "if ! python3 -m pip --version >/dev/null 2>&1; then "
            'if command -v apk >/dev/null 2>&1; then apk add --no-cache py3-pip; '
            'elif command -v apt-get >/dev/null 2>&1; then apt-get update && apt-get install -y --no-install-recommends python3-pip; '
            'else echo "No supported package manager found to install pip" >&2; exit 1; fi; '
            "fi"
        )
        install_lines.append(
            'python3 -m pip install --no-cache-dir --break-system-packages -r "$(dirname "$0")/requirements.txt"'
        )
    if setup_command:
        install_lines.append(setup_command)
    _write_executable(src_dir / "install.sh", "\n".join(install_lines) + "\n")

    scenarios_json = {
        "test_": {
            "image": image,
            "updateRemoteUserUID": False,
            "features": {
                feature_id: {},
            },
        }
    }
    (test_dir / "scenarios.json").write_text(
        json.dumps(scenarios_json, indent=4), encoding="utf-8"
    )

    test_sh = f"#!/bin/sh\nset -e\n{test_command.replace('\r', '')}\n"
    (test_dir / "test_.sh").write_bytes(test_sh.encode("utf-8"))


def execute_current_python_in_container(
    test_command: str,
    image: str,
    setup_command: str = "",
    remote_user: Optional[str] = None,
    docker_platform: str = "linux/amd64",
    nanolayer_version: Optional[str] = None,  # kept for call-site compatibility
) -> int:
    del nanolayer_version
    feature_id = "test"
    mounts: list[dict[str, str]] = []
    target_mounts_location = f"/mnt/{platform.node()}"

    host_py = f"python:{sys.version_info.major}.{sys.version_info.minor}"
    needs_native_deps = (
        "alpine" in image.lower()
        or host_py not in image.lower()
        or docker_platform != _host_docker_platform()
    )

    if not needs_native_deps:
        for global_site_package in site.getsitepackages():
            if os.path.exists(global_site_package):
                mounts.append(
                    {
                        "source": global_site_package,
                        "target": os.path.join(
                            target_mounts_location, global_site_package.strip("/")
                        ),
                        "type": "bind",
                    }
                )

        user_site_packages = site.getusersitepackages()
        if os.path.exists(user_site_packages):
            mounts.append(
                {
                    "source": user_site_packages,
                    "target": os.path.join(
                        target_mounts_location, user_site_packages.strip("/")
                    ),
                    "type": "bind",
                }
            )

    repo = git.Repo(".", search_parent_directories=True)
    if repo.working_tree_dir is None:
        raise RuntimeError("Could not determine git working tree directory")
    working_tree_dir = str(repo.working_tree_dir)
    container_repo_dir = get_container_repo_dir()
    mounts.append(
        {
            "source": working_tree_dir,
            "target": container_repo_dir,
            "type": "bind",
        }
    )

    pythonpath_entries = [mount["target"] for mount in mounts]
    container_env = {
        "PYTHONPATH": ":".join(pythonpath_entries),
    }

    github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if github_token:
        container_env["GITHUB_TOKEN"] = github_token

    requirements_file = (
        Path(working_tree_dir, "requirements.txt") if needs_native_deps else None
    )

    with tempfile.TemporaryDirectory() as tempdir:
        generated_dir = Path(tempdir, "generated_feature")
        _generate_test_feature(
            output_dir=generated_dir,
            feature_id=feature_id,
            mounts=mounts,
            container_env=container_env,
            setup_command=setup_command,
            image=image,
            test_command=test_command,
            requirements_file=requirements_file,
        )

        remote_user_cmd = "" if remote_user is None else f"--remote-user {remote_user}"

        full_run_cmd = (
            f"BUILDKIT_PROGRESS=plain DOCKER_DEFAULT_PLATFORM={docker_platform} "
            f"devcontainer features test -p {generated_dir.as_posix()} -f {feature_id} "
            f"--skip-autogenerated {remote_user_cmd}"
        )

        print(full_run_cmd)

        apply_invoke_bytes_to_read_patch()
        response = invoke.run(
            full_run_cmd,
            out_stream=sys.stdout,
            err_stream=sys.stderr,
            pty=sys.stdout.isatty(),
            warn=True,
        )

        return response.return_code if response is not None else 1


RESOURCE_DIR = os.path.join(os.path.dirname(__file__), "resources")