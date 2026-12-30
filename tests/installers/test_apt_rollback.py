import unittest
from typing import Any
from unittest.mock import patch

from nanolayer.installers.apt.apt_installer import AptInstaller
from nanolayer.installers.apt_get.apt_get_installer import AptGetInstaller
from nanolayer.installers.aptitude.aptitude_installer import AptitudeInstaller
from nanolayer.utils.invoker import Invoker
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

BACKUP_PREFIX = "cp -p -R /var/lib/apt/lists "
RESTORE_PREFIX = "rm -rf -- /var/lib/apt/lists && mv -- "
FIRST_PPA = "add-apt-repository -y --no-update ppa:example/first"
SECOND_PPA = "add-apt-repository -y --no-update ppa:example/second"
REMOVE_FIRST_PPA = "add-apt-repository -y --no-update --remove ppa:example/first"
REMOVE_SECOND_PPA = "add-apt-repository -y --no-update --remove ppa:example/second"
PURGE_SUPPORT = "apt-get -y purge software-properties-common --auto-remove"
PURGE_APTITUDE = "apt-get -y purge aptitude --auto-remove"


class TestAptRollback(unittest.TestCase):
    def setUp(self) -> None:
        self.commands: list[str] = []
        self.installed: set[str] = set()
        self.errors: dict[str, Exception] = {}
        self.fail_backup = False
        self.fail_on_update_number: int | None = None
        self.update_count = 0
        self.enterContext(patch.object(Invoker, "invoke", side_effect=self._invoke))
        self.enterContext(
            patch.object(
                LinuxInformationDesk,
                "get_release_id",
                side_effect=lambda id_like=False: (
                    LinuxInformationDesk.LinuxReleaseID.debian
                    if id_like
                    else LinuxInformationDesk.LinuxReleaseID.ubuntu
                ),
            )
        )

    def _invoke(self, command: str, *, raise_on_failure: bool = True) -> int:
        self.commands.append(command)
        if command.startswith(BACKUP_PREFIX) and self.fail_backup:
            raise RuntimeError("backup failed")
        if command == "apt-get update -y":
            self.update_count += 1
            if self.update_count == self.fail_on_update_number:
                raise RuntimeError("index refresh failed")
        if command in self.errors:
            raise self.errors[command]
        if command.startswith("dpkg -s "):
            self.assertFalse(raise_on_failure)
            return int(command.removeprefix("dpkg -s ") not in self.installed)
        return 0

    def _assert_partial_ppa_rollback(self, installer: Any, clean: str) -> None:
        primary = RuntimeError("could not add second repository")
        self.errors = {SECOND_PPA: primary}
        ppas = ["example/first", "ppa:example/second"]

        with self.assertRaises(RuntimeError) as actual:
            installer.install(["jq"], ppas=ppas)

        self.assertIs(actual.exception, primary)
        self.assertEqual(ppas, ["example/first", "ppa:example/second"])
        self.assertIn(FIRST_PPA, self.commands)
        self.assertNotIn(REMOVE_SECOND_PPA, self.commands)
        self.assertIn(REMOVE_FIRST_PPA, self.commands)
        self.assertIn(clean, self.commands)
        self.assertIn(PURGE_SUPPORT, self.commands)
        self.assertEqual(PURGE_APTITUDE in self.commands, installer is AptitudeInstaller)
        self.assertTrue(self.commands[-1].startswith(RESTORE_PREFIX))

    def test_partial_ppa_setup_is_rolled_back_for_apt(self) -> None:
        self._assert_partial_ppa_rollback(AptInstaller, "apt clean")

    def test_partial_ppa_setup_is_rolled_back_for_apt_get(self) -> None:
        self._assert_partial_ppa_rollback(AptGetInstaller, "apt-get clean")

    def test_partial_ppa_setup_is_rolled_back_for_aptitude(self) -> None:
        self._assert_partial_ppa_rollback(AptitudeInstaller, "aptitude clean")

    def test_failed_index_refresh_keeps_the_ppa_journal(self) -> None:
        self.fail_on_update_number = 2

        with self.assertRaisesRegex(RuntimeError, "index refresh failed"):
            AptGetInstaller.install(["jq"], ppas=["example/first", "example/second"])

        removals = [cmd for cmd in self.commands if "--remove ppa:" in cmd]
        self.assertEqual(removals, [REMOVE_SECOND_PPA, REMOVE_FIRST_PPA])
        self.assertTrue(self.commands[-1].startswith(RESTORE_PREFIX))

    def test_failed_second_helper_install_purges_first_helper(self) -> None:
        self.errors = {"apt-get install -y python3-launchpadlib": RuntimeError("helper failed")}
        with patch.object(
            LinuxInformationDesk,
            "get_release_id",
            return_value=LinuxInformationDesk.LinuxReleaseID.debian,
        ):
            with self.assertRaisesRegex(RuntimeError, "helper failed"):
                AptGetInstaller.install(
                    ["jq"], ppas=["example/first"], force_ppas_on_non_ubuntu=True
                )

        self.assertIn(PURGE_SUPPORT, self.commands)
        self.assertNotIn("apt-get -y purge python3-launchpadlib --auto-remove", self.commands)
        self.assertNotIn(FIRST_PPA, self.commands)
        self.assertTrue(self.commands[-1].startswith(RESTORE_PREFIX))

    def test_cleanup_failures_do_not_mask_install_error_or_skip_restore(self) -> None:
        primary = RuntimeError("package install failed")
        self.errors = {
            "apt-get install -y --no-install-recommends jq": primary,
            REMOVE_FIRST_PPA: RuntimeError("repository removal failed"),
            "apt-get clean": RuntimeError("archive cleaning failed"),
        }

        with self.assertRaises(RuntimeError) as actual:
            AptGetInstaller.install(["jq"], ppas=["example/first"])

        self.assertIs(actual.exception, primary)
        self.assertEqual(
            getattr(primary, "__notes__", []),
            [
                "APT cleanup also failed: repository removal failed",
                "APT cleanup also failed: archive cleaning failed",
            ],
        )
        self.assertIn(PURGE_SUPPORT, self.commands)
        self.assertTrue(self.commands[-1].startswith(RESTORE_PREFIX))

    def test_successful_install_reports_cleanup_failure_and_attempts_restore(self) -> None:
        cleanup_error = RuntimeError("archive cleaning failed")
        self.errors = {"apt-get clean": cleanup_error}
        self.installed.add("software-properties-common")

        with self.assertRaises(ExceptionGroup) as actual:
            AptGetInstaller.install(["jq"], ppas=["example/first"])

        self.assertEqual(actual.exception.exceptions, (cleanup_error,))
        self.assertNotIn(PURGE_SUPPORT, self.commands)
        self.assertTrue(self.commands[-1].startswith(RESTORE_PREFIX))

    def test_backup_failure_does_not_run_install_or_cleanup(self) -> None:
        self.fail_backup = True
        with self.assertRaisesRegex(RuntimeError, "backup failed"):
            AptitudeInstaller.install(["jq"])
        self.assertEqual(len(self.commands), 1)
        self.assertTrue(self.commands[0].startswith(BACKUP_PREFIX))
