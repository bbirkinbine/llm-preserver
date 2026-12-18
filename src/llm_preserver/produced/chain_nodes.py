"""The lineage tree ``show`` prints for a produced version (spec 0039).

A :class:`LineageNode` is one line of the tree: the shown version at the
top, then one node per recipe input, a produced input carrying its own
inputs as children and a hub input a leaf (a root). A
:class:`LineageTally` counts what the verdict line needs. Neither does
any I/O; :mod:`llm_preserver.produced.chain_walk` builds them.
"""

from dataclasses import dataclass, field
from typing import Literal

NodeKind = Literal["hub", "produced"]


@dataclass
class LineageNode:
    """One line of the lineage tree.

    Attributes:
        kind: ``hub`` for a hub model file (a root), ``produced`` for the
            shown version or a produced input. An input whose target does
            not parse is a ``hub`` leaf holding only its problem; it is
            never a root.
        home: ``owner/repo`` for a hub input, ``@NS/NAME`` for a produced
            one, or the raw target for an input that does not parse.
        path: The file inside ``home`` the recipe pins; empty for the
            shown version itself.
        version: The produced version ``N``; None for a hub input.
        state: A root's state (``hub-verified`` or ``not hub-verified
            (<provenance>)``); None until a hub check passes.
        provenance: The recorded provenance of a root's bytes
            (``verified``, ``hashed-locally``, ...); None for anything else
            and when the record names none.
        problems: Failed checks of this edge, in ``verify``'s words.
        notes: Facts that are not problems (a replaced root's kept copy).
        unchecked: Why this edge's version was not checked (it needs a
            newer reader).
        see_above: The version was expanded earlier in the same tree.
        children: This produced version's inputs, in recipe order.
    """

    kind: NodeKind
    home: str
    path: str = ""
    version: int | None = None
    state: str | None = None
    provenance: str | None = None
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)
    see_above: bool = False
    children: list["LineageNode"] = field(default_factory=list)


@dataclass
class LineageTally:
    """What one version's walk found, for the verdict line.

    Attributes:
        steps: Input edges printed, ``(see above)`` edges included.
        roots: Distinct ``owner/repo/<path>`` hub roots whose check passed.
        unverified_roots: The subset of ``roots`` not recorded as
            hub-verified.
        unchecked: Edges left unchecked (their version needs a newer
            reader).
        problems: Problem lines printed.
    """

    steps: int = 0
    roots: set[str] = field(default_factory=set)
    unverified_roots: set[str] = field(default_factory=set)
    unchecked: int = 0
    problems: int = 0
