"""The lineage walk over one version's recipe (spec 0039 criteria 1-3).

Each hub input of a walked version becomes a ``hub`` node with no
children, in recipe input order. It is checked as ``verify`` checks a
recipe's hub input (``verify.pairings.file_problem`` pinned by "the
recipe"): a failed check is a problem in ``verify``'s words without its
``input <target>:`` prefix; a replaced file whose superseded copy holds
the pinned bytes is a note naming the copy. A root says what is known
from its file entry's ``provenance``: ``verified`` prints
``hub-verified``, anything else ``not hub-verified (<provenance>)``, no
recorded provenance ``not hub-verified (unknown)``; a replaced root
takes the provenance of the superseded entry holding the pinned bytes.

Root states are asserted on ``lineage_lines`` output, not on a node
field, so the walk may hold the state however it likes.

Expected red (test-first): ``llm_preserver.produced.chain_walk`` does
not exist (ModuleNotFoundError from the lazy import in
``lineage_shapes``).
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from lineage_shapes import hub_dir, rendered, set_hub_provenance, walk
from migrate_shapes import Q4, Q4_REL, sha256_hex
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    COMPANION_REL,
    MODEL_ID,
    SUPERSEDED_ON,
    Shelf,
    set_record_file,
    supersede,
)
from produced_shapes import (
    INPUT_ARG,
    admit_version,
    produced_shelf,
    read_recipe,
    unlock,
    version_path,
)

OTHER_SHA = "0" * 64
WRONG_SIZE = 99


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The produced shelf with ``PRODUCED_ID`` v1 admitted from ``INPUT_ARG``."""
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def hub_line(lines: list[str], path: str = Q4_REL) -> str:
    """The one printed line naming the hub input at ``path``."""
    (line,) = [line for line in lines if MODEL_ID in line and path in line]
    return line


# --- Tree shape: hub inputs are leaves, in recipe order. ---


def test_each_hub_input_is_a_leaf_in_recipe_input_order(tmp_path: Path) -> None:
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path, inputs=[COMPANION_ARG, INPUT_ARG])
    targets = [item["file"]["target"] for item in read_recipe(version_path(built.root))["inputs"]]
    expected = {
        f"{MODEL_ID}/{Q4_REL}": ("hub", MODEL_ID, Q4_REL),
        f"{COMPANION_ID}/{COMPANION_REL}": ("hub", COMPANION_ID, COMPANION_REL),
    }

    node, _ = walk(built.root)

    children = node.children  # type: ignore[attr-defined]
    assert [(c.kind, c.home, c.path) for c in children] == [expected[t] for t in targets]
    assert all(c.children == [] and c.problems == [] for c in children), children


# --- Hub-edge problems, in verify's words without its prefix. ---


def _model_missing(root: Path) -> str:
    model = hub_dir(root)
    model.rename(model.with_name("tiny-chat-moved"))
    return "not an archived model"


def _path_not_in_record(root: Path) -> str:
    set_record_file(hub_dir(root), Q4_REL, path="gguf/renamed-Q4_K_M.gguf")
    return f"no longer in the record of {MODEL_ID}"


def _pin_mismatch(root: Path) -> str:
    set_record_file(hub_dir(root), Q4_REL, sha256=OTHER_SHA)
    return f"the record holds SHA-256 {OTHER_SHA}, the recipe pins {sha256_hex(Q4)}"


def _wrong_size_on_disk(root: Path) -> str:
    target = hub_dir(root) / Q4_REL
    unlock(target)
    target.write_bytes(b"x" * WRONG_SIZE)
    return f"{Q4_REL} is {WRONG_SIZE} bytes on disk, the record says {len(Q4)}"


def _record_unreadable(root: Path) -> str:
    record = hub_dir(root) / "model-record.json"
    unlock(record)
    record.write_text("{not json", encoding="utf-8")
    return "its model-record.json cannot be read"


@pytest.mark.parametrize(
    "breaks",
    [
        pytest.param(_model_missing, id="model-missing"),
        pytest.param(_path_not_in_record, id="path-not-in-record"),
        pytest.param(_pin_mismatch, id="pin-mismatch"),
        pytest.param(_wrong_size_on_disk, id="wrong-size-on-disk"),
        pytest.param(_record_unreadable, id="record-unreadable"),
    ],
)
def test_a_failed_hub_check_is_a_problem_in_verifys_words_without_the_input_prefix(
    arch: Shelf, breaks: Callable[[Path], str]
) -> None:
    detail = breaks(arch.root)

    node, tally = walk(arch.root)

    (hub,) = node.children  # type: ignore[attr-defined]
    assert hub.problems == [detail], hub.problems
    assert hub.children == []
    assert tally.problems == 1  # type: ignore[attr-defined]


# --- A replaced root: the superseded copy holds the pinned bytes. ---


def replace_root(root: Path, superseded: str | None, live: str | None) -> None:
    """Replace the pinned Q4 file as ``pull --replace`` does (``pairing_shapes.supersede``).

    The superseded copy keeps ``superseded``'s provenance; the new live
    entry gets ``live``'s.
    """
    set_hub_provenance(root, Q4_REL, superseded)
    supersede(root, MODEL_ID, Q4_REL, b"replacement q4 bytes, other size")
    set_hub_provenance(root, Q4_REL, live)


def test_a_replaced_root_whose_superseded_copy_holds_the_pinned_bytes_is_a_note(
    arch: Shelf,
) -> None:
    replace_root(arch.root, "verified", "verified")
    dated = f"{Q4_REL}.superseded-{SUPERSEDED_ON}"

    node, tally = walk(arch.root)

    (hub,) = node.children  # type: ignore[attr-defined]
    assert hub.problems == []
    assert tally.problems == 0  # type: ignore[attr-defined]
    (note,) = hub.notes
    assert f"the pinned bytes are kept as superseded copy {dated}" in note, note


def test_a_replaced_root_takes_the_provenance_of_the_superseded_copy(arch: Shelf) -> None:
    replace_root(arch.root, "verified", "hashed-locally")

    line = hub_line(rendered(arch.root))

    assert line.rstrip().endswith("hub-verified"), line
    assert "not hub-verified" not in line, line


# --- Root states: what the file entry's provenance says. ---


@pytest.mark.parametrize(
    ("provenance", "state"),
    [
        pytest.param("verified", "hub-verified", id="verified"),
        pytest.param("hashed-locally", "not hub-verified (hashed-locally)", id="hashed-locally"),
        pytest.param("unverified", "not hub-verified (unverified)", id="unverified"),
        pytest.param(None, "not hub-verified (unknown)", id="none-recorded"),
    ],
)
def test_a_root_prints_the_state_its_file_provenance_supports(
    arch: Shelf, provenance: str | None, state: str
) -> None:
    set_hub_provenance(arch.root, Q4_REL, provenance)

    line = hub_line(rendered(arch.root))

    assert line.rstrip().endswith(state), line
    if provenance == "verified":
        assert "not hub-verified" not in line, line
