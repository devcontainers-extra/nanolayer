import shlex
from typing import List, Optional

from nanolayer.installers.apt_common import apt_install_session
from nanolayer.installers.apt_get.apt_get_installer import AptGetInstaller
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


class AptitudeInstaller:
    @classmethod
    def is_debian_like(cls) -> bool:
        return (
            LinuxInformationDesk.get_release_id(id_like=True)
            == LinuxInformationDesk.LinuxReleaseID.debian
        )

    @classmethod
    def install(
        cls,
        packages: List[str],
        ppas: Optional[List[str]] = None,
        force_ppas_on_non_ubuntu: bool = False,
        clean_ppas: bool = True,
        clean_cache: bool = True,
        preserve_apt_list: bool = True,
    ) -> None:
        assert (
            cls.is_debian_like()
        ), "aptitude should be used on debian-like linux distribution (debian, ubuntu, raspian  etc)"

        package_args = shlex.join([package.strip() for package in packages])
        with apt_install_session(
            "apt-get clean",
            clean_ppas=clean_ppas,
            clean_cache=clean_cache,
            preserve_apt_list=preserve_apt_list,
        ) as session:
            Invoker.invoke("apt-get update -y")
            session.ensure_temporary_package("aptitude", no_install_recommends=True)
            session.clean_command = "aptitude clean"
            if ppas:
                session.add_ppas(
                    ppas,
                    is_ubuntu=AptGetInstaller.is_ubuntu(),
                    force_on_non_ubuntu=force_ppas_on_non_ubuntu,
                )
            Invoker.invoke(
                f"aptitude install -y {package_args}"
            )
