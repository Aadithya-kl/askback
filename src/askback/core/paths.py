"""How a file is named in a message that may end up in a report.

Reports are uploaded as CI artifacts and to code scanning. An absolute path in one
carries this machine's directories, a user name among them, and no writer can
reliably find a path inside a sentence afterwards. So a message that reaches a
report is built with these, and never holds one.

This covers what we write, and the file an `OSError` names. The text of any other
exception is passed on as its library wrote it.
"""

from __future__ import annotations

import os
from pathlib import Path

#: This source checkout, or None in an installed package. Only for showing a path in a message:
#: no file is found with it.
_ABOVE = Path(__file__).resolve().parents[3]
_CHECKOUT = _ABOVE if (_ABOVE / "pyproject.toml").is_file() else None


def display_path(path: str | Path) -> str:
    """`path` relative to the checkout or the current folder, else its file name alone."""
    resolved = Path(path).resolve()
    home = Path.home().resolve()
    for root in (*([_CHECKOUT] if _CHECKOUT else []), Path.cwd().resolve()):
        # Relative to a directory above the home directory would still spell out whose it is.
        if root != home and home.is_relative_to(root):
            continue
        if resolved != root and resolved.is_relative_to(root):
            return resolved.relative_to(root).as_posix()
    # The home directory's own name is the user's.
    return "." if resolved == home else resolved.name


def describe_error(exc: BaseException) -> str:
    """`Type: message`, as errors are recorded, with an `OSError`'s files named safely."""
    kind = type(exc).__name__
    if isinstance(exc, OSError) and exc.filename is not None:
        named = ", ".join(
            # A file descriptor is a number, and says nothing about this machine.
            str(f) if isinstance(f, int) else display_path(os.fsdecode(f))
            for f in (exc.filename, exc.filename2)
            if f is not None
        )
        return f"{kind}: {exc.strerror}: {named}"
    return f"{kind}: {exc}"


__all__ = ["describe_error", "display_path"]
