import pytest

from nanolayer.installers.apk.apk_installer import ApkInstaller
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


def test_apk_installer_delete_invokes_apk_del_on_alpine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked: list[str] = []
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_release_id",
        classmethod(
            lambda cls, id_like=False: LinuxInformationDesk.LinuxReleaseID.alpine
        ),
    )
    def _fake_invoke(command: str, **kwargs: object) -> int:
        invoked.append(command)
        return 0

    monkeypatch.setattr(Invoker, "invoke", staticmethod(_fake_invoke))

    ApkInstaller.delete(["jq", "curl"])
    assert invoked == ["apk del jq curl"]


def test_apk_installer_delete_rejects_non_alpine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_release_id",
        classmethod(
            lambda cls, id_like=False: LinuxInformationDesk.LinuxReleaseID.debian
        ),
    )

    with pytest.raises(AssertionError, match="alpine"):
        ApkInstaller.delete(["jq"])
