import sys
from typing import TYPE_CHECKING

import pytest

from nanolayer.installers.devcontainer_feature.oci_feature_installer import (
    OCIFeatureInstaller,
)

if sys.platform != "win32" or TYPE_CHECKING:
    import pwd
else:
    pytest.skip("POSIX pwd module is required", allow_module_level=True)


def _pw(name: str, uid: int) -> pwd.struct_passwd:
    return pwd.struct_passwd((name, "x", uid, uid, "", f"/home/{name}", "/bin/sh"))


def test_resolve_remote_user_returns_explicit_user_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users = {"customuser": _pw("customuser", 1005)}
    monkeypatch.setattr(pwd, "getpwnam", lambda name: users[name])

    resolved = OCIFeatureInstaller._resolve_remote_user("customuser")
    assert resolved.pw_name == "customuser"
    assert resolved.pw_uid == 1005


def test_resolve_remote_user_falls_back_to_ordered_base_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    users = {"node": _pw("node", 1000), "codespace": _pw("codespace", 1001)}

    def _fake_getpwnam(name: str) -> pwd.struct_passwd:
        if name not in users:
            raise KeyError(name)
        return users[name]

    monkeypatch.setattr(pwd, "getpwnam", _fake_getpwnam)

    resolved = OCIFeatureInstaller._resolve_remote_user("missing-user")
    assert resolved.pw_name == "node"


@pytest.mark.parametrize(
    "available_uids,current_uid,expected_name",
    [
        ({1000: _pw("ubuntu", 1000), 0: _pw("root", 0)}, 0, "ubuntu"),
        ({0: _pw("root", 0)}, 0, "root"),
        ({2000: _pw("runner", 2000)}, 2000, "runner"),
    ],
)
def test_resolve_remote_user_uid_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
    available_uids: dict[int, pwd.struct_passwd],
    current_uid: int,
    expected_name: str,
) -> None:
    def _no_named_user(name: str) -> pwd.struct_passwd:
        raise KeyError(name)

    def _fake_getpwuid(uid: int) -> pwd.struct_passwd:
        if uid not in available_uids:
            raise KeyError(uid)
        return available_uids[uid]

    monkeypatch.setattr(pwd, "getpwnam", _no_named_user)
    monkeypatch.setattr(pwd, "getpwuid", _fake_getpwuid)
    monkeypatch.setattr("os.getuid", lambda: current_uid)

    resolved: pwd.struct_passwd = OCIFeatureInstaller._resolve_remote_user(None)
    assert resolved.pw_name == expected_name
