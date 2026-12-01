"""Guard against writing over input files.

Every command that reads input files computes the full list of files it is about to write (temporary
files included) and calls ``assert_no_collision`` BEFORE writing anything; commands that replace a
whole directory also call ``assert_no_input_inside``. A collision is detected when an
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


def assert_no_input_inside(inputs: list[str | os.PathLike], dirs: list[str | os.PathLike]) -> None:
    """Refuse when an input lies inside a directory that a command will create, replace or remove
    (resolved paths and same-file checks on every ancestor, so symlinked or case-variant aliases
    of the directory are caught too)."""
    for i in map(Path, inputs):
        ancestors = [i.resolve().parent, *i.resolve().parent.parents]
        for d in map(Path, dirs):
            if any(_same(a, d) for a in ancestors):
                raise OutputCollisionError(
                    f"Input {i} lies inside {d}, which this command would replace. Choose another output location.")


def write_text_atomic(path: str | os.PathLike, text: str) -> None:
    """Write to a NEW temporary sibling (O_EXCL: an existing name, symlink or hard link, is never written
    through), then rename it onto ``path``: readers never see a half-written file."""
    path = Path(path)
    tmp = tmp_json(path)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise OutputCollisionError(
            f"temporary file {tmp} already exists (left by an interrupted run?); inspect and remove it") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)  # only the temporary file this call created
        raise


def write_json_atomic(path: str | os.PathLike, obj, **dump_kw) -> None:
    """JSON variant of ``write_text_atomic``."""
    import json

    kw = {"indent": 2, "default": str, **dump_kw}
    write_text_atomic(path, json.dumps(obj, **kw) + "\n")


def tmp_json(path: str | os.PathLike) -> Path:
    """The temporary sibling used by ``write_json_atomic`` (listed among planned outputs)."""
    path = Path(path)
    return path.with_name(f".{path.name}.tmp")
