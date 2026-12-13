"""``add_pairing`` on a produced version's files (spec 0037 criteria 1, 2, 4, 5, 11).

``MODEL_ID`` may be an admitted ``@NAMESPACE/NAME``; the pairing is
filed under ``pairings/@NAMESPACE/NAME/<YYYY-MM-DD>-<engine>[-N]/`` (the
version is not a directory level). Inside a produced ``MODEL_ID`` a
``--file`` path is ``v<N>/<path>``; another model's file is named in
full (``OWNER/REPO/PATH``, or ``@NAMESPACE/NAME/v<N>/PATH``). A produced
file is stored as its ``model-file`` reference plus a ``version``
reference of kind ``produced`` pinned by the version's recipe SHA-256;
a hub file has no ``version`` key. A pairing holding a produced file is
written as schema 2 with ``min_reader_version`` 2. Its ``PAIRING.md``
lists each produced version's pin once; a hub-only one has no such
section.

API pinned here (``llm_preserver.pairings``): ``add_pairing`` through
``pairing_shapes.pair``; ``paths.model_pairings_dir(root, model_id)``
accepting ``@NAMESPACE/NAME`` (parsed by ``ProducedId.parse``). The
refusals live in ``test_pairings_produced_checks.py``.

Expected red (test-first): ``add_pairing`` refuses every produced
file today (``PairingRefusedError``, the behavior this spec lifts), and
``model_pairings_dir`` raises ``ValueError`` on an ``@`` id.
"""

from pathlib import Path

import pytest
from migrate_shapes import Q4_REL, sha256_hex, tree_snapshot
from pairing_shapes import (
    COMPANION_ARG,
    MODEL_ID,
    Shelf,
    model_pairings,
    pair,
    read_pairing,
    request,
    shelf,
)
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    read_recipe,
    read_record,
    version_path,
)

OWN_FILE = f"v1/{OUTPUT_REL}"
"""The admitted file, named inside ``PRODUCED_ID``."""
FULL_FILE = f"{PRODUCED_ID}/v1/{OUTPUT_REL}"
"""The same file, named in full from another model."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf with ``PRODUCED_ID`` v1 admitted from its Q4."""
    shelved = shelf(tmp_path)
    admit(shelved.root, admit_request(shelved, make_output(tmp_path)))
    return shelved


def produced_request(arch: Shelf, *files: str) -> object:
    """A valid request filed under ``PRODUCED_ID``; its own file as primary by default."""
    return request(arch, model_id=PRODUCED_ID, files=list(files) or [f"{OWN_FILE}:primary"])


def version_pin(root: Path, version: int = 1) -> dict[str, object]:
    """The ``version`` reference a file of ``PRODUCED_ID`` v``version`` must carry."""
    vdir = version_path(root, version)
    return {
        "ref_version": 1,
        "kind": "produced",
        "target": f"{PRODUCED_ID}/v{version}",
        "pin": read_record(vdir)["produced"]["recipe_sha256"],
        "target_schema_version": read_recipe(vdir)["schema_version"],
    }


def test_a_produced_pairing_is_filed_two_levels_under_the_id_not_under_the_version(
    arch: Shelf,
) -> None:
    result = pair(arch.root, produced_request(arch))

    (directory,) = model_pairings(arch.root, PRODUCED_ID)
    assert directory.parent == arch.root / "pairings" / "@acme" / "tiny-chat-q4"
    assert directory.name.endswith("-llama.cpp")
    assert (result.id, result.model_id) == (directory.name, PRODUCED_ID)  # type: ignore[attr-defined]
    stored = read_pairing(directory)
    assert (stored["id"], stored["model_id"]) == (directory.name, PRODUCED_ID)
    assert (stored["schema_version"], stored["min_reader_version"]) == (2, 2)
    assert (directory / "PAIRING.md").is_file()


def test_a_produced_file_is_stored_with_its_file_pin_and_its_version_pin(arch: Shelf) -> None:
    pair(arch.root, produced_request(arch))

    (paired,) = read_pairing(model_pairings(arch.root, PRODUCED_ID)[0])["files"]
    assert paired["role"] == "primary"
    assert paired["ref"] == {
        "ref_version": 1,
        "kind": "model-file",
        "target": FULL_FILE,
        "pin": sha256_hex(OUTPUT),
        "target_schema_version": read_record(version_path(arch.root))["record_schema_version"],
    }
    assert paired["version"] == version_pin(arch.root)
    assert paired["version"]["pin"] == sha256_hex(
        (version_path(arch.root) / "recipe" / "recipe.json").read_bytes()
    )


