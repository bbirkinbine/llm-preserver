"""An ``admit`` request and its result (spec 0036 criteria 1, 12, 17).

:class:`AdmitRequest` is what the human or agent declared, raw text as
:class:`~llm_preserver.pairings.request.PairRequest` holds it;
:class:`AdmitResult` is what :func:`llm_preserver.produced.admit.admit`
did, and its ``to_dict()`` is the ``--json`` envelope's ``data``.
"""

from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.produced.recipe import RecipeAux, RecipeLicenseFile, stored_aux_rel
from llm_preserver.sources.pin import PinResult
from llm_preserver.sources.pin_records import partial_exit_code


@dataclass(frozen=True)
class AdmitRequest:
    """An ``admit`` request, as declared.

    Attributes:
        produced_id: ``@NAMESPACE/NAME``.
        outputs: ``LOCAL:ARCHIVED`` texts, one per ``--output``.
        inputs: ``OWNER/REPO/PATH`` or ``@NAMESPACE/NAME/v<N>/PATH``
            texts, one per ``--input``.
        tool: ``URL@SHA`` of the tool's declared, fetched source.
        command: The command, verbatim.
        command_file: A file holding the command instead.
        note: Free text, verbatim.
        configs: Config files the command read, one per ``--config``.
        aux: Auxiliary inputs (recorded by hash, never copied), one
            per ``--aux``.
        store_aux: Auxiliary inputs recorded by hash and copied into the
            version's ``recipe/auxiliary/`` (spec 0038), one per ``--store-aux``.
        reproducible: The ``--reproducible`` text, checked by ``admit``.
    """

    produced_id: str
    outputs: list[str]
    inputs: list[str]
    tool: str
    command: str | None = None
    command_file: Path | None = None
    note: str | None = None
    configs: list[Path] = field(default_factory=list)
    aux: list[Path] = field(default_factory=list)
    store_aux: list[Path] = field(default_factory=list)
    reproducible: str = "unknown"


@dataclass(frozen=True)
class AdmittedOutput:
    """One output as admitted (or, for a plan, as it would be).

    Attributes:
        path: Its path inside the version (``<fmt>/<file>``).
        size: Its size in bytes.
        sha256: SHA-256 of the archived copy; None for a plan, which
            hashes no output.
    """

    path: str
    size: int
    sha256: str | None = None

    def to_dict(self) -> dict[str, object]:
        """``{path, size, sha256}``."""
        return {"path": self.path, "size": self.size, "sha256": self.sha256}


