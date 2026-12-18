"""Pull record-keeping: fold a pull into the record, write the manifest.

Split out of ``pull.py`` (300-line rule): this module owns what a
completed pull writes *about* the files — ``pull.py`` owns the files
themselves (stage, hash, verify, move).
"""

import datetime
import hashlib
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from llm_preserver.hub import RepoInfo
from llm_preserver.layout import source_repo_url, split_repo_id
from llm_preserver.pull_scope import ScopeClaim
from llm_preserver.records import (
    MANIFEST_FILENAME,
    RECORD_FILENAME,
    ArtifactEntry,
    ArtifactFormat,
    BaseModelSource,
    FileEntry,
    ModelRecord,
    Role,
    derive_artifact_provenance,
    is_local_derivative,
    stamp_current_schema,
)


def _usable_claim(base_model: str | None) -> str | None:
    """The card's ``base_model`` if it is a repo id, else nothing.

    Card values are hub-supplied free text: real cards carry a full
    URL, a bare model name, or a ``.../tree/main`` suffix. Feeding one
    into the record raised a validator error *after* the payload had
    landed, leaving bytes with no record and a repo that could never be
    archived (review, 2026-08-11).

    Dropping an unusable claim is the same discipline as never
    inventing one: the advisory has already told the human the value is
    not a usable repo id, and a lineage field the tool cannot represent
    is better absent than fatal.
    """
    if base_model is None:
        return None
    try:
        split_repo_id(base_model)
    except ValueError:
        return None
    return base_model


def artifact_for(
    record: ModelRecord, subdir: ArtifactFormat, source_repo: str
) -> ArtifactEntry | None:
    """The artifact a pull of ``source_repo`` into ``subdir`` belongs to, or None.

    v1 records carry no ``source_repo``; a same-format artifact without one
    is this pull's own history, not a different source, so it is the match
    and its source is filled in. An entry the owner flagged
    ``local_derivative`` is not hub history: it is theirs, and a pull never
    adopts it (spec 0032 decision B).

    Args:
        record: The model's record; a v1 match is updated in place.
        subdir: The format subdirectory the pull lands in.
        source_repo: The source repo's URL.

    Returns:
        The artifact, or None when this pull's would be new.
    """
    same_format = [a for a in record.artifacts if a.format == subdir]
    for artifact in same_format:
        if artifact.source_repo == source_repo:
            return artifact
    for artifact in same_format:
        if artifact.source_repo is None and not is_local_derivative(artifact):
            artifact.source_repo = source_repo
            return artifact
    return None


