"""Render a pull preparation as a printable dry-run report (spec 0005).

Pure formatting: a ``PullPreparation`` plus the recorded would-ask
prompts in, printable lines out. The CLI echoes them; nothing here
performs I/O. Unlike the size confirmation (counts only — listing 500
shards in a prompt is noise), the plan report is exactly the place
for the itemized view: per-file sizes are what catch a
subtly-wrong ``--include`` pattern before bytes move.
"""

from collections.abc import Sequence

from llm_preserver.pull_preflight import human_size
from llm_preserver.pull_prepare import PullPreparation
from llm_preserver.render import clean_text
from llm_preserver.revision import revision_line
from llm_preserver.selection import checked_target_path, is_doc_file


def render_plan(
    prep: PullPreparation, would_ask: Sequence[str], *, requested_revision: str | None = None
) -> list[str]:
    """Compose the ``--plan`` report lines for a prepared pull.

    Args:
        prep: The pull's decision state from ``prepare_pull``.
        would_ask: Prompts a real pull would have asked, in the order
            they were recorded by the plan-mode confirm callback.
        requested_revision: The ``--revision`` value as typed, or None.
            When set, the line under the header names it beside the
            commit it resolved to (spec 0024), so the immutable pin is
            on screen before a large transfer starts.

    Returns:
        Printable report lines, ending with the nothing-happened
        closing line.
    """
    to_download = {planned.repo_file.path for planned in prep.plan.to_download}
    # Spec 0027: a replacement names where the archived copy will be kept,
    # the same name the real pull uses (planning fixes it).
    kept_as = {
        planned.repo_file.path: planned.superseded.path
        for planned in prep.plan.to_download
        if planned.superseded is not None
    }
    # Spec 0027 recovery: what a real run records without downloading.
    recovered_targets = {e.path for e in prep.plan.recovered if not e.is_superseded}
    # Spec 0029: left out of a capped pull, so neither downloaded nor
    # already archived; the row must not claim either.
    deferred = {planned.repo_file.path for planned in prep.deferred}
    lines = [f"plan: pull from {prep.repo_id} into {prep.model_dir}"]
    if requested_revision is not None:
        lines.append(revision_line(requested_revision, prep.info.commit))
    for repo_file in prep.selected:
        size = "?" if repo_file.size is None else human_size(repo_file.size)
        target = checked_target_path(
            prep.subdir, prep.repo_id, repo_file.path, relocate_docs=not prep.select_all
        )
        if repo_file.path in deferred:
            marker = "  — deferred: over the plain-HTTP limit"
        elif target in recovered_targets:
            marker = "  — already in place from an interrupted pull; will be recorded"
        elif repo_file.path in kept_as:
            kept = clean_text(kept_as[repo_file.path], single_line=True)
            marker = f"  — replaces the archived copy, kept as {kept}"
        elif repo_file.path not in to_download:
            marker = "  — already archived"
        elif is_doc_file(repo_file.path):
            marker = "  — doc, rides along"
        else:
            marker = ""
        # Hub-supplied paths are untrusted; strip control characters
        # before they reach a terminal.
        lines.append(f"  {size:>10}  {clean_text(repo_file.path, single_line=True)}{marker}")
    lines.extend(
        f"will record kept copy {clean_text(entry.path, single_line=True)} "
        "(left by an interrupted replacement)"
        for entry in prep.plan.recovered
        if entry.is_superseded
    )
    lines.append(
        f"total to download: {human_size(prep.needed_bytes)} "
        f"({len(prep.plan.to_download)} of {prep.covered_count} files)"
    )
    if prep.needed_bytes > prep.disk_free:
        lines.append(
            f"disk preflight: insufficient space — {human_size(prep.needed_bytes)} needed, "
            f"{human_size(prep.disk_free)} available"
        )
    else:
        lines.append(f"disk preflight: ok ({human_size(prep.disk_free)} free)")
    if prep.adapter_config_fetched:
        # The one adjudicated exception to "downloads nothing" — the
        # report must own it, not just a stderr log line.
        lines.append("fetched adapter_config.json to read its base-model pointer (advisory only)")
    lines.extend(
        f"{advisory.severity}: {clean_text(advisory.message, single_line=True)}"
        for advisory in prep.advisories
    )
    lines.extend(f"would ask: {prompt}" for prompt in would_ask)
    if prep.adapter_config_fetched:
        lines.append("plan only: no weights downloaded, nothing written")
    else:
        lines.append("plan only: nothing downloaded, nothing written")
    return lines
