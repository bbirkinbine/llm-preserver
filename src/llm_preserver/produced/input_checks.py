"""``admit --input`` checks (spec 0036 criterion 3).

Each input names an archived model file the way ``pair add --file``
names a companion's (``OWNER/REPO/PATH``). It must be in its record
with a SHA-256 (else exit 2) and on disk as a regular file of the
recorded size (else exit 5; size, not a re-hash). Records are read
through :class:`~llm_preserver.pairings.inputs.RecordBook`, entries
found with :func:`~llm_preserver.pairings.inputs.find_file_entry`, and
the disk checked by
:func:`~llm_preserver.pairings.checks.check_entry_on_disk`, exactly as
``pair add`` does. The same input twice is refused. An input from a
produced version (``@NAMESPACE/NAME/v<N>/PATH``) is checked in
:mod:`.chain_inputs`.
"""

from llm_preserver.archive import PRODUCED_PREFIX
from llm_preserver.pairings.checks import check_entry_on_disk
from llm_preserver.pairings.inputs import RecordBook, find_file_entry
from llm_preserver.pairings.problems import Findings
from llm_preserver.references import split_model_file_target

from .chain_inputs import check_produced_input
from .checked_input import CheckedInput
from .recipe import RecipeLicense


def check_inputs(texts: list[str], book: RecordBook, findings: Findings) -> list[CheckedInput]:
    """Resolve and check every ``--input``; problems are collected."""
    if not texts:
        findings.add(2, "--input", "at least one --input OWNER/REPO/PATH is required")
        return []
    checked: list[CheckedInput] = []
    seen: set[str] = set()
    for text in texts:
        name = f"--input {text}"
        if text in seen:
            findings.add(2, name, "this input is named more than once")
            continue
        seen.add(text)
        if text.startswith(PRODUCED_PREFIX):
            found = check_produced_input(book.root, text, name, findings)
        else:
            found = _check_input(text, name, book, findings)
        if found is not None:
            checked.append(found)
    return checked


def _check_input(text: str, name: str, book: RecordBook, findings: Findings) -> CheckedInput | None:
    try:
        model_id, path = split_model_file_target(text)
    except ValueError:
        findings.add(
            2,
            name,
            "--input takes OWNER/REPO/PATH (an archived model's file) or @NAMESPACE/NAME/v<N>/PATH",
        )
        return None
    record = book.get(model_id)
    if record is None:
        reason = book.errors.get(model_id, "not an archived model")
        findings.add(2, name, f"{model_id}: {reason}")
        return None
    entry = find_file_entry(record, path)
    if entry is None:
        findings.add(2, name, f"no file at {path} in the record of {model_id}")
        return None
    if entry.sha256 is None:
        findings.add(
            2,
            name,
            "its record holds no SHA-256, so a recipe could not pin it; "
            "name a file the record hashes (`show MODEL_ID` lists them)",
        )
        return None
    before = len(findings.problems)
    check_entry_on_disk(name, entry, book.model_dir(model_id) / path, findings)
    if len(findings.problems) > before:
        return None
    return CheckedInput(
        target=text,
        sha256=entry.sha256.lower(),
        record_schema_version=record.record_schema_version,
        licenses=(RecipeLicense(model_id=model_id, license=record.license),),
        model_id=model_id,
    )
