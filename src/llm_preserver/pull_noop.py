"""What a pull with nothing to download may still write to the record.

Split out of ``pull.py`` at the 300-line rule (spec 0041). Already
archived is exactly when a curator corrects a lineage claim, so
``--role`` and ``--base-model`` are honoured on a no-op pull. A
``--whole-repo`` run that finds everything archived has also just proven
the artifact is the whole repo, which is recorded once. Anything else
writes nothing (spec 0014).
"""

from dataclasses import dataclass

from llm_preserver.hub import PullEnvError
from llm_preserver.layout import source_repo_url
from llm_preserver.pull_prepare import PullPreparation
from llm_preserver.pull_record import artifact_for, write_manifest
from llm_preserver.records import ModelRecord, Role, save_record


@dataclass(frozen=True)
class NoOpWrites:
    """What a pull that moved no bytes recorded; both False means no write.

    Attributes:
        metadata: ``--role`` or ``--base-model`` changed the record.
        scope: The artifact is now recorded as a whole-repo pull.
    """

    metadata: bool
    scope: bool


def record_without_files(
    prep: PullPreparation, roles: list[Role], asserted_base: str | None
) -> NoOpWrites:
    """Write what a pull with no files to move still has to say, in one save.

    Args:
        prep: The pull's preparation, with nothing to download or adopt.
        roles: Validated roles to assign; ones already recorded are ignored.
        asserted_base: The validated ``--base-model``, or None.

    Returns:
        What was recorded, so the caller reports that rather than
        "nothing to pull".

    Raises:
        PullEnvError: The record or manifest could not be written.
    """
    record = prep.record
    if record is None:
        return NoOpWrites(metadata=False, scope=False)
    writes = NoOpWrites(
        metadata=_set_metadata(record, roles, asserted_base), scope=_set_scope(prep, record)
    )
    if writes.metadata or writes.scope:
        try:
            write_manifest(prep.model_dir, record)
            save_record(record, prep.model_dir)
        except OSError as exc:
            raise PullEnvError(
                f"{prep.repo_id} is already archived, but its record could not be updated: "
                f"{exc}; check that {prep.model_dir} is writable, then retry"
            ) from exc
    return writes


def _set_metadata(record: ModelRecord, roles: list[Role], asserted_base: str | None) -> bool:
    new_roles = [role for role in roles if role not in record.roles]
    # A human asserting the value the card already gave is still a
    # change: the claim is the same, the authority behind it is not,
    # and `base_model_source` exists precisely to tell them apart.
    asserts_base = asserted_base is not None and (
        asserted_base != record.base_model or record.base_model_source != "asserted"
    )
    record.roles.extend(new_roles)
    if asserts_base and asserted_base is not None:
        record.base_model = asserted_base
        record.base_model_source = "asserted"
    return bool(new_roles) or asserts_base


def _set_scope(prep: PullPreparation, record: ModelRecord) -> bool:
    claim = prep.scope_claim
    if claim is None:
        return False
    artifact = artifact_for(record, prep.subdir, source_repo_url(prep.repo_id))
    if artifact is None:
        return False
    recorded = artifact.acquisition_scope
    if recorded is not None and recorded.scope == "whole-repo":
        return False  # once: a newer commit with the same files is no news
    return claim.apply(artifact, created=False)
