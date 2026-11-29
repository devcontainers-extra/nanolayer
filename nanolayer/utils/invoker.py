import io
import os
import sys
import shutil
from typing import Optional, Type

import invoke
from nanolayer.utils.invoker_patch import apply_invoke_bytes_to_read_patch
apply_invoke_bytes_to_read_patch()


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
        exception_class: Type["Invoker.InvokerException"] = InvokerException,
        clean_history: bool = True,
        envs: Optional[dict[str, str]] = None,
    ) -> int:
        apply_invoke_bytes_to_read_patch()
        Invoker.check_root_privileges()

        env = dict(envs) if envs is not None else {}
        if clean_history:
            env["HISTFILE"] = "/dev/null"

        env.setdefault("DEBIAN_FRONTEND", "noninteractive")

        shell = shutil.which("bash") or "/bin/sh"

        response = invoke.run(
            command,
            shell=shell,
            out_stream=sys.stdout,
            err_stream=sys.stderr,
            pty=True,
            warn=True,
            echo=True,
            env=env,
        )

        if response is None:
            if raise_on_failure:
                raise exception_class(command=command, error="No result returned")
            return 1

        if raise_on_failure and not response.ok:
            raise exception_class(
                command=command, error=f"Return Code: {response.return_code}"
            )

        return response.return_code
