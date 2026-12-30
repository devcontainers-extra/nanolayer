from pathlib import Path
from tarfile import is_tarfile
from typing import Any
from zipfile import is_zipfile

from nanolayer.installers.gh_release.utils.tar_archive import TarArchive
from nanolayer.installers.gh_release.utils.zip_archive import ZipArchive


class Archive:
    def __init__(self, name: str) -> None:
        self._archive: TarArchive | ZipArchive
        if is_tarfile(name):
            self._archive = TarArchive.open(name=name)
        elif is_zipfile(name):
            self._archive = ZipArchive(name)
        else:
            raise ValueError(f"unsupported archive: {name}")

    def __enter__(self) -> "Archive":
        self._archive.__enter__()
        return self

    def __exit__(self, *args: Any, **kwargs: Any) -> Any:
        return self._archive.__exit__(*args, **kwargs)

    @staticmethod
    def is_archive(name: str) -> bool:
        return is_tarfile(name) or is_zipfile(name)

    @staticmethod
    def _validate_zip_member_path(target_dir: str | Path, member_name: str) -> None:
        base_dir = Path(target_dir).resolve()
        destination = (base_dir / member_name).resolve()
        if destination != base_dir and base_dir not in destination.parents:
            raise ValueError(f"Unsafe zip archive member path: {member_name!r}")

    def get_member_permissions(self, member_name: str) -> int:
        return self._archive.get_member_permissions(member_name)

    def extract(self, member: str, path: str) -> None:
        if isinstance(self._archive, TarArchive):
            self._archive.extract(member, path, filter="tar")
        else:
            self._validate_zip_member_path(path, member)
            self._archive.extract(member, path)

    def extractall(self, path: str) -> None:
        if isinstance(self._archive, TarArchive):
            self._archive.extractall(path, filter="tar")
        else:
            for member_name in self._archive.namelist():
                self._validate_zip_member_path(path, member_name)
            self._archive.extractall(path)

    def get_names_by_prefix(self, prefix: str) -> list[str]:
        return self._archive.get_names_by_prefix(prefix)

    def get_names_by_suffix(self, suffix: str) -> list[str]:
        return self._archive.get_names_by_suffix(suffix)

    def names_by_filename(self, filename: str) -> list[str]:
        return self._archive.names_by_filename(filename)

    def get_file_members(self) -> list[str]:
        return self._archive.get_file_members()
