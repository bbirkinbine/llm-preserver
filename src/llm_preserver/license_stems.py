"""License-file stems, shared by pull's doc selection and admit's license copies.

A file's stem is its base name before the first dot, lowercased. Pull's
doc selection (:func:`llm_preserver.selection.is_doc_file`) keeps a
file whose stem is one of :data:`LICENSE_STEMS`. Admit's license
copying (:func:`is_license_file`, spec 0038) also takes a stem that
starts with one of them followed by ``-`` or ``_`` (``LICENSE-MODEL``,
``LICENSE_GEMMA``, ``NOTICE-THIRD-PARTY.md``); pull's rule is unchanged.
"""

from pathlib import PurePosixPath

LICENSE_STEMS = frozenset({"license", "licence", "notice", "copying", "use_policy"})
"""License-material stems (case-insensitive). ``use_policy`` covers
Meta-Llama repos, which ship license terms in USE_POLICY.md."""

_SUFFIX_SEPARATORS = ("-", "_")


def is_license_file(path: str) -> bool:
    """Return True for a file admit copies as license material.

    Args:
        path: Repo-relative or archive-relative file path.

    Returns:
        True when the base name's stem before its first dot, lowercased,
        is in :data:`LICENSE_STEMS`, or starts with one of them followed
        by ``-`` or ``_``.
    """
    stem = PurePosixPath(path).name.split(".", 1)[0].lower()
    if stem in LICENSE_STEMS:
        return True
    return any(
        stem.startswith(base + separator)
        for base in LICENSE_STEMS
        for separator in _SUFFIX_SEPARATORS
    )
