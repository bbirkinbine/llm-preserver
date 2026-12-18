"""Walk a produced version's recipes back to hub roots (spec 0039, ADR 0006 rule 5).

Each recipe input is one edge, checked as ``verify`` checks one hop and
never by hashing a model file. A hub input is checked against its model
record (archived, file in the record at the pinned SHA-256, on disk at
its recorded size, or replaced with a superseded copy that holds the
pinned bytes) and becomes a root whose state says whether its record
marks it hub-verified. A produced input is checked as ``verify``
checks it (the version archived, its record readable, its recipe bytes
matching the record and readable; the file in the record and on disk at
its recorded size; both pins equal), and its own inputs are walked below
it; a failed or newer version is not descended. A version expanded
earlier in the same tree is marked ``(see above)`` and not expanded
again, and one already on the current path is a cycle problem (only a
hand-edited recipe can make one), so every walk terminates. Version-level checks run
once per version per walker; edge-level checks run on every edge.
Reads only; one :class:`LineageWalker` per ``show`` shares one
:class:`~llm_preserver.pairings.inputs.RecordBook`.
"""

from pathlib import Path

from llm_preserver.pairings.file_entries import check_entry_on_disk, find_file_entry
from llm_preserver.pairings.inputs import RecordBook
from llm_preserver.pairings.problems import Findings
from llm_preserver.produced.chain_inputs import (
    FORM,
    CheckedVersion,
    InputVersionNewerError,
    check_version,
)
from llm_preserver.produced.chain_nodes import LineageNode, LineageTally
from llm_preserver.produced.index import IndexedVersion
from llm_preserver.produced.recipe import RecipeInput
from llm_preserver.references import (
    parse_file_target,
    split_model_file_target,
    split_produced_version,
)
from llm_preserver.verify.pairings import file_problem
from llm_preserver.verify.produced_refs import newer_detail, pin_problems

HUB_VERIFIED = "hub-verified"
"""A root whose file entry has provenance ``verified``."""


