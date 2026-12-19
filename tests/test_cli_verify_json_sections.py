"""``verify --json``: the engine-source and pairing sections (spec 0041 criterion 12).

Companion to ``test_cli_verify_json.py``, which names the contract. The
checks are pinned in ``test_verify_sources.py`` and
``test_verify_pairings.py``; these tests pin that each finding is data, so
none exists only in the text output. Produced versions are in
``test_cli_verify_json_produced.py``.

Expected red (test-first): ``verify`` refuses ``--json``.
"""

from pathlib import Path

import pytest
from git_shapes import git
from json_read_shapes import (
    drop_pins,
    next_argvs,
    plant_unreadable_pairing,
    read_json,
)
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    model_pairings,
    pair,
    partial_engine,
    read_pairing,
    request,
    shelf,
    supersede,
    write_pairing,
)
from sources_shapes import pin_ref, source_dir

SOURCE_KEYS = {
    "url",
    "path",
    "integrity",
    "pin_count",
    "problems",
    "unchecked",
    "unrecorded_pins",
    "partial_pins",
}
PAIRING_KEYS = {
    "model_id",
    "id",
    "path",
    "integrity",
    "problems",
    "unchecked",
    "closure_incomplete",
    "notes",
    "partly_paired_sets",
}


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """Two hub models, two sources and one pairing of the first model."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = shelf(tmp_path)
    pair(built.root, request(built))
    return built


def source_of(data: dict, url: str) -> dict:
    assert set(data["engine_sources"]) == {"error", "sources", "undeclared"}
    (source,) = [source for source in data["engine_sources"]["sources"] if source["url"] == url]
    assert set(source) == SOURCE_KEYS
    found: dict = source
    return found


def pairings_of(data: dict) -> list[dict]:
    assert set(data["pairings"]) == {"error", "pairings"}
    assert data["pairings"]["error"] is None
    found: list[dict] = data["pairings"]["pairings"]
    assert all(set(pairing) == PAIRING_KEYS for pairing in found)
    return found


def interrupt_or_expire_fsck(
    monkeypatch: pytest.MonkeyPatch, repo: Path, *, interrupt: bool
) -> None:
    """``git fsck`` on ``repo`` alone is stopped by Ctrl-C, or runs past its time limit."""
    from llm_preserver.verify import sources as checks

    real = checks.run_git

    def run(args: list[str], *, timeout: float, **kwargs: object) -> object:
        if "fsck" in args and str(repo) in args:
            if interrupt:
                raise KeyboardInterrupt
            timeout = 1e-6
        return real(args, timeout=timeout, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(checks, "run_git", run)


def test_intact_sources_and_pairings_are_listed_exactly(arch: Shelf) -> None:
    (directory,) = model_pairings(arch.root)

    data = read_json("verify", str(arch.root))["data"]

    quiet = {"problems": [], "unchecked": []}
    assert data["engine_sources"] == {
        "error": None,
        "sources": [
            {
                "url": upstream.url,
                "path": str(source_dir(arch.root, upstream)),
                "integrity": "intact",
                "pin_count": pins,
                **quiet,
                "unrecorded_pins": [],
                "partial_pins": [],
            }
            for upstream, pins in ((arch.engine, 1), (arch.dep, 0))
        ],
        "undeclared": [],
    }
    assert data["pairings"] == {
        "error": None,
        "pairings": [
            {
                "model_id": MODEL_ID,
                "id": directory.name,
                "path": str(directory),
                "integrity": "intact",
                **quiet,
                "closure_incomplete": False,
                "notes": [],
                "partly_paired_sets": [],
            }
        ],
    }
    assert data["produced"] is None  # nothing produced is archived


def test_a_lost_pin_ref_is_a_source_problem_naming_the_pin(arch: Shelf) -> None:
    repo = source_dir(arch.root, arch.engine)
    git("--git-dir", str(repo), "update-ref", "-d", pin_ref(arch.engine_sha))

    data = read_json("verify", str(arch.root), code=5)["data"]

    source = source_of(data, arch.engine.url)
    assert source["integrity"] == "problems"
    (problem,) = source["problems"]
    assert set(problem) == {"pin", "detail"}
    assert problem["pin"] == arch.engine_sha
    assert "missing" in problem["detail"]
    assert source_of(data, arch.dep.url)["integrity"] == "intact"


def test_an_unrecorded_pin_gives_the_command_that_records_it(arch: Shelf) -> None:
    drop_pins(arch.root, arch.engine.url)

    envelope = read_json("verify", str(arch.root))

    source = source_of(envelope["data"], arch.engine.url)
    assert (source["integrity"], source["pin_count"]) == ("intact", 0)
    assert source["unrecorded_pins"] == [arch.engine_sha]
    assert next_argvs(envelope) == [
        ["llm-preserver", "sources", "pin", arch.engine.url, arch.engine_sha, str(arch.root)]
    ]


def test_an_incomplete_closure_is_shown_on_the_source_and_the_pairing(
    arch: Shelf, tmp_path: Path
) -> None:
    url, sha = partial_engine(tmp_path, arch.root)
    made = pair(arch.root, request(arch, engine=url, commit=sha))

    data = read_json("verify", str(arch.root))["data"]

    source = source_of(data, url)
    assert (source["integrity"], source["partial_pins"]) == (
        "intact",
        [{"sha": sha, "unresolved_count": 1}],
    )
    incomplete = {pairing["id"]: pairing["closure_incomplete"] for pairing in pairings_of(data)}
    assert len(incomplete) == 2
    assert incomplete[made.id] is True  # type: ignore[attr-defined]
    assert sum(incomplete.values()) == 1


def test_an_undeclared_repo_directory_is_listed_and_exits_zero(arch: Shelf) -> None:
    stray = arch.root / "sources" / "other.test" / "someone" / "stray.git"
    stray.mkdir(parents=True)

    data = read_json("verify", str(arch.root))["data"]

    assert data["engine_sources"]["undeclared"] == [str(stray)]


def test_a_source_git_could_not_check_is_not_fully_checked(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    interrupt_or_expire_fsck(monkeypatch, source_dir(arch.root, arch.dep), interrupt=False)

    data = read_json("verify", str(arch.root), code=3)["data"]

    source = source_of(data, arch.dep.url)
    assert (source["integrity"], source["problems"]) == ("not-fully-checked", [])
    (reason,) = source["unchecked"]
    assert "timed out" in reason
    assert source_of(data, arch.engine.url)["integrity"] == "intact"


def test_an_interrupt_keeps_the_sources_and_models_already_checked(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    interrupt_or_expire_fsck(monkeypatch, source_dir(arch.root, arch.dep), interrupt=True)

    data = read_json("verify", str(arch.root), code=130)["data"]

    assert data["finished"] is False
    assert [model["model_id"] for model in data["models"]] == [MODEL_ID, COMPANION_ID]
    assert [source["url"] for source in data["engine_sources"]["sources"]] == [arch.engine.url]


def test_sections_that_cannot_be_checked_say_why(arch: Shelf) -> None:
    corrupt_sources_json(arch.root)

    data = read_json("verify", str(arch.root), code=1)["data"]

    for section in ("engine_sources", "pairings"):
        assert "sources.json" in data[section]["error"]
    assert (data["engine_sources"]["sources"], data["engine_sources"]["undeclared"]) == (None, None)
    assert data["pairings"]["pairings"] is None
    assert [model["integrity"] for model in data["models"]] == ["valid", "valid"]


def test_a_pairing_whose_pinned_file_changed_is_a_problem(arch: Shelf) -> None:
    (directory,) = model_pairings(arch.root)
    content = read_pairing(directory)
    content["files"][0]["ref"]["pin"] = "0" * 64
    write_pairing(directory, content)

    data = read_json("verify", str(arch.root), code=5)["data"]

    (pairing,) = pairings_of(data)
    assert pairing["integrity"] == "problems"
    (problem,) = pairing["problems"]
    assert set(problem) == {"path", "detail"}
    assert problem["path"].endswith(Q4_REL)


@pytest.mark.parametrize(
    ("newer", "integrity", "code"), [(False, "problems", 5), (True, "newer", 1)]
)
def test_a_pairing_that_cannot_be_read_says_which_way(
    arch: Shelf, newer: bool, integrity: str, code: int
) -> None:
    (readable,) = model_pairings(arch.root)
    name = plant_unreadable_pairing(arch.root, MODEL_ID)
    if newer:
        write_pairing(readable.with_name(name), {**read_pairing(readable), "schema_version": 99})

    data = read_json("verify", str(arch.root), code=code)["data"]

    found = {pairing["id"]: pairing["integrity"] for pairing in pairings_of(data)}
    assert found == {readable.name: "intact", name: integrity}
    left_out = {pairing["id"]: pairing["partly_paired_sets"] for pairing in pairings_of(data)}
    assert left_out == {readable.name: [], name: None}


def test_a_replaced_files_kept_copy_is_a_note_on_the_pairing(arch: Shelf) -> None:
    kept = supersede(arch.root, MODEL_ID, Q4_REL, b"re-quantized bytes")

    (pairing,) = pairings_of(read_json("verify", str(arch.root))["data"])

    assert pairing["integrity"] == "intact"
    (note,) = pairing["notes"]
    assert kept in note
