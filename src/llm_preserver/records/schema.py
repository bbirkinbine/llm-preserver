"""Model-record schema: the Pydantic models and their validation.

The per-model ``model-record.json`` is the source of truth for
everything archived about one logical model (ADR 0001). The schema is
deliberately conservative: unknown-at-download-time fields are
explicitly nullable and serialize as ``null`` rather than being
omitted, so schema evolution is add-a-field, never rename. Reading
and writing the file lives in ``records.io``. ``FileEntry`` lives in
``records.file_entry`` and the building blocks both modules share in
``records.common``; this module re-exports them.
"""

import datetime
import re
from typing import Literal

from pydantic import Field, model_validator

from llm_preserver.records.common import (
    _COMMIT_HASH_PATTERN,
    MANIFEST_FILENAME,
    RECORD_FILENAME,
    RENDERED_FILENAME,
    TOOL_OWNED_ROOT_FILENAMES,
    FileSource,
    Provenance,
    _PreservingModel,
)
from llm_preserver.records.file_entry import ClientVersions, FileEntry, Transport
from llm_preserver.records.produced_info import ProducedInfo

__all__ = [
    "ID_COMPONENT_RE",
    "MANIFEST_FILENAME",
    "RECORD_FILENAME",
    "RECORD_SCHEMA_VERSION",
    "RENDERED_FILENAME",
    "TOOL_OWNED_ROOT_FILENAMES",
    "AcquisitionScope",
    "ArtifactEntry",
    "ArtifactFormat",
    "BaseModelSource",
    "ClientVersions",
    "FileEntry",
    "FileSource",
    "ModelRecord",
    "ProducedInfo",
    "Provenance",
    "Role",
    "Transport",
]

RECORD_SCHEMA_VERSION = 8
"""Schema v8 (spec 0041): ``ArtifactEntry.acquisition_scope`` says whether
the artifact is a whole repo or a selection from one. A v7 tool still
loads a hub record (extras are preserved) and flags it as newer; it
reports a produced version's record as newer and not checked.
v7 (spec 0036): ``produced`` provenance and the
``ModelRecord.produced`` version block of a produced version's record;
hub records carry ``produced: null``. A v6 tool still loads a hub record
(extras are preserved) and flags it as newer.
v6 (spec 0030): ``FileEntry.transport`` and ``client_versions``
record how each newly fetched file's bytes were requested and with which
client stack. A v5 tool still loads such a record (extras are preserved)
and flags it as newer.
v5 (spec 0027): ``FileEntry.superseded_from`` and
``superseded_on`` mark a copy a replacement moved aside. A v4 tool
still loads such a record (extras are preserved) and flags it as newer.
v4 (issue #69): ``diffusion``, ``video`` and ``image`` roles.
Bumped so a v3 tool, which rejects those values, reports the record as
newer rather than as corrupt. v3 (spec 0017) added ``base_model`` and
``base_model_source``. v1-v3 records still load — every change so far
is a widening (new optional field, new enum value, relaxed
constraint)."""

Role = Literal[
    "chat", "coding", "embedding", "reranker", "multimodal", "diffusion", "video", "image"
]
ArtifactFormat = Literal["gguf", "hf-snapshot", "mlx"]
BaseModelSource = Literal["card", "asserted", "migrated"]
"""Where a recorded ``base_model`` claim came from (spec 0017).

``card`` — the source repo's model card declared it. ``asserted`` — the
curator passed ``--base-model``. ``migrated`` — harvested from the
directory a pre-ADR-0003 archive filed the artifact under, which is the
only place that judgment survived. Three origins with different
trustworthiness; a record that flattened them into one field could not
be audited later, so the origin is stored beside the claim.
"""

ID_COMPONENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
"""One segment of an ``<owner>/<repo>`` id.

Hub namespaces and repo names match this; anything else (``..``,
absolute paths, extra slashes) could address files outside an
archive's ``models/`` tree and is rejected before path construction.
The single definition shared by the CLI (``show``) and ``layout``.
"""


class AcquisitionScope(_PreservingModel):
    """Whether an artifact is a whole repo or a selection from one (spec 0041).

    Attributes:
        scope: ``whole-repo`` when a ``--whole-repo`` pull had archived
            every file of the repo; ``selective`` when the artifact was
            first pulled with ``--include``.
        revision: The repo's full commit hash when the scope was recorded
            (D10). Not a promise that those exact bytes are archived: a
            file may have been replaced since, and one the hub publishes
            no hash for was matched by name and size. Each file's own
            ``revision`` and ``sha256`` say what is held. Kept apart from
            ``ArtifactEntry.revision``, which moves on every pull.
    """

    scope: Literal["whole-repo", "selective"]
    revision: str = Field(pattern=_COMMIT_HASH_PATTERN)


