"""The symlink check every reader and deleter of recorded paths shares.

A leaf module: :mod:`llm_preserver.coverage` needs it, and ``remove``'s
guards need ``coverage``, so it cannot live in ``remove`` (spec 0042).
"""

from pathlib import Path


def escapes_model_dir(model_dir: Path, rel_path: str) -> bool:
    """Whether deleting ``model_dir/rel_path`` would leave the model dir.

    The same symlink posture as verify (spec 0009) and every other
    archive surface: a recorded path is untrusted, and an intermediate
    symlink component could redirect an ``unlink`` at data *outside* the
    archive. Such a target is refused — the offending symlink itself is
    still swept away by the directory removal, which never follows it.
    """
    target = model_dir / rel_path
    try:
        return target.is_symlink() or not target.resolve().is_relative_to(model_dir.resolve())
    except OSError:
        return True  # unresolvable path: refuse to touch it
