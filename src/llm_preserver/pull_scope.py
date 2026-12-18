"""What a pull may claim about an artifact's acquisition scope (spec 0041).

One place for the rules, shared by a pull that moved files and one that
found nothing to move. The record is never guessed at: a claim that does
not hold leaves the recorded scope as it was.
"""

from dataclasses import dataclass

from llm_preserver.records import AcquisitionScope, ArtifactEntry


@dataclass(frozen=True)
class ScopeClaim:
    """The scope one pull can claim once its files are archived.

    Attributes:
        scope: ``whole-repo`` or ``selective``, with the pull's commit.
        paths: For ``whole-repo``, where every file of the repo is
            archived, relative to the model directory.
    """

    scope: AcquisitionScope
    paths: frozenset[str] = frozenset()

    def apply(self, artifact: ArtifactEntry, *, created: bool) -> bool:
        """Record the claim on ``artifact`` if it holds.

        ``whole-repo`` holds only when the artifact itself names every
        file: planning skips a file any artifact of the record holds, so
        the pull can succeed while this one has just a part (D9).
        ``selective`` holds only for an artifact this pull created; it
        must neither downgrade a whole repo nor explain an unknown.

        Args:
            artifact: The artifact, with this pull's files already in it.
            created: This pull created the artifact.

        Returns:
            True when the scope was recorded.
        """
        if self.scope.scope == "selective":
            holds = created
        else:
            live = {entry.path for entry in artifact.files if not entry.is_superseded}
            holds = self.paths <= live
        if holds:
            artifact.acquisition_scope = self.scope
        return holds
