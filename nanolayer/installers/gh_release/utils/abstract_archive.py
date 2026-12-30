from abc import ABC, abstractmethod


class AbstractExtendedArchive(ABC):
    @abstractmethod
    def get_member_permissions(self, member_name: str) -> int:
        raise NotImplementedError()

    @abstractmethod
    def get_names_by_prefix(self, prefix: str) -> list[str]:
        raise NotImplementedError()

    @abstractmethod
    def get_names_by_suffix(self, suffix: str) -> list[str]:
        raise NotImplementedError()

    @abstractmethod
    def names_by_filename(self, filename: str) -> list[str]:
        raise NotImplementedError()

    @abstractmethod
    def get_file_members(self) -> list[str]:
        raise NotImplementedError()
