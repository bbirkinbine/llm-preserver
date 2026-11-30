"""Spec 0029 non-goal: the every-weight question under a cap.

The question counts the human's whole selection, deferred files
included, because the uncapped follow-up completes that selection
(review round, 2026-11-30). As always it is asked only when the run has
something to fetch, adopt or recover (spec 0014), so a deferred-only
capped re-pull asks nothing. Split from ``test_pull_prepare_defer`` at
the file-size cap; the shared helpers live there.
"""

import pytest
from huggingface_hub import constants as hf_constants
from test_pull_prepare_defer import (
    BIG,
    BIG_BYTES,
    LIMIT,
    README,
    README_BYTES,
    REPO_ID,
    SMALL,
    SMALL_BYTES,
    archive_first,
    hub,
    paths,
    prepare,
)

from llm_preserver.archive import init_archive
from llm_preserver.pull_prepare import prepare_pull


@pytest.fixture(autouse=True)
def _small_limit(monkeypatch):
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    init_archive(root)
    return root


TWO_WEIGHTS = [(SMALL, SMALL_BYTES, True), (BIG, BIG_BYTES, True), (README, README_BYTES, False)]


def test_a_capped_pull_with_work_asks_the_every_weight_question_on_the_whole_selection(
    archive, fake_hub_factory
):
    """SMALL is fetched, BIG deferred: the question still covers the whole selection (non-goal)."""
    asked: list[str] = []

    prep = prepare(
        archive,
        hub(fake_hub_factory, TWO_WEIGHTS),
        include=["*.gguf"],
        asked=asked,
        defer_over_http_limit=True,
    )

    assert len(asked) == 1 and "every weight file" in asked[0], asked
    assert paths(prep.deferred) == [BIG]
    assert SMALL in paths(prep.plan.to_download)


def test_declining_the_every_weight_question_stops_a_capped_pull(archive, fake_hub_factory):
    from llm_preserver.pull_decline import PullDeclined

    with pytest.raises(PullDeclined):
        prepare_pull(
            archive,
            REPO_ID,
            hub(fake_hub_factory, TWO_WEIGHTS),
            include=["*.gguf"],
            confirm=lambda prompt: False,
            defer_over_http_limit=True,
        )


def test_a_deferred_only_capped_re_pull_asks_nothing(archive, fake_hub_factory):
    """Nothing left to fetch, adopt or recover: no answer changes the outcome (spec 0014)."""
    archive_first(archive, hub(fake_hub_factory, TWO_WEIGHTS), ["*Q4_K_M*"])
    asked: list[str] = []

    prep = prepare(
        archive,
        hub(fake_hub_factory, TWO_WEIGHTS),
        include=["*.gguf"],
        asked=asked,
        defer_over_http_limit=True,
    )

    assert asked == []
    assert paths(prep.deferred) == [BIG]
    assert prep.plan.to_download == []


def test_the_same_selection_uncapped_asks_the_every_weight_question(archive, fake_hub_factory):
    """Control: uncapped, the same selection asks the same question."""
    archive_first(archive, hub(fake_hub_factory, TWO_WEIGHTS), ["*Q4_K_M*"])
    asked: list[str] = []

    prepare(archive, hub(fake_hub_factory, TWO_WEIGHTS), include=["*.gguf"], asked=asked)

    assert len(asked) == 1 and "every weight file" in asked[0], asked
