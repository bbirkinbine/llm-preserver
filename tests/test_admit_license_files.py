"""``admit`` copies a hub input's license files into the version (spec 0038 criteria 3, 13).

For each hub input model, every current file in its record whose
base-name stem is ``license``, ``licence``, ``notice``, ``copying`` or
``use_policy`` (any case and extension), from every artifact of the
model, is read from the archive, checked against its recorded SHA-256,
copied to ``v<N>/recipe/licenses/<owner>--<repo>/<record path>``, and
listed in the recipe's ``license_files`` (``model_id``,
``source_path``, ``stored_as``, ``sha256``, ``size``, ``via`` None).
Superseded copies, the README and every other file stay behind. The
copy is hashed from the staged copy; a file that changes between the
check and the copy is exit 5 "changed during admit". A listed file
missing on disk or not matching its record is exit 5 naming it, with
``verify`` as the next step, and nothing is copied or published. A
record entry with no SHA-256 is copied and the staged hash recorded.
An input model with no license file is no error: the result names it
in ``models_without_license_files`` and the recipe's ``licenses`` still
carries its license string. ``manifest-sha256.txt`` and the record stay
outputs only. ``AdmitResult.to_dict()["license_files"]`` lists what
this run copied (empty when already admitted).

Carried copies from produced inputs, de-duplication and collisions are
in ``test_admit_license_chain.py``.

Expected red (test-first, pass 3): nothing is copied, the recipe's
``license_files`` stays empty, and the result has no ``license_files``
or ``models_without_license_files`` key (behavior-level
``AssertionError`` / ``KeyError``).
"""

from pathlib import Path

import pytest
from license_shapes import (
    COPIED,
    LICENSE_REL,
    NOTICE_REL,
    copied_entries,
    copied_paths,
    hub_file,
    license_dest,
    license_entry,
    licensed_shelf,
)
from migrate_shapes import sha256_hex, tree_snapshot
from pairing_shapes import MODEL_ID, Shelf, set_record_file
from produced_shapes import (
    LICENSE,
    NAMESPACE_DIR,
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_recipe,
    read_record,
    refused,
    staged_dirs,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return licensed_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


def by_stored_as(entry: dict) -> str:
    return str(entry["stored_as"])


# --- What is copied, and where. ---


def test_every_current_license_file_of_the_input_model_is_copied_at_its_record_path(
    arch: Shelf, local: Path
) -> None:
    admit(arch.root, admit_request(arch, local))

    vdir = version_path(arch.root)
    # From both artifacts; never the superseded LICENSE, the README or the config.
    assert copied_paths(vdir) == sorted(license_dest(rel) for rel in COPIED)
    for rel, content in COPIED.items():
        assert (vdir / license_dest(rel)).read_bytes() == content, rel


def test_the_recipe_lists_each_copied_license_file_with_its_source_and_hash(
    arch: Shelf, local: Path
) -> None:
    admit(arch.root, admit_request(arch, local))

    listed = read_recipe(version_path(arch.root))["license_files"]
    expected = [license_entry(rel, content, license_dest(rel)) for rel, content in COPIED.items()]
    assert sorted(listed, key=by_stored_as) == sorted(expected, key=by_stored_as)


def test_license_copies_are_pinned_by_the_recipe_not_listed_in_the_record_or_manifest(
    arch: Shelf, local: Path
) -> None:
    admit(arch.root, admit_request(arch, local))

    vdir = version_path(arch.root)
    recorded = [f["path"] for a in read_record(vdir)["artifacts"] for f in a["files"]]
    assert recorded == [OUTPUT_REL]
    manifest = (vdir / "manifest-sha256.txt").read_text(encoding="utf-8")
    assert "recipe/licenses" not in manifest, manifest


def test_the_result_lists_the_license_files_this_run_copied(arch: Shelf, local: Path) -> None:
    result = admit(arch.root, admit_request(arch, local))

    data = result.to_dict()  # type: ignore[attr-defined]
    # The documented shape: [{model_id, source_path, stored_as, sha256, size, via}].
    assert sorted(data["license_files"], key=by_stored_as) == copied_entries()
    assert data["models_without_license_files"] == []


def test_an_already_admitted_version_copies_nothing_and_lists_no_license_files(
    arch: Shelf, local: Path
) -> None:
    admit(arch.root, admit_request(arch, local))
    before = tree_snapshot(arch.root / "models")

    again = admit(arch.root, admit_request(arch, local))

    assert (again.version, again.already_admitted) == (1, True)  # type: ignore[attr-defined]
    assert again.to_dict()["license_files"] == []  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root / "models") == before


# --- An input model without license files. ---


