"""Files of produced versions in a pairing (spec 0037 criteria 1-3).

``MODEL_ID`` may be an admitted ``@NAMESPACE/NAME``, spelled exactly as
the archive spells it. Within such a ``MODEL_ID`` a ``--file`` path is
``v<N>/<path>``; a file of another model is named in full, a hub file
as ``OWNER/REPO/PATH`` and a produced one as
``@NAMESPACE/NAME/v<N>/PATH``. A produced file is checked by
:func:`~llm_preserver.produced.chain_inputs.check_produced_input`, the
resolver ``admit`` uses (decision D1): in the version's record with a
SHA-256 (else 2), on disk at the recorded size and with a recipe that
still hashes to its record's pin (else 5); a version needing a newer
reader raises (exit 1).

As for hub files, a path both readings resolve is refused as
ambiguous: inside a produced id, ``v1/x/y`` could also name the hub
repo ``v1/x``.
"""

import logging
import re
from pathlib import Path

from pydantic import ValidationError

from llm_preserver.archive import PRODUCED_PREFIX
from llm_preserver.layout import model_dir_for
from llm_preserver.produced.chain_inputs import check_produced_input
from llm_preserver.produced.ids import (
    ProducedId,
    archived_case_variant,
    produced_dir,
    produced_ids,
    version_dir,
)
from llm_preserver.records import load_record
from llm_preserver.references import parse_file_target, split_produced_version

from .file_entries import find_file_entry
from .inputs import RecordBook, ResolvedFile, companion_file, lookup_file
from .models import Role
from .problems import Findings

logger = logging.getLogger(__name__)

VERSION_PATH_RE = re.compile(r"v[1-9][0-9]*/.+")
"""A path inside a produced ``MODEL_ID``: ``v<N>/<path>``."""


def is_produced_id(model_id: str) -> bool:
    """True when ``model_id`` is in the produced id class (starts with ``@``)."""
    return model_id.startswith(PRODUCED_PREFIX)


def check_produced_model_id(root: Path, model_id: str, findings: Findings) -> bool:
    """Check ``model_id`` is an admitted produced id, spelled exactly; problems are 2.

    Args:
        root: The archive root.
        model_id: The ``MODEL_ID`` argument, ``@NAMESPACE/NAME``.
        findings: Where problems are collected.

    Returns:
        True when the archive holds it in this spelling.
    """
    try:
        produced_id = ProducedId.parse(model_id)
    except ValueError as exc:
        findings.add(2, model_id, str(exc))
        return False
    if produced_id in produced_ids(root):
        return True
    variant = archived_case_variant(root, produced_id)
    if variant is not None:
        findings.add(2, model_id, f"the archive spells it {variant}; use that spelling")
    else:
        findings.add(2, model_id, "not an admitted produced id; pair a model this archive holds")
    return False


def resolve_produced(
    book: RecordBook, text: str, target: str, role: Role, findings: Findings
) -> ResolvedFile | None:
    """Resolve and check ``target``, a ``@NAMESPACE/NAME/v<N>/PATH``; problems are collected.

    Args:
        book: The run's records (its root is the archive).
        text: The ``--file`` argument, for problem reports.
        target: The file named in full.
        role: Its role.
        findings: Where problems are collected.

    Returns:
        The file, carrying its version pin; None when it has a problem.

    Raises:
        InputVersionNewerError: The version's record or recipe needs a
            newer reader (exit 1, "upgrade llm-preserver").
    """
    checked = check_produced_input(book.root, target, text, findings)
    if checked is None:
        return None
    home, path = parse_file_target(target)
    id_text, number = split_produced_version(home)
    produced_id = ProducedId.parse(id_text)
    try:  # the checked input carries the SHA-256 but not the record entry
        entry = find_file_entry(load_record(version_dir(book.root, produced_id, number)), path)
    except (OSError, ValueError, ValidationError) as exc:
        logger.warning("cannot re-read the record of %s: %s", home, exc)
        entry = None
    if entry is None:
        findings.add(2, text, f"the record of {home} could not be read again for {path}")
        return None
    return ResolvedFile(
        text=text,
        role=role,
        model_id=id_text,
        path=f"v{number}/{path}",
        entry=entry,
        model_dir=produced_dir(book.root, produced_id),
        record_schema_version=checked.record_schema_version,
        version=checked.version,
    )


