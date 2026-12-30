import os
import platform
from enum import Enum
from typing import Optional


class EnvFile:
    @staticmethod
    def parse(path: str) -> dict[str, str]:
        items: dict[str, str] = {}
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                items[key.strip()] = value.strip().strip('"').strip("'")
        return items


class ProcFile:
    @staticmethod
    def parse(path: str) -> dict[str, str]:
        items: dict[str, str] = {}
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                if ":" in line:
                    key, value = line.split(":", 1)
                    items[key.strip()] = value.strip()
        return items


class LinuxInformationDesk:
    OS_RELEASE_PATH = "/etc/os-release"

    class Bitness(Enum):
        B32BIT = "32bit"
        B64BIT = "64bit"

    class Architecture(Enum):
        ARM64 = "arm64"
        x86_64 = "x86_64"
        ARMV5 = "armv5"
        ARMV6 = "armv6"
        ARMV7 = "armv7"
        ARMHF = "armhf"
        ARM32 = "arm32"
        I386 = "i386"
        I686 = "i686"
        PPC64 = "ppc64"
        S390 = "s390"
        RISCV64 = "riscv64"
        LOONGARCH64 = "loongarch64"
        MIPS = "mips"
        SPARC = "sparc"
        OTHER = "other"

    @classmethod
    def get_architecture(cls) -> "LinuxInformationDesk.Architecture":
        architecture = platform.machine().lower()
        if "x86_64" in architecture or "amd64" in architecture:
            return cls.Architecture.x86_64
        if "arm64" in architecture or "aarch64" in architecture:
            return cls.Architecture.ARM64
        if "armv5" in architecture:
            return cls.Architecture.ARMV5
        if "armv6" in architecture:
            return cls.Architecture.ARMV6
        if "armv7" in architecture:
            return cls.Architecture.ARMV7
        if "armhf" in architecture:
            return cls.Architecture.ARMHF
        if "i386" in architecture:
            return cls.Architecture.I386
        if "i686" in architecture:
            return cls.Architecture.I686
        if "ppc" in architecture:
            return cls.Architecture.PPC64
        if "arm32" in architecture:
            return cls.Architecture.ARM32
        if "s390" in architecture:
            return cls.Architecture.S390
        if "riscv64" in architecture:
            return cls.Architecture.RISCV64
        if "loongarch64" in architecture or "loong64" in architecture:
            return cls.Architecture.LOONGARCH64
        if "mips" in architecture:
            return cls.Architecture.MIPS
        if "sparc" in architecture:
            return cls.Architecture.SPARC
        return cls.Architecture.OTHER

    class LinuxReleaseID(Enum):
        ubuntu = "ubuntu"
        debian = "debian"
        alpine = "alpine"
        rhel = "rhel"
        fedora = "fedora"
        opensuse = "opensuse"
        raspbian = "raspbian"
        manjaro = "manjaro"
        arch = "arch"

    @classmethod
    def _get_release_id_str(cls, id_like: bool = False) -> str:
        # Reading OS metadata does not require elevated privileges.
        parsed_os_release = EnvFile.parse(cls.OS_RELEASE_PATH)

        if id_like:
            os_release_id = parsed_os_release.get("ID_LIKE")
            if os_release_id is None:
                os_release_id = parsed_os_release["ID"]
        else:
            os_release_id = parsed_os_release["ID"]

        return os_release_id

    @classmethod
    def get_bitness(cls) -> "LinuxInformationDesk.Bitness":
        bitness = platform.architecture()[0]

        if "32" in bitness:
            return cls.Bitness.B32BIT
        if "64" in bitness:
            return cls.Bitness.B64BIT
        raise ValueError(f"could not resolve bitness: {bitness}")

    @classmethod
    def get_release_id(
        cls, id_like: bool = False
    ) -> Optional["LinuxInformationDesk.LinuxReleaseID"]:
        os_release_id = cls._get_release_id_str(id_like=id_like).lower()

        if "ubuntu" in os_release_id:
            return cls.LinuxReleaseID.ubuntu
        if "debian" in os_release_id:
            return cls.LinuxReleaseID.debian
        if "alpine" in os_release_id:
            return cls.LinuxReleaseID.alpine
        if "fedora" in os_release_id:
            return cls.LinuxReleaseID.fedora
        if "opensuse" in os_release_id:
            return cls.LinuxReleaseID.opensuse
        if "rhel" in os_release_id:
            return cls.LinuxReleaseID.rhel
        if "raspbian" in os_release_id:
            return cls.LinuxReleaseID.raspbian
        if "manjaro" in os_release_id:
            return cls.LinuxReleaseID.manjaro
        if "arch" in os_release_id:
            return cls.LinuxReleaseID.arch
        return None

    @staticmethod
    def has_root_privileges() -> bool:
        # credit: https://stackoverflow.com/a/69134255/5922329
        return bool(os.environ.get("SUDO_UID")) or os.geteuid() == 0