class ArtifactEntry(_PreservingModel):
    """One archived form of a model (a format at a quantization).

    Attributes:
        format: Weight format of this artifact.
        quantization: Quant label (e.g. ``Q4_K_M``), or None where the
            concept does not apply (full-precision snapshots).
        source_repo: URL of the hub repo the files came from — the
            *actual* source, which for third-party quants differs from
            the model's own hub id. None for imports with no known
            source.
        revision: Full commit hash of the *most recent pull* into this
            artifact. A branch name is a moving pointer, not
            provenance, and is rejected. Each file carries its own
            ``FileEntry.revision`` pin — this field says when the
            artifact was last touched, not what every file was checked
            against. None when unknown (e.g. unverified cache import).
        download_date: Date the artifact entered the archive.
        runtime_tested: Runtime/hardware the artifact was smoke-tested
            on, or None if untested.
        provenance: ``verified`` for a hub pull whose hashes match the
            pinned revision; ``unverified`` for a cache import that
            cannot be checked against a source.
        acquisition_scope: Whole repo or selection, and at which commit;
            None when unknown (recorded before schema v8, a capped
            whole-repo pull that left files out, or a repo split over
            two artifacts) and for a produced
            artifact, which no pull acquired.
        files: Every file that makes up this artifact.
    """

    format: ArtifactFormat
    quantization: str | None = None
    source_repo: str | None = None
    revision: str | None = Field(default=None, pattern=_COMMIT_HASH_PATTERN)
    download_date: datetime.date | None = None
    runtime_tested: str | None = None
    provenance: Provenance
    acquisition_scope: AcquisitionScope | None = None
    files: list[FileEntry] = Field(default_factory=list)


class ModelRecord(_PreservingModel):
    """The per-model record: one logical model, all archived forms.

    Attributes:
        record_schema_version: Version of the record schema itself, so
            a lone rsynced model directory stays self-describing even
            without the archive-level marker.
        name: Short human name of the model.
        hub_id: The **source repo's** hub id (``owner/repo``), which
            the model directory's path mirrors verbatim (ADR 0003).
            This is the *post-migration* contract: one directory holds
            one repo's bytes, so it agrees with every artifact's
            ``source_repo``. Records written before the layout change
            (and records this tool still writes until spec 0017 pass 3
            lands) carry the pre-ADR-0003 meaning — the *original*
            model's id, with third-party artifacts filed underneath.
            ``layout.layout_state`` is what tells the two apart, and
            ``verify`` reports the old shape as ``unmigrated``. The
            schema version does **not**: v3 records exist in both
            shapes.
        roles: Curator-assigned purposes — why the model is on the
            shelf. May be empty (schema v2): roles are judgment the
            tool never fabricates, so a freshly pulled model can carry
            none yet. The first entry is the primary role and drives
            ``status`` grouping; role-less models group under a
            visible "(no role)" bucket. Distinct from ``capabilities``:
            roles are human judgment, capabilities are machine facts.
        capabilities: Machine-derived feature flags (e.g. ``tools``,
            ``vision``, ``thinking``, ``embedding``), recorded from
            source metadata by the download/import features. Free
            strings, not an enum — the vocabulary belongs to external
            reporting (hubs, runtimes) and will grow. None until
            populated.
        pipeline_tag: The source repo's Hugging Face ``pipeline_tag``,
            verbatim provenance. None until recorded.
        license: SPDX-ish license label, or None when not yet recorded.
        parameter_count: Human-readable size (e.g. ``7B``), or None.
        context_length: Context window in tokens, or None.
        notes: Free-form curator notes.
        base_model: The model this repo derives from, as a hub repo id,
            or None when no claim exists. Lineage the ADR 0003 layout
            no longer states structurally — a quant repo is its own
            directory, so the relationship lives here (spec 0017).
            Never inferred: the tool records what a card declares, what
            the curator asserts, or what an old nested path meant, and
            guesses nothing.
        base_model_source: Where the ``base_model`` claim came from, so
            the three origins stay distinguishable. None whenever
            ``base_model`` is None.
        artifacts: Every archived form of the model.
        produced: For a produced version's record (spec 0036), its
            version number and recipe SHA-256; None for a hub model.
    """

    record_schema_version: int = RECORD_SCHEMA_VERSION
    name: str
    hub_id: str
    roles: list[Role] = Field(default_factory=list)
    capabilities: list[str] | None = None
    pipeline_tag: str | None = None
    license: str | None = None
    parameter_count: str | None = None
    context_length: int | None = Field(default=None, ge=0)
    notes: str | None = None
    base_model: str | None = None
    base_model_source: BaseModelSource | None = None
    artifacts: list[ArtifactEntry] = Field(default_factory=list)
    produced: ProducedInfo | None = None

    @model_validator(mode="after")
    def _check_lineage(self) -> "ModelRecord":
        """Keep a lineage claim and its attribution inseparable.

        Two ways a record could otherwise lie about provenance, which is
        the one thing this field pair exists to prevent: an attribution
        with nothing attributed (``base_model_source: card`` and no
        ``base_model`` claims a card declared something it did not), and
        a claim that is not a usable repo id (it is rendered into
        ``MODEL-RECORD.md`` and, from pass 4, composed into commands).

        Raises:
            ValueError: If the two fields disagree, or the claim is not
                an ``<owner>/<repo>`` id.
        """
        if self.base_model is None:
            if self.base_model_source is not None:
                raise ValueError("base_model_source requires a base_model")
            return self
        owner, separator, repo = self.base_model.partition("/")
        if (
            not separator
            or not ID_COMPONENT_RE.fullmatch(owner)
            or not ID_COMPONENT_RE.fullmatch(repo)
        ):
            raise ValueError(f"base_model must look like <owner>/<repo>, got {self.base_model!r}")
        return self


def is_local_derivative(artifact: ArtifactEntry) -> bool:
    """Whether the entry carries the hand-written ``local_derivative: true``.

    The tool never writes this field; an owner adds it to a record for
    something they made (spec 0032). The check is ``is True``: a string
    ``"true"`` or an integer ``1`` is not the recorded claim.
    """
    return (artifact.model_extra or {}).get("local_derivative") is True
