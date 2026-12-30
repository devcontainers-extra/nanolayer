import io
import os
import shutil
import subprocess
import sys

# Some processes print UTF-8 while container stdout/stderr may default to ASCII,
# causing UnicodeEncodeError without explicit UTF-8 reconfiguration.
if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")
if isinstance(sys.stderr, io.TextIOWrapper):
    sys.stderr.reconfigure(encoding="utf-8")


class Invoker:
    class InvokerException(Exception):
        def __init__(self, command: str, error: str) -> None:
            self.command = command
            self.error = error

        def __str__(self) -> str:
            return (
                f"The command '{self.command}' failed. "
                f"error: {self.error}. see logs for details."
            )

    @staticmethod
    def check_root_privileges() -> None:
        # credit: https://stackoverflow.com/a/69134255/5922329
        if not os.environ.get("SUDO_UID") and os.geteuid() != 0:
            raise PermissionError("You need to run this script with sudo or as root.")

    @staticmethod
    def invoke(
        command: str,
        raise_on_failure: bool = True,
        exception_class: type["Invoker.InvokerException"] = InvokerException,
        clean_history: bool = True,
        envs: dict[str, str] | None = None,
    ) -> int:
        Invoker.check_root_privileges()

        env = os.environ.copy()
        if envs is not None:
            env.update(envs)
        if clean_history:
            env["HISTFILE"] = "/dev/null"

        env.setdefault("DEBIAN_FRONTEND", "noninteractive")

        shell = shutil.which("bash") or "/bin/sh"

        print(command, flush=True)
        result = subprocess.run(
            command,
            shell=True,
            executable=shell,
            env=env,
            check=False,
        )

        if raise_on_failure and result.returncode != 0:
            raise exception_class(
                command=command, error=f"Return Code: {result.returncode}"
            )

        return result.returncode
