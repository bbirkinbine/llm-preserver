"""A ``pair add`` request and its result (spec 0033 criteria 1, 4, 6a).

:class:`PairRequest` is what the human or agent declared;
:class:`PairResult` is what :func:`llm_preserver.pairings.add.add_pairing`
did, and its ``to_dict()`` is the ``--json`` envelope's ``data``.
"""

from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.sources.pin import PinResult
from llm_preserver.sources.pin_records import partial_exit_code

from .models import PairingFile
from .partly_paired import PartlyPaired


@dataclass(frozen=True)
class PairRequest:
    """A ``pair add`` request, as the human or agent declared it.

    Attributes:
        model_id: The primary file's model id; the pairing is filed under it.
        engine: The engine's declared source URL.
        commit: The engine commit, a full 40-hex SHA.
        files: ``PATH:ROLE`` arguments (``OWNER/REPO/PATH:ROLE`` for a companion).
        depends: ``URL@SHA`` arguments for dependency sources.
        launch: The launch line, verbatim.
        launch_file: A file holding the launch line instead.
        note: Free text, verbatim.
    """

    model_id: str
    engine: str
    commit: str
    files: list[str]
    depends: list[str] = field(default_factory=list)
    launch: str | None = None
    launch_file: Path | None = None
    note: str | None = None


@dataclass
class PairResult:
    """What ``add_pairing`` did; ``to_dict()`` is the envelope's ``data``.

    Attributes:
        id: The pairing directory's name.
        model_id: The model it is filed under.
        path: The pairing directory (absolute); for a plan, where it would go.
        already_recorded: An identical pairing existed; nothing new was written.
        plan: A ``--plan`` run, which wrote nothing.
        pairing: The pairing as recorded (or as it would be).
        pins: ``sources pin``'s result for the engine and each dependency.
        archive: The archive root, for the ``next`` commands.
        partly_paired: The shard sets it names only in part (spec 0042).
    """

    id: str
    model_id: str
    path: str
    already_recorded: bool
    plan: bool
    pairing: PairingFile
    pins: list[PinResult]
    archive: Path
    partly_paired: PartlyPaired = field(default_factory=PartlyPaired)

    @property
    def complete(self) -> bool:
        """True when every pin's submodule closure was followed."""
        return all(pin.complete for pin in self.pins)

    @property
    def exit_code(self) -> int:
        """0, or ``sources pin``'s partial code over every pin (never for a plan)."""
        if self.plan:
            return 0
        return partial_exit_code([link for pin in self.pins for link in pin.unfetchable])

    @property
    def next_steps(self) -> list[NextCommand]:
        """``sources pin`` for each pin whose closure is incomplete."""
        return [
            NextCommand(
                argv=["llm-preserver", "sources", "pin", pin.url, pin.sha, str(self.archive)],
                why="re-walk the submodule closure once its links can be fetched",
            )
            for pin in self.pins
            if not pin.complete and not self.plan
        ]

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {
            "id": self.id,
            "model_id": self.model_id,
            "path": self.path,
            "already_recorded": self.already_recorded,
            "plan": self.plan,
            "complete": self.complete,
            "pairing": self.pairing.model_dump(mode="json"),
            "pins": [pin.to_dict() for pin in self.pins],
        }
