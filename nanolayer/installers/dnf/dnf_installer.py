import shlex

from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


class DnfInstaller:
    SUPPORTED_RELEASE_IDS = frozenset(
        {
            LinuxInformationDesk.LinuxReleaseID.fedora,
            LinuxInformationDesk.LinuxReleaseID.rhel,
        }
    )

    @classmethod
    def is_rhel_or_fedora_like(cls) -> bool:
        return (
            LinuxInformationDesk.get_release_id(id_like=True)
            in cls.SUPPORTED_RELEASE_IDS
        )

    @classmethod
    def install(cls, packages: list[str]) -> None:
        assert cls.is_rhel_or_fedora_like(), (
            "dnf should be used on RHEL/Fedora-like linux distributions "
            "(RHEL, CentOS, Rocky, Alma, Fedora, Universal Blue, etc.)"
        )

        cleaned_packages = [package.strip() for package in packages if package.strip()]
        if not cleaned_packages:
            raise ValueError("packages cannot be empty")

        package_args = shlex.join(cleaned_packages)
        try:
            Invoker.invoke(command=f"dnf install -y {package_args}")
        finally:
            Invoker.invoke(command="dnf clean all")
