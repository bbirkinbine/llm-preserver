"""The ``lineage:`` block ``show`` prints under a produced version (spec 0039).

``  lineage:``, the version at four spaces, each input two spaces deeper
per hop, its ``problem:`` / ``not checked:`` / ``note:`` lines two
spaces deeper than the input, then one verdict and a caveat at two
spaces. The verdict says what the walk checked (records, sizes, pins)
and never more: the caveat points at ``verify --repo`` on each id in
the tree for the bytes (on the shown id alone it re-hashes only that
id's files).
"""

from llm_preserver.produced.chain_nodes import LineageNode, LineageTally

CAVEAT = "  (checked from records and sizes; run verify --repo on each id above to re-hash)"


def lineage_lines(node: LineageNode, tally: LineageTally) -> list[str]:
    """The whole block: the tree, then the verdict and its caveat.

    Args:
        node: The shown version's top node.
        tally: What its walk found.

    Returns:
        The block's lines, indented as ``show`` prints them.
    """
    lines = ["  lineage:"]
    lines += _node_lines(node, depth=0)
    return lines + verdict_lines(tally)


def verdict_of(tally: LineageTally) -> str:
    """The verdict as one fixed word, by precedence (``show --json``, spec 0041).

    Args:
        tally: What a version's walk found.

    Returns:
        ``broken``, ``not-fully-checked``, ``not-hub-verified`` or ``unbroken``.
    """
    if tally.problems:
        return "broken"
    if tally.unchecked:
        return "not-fully-checked"
    return "not-hub-verified" if tally.unverified_roots else "unbroken"


def verdict_lines(tally: LineageTally) -> list[str]:
    """One verdict line worded from :func:`verdict_of`, then the caveat.

    Args:
        tally: What a version's walk found.

    Returns:
        Two lines at two spaces.
    """
    word = verdict_of(tally)
    if word == "broken":
        verdict = f"broken ({tally.problems} problem(s))"
    elif word == "not-fully-checked":
        verdict = f"not fully checked ({tally.unchecked} step(s) need a newer reader)"
    elif word == "not-hub-verified":
        verdict = f"complete, but {len(tally.unverified_roots)} root file(s) are not hub-verified"
    else:
        verdict = (
            f"unbroken back to hub hashes ({tally.steps} step(s), {len(tally.roots)} hub root(s))"
        )
    return [f"  lineage: {verdict}", CAVEAT]


def _node_lines(node: LineageNode, depth: int) -> list[str]:
    """``node``'s line and everything under it, ``depth`` hops below the version."""
    pad = "    " + "  " * depth
    lines = [pad + _label(node)]
    detail = pad + "  "
    lines += [f"{detail}problem: {text}" for text in node.problems]
    lines += [f"{detail}not checked: {text}" for text in node.unchecked]
    lines += [f"{detail}note: {text}" for text in node.notes]
    for child in node.children:
        lines += _node_lines(child, depth + 1)
    return lines


def _label(node: LineageNode) -> str:
    """The node's own line, without indentation."""
    if node.kind == "hub":
        return "  ".join(part for part in (node.home, node.path, node.state) if part)
    label = f"{node.home} v{node.version}"
    if node.path:
        label += f"  {node.path}"
    if node.see_above:
        label += "  (see above)"
    return label
