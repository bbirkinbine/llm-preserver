"""``admit --plan`` (spec 0036 criteria 16, 17).

``--plan`` runs every check and reports the version it would write
(id, ``N``, recipe SHA-256, outputs with sizes) without hashing an
output, copying, pinning or raising the marker. It does hash ``--aux``
files, which the recipe SHA-256 needs, so its recipe SHA-256 is the
one the real run records. When an existing version has the same recipe
SHA-256, ``AdmitResult.to_dict()["matches_recipe_of"]`` names it.
Output hashing is observed through the late-bound
``llm_preserver.hashing.sha256_of`` seam staging uses.

Expected red (test-first): ``AdmitRequest`` has no ``configs`` / ``aux``
field yet (a ``TypeError`` naming the missing keyword); a marker-1
refusal carries no ``migrate`` next step; no ``matches_recipe_of`` yet.
Spec 0038 pass 2: ``AdmitRequest`` has no ``store_aux`` field (a
``TypeError`` naming the unexpected keyword). Pass 3: the result has no
``license_files`` key (``KeyError``).
"""

from pathlib import Path

import pytest
from license_shapes import copied_entries, licensed_shelf
from migrate_shapes import tree_snapshot
from pairing_shapes import Shelf
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    version_path,
)
from sources_shapes import write_marker
from stored_aux_shapes import stored_aux_listing

AUX = b"calibration text for the imatrix"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def names_version(value: object, number: int) -> bool:
    """True when ``matches_recipe_of`` names version ``number`` of ``PRODUCED_ID``."""
    if isinstance(value, dict):
        return value.get("version") == number
    return value in (number, f"v{number}", f"{PRODUCED_ID} v{number}") or (
        isinstance(value, str) and Path(value).name == f"v{number}"
    )


def test_plan_hashes_no_output_and_writes_nothing(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real = hashing.sha256_of
    hashed: list[Path] = []

    def recording(path: Path, progress: object = None) -> str:
        hashed.append(Path(path).resolve())
        return real(path, progress)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", recording)
    local = make_output(tmp_path)
    aux = make_output(tmp_path, "imatrix.dat", AUX, subdir="calibration")
    before = tree_snapshot(arch.root)

    result = admit(arch.root, admit_request(arch, local, aux=[aux]), plan=True)

    archive = arch.root.resolve()
    assert [p for p in hashed if p == local.resolve() or p.is_relative_to(archive)] == []
    assert tree_snapshot(arch.root) == before  # no copy, no pin, marker still 3
    data = result.to_dict()  # type: ignore[attr-defined]
    assert (data["id"], data["version"], data["plan"]) == (PRODUCED_ID, 1, True)
    assert [(o["path"], o["size"]) for o in data["outputs"]] == [(OUTPUT_REL, len(OUTPUT))]


def test_plan_reports_the_recipe_sha256_the_real_run_records(arch: Shelf, tmp_path: Path) -> None:
    aux = make_output(tmp_path, "imatrix.dat", AUX, subdir="calibration")
    config = make_output(tmp_path, "quant.yaml", b"bits: 4\n", subdir="cfg")
    req = admit_request(arch, make_output(tmp_path), aux=[aux], configs=[config])

    planned = admit(arch.root, req, plan=True)
    real = admit(arch.root, req)

    assert planned.recipe_sha256 == real.recipe_sha256  # type: ignore[attr-defined]
    assert planned.version == real.version == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize("plan", [True, False], ids=["plan", "real"])
def test_a_marker_one_archive_is_an_archive_fault_with_migrate_next(
    arch: Shelf, tmp_path: Path, plan: bool
) -> None:
    from llm_preserver.sources.errors import SourceError

    write_marker(arch.root, {"tool": "llm-preserver", "schema_version": 1})
    marker = (arch.root / "archive.json").read_bytes()

    with pytest.raises(SourceError) as info:
        admit(arch.root, admit_request(arch, make_output(tmp_path)), plan=plan)

    assert info.value.exit_code == 1
    assert any("migrate" in step.argv for step in info.value.next_steps)
    assert (arch.root / "archive.json").read_bytes() == marker
    assert not version_path(arch.root).exists()


def test_plan_names_an_existing_version_with_the_same_recipe(arch: Shelf, tmp_path: Path) -> None:
    first = admit(arch.root, admit_request(arch, make_output(tmp_path)), plan=True)
    assert not first.to_dict().get("matches_recipe_of")  # type: ignore[attr-defined]
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    requantized = make_output(tmp_path, "re.gguf", b"different output bytes")

    same = admit(arch.root, admit_request(arch, requantized), plan=True)
    other = admit(arch.root, admit_request(arch, requantized, note="another run"), plan=True)

    assert names_version(same.to_dict().get("matches_recipe_of"), 1), same.to_dict()  # type: ignore[attr-defined]
    assert not other.to_dict().get("matches_recipe_of")  # type: ignore[attr-defined]


def test_plan_lists_the_aux_inputs_it_would_store_and_writes_nothing(
    arch: Shelf, tmp_path: Path
) -> None:
    # Spec 0038 criterion 8: only --store-aux files are listed, never --aux ones.
    hashed = make_output(tmp_path, "imatrix.dat", AUX, subdir="calibration")
    stored = make_output(tmp_path, "calibration.txt", b"calibration text\n", subdir="cal")
    req = admit_request(arch, make_output(tmp_path), aux=[hashed], store_aux=[stored])
    before = tree_snapshot(arch.root)

    result = admit(arch.root, req, plan=True)

    assert tree_snapshot(arch.root) == before
    assert result.to_dict()["stored_aux"] == [  # type: ignore[attr-defined]
        stored_aux_listing("calibration.txt", b"calibration text\n")
    ]


def test_plan_lists_the_license_files_it_would_copy_and_writes_nothing(tmp_path: Path) -> None:
    # Spec 0038 criterion 8; what is copied, and where, is in test_admit_license_files.py.
    licensed = licensed_shelf(tmp_path)
    req = admit_request(licensed, make_output(tmp_path))
    before = tree_snapshot(licensed.root)

    result = admit(licensed.root, req, plan=True)

    assert tree_snapshot(licensed.root) == before
    listed = result.to_dict()["license_files"]  # type: ignore[attr-defined]
    assert sorted(listed, key=lambda e: e["stored_as"]) == copied_entries(), listed
