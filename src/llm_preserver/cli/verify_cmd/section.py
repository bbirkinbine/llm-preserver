"""What one of ``verify``'s archive-wide sections found, before it is printed or serialized."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Section[Report]:
    """A section's report and the exit code it calls for.

    Attributes:
        report: What was found, or None when the section could not be checked.
        error: Why it could not be checked, or None.
        exit_code: 0, or the code the findings (or the failure) call for.
    """

    report: Report | None
    error: str | None
    exit_code: int


def integrity(
    problems: object, unchecked: object, *, newer: bool = False, quick: bool = False
) -> str:
    """One item's verdict as a fixed word.

    Args:
        problems: Its problems, if any.
        unchecked: The checks that could not run, if any.
        newer: It needs a newer tool, so nothing was checked.
        quick: The run skipped a check that reads the item's content.

    Returns:
        ``newer``, ``problems``, ``not-fully-checked``, ``complete`` (a
        quick run found nothing wrong, and claims no more) or ``intact``.
    """
    if newer:
        return "newer"
    if problems:
        return "problems"
    if unchecked:
        return "not-fully-checked"
    return "complete" if quick else "intact"