@dataclass
class AdmitResult:
    """What ``admit`` did; ``to_dict()`` is the envelope's ``data``.

    Attributes:
        id: The produced id, ``@NAMESPACE/NAME``.
        version: The version number ``N``.
        path: The version directory (absolute); for a plan, where it would go.
        recipe_sha256: The recipe's SHA-256.
        plan: A ``--plan`` run, which wrote nothing.
        outputs: The outputs, in version-path order.
        already_admitted: An existing version holds this recipe and these
            outputs; nothing was written (criterion 13).
        matches_recipe_of: For a plan, the number of an existing version
            with the same recipe content (criterion 13; the real run
            compares output hashes); None otherwise.
        damaged_matches: Versions holding this recipe and these outputs
            by their records whose outputs are missing or resized; this
            run wrote a new version beside them (``verify`` in ``next``).
        pins: ``sources pin``'s result for the tool commit.
        leftover_staging: Staging directories a killed ``admit`` of this
            id left behind; never deleted automatically.
        stored_aux: The aux inputs this run stored under ``recipe/auxiliary/``
            (or would store, for a plan); empty when already admitted.
        license_files: The license copies this run made under
            ``recipe/licenses/`` (or would make, for a plan), one per
            recipe entry; empty when already admitted.
        models_without_license_files: The input models with no license
            file to copy (hub ids, or ``@NAMESPACE/NAME/v<N>`` for a
            produced input); the recipe still carries their licenses.
        unhashed_license_files: The license copies whose record entry
            holds no SHA-256, so they could not be checked against it
            (the CLI notes each; not in ``to_dict()``; empty when
            already admitted, since nothing was copied).
        archive: The archive root, for the ``next`` commands.
    """

    id: str
    version: int
    path: str
    recipe_sha256: str
    plan: bool
    outputs: list[AdmittedOutput] = field(default_factory=list)
    already_admitted: bool = False
    matches_recipe_of: int | None = None
    damaged_matches: list[int] = field(default_factory=list)
    pins: list[PinResult] = field(default_factory=list)
    leftover_staging: list[str] = field(default_factory=list)
    stored_aux: list[RecipeAux] = field(default_factory=list)
    license_files: list[RecipeLicenseFile] = field(default_factory=list)
    models_without_license_files: list[str] = field(default_factory=list)
    unhashed_license_files: list[RecipeLicenseFile] = field(default_factory=list)
    archive: Path | None = None

    @property
    def complete(self) -> bool:
        """True when the tool pin's submodule closure was followed."""
        return all(pin.complete for pin in self.pins)

    @property
    def exit_code(self) -> int:
        """0, or ``sources pin``'s partial code (4 for a failed fetch; never for a plan)."""
        if self.plan:
            return 0
        return partial_exit_code([link for pin in self.pins for link in pin.unfetchable])

    @property
    def next_steps(self) -> list[NextCommand]:
        """``verify`` after an already-admitted or damaged match; ``sources pin`` per partial pin.

        The identical check confirms the archived outputs by existence
        and size only, so an already-admitted result points at
        ``verify``, which re-hashes them.
        """
        if self.plan:
            return []
        archive = [str(self.archive)] if self.archive is not None else []
        verify_argv = ["llm-preserver", "verify", "--repo", self.id, *archive]
        verify: list[NextCommand] = []
        if self.damaged_matches:
            verify.append(
                NextCommand(
                    argv=verify_argv,
                    why=f"{self._damaged_text()} the same recipe and outputs, but files are "
                    "missing or resized; verify reports what is damaged",
                )
            )
        elif self.already_admitted:
            verify.append(
                NextCommand(
                    argv=verify_argv,
                    why=f"v{self.version}'s outputs were confirmed by existence and size "
                    "only; verify re-hashes them",
                )
            )
        return verify + [
            NextCommand(
                argv=["llm-preserver", "sources", "pin", pin.url, pin.sha, *archive],
                why="re-walk the submodule closure once its links can be fetched",
            )
            for pin in self.pins
            if not pin.complete
        ]

    def _damaged_text(self) -> str:
        """``v1 and v3 hold``: the damaged matches, for messages."""
        named = " and ".join(f"v{number}" for number in self.damaged_matches)
        return f"{named} {'holds' if len(self.damaged_matches) == 1 else 'hold'}"

    @property
    def damaged_note(self) -> str | None:
        """One line naming the damaged matches, or None when there are none."""
        if not self.damaged_matches:
            return None
        return (
            f"{self._damaged_text()} this recipe and these outputs by their records, but "
            "files are missing or resized; a new version was written beside them "
            "(run verify)"
        )

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {
            "id": self.id,
            "version": self.version,
            "path": self.path,
            "recipe_sha256": self.recipe_sha256,
            "plan": self.plan,
            "written": not self.plan and not self.already_admitted,
            "already_admitted": self.already_admitted,
            "matches_recipe_of": self.matches_recipe_of,
            "damaged_matches": list(self.damaged_matches),
            "complete": self.complete,
            "outputs": [output.to_dict() for output in self.outputs],
            "pins": [pin.to_dict() for pin in self.pins],
            "leftover_staging": list(self.leftover_staging),
            "stored_aux": [stored_aux_dict(aux) for aux in self.stored_aux],
            "license_files": [item.model_dump(mode="json") for item in self.license_files],
            "models_without_license_files": list(self.models_without_license_files),
        }


def stored_aux_dict(aux: RecipeAux) -> dict[str, object]:
    """``{name, path, size, sha256}`` of one stored aux input, for the envelope."""
    return {
        "name": aux.name,
        "path": stored_aux_rel(aux.name),
        "size": aux.size,
        "sha256": aux.sha256,
    }
