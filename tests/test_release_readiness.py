import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_RELEASE_TARGETS = (
    "x86_64-unknown-linux-gnu",
    "x86_64-unknown-linux-musl",
    "aarch64-unknown-linux-gnu",
    "aarch64-unknown-linux-musl",
)


def test_pyproject_release_metadata_and_typed_marker() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    with pyproject_path.open("rb") as f:
        data = tomllib.load(f)

    project = data["project"]
    assert project["name"] == "nanolayer"
    assert "version" in project["dynamic"]
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert project["requires-python"] == ">=3.12"
    assert project["scripts"]["nanolayer"] == "nanolayer.__main__:main"

    classifiers = set(project["classifiers"])
    for minor in ("3.12", "3.13", "3.14"):
        assert f"Programming Language :: Python :: {minor}" in classifiers

    assert (REPO_ROOT / "nanolayer" / "py.typed").is_file()
    pkg_data = data["tool"]["setuptools"]["package-data"]["nanolayer"]
    assert "py.typed" in pkg_data
    assert "setuptools_scm" in data["tool"]
    assert any(req.startswith("setuptools>=77") for req in data["build-system"]["requires"])
    assert any("setuptools-scm" in req for req in data["build-system"]["requires"])


def test_shell_scripts_preserve_lf_and_clean_tag_guards() -> None:
    for rel_path in ("scripts/build_binary.sh", ".devcontainer/setup.sh"):
        script_bytes = (REPO_ROOT / rel_path).read_bytes()
        assert b"\r\n" not in script_bytes, f"{rel_path} must keep LF line endings"

    build_script = (REPO_ROOT / "scripts" / "build_binary.sh").read_text(
        encoding="utf-8"
    )
    assert "--specpath build" in build_script
    assert 'if [ "$GITHUB_REF_TYPE" = "tag" ]; then' in build_script
    assert "*.dev*|*+*" in build_script


def test_release_binaries_workflow_handles_tags_without_pypi() -> None:
    publish_wf_path = REPO_ROOT / ".github" / "workflows" / "python-publish.yaml"
    assert not publish_wf_path.exists(), (
        "PyPI publish workflow should not exist; releases are GitHub binaries only"
    )

    binaries_wf = (
        REPO_ROOT / ".github" / "workflows" / "release-binaries.yaml"
    ).read_text(encoding="utf-8")

    assert "push:" in binaries_wf
    assert '"v*"' in binaries_wf
    assert "workflow_dispatch:" in binaries_wf
    assert "pypa/gh-action-pypi-publish" not in binaries_wf

    for target in EXPECTED_RELEASE_TARGETS:
        assert target in binaries_wf
    assert "prerelease: ${{ contains(github.ref_name, '-') }}" in binaries_wf
    assert "generate_release_notes: true" in binaries_wf


def test_setuptools_scm_clean_and_prerelease_tag_versions(tmp_path: Path) -> None:
    setuptools_scm = pytest.importorskip("setuptools_scm")
    if shutil.which("git") is None:
        pytest.skip("git executable is required")

    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=70", "setuptools-scm>=8"]\n'
        'build-backend = "setuptools.build_meta"\n\n'
        '[project]\nname = "nanolayer"\ndynamic = ["version"]\n\n'
        "[tool.setuptools_scm]\n",
        encoding="utf-8",
    )

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    git("config", "user.email", "release-test@example.com")
    git("config", "user.name", "Release Test")
    git("add", "pyproject.toml")
    git("commit", "-m", "initial")
    git("tag", "v0.0.0-rc1")

    rc_version = setuptools_scm.get_version(root=str(tmp_path))
    assert rc_version == "0.0.0rc1"

    (tmp_path / "README.md").write_text("# nanolayer\n", encoding="utf-8")
    git("add", "README.md")
    git("commit", "-m", "docs")
    git("tag", "v0.6.0")

    final_version = setuptools_scm.get_version(root=str(tmp_path))
    assert final_version == "0.6.0"

    (tmp_path / "README.md").write_text("# dirty\n", encoding="utf-8")
    dirty_version = setuptools_scm.get_version(root=str(tmp_path))
    assert "+" in dirty_version
