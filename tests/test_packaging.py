import socket
import subprocess
import sys
import time
import venv
from pathlib import Path

import pytest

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

    built_files = [str(p) for p in dist_dir.iterdir()]
    assert built_files, "Expected built distributions in dist_dir"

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
        bin_dir = venv_dir / ("Scripts" if sys.platform == "win32" else "bin")
        pip_exe = bin_dir / "pip"
        nanolayer_exe = bin_dir / "nanolayer"

        # Extract the exact version from the built wheel (e.g. nanolayer-0.6.0rc4.dev0+...-py3-none-any.whl)
        wheel_path = next(dist_dir.glob("*.whl"))
        built_version = wheel_path.name.split("-")[1]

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
        assert result.stdout.strip(), "Expected non-empty output from nanolayer --version"
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()