import os
from pathlib import Path
from packaging.requirements import Requirement
from setuptools import find_packages, setup


def load_requirements(filename: str) -> list[str]:
    req_path = Path(__file__).parent / filename
    requirements: list[str] = []
    for raw_line in req_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-r") or line.startswith("--"):
            continue
        req = Requirement(line)
        requirements.append(str(req))
    return requirements


setup(
    name=os.environ.get("PYPI_PACKAGE_NAME") or "nanolayer",
    author="devcontainers-extra",
    use_scm_version=True,
    packages=find_packages(exclude=("tests", "tests.*")),
    install_requires=load_requirements("requirements.txt"),
    extras_require={
        "dev": load_requirements("requirements-dev.txt"),
    },
    entry_points={
        "console_scripts": [
            "nanolayer=nanolayer.__main__:main",
        ],
    },
)
