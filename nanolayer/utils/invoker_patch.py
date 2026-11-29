import fcntl
import struct
import sys
import termios

from invoke import terminals

_PATCH_ATTR = "_nanolayer_py314_fionread_patched"


def apply_invoke_bytes_to_read_patch() -> None:
    """Use a 4-byte FIONREAD buffer on Python 3.14+ for invoke.terminals.bytes_to_read.

    Workaround for https://github.com/pyinvoke/invoke/issues/1070 (2-byte buffer
    triggers SystemError: buffer overflow on Python 3.14+). Remove once fixed upstream.
    """
    if sys.version_info < (3, 14):
        return
    if getattr(terminals.bytes_to_read, _PATCH_ATTR, False):
        return

    def _bytes_to_read(input_) -> int:
        if terminals.isatty(input_) and terminals.has_fileno(input_):
            try:
                fionread = fcntl.ioctl(input_, termios.FIONREAD, struct.pack("i", 0))
                return int(struct.unpack("i", fionread)[0])
            except (OSError, TypeError, ValueError):
                return 1
        return 1

    setattr(_bytes_to_read, _PATCH_ATTR, True)
    terminals.bytes_to_read = _bytes_to_read