def resolve_with_produced(
    text: str, path: str, role: Role, model_id: str, book: RecordBook, findings: Findings
) -> ResolvedFile | None:
    """Resolve a ``--file`` of a produced ``MODEL_ID``, or one naming a produced file.

    Two readings, as for hub files: ``path`` inside ``MODEL_ID``, and
    ``path`` as another model's file named in full. A reading "finds"
    the file when it resolves or when the file is in the record but
    changed on disk (code 5); both finding it is ambiguous (2).

    Args:
        text: The ``--file`` argument, for problem reports.
        path: Its path part.
        role: Its role.
        model_id: The pairing's ``MODEL_ID``.
        book: The run's records.
        findings: Where problems are collected.

    Returns:
        The file, or None with its problems collected.

    Raises:
        InputVersionNewerError: A produced version needs a newer reader.
    """
    own_findings, full_findings = Findings(), Findings()
    own = _own_reading(text, path, role, model_id, book, own_findings)
    full_id, full = _full_reading(text, path, role, book, full_findings)
    own_found = own is not None or _drifted(own_findings)
    full_found = full is not None or _drifted(full_findings)
    if own_found and full_found:
        findings.add(
            2,
            text,
            f"ambiguous: {path} is a file of {model_id} and also names a file of {full_id}; "
            "pair one of them on its own",
        )
        return None
    if own is not None:
        return own
    if full is not None:
        return full
    if own_found:  # the reading that found the file reports it alone
        reported = [own_findings]
    elif full_found:
        reported = [full_findings]
    else:
        reported = [own_findings, full_findings]
    for collected in reported:
        findings.problems.extend(collected.problems)
        findings.next_steps.extend(collected.next_steps)
    if not any(collected.problems for collected in reported):
        findings.add(2, text, _nowhere(model_id, full_id, book))
    return None


def archived_file_path(root: Path, target: str) -> Path:
    """Where a ``model-file`` target is archived, hub or produced.

    Raises:
        ValueError: ``target`` is not a valid ``model-file`` target.
    """
    home, path = parse_file_target(target)
    if not is_produced_id(home):
        return model_dir_for(root, home) / path
    id_text, number = split_produced_version(home)
    return version_dir(root, ProducedId.parse(id_text), number) / path


def _own_reading(
    text: str, path: str, role: Role, model_id: str, book: RecordBook, findings: Findings
) -> ResolvedFile | None:
    """``path`` read inside ``model_id``: ``v<N>/<path>`` for a produced id."""
    if not is_produced_id(model_id):
        return lookup_file(book, model_id, path, text, role)
    if VERSION_PATH_RE.fullmatch(path) is None:
        return None
    return resolve_produced(book, text, f"{model_id}/{path}", role, findings)


def _full_reading(
    text: str, path: str, role: Role, book: RecordBook, findings: Findings
) -> tuple[str | None, ResolvedFile | None]:
    """``path`` read as another model's file named in full: ``(its home, file)``."""
    if not path.startswith(PRODUCED_PREFIX):
        return companion_file(book, path, text, role)
    home = "/".join(path.split("/", 3)[:3])
    return home, resolve_produced(book, text, path, role, findings)


def _drifted(findings: Findings) -> bool:
    """True when a reading found the file in its record but changed on disk (code 5)."""
    return any(problem.code == 5 for problem in findings.problems)


def _nowhere(model_id: str, full_id: str | None, book: RecordBook) -> str:
    """The "no file at this path" detail when neither reading reported a problem."""
    where = f"the record of {model_id}"
    if is_produced_id(model_id):
        where += " (a file of a produced id is named v<N>/PATH)"
    if full_id is not None:
        reason = book.errors.get(full_id)
        where += f" or of {full_id}" + (f" ({reason})" if reason else "")
    return f"no file at this path in {where}"
