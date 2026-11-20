"""Spec 0027 pass 3: which changed files ``--replace`` replaces, and the stops.

Planning alone (``plan_downloads``) over an archive a real v1 pull
built, so the record under test is the one pull writes. Criteria 1-4
and 9: a matched changed file that is not a weight plans a replacement
that keeps the old copy under a dated name, for both conflict kinds;
patterns match hub paths, case-sensitively; unmatched changes still
stop; weights never replace, not even a weight with a doc stem under
``--refresh-docs``; the three stop branches each name their own way
out. ``require_replace_patterns_match`` is the typo guard (exit 2).

The date is pinned through ``llm_preserver.supersede.utc_today``.
FakeHubClient only; ``tmp_path`` archives only.
"""

import logging

import pytest
from replace_shapes import (
    COMMIT_A,
    GEN_CONFIG,
    GEN_CONFIG_V2,
    ON,
    README,
    README_DATED,
    README_REL,
    README_V2,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TOKENIZER,
    TOKENIZER_DATED,
    TOKENIZER_REL,
    TOKENIZER_V2,
    V1,
    WEIGHT,
    WEIGHT_V2,
    archived,
    entries,
    hub_files,
    pin_today,
    plan_for,
)

import llm_preserver.hub as hub


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def changed_client(fake_hub_factory, changed, extra=None):
    return fake_hub_factory(files=hub_files(changed, extra), commit="b" * 40)


def assert_superseded_copy_of(superseded, old, dated, target):
    """The planned old-copy entry is the old entry, moved and dated."""
    assert superseded is not None
    assert superseded.path == dated
    assert superseded.superseded_from == target
    assert superseded.superseded_on == ON
    assert (superseded.sha256, superseded.size) == (old.sha256, old.size)
    assert (superseded.provenance, superseded.revision) == (old.provenance, COMMIT_A)


# --- criterion 1: matched changes plan a replacement that keeps the copy ----


def test_a_matched_hashless_size_change_plans_a_replacement_keeping_the_old_copy(
    archive, fake_hub_factory
):
    old = entries(archive)[TEMPLATE_REL]
    plan = plan_for(
        archive, changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}), replace=[TEMPLATE]
    )

    [planned] = plan.to_download
    assert planned.target_rel == TEMPLATE_REL
    assert_superseded_copy_of(planned.superseded, old, TEMPLATE_DATED, TEMPLATE_REL)
    assert plan.adopted == [] and plan.recovered == []


def test_a_matched_hash_change_plans_a_replacement_keeping_the_old_copy(archive, fake_hub_factory):
    old = entries(archive)[TOKENIZER_REL]
    plan = plan_for(
        archive, changed_client(fake_hub_factory, {TOKENIZER: TOKENIZER_V2}), replace=["*.json"]
    )

    [planned] = plan.to_download
    assert planned.target_rel == TOKENIZER_REL
    assert_superseded_copy_of(planned.superseded, old, TOKENIZER_DATED, TOKENIZER_REL)


def test_the_replacement_is_logged_naming_the_dated_copy(archive, fake_hub_factory, caplog):
    caplog.set_level(logging.INFO, logger="llm_preserver")
    plan_for(archive, changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}), replace=["*"])

    assert (
        f"will replace changed file {TEMPLATE_REL} (--replace); "
        f"archived copy kept as {TEMPLATE_DATED}"
    ) in caplog.text


def test_a_matched_unchanged_file_plans_nothing(archive, fake_hub_factory):
    # Criterion 4's second half: a pattern over only unchanged files is a
    # normal re-pull, not an error and not a replacement.
    plan = plan_for(archive, changed_client(fake_hub_factory, {}), replace=[GEN_CONFIG])

    assert plan.to_download == [] and plan.recovered == []


def test_replace_also_reaches_a_changed_doc(archive, fake_hub_factory, caplog):
    caplog.set_level(logging.INFO, logger="llm_preserver")
    plan = plan_for(
        archive, changed_client(fake_hub_factory, {README: README_V2}), replace=[README]
    )

    [planned] = plan.to_download
    assert planned.superseded is not None and planned.superseded.path == README_DATED
    assert f"will replace changed file {README_REL} (--replace)" in caplog.text


# --- patterns match hub paths, case-sensitively ---------------------------


@pytest.mark.parametrize("pattern", [TEMPLATE_REL, "hf-snapshot/*", "CHAT_TEMPLATE.JINJA"])
def test_a_pattern_on_the_archive_path_or_wrong_case_replaces_nothing(
    archive, fake_hub_factory, pattern
):
    with pytest.raises(hub.PullReplaceableError):
        plan_for(
            archive, changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}), replace=[pattern]
        )


# --- criterion 2: only matched files are replaced ------------------------


def test_an_unmatched_second_change_still_stops_the_pull(archive, fake_hub_factory):
    client = changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2, GEN_CONFIG: GEN_CONFIG_V2})

    with pytest.raises(hub.PullReplaceableError) as excinfo:
        plan_for(archive, client, replace=[TEMPLATE])

    assert excinfo.value.hub_path == GEN_CONFIG


# --- criterion 9: --refresh-docs keeps the old doc ------------------------


