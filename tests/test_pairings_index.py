"""The pairings index: reverse links derived by scanning ``pairings/`` (spec 0033 8, 12).

Reverse links are never stored (ADR 0004 rule 12): every lookup is
derived from a scan of ``pairings/``. API pinned here (planned
``llm_preserver.pairings.index``): ``scan_pairings(root) ->
PairingIndex``. ``PairingIndex.pairings`` holds one ``IndexedPairing``
(``model_id``, the id it is filed under; ``id``, the directory name;
``path``; ``pairing``, the parsed ``PairingFile``;
``closure_incomplete``) per readable pairing. ``unreadable`` and
``newer`` list the pairings this tool cannot read (each with
``model_id``, ``id``, ``path``, ``error``); they are never in
``pairings``. Lookups: ``keyed_by(model_id)`` (filed under it),
``referencing_model(model_id)`` (any file of it, companions included),
``referencing_path(model_id, path)``, ``referencing_sha256(model_id,
sha256)``, and ``using_source(url)`` (engine or dependency).
``newest(entries)`` is the newest of a lookup's pairings by ``created_at``, None when
there are none.

``closure_incomplete`` is derived from the pin records in
``sources.json``: an engine or dependency pin with unresolved
submodule links, or a submodule link whose own pin is missing.

Spec 0037: ``file_keys()`` reads every target with
``parse_file_target``, so a produced file's key is
``("@ns/name/v<N>" casefolded, path, sha256)``; and
``referencing_version(produced_id, version)`` (``produced_id`` the
``@NS/NAME`` text) lists the readable pairings naming any file of that
one version, wherever they are filed.

Expected red (test-first): ``llm_preserver.pairings.index`` does not
exist (ModuleNotFoundError naming the planned module); for spec 0037,
``add_pairing`` refusing the produced pairing the index tests set up.
"""

import json
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from git_shapes import gitmodules, make_upstream
from migrate_shapes import Q4, Q4_REL, sha256_hex
from pairing_shapes import (
    COMPANION,
    COMPANION_ARG,
    COMPANION_ID,
    COMPANION_REL,
    MMPROJ,
    MMPROJ_REL,
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    model_pairings,
    pair,
    read_pairing,
    request,
    shelf,
    write_pairing,
)
from produced_shapes import OUTPUT, OUTPUT_REL, PRODUCED_ID, admit, admit_request, make_output
from sources_shapes import add_upstream, sources_json

from llm_preserver.pairings.index import newest