class LineageWalker:
    """Builds the lineage tree of produced versions in one archive."""

    def __init__(self, root: Path) -> None:
        """Prepare to walk versions under ``root``.

        Args:
            root: The archive root.
        """
        self.root = root
        self.book = RecordBook(root)
        self._versions: dict[str, _VersionResult] = {}
        self._on_path: list[str] = []
        self._expanded: set[str] = set()

    def walk(self, entry: IndexedVersion) -> tuple[LineageNode, LineageTally]:
        """The lineage tree of one readable version, and its tally.

        Args:
            entry: The version as ``show`` read it.

        Returns:
            The top node (the version itself, its inputs as children)
            and the counts the verdict line needs.
        """
        top = LineageNode(kind="produced", home=str(entry.produced_id), version=entry.version)
        tally = LineageTally()
        top_key = f"{entry.produced_id}/v{entry.version}"
        self._on_path = [top_key]
        self._expanded = {top_key}
        # The shown version's recipe decides which inputs are walked, so it
        # is checked as an input's would be: a failure stops the walk here.
        result = self._version(top_key)
        top.problems += result.problems
        if result.newer is not None:
            top.unchecked.append(f"its version needs a newer reader ({result.newer})")
            tally.unchecked += 1
        tally.problems += len(top.problems)
        if top.problems or top.unchecked or result.checked is None:
            return top, tally
        for item in result.checked.recipe.inputs:
            top.children.append(self._edge(item, tally))
        return top, tally

    def _edge(self, item: RecipeInput, tally: LineageTally) -> LineageNode:
        """One recipe input, checked; a produced input's own inputs below it."""
        tally.steps += 1
        if item.version is None:
            return self._hub_edge(item, tally)
        return self._produced_edge(item, tally)

    def _produced_edge(self, item: RecipeInput, tally: LineageTally) -> LineageNode:
        """A produced input: its version and file checked, then its own inputs below it."""
        ref = item.file
        try:
            home, path = parse_file_target(ref.target)
            id_text, number = split_produced_version(home)
        except ValueError:
            return _unparsed(ref.target, FORM, tally)
        node = LineageNode(kind="produced", home=id_text, path=path, version=number)
        result = self._version(home)
        if result.newer is not None:
            node.unchecked.append(f"its version needs a newer reader ({result.newer})")
            tally.unchecked += 1
            return node
        node.problems += result.problems
        if result.checked is not None:
            node.problems += self._file_problems(result.checked, home, path, item)
        if home in self._on_path:
            node.problems.append(f"cycle: {id_text} v{number} is already on this path")
        elif home in self._expanded:
            node.see_above = True
        tally.problems += len(node.problems)
        if node.problems or node.see_above or result.checked is None:
            return node
        self._expanded.add(home)
        self._on_path.append(home)
        for child in result.checked.recipe.inputs:
            node.children.append(self._edge(child, tally))
        self._on_path.pop()
        return node

    def _version(self, home: str) -> "_VersionResult":
        """The version-level checks of ``home``, made once per walker."""
        if home not in self._versions:
            findings = Findings()
            try:
                checked = check_version(self.root, home, home, findings)
            except InputVersionNewerError as exc:
                self._versions[home] = _VersionResult(newer=newer_detail(exc, home))
            except OSError as exc:  # a directory the share cannot list mid-walk
                self._versions[home] = _VersionResult(problems=[f"cannot read {exc}"])
            else:
                details = [problem.detail for problem in findings.problems]
                self._versions[home] = _VersionResult(checked=checked, problems=details)
        return self._versions[home]

    def _file_problems(
        self, checked: CheckedVersion, home: str, path: str, item: RecipeInput
    ) -> list[str]:
        """The edge-level checks: the file in the version's record, on disk, and both pins."""
        entry = find_file_entry(checked.record, path)
        if entry is None or entry.sha256 is None:
            missing = "no file at" if entry is None else "no SHA-256 for"
            return [f"the record of {home} holds {missing} {path}"]
        findings = Findings()
        check_entry_on_disk(home, entry, checked.path / path, findings)
        problems = [problem.detail for problem in findings.problems]
        if problems or item.version is None:
            return problems
        return pin_problems(
            entry.sha256.lower(), checked.recipe_sha256, item.file, item.version, "the recipe"
        )

    def _hub_edge(self, item: RecipeInput, tally: LineageTally) -> LineageNode:
        """A hub input: a root, checked against its model record."""
        ref = item.file
        try:
            model_id, path = split_model_file_target(ref.target)
        except ValueError as exc:
            return _unparsed(ref.target, str(exc), tally)
        node = LineageNode(kind="hub", home=model_id, path=path)
        try:
            problem, kept_as = file_problem(ref, self.book, pinned_by="the recipe")
        except OSError as exc:  # an owner directory the share cannot list
            problem, kept_as = f"cannot read {exc}", None
        if problem is not None:
            node.problems.append(problem)
            tally.problems += 1
            return node
        if kept_as is not None:
            node.notes.append(
                f"was replaced; the pinned bytes are kept as superseded copy {kept_as}"
            )
        node.provenance = self._root_provenance(model_id, kept_as or path)
        node.state = (
            HUB_VERIFIED
            if node.provenance == "verified"
            else f"not hub-verified ({node.provenance or 'unknown'})"
        )
        tally.roots.add(ref.target)
        if node.state != HUB_VERIFIED:
            tally.unverified_roots.add(ref.target)
        return node

    def _root_provenance(self, model_id: str, path: str) -> str | None:
        """The provenance of the record entry that holds the pinned bytes."""
        record = self.book.get(model_id)
        entry = find_file_entry(record, path) if record is not None else None
        return entry.provenance if entry is not None else None


class _VersionResult:
    """What the version-level checks of one produced version found."""

    def __init__(
        self,
        checked: CheckedVersion | None = None,
        problems: list[str] | None = None,
        newer: str | None = None,
    ) -> None:
        self.checked = checked
        self.problems = problems or []
        self.newer = newer


def _unparsed(target: str, problem: str, tally: LineageTally) -> LineageNode:
    """An input whose target does not parse in its kind's form: a problem, never a crash."""
    tally.problems += 1
    return LineageNode(kind="hub", home=target, problems=[problem])