def test_refresh_docs_plans_a_replacement_keeping_the_old_doc(archive, fake_hub_factory, caplog):
    caplog.set_level(logging.INFO, logger="llm_preserver")
    old = entries(archive)[README_REL]
    plan = plan_for(
        archive, changed_client(fake_hub_factory, {README: README_V2}), refresh_docs=True
    )

    [planned] = plan.to_download
    assert_superseded_copy_of(planned.superseded, old, README_DATED, README_REL)
    assert (
        f"will replace changed file {README_REL} (--refresh-docs); "
        f"archived copy kept as {README_DATED}"
    ) in caplog.text


def test_refresh_docs_does_not_reach_a_file_that_is_not_a_doc(archive, fake_hub_factory):
    with pytest.raises(hub.PullReplaceableError):
        plan_for(
            archive, changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}), refresh_docs=True
        )


# --- criterion 3: weights are never replaced -----------------------------


def test_a_changed_weight_stops_even_when_a_pattern_matches_it(archive, fake_hub_factory):
    client = changed_client(fake_hub_factory, {WEIGHT: WEIGHT_V2})

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        plan_for(archive, client, replace=["*"])

    # Exact type: either carrier would make the CLI offer a way out.
    assert type(excinfo.value) is hub.PullIntegrityError
    assert "no flag replaces it" in str(excinfo.value)
    assert "--replace does not apply to weights" in str(excinfo.value)


def test_the_weight_stop_mentions_replace_only_when_a_pattern_matched(archive, fake_hub_factory):
    # Differential: the clause must track the match, not always print.
    client = changed_client(fake_hub_factory, {WEIGHT: WEIGHT_V2})
    with pytest.raises(hub.PullIntegrityError) as matched:
        plan_for(archive, client, replace=[WEIGHT])
    with pytest.raises(hub.PullIntegrityError) as unmatched:
        plan_for(archive, client, replace=[TEMPLATE])

    assert "--replace does not apply to weights" in str(matched.value)
    assert "no flag replaces it" in str(unmatched.value)
    assert "--replace" not in str(unmatched.value)


def test_a_weight_with_a_doc_stem_is_not_reachable_by_refresh_docs(
    tmp_path, fake_hub_factory, monkeypatch
):
    from replace_shapes import do_pull

    from llm_preserver.archive import init_archive

    pin_today(monkeypatch)
    root = tmp_path / "archive"
    init_archive(root)
    do_pull(root, fake_hub_factory(files=hub_files(extra=[("README.bin", b"w1", True)])))
    changed = fake_hub_factory(files=hub_files(extra=[("README.bin", b"w2", True)]))

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        plan_for(root, changed, refresh_docs=True)

    assert type(excinfo.value) is hub.PullIntegrityError
    assert "no flag replaces it" in str(excinfo.value)


# --- the doc and the other-file stops ------------------------------------


def test_the_doc_stop_says_archived_copies_are_kept(archive, fake_hub_factory):
    with pytest.raises(hub.PullDocRefreshError) as excinfo:
        plan_for(archive, changed_client(fake_hub_factory, {README: README_V2}))

    assert "--refresh-docs" in str(excinfo.value)
    assert "archived copies are kept" in str(excinfo.value)


def test_any_other_changed_file_stops_with_the_replaceable_carrier(archive, fake_hub_factory):
    with pytest.raises(hub.PullReplaceableError) as excinfo:
        plan_for(archive, changed_client(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}))

    error = excinfo.value
    assert isinstance(error, hub.PullIntegrityError)
    assert not isinstance(error, hub.PullDocRefreshError)
    # The hub path, which is what a --replace pattern matches.
    assert error.hub_path == TEMPLATE
    assert "--replace" in str(error)
    assert "kept under a dated name" in str(error)


# --- criterion 4: a pattern that matches nothing is a typo ---------------


def selected_files():
    from llm_preserver.hub import RepoFile

    return [RepoFile(path=path, size=len(data), sha256=None) for path, (data, _) in V1.items()]


@pytest.mark.parametrize("pattern", ["nope*", TEMPLATE_REL, "Chat_Template.jinja"])
def test_a_pattern_matching_no_selected_hub_path_is_a_user_error(pattern):
    from llm_preserver.pull_replace import require_replace_patterns_match

    with pytest.raises(hub.PullUserError) as excinfo:
        require_replace_patterns_match(selected_files(), [TEMPLATE, pattern])

    assert pattern in str(excinfo.value)


def test_a_pattern_over_a_file_outside_the_selection_is_a_user_error():
    from llm_preserver.pull_replace import require_replace_patterns_match

    in_selection = [f for f in selected_files() if f.path != TEMPLATE]
    with pytest.raises(hub.PullUserError):
        require_replace_patterns_match(in_selection, [TEMPLATE])


def test_patterns_that_each_match_a_selected_file_pass():
    from llm_preserver.pull_replace import require_replace_patterns_match

    require_replace_patterns_match(selected_files(), [TEMPLATE, "*.json"])
    require_replace_patterns_match(selected_files(), [])


def test_pull_refuses_an_unmatched_pattern_before_any_download(
    tmp_path, fake_hub_factory, monkeypatch
):
    from replace_shapes import do_pull

    from llm_preserver.archive import init_archive

    root = tmp_path / "archive"
    init_archive(root)
    client = fake_hub_factory(files=hub_files())

    with pytest.raises(hub.PullUserError) as excinfo:
        do_pull(root, client, replace=["nope*"])

    assert "nope*" in str(excinfo.value)
    assert client.download_calls == []