OWN = f"v1/{OUTPUT_REL}:primary"
"""``PRODUCED_ID`` v1's file as its own primary (spec 0037)."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def scan(root: Path, *, closure: bool = False):  # type: ignore[no-untyped-def]
    from llm_preserver.pairings.index import scan_pairings

    return scan_pairings(root, closure=closure)


def ids(found: object) -> set[tuple[str, str]]:
    return {(entry.model_id, entry.id) for entry in found}  # type: ignore[attr-defined]


def test_every_readable_pairing_is_indexed_with_its_parsed_file(arch: Shelf) -> None:
    result = pair(arch.root, request(arch))

    index = scan(arch.root)

    (entry,) = index.pairings
    assert (entry.model_id, entry.id) == (MODEL_ID, result.id)  # type: ignore[attr-defined]
    assert Path(entry.path).resolve() == model_pairings(arch.root)[0].resolve()
    assert entry.pairing.engine.pin == arch.engine_sha
    assert (index.unreadable, index.newer) == ([], [])


def test_an_archive_without_pairings_indexes_nothing(arch: Shelf) -> None:
    index = scan(arch.root)

    assert (index.pairings, index.unreadable, index.newer) == ([], [], [])
    assert index.referencing_model(MODEL_ID) == []
    assert newest(index.referencing_model(MODEL_ID)) is None


def test_a_companion_file_links_its_model_but_the_pairing_stays_keyed_by_the_primary(
    arch: Shelf,
) -> None:
    result = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))
    expected = {(MODEL_ID, result.id)}  # type: ignore[attr-defined]

    index = scan(arch.root)

    assert ids(index.keyed_by(MODEL_ID)) == expected
    assert ids(index.keyed_by(COMPANION_ID)) == set()
    assert ids(index.referencing_model(MODEL_ID)) == expected
    assert ids(index.referencing_model(COMPANION_ID)) == expected


def test_file_lookups_match_by_path_or_by_sha256_within_the_model(arch: Shelf) -> None:
    result = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))
    expected = {(MODEL_ID, result.id)}  # type: ignore[attr-defined]

    index = scan(arch.root)

    assert ids(index.referencing_path(MODEL_ID, Q4_REL)) == expected
    assert ids(index.referencing_path(COMPANION_ID, COMPANION_REL)) == expected
    assert ids(index.referencing_sha256(MODEL_ID, sha256_hex(Q4))) == expected
    assert ids(index.referencing_sha256(COMPANION_ID, sha256_hex(COMPANION))) == expected
    # Unpaired files, and a paired path or SHA asked of the wrong model.
    assert ids(index.referencing_path(MODEL_ID, MMPROJ_REL)) == set()
    assert ids(index.referencing_sha256(MODEL_ID, sha256_hex(MMPROJ))) == set()
    assert ids(index.referencing_path(COMPANION_ID, Q4_REL)) == set()
    assert ids(index.referencing_sha256(COMPANION_ID, sha256_hex(Q4))) == set()


def test_a_produced_file_is_keyed_by_its_version_home_beside_a_hub_companion(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[OWN, f"{COMPANION_ARG}:draft"]))

    (entry,) = scan(arch.root).pairings

    assert entry.model_id == PRODUCED_ID
    assert sorted(entry.file_keys()) == sorted(
        [
            (f"{PRODUCED_ID}/v1", OUTPUT_REL, sha256_hex(OUTPUT)),
            (COMPANION_ID.casefold(), COMPANION_REL, sha256_hex(COMPANION)),
        ]
    )


def test_referencing_version_finds_every_pairing_using_a_file_of_that_version_only(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    filed = pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[OWN]))
    companion = f"{PRODUCED_ID}/v1/{OUTPUT_REL}:draft"
    used = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", companion]))
    pair(arch.root, request(arch, note="hub only"))

    index = scan(arch.root)

    assert ids(index.referencing_version(PRODUCED_ID, 1)) == {
        (PRODUCED_ID, filed.id),  # type: ignore[attr-defined]
        (MODEL_ID, used.id),  # type: ignore[attr-defined]
    }
    assert ids(index.referencing_version(PRODUCED_ID, 2)) == set()


def test_source_lookup_finds_pairings_using_the_url_as_engine_or_dependency(
    arch: Shelf, tmp_path: Path
) -> None:
    with_dep = pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))
    unused = make_upstream(tmp_path, owner="acme", repo="unused")
    add_upstream(arch.root, unused.url)

    index = scan(arch.root)

    assert ids(index.using_source(arch.engine.url)) == {(MODEL_ID, with_dep.id)}  # type: ignore[attr-defined]
    assert ids(index.using_source(arch.dep.url)) == {(MODEL_ID, with_dep.id)}  # type: ignore[attr-defined]
    assert ids(index.using_source(unused.url)) == set()


def test_newest_is_the_newest_by_created_at_not_by_directory_name(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    (recorded,) = model_pairings(arch.root)
    stored = read_pairing(recorded)
    home = recorded.parent
    # By name, "-9" sorts after "-10" and both after "2026-01-05": only
    # created_at says which is newest.
    for name, created in [
        ("2026-01-05-llama.cpp", datetime(2026, 1, 5, 9, tzinfo=UTC)),
        ("2026-03-01-llama.cpp-9", datetime(2026, 3, 1, 10, tzinfo=UTC)),
        ("2026-03-01-llama.cpp-10", datetime(2026, 3, 1, 11, tzinfo=UTC)),
    ]:
        write_pairing(home / name, {**stored, "id": name, "created_at": created.isoformat()})
    today = recorded.name  # recorded today, after every hand-built one

    assert newest(scan(arch.root).referencing_model(MODEL_ID)).id == today  # type: ignore[union-attr]

    shutil.rmtree(home / today)  # a pairing dir also holds PAIRING.md
    found = newest(scan(arch.root).referencing_model(MODEL_ID))
    assert found.id == "2026-03-01-llama.cpp-10"  # type: ignore[union-attr]


@pytest.mark.parametrize("kind", ["unreadable", "newer"])
def test_a_pairing_this_tool_cannot_read_is_listed_apart_and_others_still_index(
    arch: Shelf, kind: str
) -> None:
    pair(arch.root, request(arch))
    good = pair(arch.root, request(arch, note="second route"))
    bad = arch.root / "pairings" / COMPANION_ID / "2026-01-05-llama.cpp"
    if kind == "unreadable":
        bad.mkdir(parents=True)
        (bad / "pairing.json").write_text("{not json", encoding="utf-8")
    else:
        stored = read_pairing(Path(good.path))  # type: ignore[attr-defined]
        write_pairing(bad, {**stored, "schema_version": 3, "id": bad.name})

    index = scan(arch.root)

    listed = index.unreadable if kind == "unreadable" else index.newer
    other = index.newer if kind == "unreadable" else index.unreadable
    assert [(e.model_id, e.id) for e in listed] == [(COMPANION_ID, bad.name)]
    assert Path(listed[0].path).resolve() == bad.resolve()
    assert listed[0].error
    assert other == []
    assert len(index.pairings) == 2
    assert ids(index.keyed_by(COMPANION_ID)) == set()


def test_a_complete_closure_is_not_marked_incomplete(arch: Shelf) -> None:
    pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))

    (entry,) = scan(arch.root, closure=True).pairings

    assert entry.closure_incomplete is False


def test_an_engine_pin_with_unresolved_submodule_links_is_closure_incomplete(
    arch: Shelf, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, owner="turboderp-org", repo="exllamav3", with_history=False)
    sha = engine.commit(
        files={
            "README.md": b"engine\n",
            ".gitmodules": gitmodules({"legacy": "http://example.test/acme/legacy"}),
        },
        gitlinks={"legacy": "cd" * 20},
    )
    add_upstream(arch.root, engine.url)
    pair(arch.root, request(arch, engine=engine.url, commit=sha))

    (entry,) = scan(arch.root, closure=True).pairings

    assert entry.closure_incomplete is True


def test_a_dependency_whose_submodule_pin_is_missing_is_closure_incomplete(
    arch: Shelf, tmp_path: Path
) -> None:
    helper = make_upstream(tmp_path, owner="acme", repo="helper", with_history=False)
    ggml = make_upstream(tmp_path, owner="acme", repo="ggml", with_history=False)
    g1 = ggml.commit()
    h1 = helper.commit(
        files={"README.md": b"helper\n", ".gitmodules": gitmodules({"ggml": "../ggml.git"})},
        gitlinks={"ggml": g1},
    )
    add_upstream(arch.root, helper.url)
    pair(arch.root, request(arch, depends=[f"{helper.url}@{h1}"]))
    assert scan(arch.root, closure=True).pairings[0].closure_incomplete is False
    # Drop the submodule repo's pin record: the dependency's own pin is
    # intact, but the closure it names no longer is.
    path = arch.root / "sources" / "sources.json"
    loaded = sources_json(arch.root)
    for entry in loaded["sources"]:  # type: ignore[attr-defined]
        if entry["path"].endswith("/acme/ggml.git"):
            entry["pins"] = []
    path.write_text(json.dumps(loaded), encoding="utf-8")

    (entry,) = scan(arch.root, closure=True).pairings

    assert entry.closure_incomplete is True


def test_closure_is_opt_in_and_an_unreadable_sources_json_only_logs_at_debug(
    arch: Shelf, caplog: pytest.LogCaptureFixture
) -> None:
    # remove's guard scans without closure: sources.json is not its
    # business, so a broken one must not print an unrelated warning.
    pair(arch.root, request(arch))
    corrupt_sources_json(arch.root)

    with caplog.at_level(logging.DEBUG, logger="llm_preserver.pairings.index"):
        (plain,) = scan(arch.root).pairings
        (opted,) = scan(arch.root, closure=True).pairings

    assert (plain.closure_incomplete, opted.closure_incomplete) == (None, None)
    assert [r.levelno for r in caplog.records if r.levelno > logging.DEBUG] == []
