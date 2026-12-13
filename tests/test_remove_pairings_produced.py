"""``remove`` keeps pairings on produced versions whole (spec 0037 criterion 10).

``remove @NAMESPACE/NAME --version N`` refuses while any pairing uses a
file of version N, naming each pairing, exactly as ``remove`` refuses a
hub file a pairing uses (``test_remove_pairings.py``): a pairing filed
under the ``@`` id that holds the file as its primary, and a pairing
filed under a hub model that holds it as a companion, both block it.
Another version of the same id stays removable. A ``pairing.json`` this
tool cannot read (unreadable or newer) makes the version removal fail
closed: the tool cannot prove the version is unreferenced. The reverse
holds too: a pairing filed under the ``@`` id that holds a hub file as a
companion blocks ``plan_removal`` of that hub file, naming the pairing
by its ``@`` home.

API pinned here: ``llm_preserver.remove.produced.plan_version_removal``
raises a ``RemoveUserError`` (the CLI's exit 2) naming each pairing, and
a ``RemoveError`` (exit 1, not a ``RemoveUserError``) naming a pairing it
cannot read. The CLI wiring test lives in ``test_cli_remove_produced.py``.

Expected red (test-first): ``plan_version_removal`` does not consult
pairings yet (behavior-level: DID NOT RAISE).
"""

from pathlib import Path

import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    pair,
    read_pairing,
    request,
    write_pairing,
)
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    produced_shelf,
)

from llm_preserver.remove import RemoveError, RemovePlan, RemoveUserError, plan_removal
from llm_preserver.remove.pairing_guard import PairedFilesError

PRODUCED_PAIRINGS = ("@acme", "tiny-chat-q4")
"""``pairings/@NAMESPACE/NAME`` for ``PRODUCED_ID``."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf plus ``PRODUCED_ID`` v1, made from ``MODEL_ID``'s Q4."""
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def plan_version(root: Path, version: int = 1) -> RemovePlan:
    from llm_preserver.remove.produced import plan_version_removal

    plan: RemovePlan = plan_version_removal(root, PRODUCED_ID, version)
    return plan


def pair_version(arch: Shelf, use: str, version: int = 1) -> tuple[str, str]:
    """Pair a file of ``PRODUCED_ID`` v``version``; return the pairing's ``(model_id, id)``.

    ``use`` is ``primary`` (filed under ``PRODUCED_ID``) or ``companion``
    (a ``draft`` of ``MODEL_ID``'s Q4, filed under ``MODEL_ID``).
    """
    own = f"v{version}/{OUTPUT_REL}"
    if use == "primary":
        req = request(arch, model_id=PRODUCED_ID, files=[f"{own}:primary"])
    else:
        full = f"{PRODUCED_ID}/{own}"
        req = request(arch, files=[f"{Q4_REL}:primary", f"{full}:draft"])
    result = pair(arch.root, req)
    return result.model_id, result.id  # type: ignore[attr-defined]


def names(message: str, model_id: str, pairing_id: str) -> bool:
    """Whether ``message`` names the pairing with its home, as the hub refusal does.

    The hub refusal writes ``<model_id> <pairing_id>``; the qualified
    ``<model_id>/<pairing_id>`` that ``status`` prints names it too.
    """
    return f"{model_id} {pairing_id}" in message or f"{model_id}/{pairing_id}" in message


def test_a_version_pairings_use_is_refused_naming_each_pairing_with_its_home(
    arch: Shelf,
) -> None:
    # One pairing holds v1's file as its primary, filed under the @ id;
    # the other holds it as a draft companion, filed under a hub model.
    # Both are filed the same day on the same engine, so their bare ids
    # can coincide: only the home they are filed under tells them apart.
    own = pair_version(arch, "primary")
    hub = pair_version(arch, "companion")
    assert (own[0], hub[0]) == (PRODUCED_ID, MODEL_ID)  # precondition: filed where stated

    with pytest.raises(RemoveUserError) as info:
        plan_version(arch.root)

    message = str(info.value)
    assert names(message, *own), message
    assert names(message, *hub), message


@pytest.mark.parametrize("kind", ["unreadable", "newer"])
def test_a_pairing_this_tool_cannot_read_fails_a_version_removal_closed_naming_it(
    arch: Shelf, tmp_path: Path, kind: str
) -> None:
    # The only readable pairing uses v2, so only "cannot prove v1 is
    # unreferenced" explains a refusal to remove v1.
    admit_version(arch, tmp_path, content=b"a second q4, requantized")
    _, v2_pairing = pair_version(arch, "primary", version=2)
    bad = arch.root.joinpath("pairings", *PRODUCED_PAIRINGS, "2026-01-05-llama.cpp")
    if kind == "unreadable":
        bad.mkdir(parents=True)
        (bad / "pairing.json").write_text("{not json", encoding="utf-8")
    else:
        stored = read_pairing(arch.root.joinpath("pairings", *PRODUCED_PAIRINGS, v2_pairing))
        newer = {**stored, "schema_version": 3, "min_reader_version": 3, "id": bad.name}
        write_pairing(bad, newer)

    with pytest.raises(RemoveError) as info:
        plan_version(arch.root)

    assert bad.name in str(info.value)
    assert not isinstance(info.value, RemoveUserError)


# --- Current behavior the guard must keep (passes before and after). ---


def test_another_version_of_a_paired_id_is_still_removable(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path, content=b"a second q4, requantized")
    pair_version(arch, "primary", version=1)
    pair_version(arch, "companion", version=1)

    plan = plan_version(arch.root, version=2)

    assert (plan.model_id, plan.version) == (PRODUCED_ID, 2)
    assert {entry.path for entry in plan.files} == {OUTPUT_REL}


def test_an_unpaired_version_of_an_id_whose_hub_input_is_paired_is_still_removable(
    arch: Shelf,
) -> None:
    # A hub pairing of the Q4 the version was made from uses no file of
    # the version itself.
    pair(arch.root, request(arch))

    plan = plan_version(arch.root)

    assert (plan.model_id, plan.version) == (PRODUCED_ID, 1)
    assert {entry.path for entry in plan.files} == {OUTPUT_REL}


@pytest.mark.parametrize("include", [None, ["gguf/*Q6*"]], ids=["whole-model", "pattern"])
def test_a_hub_file_a_produced_pairing_uses_as_companion_is_refused_naming_its_home(
    arch: Shelf, include: list[str] | None
) -> None:
    own = f"v1/{OUTPUT_REL}"
    req = request(arch, model_id=PRODUCED_ID, files=[f"{own}:primary", f"{COMPANION_ARG}:draft"])
    result = pair(arch.root, req)

    with pytest.raises(PairedFilesError) as info:
        plan_removal(arch.root, COMPANION_ID, include)

    assert info.value.pairings == [(PRODUCED_ID, result.id)]  # type: ignore[attr-defined]
    assert f"{PRODUCED_ID} {result.id}" in str(info.value)  # type: ignore[attr-defined]
