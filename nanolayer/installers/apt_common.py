"""Shared state tracking and cleanup for the Debian-family installers."""

import shlex
import tempfile
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from nanolayer.utils.invoker import Invoker

APT_LISTS_DIR = "/var/lib/apt/lists"
PPA_SUPPORT_PACKAGES: tuple[str, ...] = ("software-properties-common",)
PPA_SUPPORT_PACKAGES_DEBIAN: tuple[str, ...] = ("python3-launchpadlib",)


class AptInstallSession:
    def __init__(
        self,
        clean_command: str,
        *,
        clean_ppas: bool = True,
        clean_cache: bool = True,
        preserve_apt_list: bool = True,
    ) -> None:
        self.clean_command = clean_command
        self.clean_ppas = clean_ppas
        self.clean_cache = clean_cache
        self.preserve_apt_list = preserve_apt_list
        self._added_ppas: list[str] = []
        self._temporary_packages: list[str] = []

    def ensure_temporary_package(
        self, package: str, *, no_install_recommends: bool = False
    ) -> None:
        name = shlex.quote(package)
        if Invoker.invoke(f"dpkg -s {name}", raise_on_failure=False) == 0:
            return
        flags = " --no-install-recommends" if no_install_recommends else ""
        Invoker.invoke(f"apt-get install -y{flags} {name}")
        self._temporary_packages.append(name)

    def add_ppas(
        self,
        ppas: list[str] | None,
        *,
        is_ubuntu: bool,
        force_on_non_ubuntu: bool,
    ) -> None:
        if not ppas:
            return
        if not is_ubuntu and not force_on_non_ubuntu:
            warnings.warn(
                "PPAs are ignored on non-Ubuntu distributions; "
                "use --force-ppas-on-non-ubuntu to include them anyway.",
                stacklevel=2,
            )
            return

        packages = PPA_SUPPORT_PACKAGES
        if not is_ubuntu:
            packages += PPA_SUPPORT_PACKAGES_DEBIAN
        for package in packages:
            self.ensure_temporary_package(package)

        for ppa in ppas:
            name = shlex.quote(ppa if ppa.startswith("ppa:") else f"ppa:{ppa}")
            # Update separately so a failed index refresh cannot lose additions.
            Invoker.invoke(f"add-apt-repository -y --no-update {name}")
            self._added_ppas.append(name)
        Invoker.invoke("apt-get update -y")

    def cleanup(self, backup: Path | None = None) -> list[Exception]:
        commands: list[str] = []
        if self.clean_ppas:
            commands.extend(
                f"add-apt-repository -y --no-update --remove {ppa}"
                for ppa in reversed(self._added_ppas)
            )
        if self.clean_cache:
            commands.append(self.clean_command)
        commands.extend(
            f"apt-get -y purge {package} --auto-remove"
            for package in reversed(self._temporary_packages)
        )
        if self.preserve_apt_list and backup is not None:
            commands.append(
                f"rm -rf -- {APT_LISTS_DIR} && mv -- {shlex.quote(str(backup))} {APT_LISTS_DIR}"
            )
        failures: list[Exception] = []
        for command in commands:
            try:
                Invoker.invoke(command)
            except Exception as exc:
                failures.append(exc)
        return failures


@contextmanager
def apt_install_session(
    clean_command: str,
    *,
    clean_ppas: bool = True,
    clean_cache: bool = True,
    preserve_apt_list: bool = True,
) -> Iterator[AptInstallSession]:
    with tempfile.TemporaryDirectory() as tempdir:
        backup: Path | None = None
        if preserve_apt_list:
            # Do not attempt a restore unless the backup completed successfully.
            Invoker.invoke(f"cp -p -R {APT_LISTS_DIR} {shlex.quote(tempdir)}")
            backup = Path(tempdir) / "lists"
        session = AptInstallSession(
            clean_command,
            clean_ppas=clean_ppas,
            clean_cache=clean_cache,
            preserve_apt_list=preserve_apt_list,
        )
        install_error: BaseException | None = None
        try:
            yield session
        except BaseException as exc:
            install_error = exc
            raise
        finally:
            failures = session.cleanup(backup)
            if failures and install_error is None:
                raise ExceptionGroup("APT cleanup failed", failures)
            if install_error is not None:
                for failure in failures:
                    install_error.add_note(f"APT cleanup also failed: {failure}")
