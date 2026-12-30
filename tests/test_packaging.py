import os
import socket
import subprocess
import sys
import time
import venv
import zipfile
from pathlib import Path

import pytest
from packaging.utils import parse_wheel_filename

pytestmark = pytest.mark.packaging


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"pypiserver did not start on port {port} within {timeout}s")


def test_build_upload_and_install_from_local_pypi(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    dist_dir = tmp_path / "dist"
    packages_dir = tmp_path / "packages"
    venv_dir = tmp_path / "venv"
    packages_dir.mkdir()

    # 1. Build wheel and sdist into tmp_path so the repo working tree stays clean
    subprocess.run(
        [sys.executable, "-m", "build", "--outdir", str(dist_dir)],
        cwd=repo_root,
        check=True,
    )

    wheels = list(dist_dir.glob("*.whl"))
    sdists = list(dist_dir.glob("*.tar.gz"))
    assert len(wheels) == len(sdists) == 1, "Expected one wheel and one source distribution"
    with zipfile.ZipFile(wheels[0]) as whl:
        assert any(name.endswith("/LICENSE") for name in whl.namelist()), (
            "Expected LICENSE file to be bundled in the wheel"
        )
    built_files = [str(wheels[0]), str(sdists[0])]
    _, built_version, _, _ = parse_wheel_filename(wheels[0].name)

    # 2. Validate package metadata with twine
    subprocess.run(
        [sys.executable, "-m", "twine", "check", *built_files],
        check=True,
    )

    # 3. Start an ephemeral local pypiserver on a free port
    port = _get_free_port()
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "pypiserver",
            "run",
            "-P",
            ".",
            "-a",
            ".",
            "-i",
            "127.0.0.1",
            "-p",
            str(port),
            str(packages_dir),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        _wait_for_port(port)

        # 4. Upload distributions to the local server
        subprocess.run(
            [
                sys.executable,
                "-m",
                "twine",
                "upload",
                "--repository-url",
                f"http://127.0.0.1:{port}",
                "-u",
                "",
                "-p",
                "",
                *built_files,
            ],
            check=True,
        )

        # 5. Install from the local server into a fresh venv and verify the CLI
        venv.create(venv_dir, with_pip=True)
        is_win = sys.platform == "win32"
        bin_dir = venv_dir / ("Scripts" if is_win else "bin")
        pip_exe = bin_dir / ("pip.exe" if is_win else "pip")
        nanolayer_exe = bin_dir / ("nanolayer.exe" if is_win else "nanolayer")

        subprocess.run(
            [
                str(pip_exe),
                "install",
                "--pre",
                "--index-url",
                f"http://127.0.0.1:{port}/simple/",
                "--extra-index-url",
                "https://pypi.org/simple/",
                f"nanolayer=={built_version}",
            ],
            check=True,
        )

        result = subprocess.run(
            [str(nanolayer_exe), "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        assert result.stdout.strip() == str(built_version)
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)


def test_prerelease_tag_version_builds_clean_distributions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    dist_dir = tmp_path / "dist"
    monkeypatch.setenv("SETUPTOOLS_SCM_PRETEND_VERSION_FOR_NANOLAYER", "0.0.0rc1")

    subprocess.run(
        [sys.executable, "-m", "build", "--outdir", str(dist_dir)],
        cwd=repo_root,
        env=os.environ.copy(),
        check=True,
    )

    wheels = list(dist_dir.glob("*.whl"))
    sdists = list(dist_dir.glob("*.tar.gz"))
    assert len(wheels) == len(sdists) == 1

    _, built_version, _, _ = parse_wheel_filename(wheels[0].name)
    assert str(built_version) == "0.0.0rc1"
    assert not built_version.is_devrelease
    assert built_version.local is None

    subprocess.run(
        [sys.executable, "-m", "twine", "check", str(wheels[0]), str(sdists[0])],
        check=True,
    )