def update_record(
    record: ModelRecord | None,
    info: RepoInfo,
    repo_id: str,
    creator: str,
    name: str,
    roles: list[Role],
    subdir: ArtifactFormat,
    new_entries: Sequence[FileEntry],
    asserted_base: str | None = None,
    scope_claim: ScopeClaim | None = None,
) -> ModelRecord:
    """Fold this pull's files into the one record that spans formats.

    Re-pulling updates the matching artifact (same format and source
    repo) in place — replacing re-downloaded file entries, keeping the
    rest — and never clobbers artifacts recorded by earlier pulls. A
    v1-era artifact of the same format with no ``source_repo`` is the
    merge target (the source is filled in), not a duplicate. Hub facts
    are never erased: ``pipeline_tag`` (like ``license``) only
    overwrites with a non-null value. ``artifact.revision`` becomes
    this pull's commit (most-recent-pull semantics); each file keeps
    its own ``FileEntry.revision`` pin.

    Args:
        record: The model's existing record, or None for a first pull.
        info: The repo metadata this pull resolved.
        repo_id: The hub repo the files came from.
        creator: Canonical model creator (directory segment).
        name: Canonical model name (directory segment).
        roles: Validated roles to assign; merged into existing roles.
        subdir: The format subdirectory the pull landed in.
        new_entries: File entries for everything this pull archived.
        asserted_base: A curator-asserted ``base_model`` from
            ``--base-model``. Beats the card's declaration, because a
            human looking at the repo outranks metadata they can see is
            wrong or absent (spec 0017 criterion 6).
        scope_claim: What this pull can claim about the artifact's scope
            (spec 0041), or None for nothing.

    Returns:
        The updated (or freshly built) record, ready to save.
    """
    source_repo = source_repo_url(repo_id)
    today = datetime.date.today()
    # Lineage the ADR 0003 layout no longer states structurally: a quant
    # is its own directory, so the relationship lives in the record.
    # Attribution travels with the claim — an unattributable lineage is
    # exactly what the field pair exists to prevent.
    base_source: BaseModelSource = "asserted" if asserted_base else "card"
    base = asserted_base or _usable_claim(info.base_model)
    if record is None:
        record = ModelRecord(
            name=name,
            hub_id=f"{creator}/{name}",
            roles=roles,
            pipeline_tag=info.pipeline_tag,
            license=info.license,
            base_model=base,
            base_model_source=base_source if base else None,
        )
    else:
        if info.pipeline_tag is not None:
            record.pipeline_tag = info.pipeline_tag
        if record.license is None:
            record.license = info.license
        record.roles.extend(role for role in roles if role not in record.roles)
        # A curator assertion overwrites; a card declaration only fills
        # a gap, so re-pulling never downgrades a human's judgment to
        # whatever the card happens to say today.
        if asserted_base or (base and record.base_model is None):
            record.base_model = base
            record.base_model_source = base_source
    artifact = artifact_for(record, subdir, source_repo)
    created = artifact is None
    if artifact is None:
        artifact = ArtifactEntry(
            format=subdir,
            source_repo=source_repo,
            provenance="hashed-locally",  # recomputed below from the files
        )
        record.artifacts.append(artifact)
    by_path = {entry.path: index for index, entry in enumerate(artifact.files)}
    for entry in new_entries:
        if entry.path in by_path:
            artifact.files[by_path[entry.path]] = entry
        else:
            artifact.files.append(entry)
    if scope_claim is not None:
        scope_claim.apply(artifact, created=created)
    artifact.revision = info.commit
    artifact.download_date = today
    artifact.provenance = derive_artifact_provenance(artifact.files)
    return record


def write_manifest(model_dir: Path, record: ModelRecord, record_sha256: str | None = None) -> None:
    """Write ``manifest-sha256.txt`` covering payload plus the record.

    ``sha256sum -c``-compatible lines for every hashed file entry, plus
    one for ``model-record.json`` itself. The write is atomic (tmp file
    then rename), so an interrupted run never leaves a partial sidecar.

    Args:
        model_dir: The model directory receiving the sidecar.
        record: The record whose hashed file entries become the lines.
        record_sha256: Digest for the ``model-record.json`` line. Pull
            omits it: the default hashes the exact serialization
            ``save_record`` writes next (the record stays the last
            write; the manifest anticipates it byte-for-byte). Verify
            (spec 0009) passes the digest of the record bytes already
            on disk — a loaded record's re-serialization need not be
            byte-identical to the file it came from, and a manifest
            line ``sha256sum -c`` rejects would defeat the sidecar.
    """
    # The record is about to be saved; stamp it first so the digest
    # anticipated here is of the bytes that actually land.
    stamp_current_schema(record)
    if record_sha256 is None:
        record_json = record.model_dump_json(indent=2) + "\n"
        record_sha256 = hashlib.sha256(record_json.encode("utf-8")).hexdigest()
    lines = [
        f"{entry.sha256}  {entry.path}"
        for artifact in record.artifacts
        for entry in artifact.files
        if entry.sha256 is not None
    ]
    lines.append(f"{record_sha256}  {RECORD_FILENAME}")
    # mkstemp opens O_CREAT|O_EXCL: a pre-planted symlink at a
    # predictable tmp name can never redirect this write outside the
    # archive (verify runs against archives the user did not author).
    handle_fd, tmp_name = tempfile.mkstemp(
        dir=model_dir, prefix=MANIFEST_FILENAME + ".", suffix=".tmp"
    )
    manifest_tmp = Path(tmp_name)
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        manifest_tmp.replace(model_dir / MANIFEST_FILENAME)
    except BaseException:
        # Interrupt or write/rename fault: never strand tmp debris.
        manifest_tmp.unlink(missing_ok=True)
        raise
