"""Problems collected by the pairing checks (spec 0033 criterion 6).

An input problem is code 2; an archived file whose on-disk state
disagrees with its record is code 5. :class:`PairingRefusedError`
carries every problem of a run and exits 5 when any is 5, else 2.
"""

from dataclasses import dataclass, field

from llm_preserver.envelope import NextCommand
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a ``pair add`` request.

    Attributes:
        code: 2 for an input problem, 5 for an archived file whose
            on-disk state disagrees with its record.
        input: The argument it concerns (a path, URL or SHA).
        detail: What is wrong, in one line.
    """

    code: int
    input: str
    detail: str

    def to_dict(self) -> dict[str, object]:
        """``{code, input, detail}`` for the envelope."""
        return {"code": self.code, "input": self.input, "detail": self.detail}


class PairingRefusedError(SourceError):
    """``pair add`` refused the request; nothing was written.

    Attributes:
        problems: Every problem found, in the order checked.
    """

    subject = "the pairing"
    """What is refused, for the message; ``admit``'s subclass names its own."""

    def __init__(self, problems: list[Problem], *, next_steps: list[NextCommand]) -> None:
        """Refuse with every problem found.

        Args:
            problems: The problems, at least one.
            next_steps: Recovery commands for the envelope's ``next``.
        """
        listed = "; ".join(f"{problem.input}: {problem.detail}" for problem in problems)
        super().__init__(
            f"refusing {self.subject}: {len(problems)} problem(s): {listed}",
            next_steps=next_steps,
        )
        self.problems = list(problems)
        self.exit_code = 5 if any(problem.code == 5 for problem in problems) else 2


@dataclass
class Findings:
    """Problems and recovery steps collected by the checks."""

    problems: list[Problem] = field(default_factory=list)
    next_steps: list[NextCommand] = field(default_factory=list)

    def add(self, code: int, text: str, detail: str) -> None:
        """Record one problem; ``text`` is scrubbed of control characters.

        Callers redact URL userinfo in ``text`` themselves, because a
        blanket redaction would also eat ``URL@SHA`` arguments whole.
        """
        self.problems.append(Problem(code, clean_text(text, single_line=True), detail))
