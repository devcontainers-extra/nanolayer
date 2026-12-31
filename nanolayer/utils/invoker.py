import io
import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from typing import IO

# Some processes print UTF-8 while container stdout/stderr may default to ASCII,
# causing UnicodeEncodeError without explicit UTF-8 reconfiguration.
if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")
if isinstance(sys.stderr, io.TextIOWrapper):
    sys.stderr.reconfigure(encoding="utf-8")

MAX_CAPTURED_STDERR_LINES = 25


class Invoker:
    class InvokerException(Exception):
        def __init__(
            self, command: str, error: str, stderr: str = ""
        ) -> None:
            self.command = command
            self.error = error
            self.stderr = stderr
            super().__init__(str(self))

        def __str__(self) -> str:
            if self.stderr and self.stderr not in self.error:
                return (
                    f"The command '{self.command}' failed. "
                    f"error: {self.error}\nstderr:\n{self.stderr}"
                )
            if "\nstderr:\n" in self.error:
                return f"The command '{self.command}' failed. error: {self.error}"
            return (
                f"The command '{self.command}' failed. "
                f"error: {self.error}. see logs for details."
            )

    @staticmethod
    def _stream_and_capture_stderr(
        stream: IO[bytes], captured_lines: deque[str]
    ) -> None:
        for raw_line in iter(stream.readline, b""):
            decoded = raw_line.decode("utf-8", errors="replace")
            sys.stderr.write(decoded)
            sys.stderr.flush()
            stripped = decoded.rstrip("\r\n")
            if stripped.strip():
                captured_lines.append(stripped)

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
        captured_stderr: deque[str] = deque(maxlen=MAX_CAPTURED_STDERR_LINES)
        proc = subprocess.Popen(
            command,
            shell=True,
            executable=shell,
            env=env,
            stderr=subprocess.PIPE,
        )
        assert proc.stderr is not None
        reader = threading.Thread(
            target=Invoker._stream_and_capture_stderr,
            args=(proc.stderr, captured_stderr),
            daemon=True,
        )
        reader.start()
        try:
            returncode = proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            reader.join(timeout=2.0)
            if not reader.is_alive():
                proc.stderr.close()

        if raise_on_failure and returncode != 0:
            stderr_text = "\n".join(captured_stderr)
            error_msg = f"Return Code: {returncode}"
            if stderr_text:
                error_msg = f"{error_msg}\nstderr:\n{stderr_text}"
            exc = exception_class(command=command, error=error_msg)
            exc.stderr = stderr_text
            raise exc

        return returncode