def test_an_input_model_with_no_license_file_is_named_and_its_license_string_kept(
    tmp_path: Path,
) -> None:
    arch = produced_shelf(tmp_path)  # acme/tiny-chat's record holds no license file

    result = admit(arch.root, admit_request(arch, make_output(tmp_path)))

    assert result.exit_code == 0  # type: ignore[attr-defined]
    data = result.to_dict()  # type: ignore[attr-defined]
    assert data["license_files"] == []
    assert data["models_without_license_files"] == [MODEL_ID]
    recipe = read_recipe(version_path(arch.root))
    assert recipe["license_files"] == []
    assert [(lic["model_id"], lic["license"]) for lic in recipe["licenses"]] == [
        (MODEL_ID, LICENSE)
    ]


# --- A listed license file that does not match its record. ---


def _remove(root: Path) -> None:
    hub_file(root, NOTICE_REL).unlink()


def _change(root: Path) -> None:
    content = COPIED[NOTICE_REL]
    hub_file(root, NOTICE_REL).write_bytes(bytes(reversed(content)))  # same size


@pytest.mark.parametrize("damage", [_remove, _change], ids=["missing", "changed"])
def test_a_license_file_missing_or_not_matching_its_record_refuses_at_exit_five(
    arch: Shelf, local: Path, damage: object
) -> None:
    damage(arch.root)  # type: ignore[operator]

    error = refused(arch.root, admit_request(arch, local))

    assert error.exit_code == 5  # type: ignore[attr-defined]
    naming = [p for p in error.problems if NOTICE_REL in f"{p.input} {p.detail}"]  # type: ignore[attr-defined]
    assert [p.code for p in naming] == [5], error.problems  # type: ignore[attr-defined]
    argvs = [step.argv for step in error.next_steps]  # type: ignore[attr-defined]
    assert any("verify" in argv for argv in argvs), argvs
    assert not version_path(arch.root).exists()
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()
    assert staged_dirs(arch.root) == []


def test_a_license_file_whose_record_entry_has_no_hash_is_copied_with_its_staged_hash(
    arch: Shelf, local: Path
) -> None:
    set_record_file(arch.root / "models" / MODEL_ID, NOTICE_REL, sha256=None)

    result = admit(arch.root, admit_request(arch, local))

    assert result.exit_code == 0  # type: ignore[attr-defined]
    vdir = version_path(arch.root)
    assert license_dest(NOTICE_REL) in copied_paths(vdir), copied_paths(vdir)
    assert (vdir / license_dest(NOTICE_REL)).read_bytes() == COPIED[NOTICE_REL]
    (entry,) = [e for e in read_recipe(vdir)["license_files"] if e["source_path"] == NOTICE_REL]
    assert entry["sha256"] == sha256_hex(COPIED[NOTICE_REL])


def test_a_license_file_changed_during_admit_is_exit_five_and_nothing_is_published(
    arch: Shelf, local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    source = hub_file(arch.root, LICENSE_REL)
    real_hash = hashing.sha256_of
    changed: list[Path] = []

    def hash_then_change(path: Path, progress: object = None) -> str:
        digest = real_hash(path, progress)  # type: ignore[arg-type]
        if Path(path) == source and not changed:
            # Another process rewrites the archived file after admit's checks hashed it.
            source.write_bytes(bytes(reversed(COPIED[LICENSE_REL])))
            changed.append(Path(path))
        return digest

    monkeypatch.setattr(hashing, "sha256_of", hash_then_change)

    error = refused(arch.root, admit_request(arch, local))

    assert changed, "the checks never hashed the archived license file"
    assert error.exit_code == 5  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    said = f"{problem.input} {problem.detail}"
    assert problem.code == 5
    assert LICENSE_REL in said, said
    assert "changed during admit" in said, said
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []


def test_a_license_file_that_grows_while_hashed_is_exit_five_and_nothing_is_published(
    arch: Shelf, local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review round 1: a size taken before the hash disagreed with the hashed bytes.
    from llm_preserver import hashing

    set_record_file(arch.root / "models" / MODEL_ID, NOTICE_REL, sha256=None)  # no record check
    source = hub_file(arch.root, NOTICE_REL)
    real_hash = hashing.sha256_of
    grown: list[Path] = []

    def grow_then_hash(path: Path, progress: object = None) -> str:
        if Path(path) == source and not grown:
            with source.open("ab") as handle:
                handle.write(b"appended while admit hashed it\n")
            grown.append(Path(path))
        return real_hash(path, progress)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", grow_then_hash)

    error = refused(arch.root, admit_request(arch, local))

    assert grown, "the checks never hashed the archived license file"
    assert error.exit_code == 5  # type: ignore[attr-defined]
    said = " ".join(f"{p.input} {p.detail}" for p in error.problems)  # type: ignore[attr-defined]
    assert NOTICE_REL in said and "changed during admit" in said, said
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []
