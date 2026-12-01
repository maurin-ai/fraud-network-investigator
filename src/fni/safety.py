"""Guard against writing over input files.

Every command computes the full list of files it is about to write and calls
``assert_no_collision`` BEFORE writing anything. A collision is detected when an
output and an input:

* resolve to the same path (``..``, relative paths, symlinked directories), or
* are the same existing file under different names (``os.path.samefile``:
  hard links, symlinks, and names differing only in case on case-insensitive
  file systems such as default macOS APFS, where such a name "exists").

An output whose path is an existing symlink is refused too, because writing
through it would modify whatever it points to.
"""

from __future__ import annotations

import os
from pathlib import Path


class OutputCollisionError(ValueError):
    pass


def _same(a: Path, b: Path) -> bool:
    if a.resolve() == b.resolve():
        return True
    if a.exists() and b.exists():
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False
    return False


def assert_no_collision(inputs: list[str | os.PathLike], outputs: list[str | os.PathLike]) -> None:
    ins = [Path(p) for p in inputs]
    for o in map(Path, outputs):
        if o.is_symlink():
            raise OutputCollisionError(f"Refusing to write through symlink {o}")
        for i in ins:
            if _same(i, o):
                raise OutputCollisionError(
                    f"Output {o} would overwrite input {i}. Choose another --out directory. "
                    "Source data is never written to.")