def test_a_hub_model_may_pair_a_produced_companion_named_in_full(arch: Shelf) -> None:
    pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{FULL_FILE}:draft"]))

    (directory,) = model_pairings(arch.root)
    stored = read_pairing(directory)
    assert (stored["model_id"], stored["schema_version"], stored["min_reader_version"]) == (
        MODEL_ID,
        2,
        2,
    )
    primary, draft = sorted(stored["files"], key=lambda f: f["role"] != "primary")
    assert "version" not in primary
    assert (draft["ref"]["target"], draft["version"]) == (FULL_FILE, version_pin(arch.root))


def test_a_produced_model_may_pair_a_hub_companion_which_carries_no_version(arch: Shelf) -> None:
    pair(arch.root, produced_request(arch, f"{OWN_FILE}:primary", f"{COMPANION_ARG}:draft"))

    stored = read_pairing(model_pairings(arch.root, PRODUCED_ID)[0])
    by_role = {f["role"]: f for f in stored["files"]}
    assert by_role["draft"]["ref"]["target"] == COMPANION_ARG
    assert "version" not in by_role["draft"]
    assert by_role["primary"]["version"] == version_pin(arch.root)


def test_one_pairing_may_hold_files_of_two_versions_of_the_same_id(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path, content=b"a second admission")

    pair(arch.root, produced_request(arch, f"{OWN_FILE}:primary", f"v2/{OUTPUT_REL}:draft"))

    stored = read_pairing(model_pairings(arch.root, PRODUCED_ID)[0])
    versions = {f["role"]: f["version"] for f in stored["files"]}
    assert versions == {"primary": version_pin(arch.root, 1), "draft": version_pin(arch.root, 2)}


def test_an_identical_produced_re_run_returns_the_existing_pairing_and_writes_nothing(
    arch: Shelf,
) -> None:
    first = pair(arch.root, produced_request(arch))
    before = tree_snapshot(arch.root / "pairings")

    again = pair(arch.root, produced_request(arch))

    assert again.already_recorded is True  # type: ignore[attr-defined]
    assert again.id == first.id  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root / "pairings") == before


def test_a_produced_plan_writes_nothing_and_shows_the_version_pin(arch: Shelf) -> None:
    result = pair(arch.root, produced_request(arch), plan=True)

    assert result.plan is True  # type: ignore[attr-defined]
    assert Path(result.path).parent == arch.root / "pairings" / "@acme" / "tiny-chat-q4"  # type: ignore[attr-defined]
    (paired,) = result.to_dict()["pairing"]["files"]  # type: ignore[attr-defined]
    assert paired["version"] == version_pin(arch.root)
    assert not (arch.root / "pairings").exists()


def test_model_pairings_dir_files_a_produced_id_two_levels_deep(tmp_path: Path) -> None:
    from llm_preserver.pairings.paths import model_pairings_dir

    assert model_pairings_dir(tmp_path, "@ns/x") == tmp_path / "pairings" / "@ns" / "x"


@pytest.mark.parametrize("bad", ["@ns", "@/x", "@ns/", "@-ns/x", "@ns/x/v1"])
def test_model_pairings_dir_refuses_a_malformed_produced_id(tmp_path: Path, bad: str) -> None:
    from llm_preserver.pairings.paths import model_pairings_dir

    model_pairings_dir(tmp_path, "@ns/x")  # precondition: a well-formed @ id is accepted

    with pytest.raises(ValueError):
        model_pairings_dir(tmp_path, bad)


def test_pairing_md_lists_a_produced_version_pin_once_for_two_of_its_files(
    tmp_path: Path,
) -> None:
    arch = shelf(tmp_path)
    first = make_output(tmp_path, name="a.gguf")
    second = make_output(tmp_path, name="b.gguf", content=b"my own q5 weight bytes")
    second_rel = "gguf/tiny-chat-mine-Q5_K_M.gguf"
    outputs = [f"{first}:{OUTPUT_REL}", f"{second}:{second_rel}"]
    admit(arch.root, admit_request(arch, first, outputs=outputs))
    pin = read_record(version_path(arch.root))["produced"]["recipe_sha256"]

    pair(arch.root, produced_request(arch, f"{OWN_FILE}:primary", f"v1/{second_rel}:draft"))

    text = (model_pairings(arch.root, PRODUCED_ID)[0] / "PAIRING.md").read_text(encoding="utf-8")
    assert text.count(f"- Version: {PRODUCED_ID}/v1 @ {pin}\n") == 1
    assert text.count("## Produced versions") == 1


def test_pairing_md_of_hub_files_only_has_no_produced_versions_section(arch: Shelf) -> None:
    pair(arch.root, request(arch))

    text = (model_pairings(arch.root)[0] / "PAIRING.md").read_text(encoding="utf-8")
    assert "## Model files" in text
    assert "Produced versions" not in text
    assert "- Version:" not in text
