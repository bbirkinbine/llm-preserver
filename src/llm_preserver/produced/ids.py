"""The ``@NAMESPACE/NAME`` id class and its version directories (spec 0036 2, 12).

A produced id names models the owner made; both parts follow the hub
id component rule (:data:`~llm_preserver.records.ID_COMPONENT_RE`), and
the leading ``@`` keeps it apart from every hub id. Each admission is a
version directory ``v<N>`` (``N`` from 1, no leading zero) under
``models/@NAMESPACE/NAME/``, assembled first under
``.staging/@NAMESPACE/NAME/``.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.archive import PRODUCED_PREFIX, real_subdirs
from llm_preserver.layout import MODELS_DIRNAME, STAGING_DIRNAME
from llm_preserver.records import ID_COMPONENT_RE

VERSION_DIR_RE = re.compile(r"v([1-9][0-9]*)")
"""A version directory's name: ``v`` and a number from 1, no leading zero."""

ID_RULE = (
    "a produced id is @NAMESPACE/NAME, each part a letter or digit followed by "
    "letters, digits, '.', '_' or '-'"
)


@dataclass(frozen=True)
class ProducedId:
    """A parsed ``@NAMESPACE/NAME`` id.

    Attributes:
        namespace: The part after ``@`` (the owner's namespace).
        name: The part after ``/``.
    """

    namespace: str
    name: str

    @classmethod
    def parse(cls, text: str) -> "ProducedId":
        """Parse ``@NAMESPACE/NAME``.

        Raises:
            ValueError: ``text`` does not follow the id rule; the
                message states the rule.
        """
        namespace, sep, name = text.removeprefix(PRODUCED_PREFIX).partition("/")
        if (
            not text.startswith(PRODUCED_PREFIX)
            or not sep
            or not ID_COMPONENT_RE.fullmatch(namespace)
            or not ID_COMPONENT_RE.fullmatch(name)
        ):
            raise ValueError(ID_RULE)
        return cls(namespace=namespace, name=name)

    def __str__(self) -> str:
        """``@NAMESPACE/NAME``."""
        return f"{PRODUCED_PREFIX}{self.namespace}/{self.name}"

    @property
    def namespace_dir(self) -> str:
        """The namespace directory's name, ``@NAMESPACE``."""
        return f"{PRODUCED_PREFIX}{self.namespace}"


def produced_dir(root: Path, produced_id: ProducedId) -> Path:
    """``models/@NAMESPACE/NAME``: where every version of the id lives."""
    return root / MODELS_DIRNAME / produced_id.namespace_dir / produced_id.name


def version_dir(root: Path, produced_id: ProducedId, version: int) -> Path:
    """``models/@NAMESPACE/NAME/v<version>``."""
    return produced_dir(root, produced_id) / f"v{version}"


def staging_leaf(root: Path, produced_id: ProducedId) -> Path:
    """``.staging/@NAMESPACE/NAME``: where a version is assembled and claimed."""
    return root / STAGING_DIRNAME / produced_id.namespace_dir / produced_id.name


def existing_versions(root: Path, produced_id: ProducedId) -> list[int]:
    """The version numbers present for ``produced_id``, ascending.

    Only real directories named like a version count; a file, a
    symlink or a stray name (``v01``, ``V2``, ``notes``) is not a version.
    """
    home = produced_dir(root, produced_id)
    if home.is_symlink() or not home.is_dir():
        return []
    numbers = []
    for child in real_subdirs(home):
        match = VERSION_DIR_RE.fullmatch(child.name)
        if match is not None:
            numbers.append(int(match.group(1)))
    return sorted(numbers)


def produced_ids(root: Path) -> list[ProducedId]:
    """Every produced id with a directory under ``models/``, sorted.

    The ``@`` directories :func:`llm_preserver.archive.iter_model_dirs`
    skips; a directory whose name does not parse as an id is left out.
    """
    models = root / MODELS_DIRNAME
    if models.is_symlink() or not models.is_dir():
        return []
    found = []
    for namespace_dir in sorted(real_subdirs(models)):
        if not namespace_dir.name.startswith(PRODUCED_PREFIX):
            continue
        for name_dir in sorted(real_subdirs(namespace_dir)):
            try:
                found.append(ProducedId.parse(f"{namespace_dir.name}/{name_dir.name}"))
            except ValueError:
                continue
    return found


def archived_case_variant(root: Path, produced_id: ProducedId) -> str | None:
    """The archived spelling ``produced_id`` differs from only by case, or None.

    Archives are copied to case-insensitive shares, so an id that
    differs from an archived one only by case is refused on every
    filesystem (spec 0036 criterion 2). The namespace is compared too:
    ``@ACME/x`` conflicts with an archived ``@acme/``; the answer is the
    archived full id when the name is there as well, else the archived
    namespace. Directory names are read, never opened by the asked
    spelling, so a case-insensitive filesystem cannot hide a conflict.
    """
    models = root / MODELS_DIRNAME
    if models.is_symlink() or not models.is_dir():
        return None
    wanted_ns = produced_id.namespace_dir
    namespaces = [d for d in real_subdirs(models) if d.name.casefold() == wanted_ns.casefold()]
    for namespace_dir in namespaces:
        names = [
            d
            for d in real_subdirs(namespace_dir)
            if d.name.casefold() == produced_id.name.casefold()
        ]
        for name_dir in names:
            if (namespace_dir.name, name_dir.name) != (wanted_ns, produced_id.name):
                return f"{namespace_dir.name}/{name_dir.name}"
        if namespace_dir.name != wanted_ns:
            return namespace_dir.name
    return None
