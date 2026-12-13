"""License files carried through produced inputs, de-duplicated, collisions kept (spec 0038 3, 13).

For each produced input version, every entry of that version's
``license_files`` is copied from that version's tree to the same
``stored_as``, with ``via`` naming the version (``@NS/NAME/v<N>``). A
carried copy is checked against the input recipe's
``license_files[].sha256``: missing or changed refuses at exit 5 with
``verify --repo @NS/NAME`` as the next step, and nothing is published.

One ``license_files`` entry per distinct (``model_id``,
``source_path``, ``stored_as``, ``sha256``, ``via``); each ``stored_as``
is written once. Two candidates for one destination with different
SHA-256s are both kept: candidates sort by (direct before carried,
``model_id``, ``source_path``, ``sha256``), the first takes the plain
path, the others go to
``recipe/licenses/<owner>--<repo>/<sha256 first 12 hex>/<record path>``.

The shelf is ``license_shapes.licensed_shelf``; ``@me/a`` v1 is
admitted from ``acme/tiny-chat`` and so carries its license copies.

Expected red (test-first, passes 3 and 4): nothing is copied or
carried, and ``license_files`` stays empty (behavior-level
``AssertionError``); before pass 3 ``@me/a`` v1 holds no copy to
damage (the precondition ``AssertionError``), and between passes 3 and
4 the damaged carried copy is not checked, so the admission succeeds
(``Failed: DID NOT RAISE`` from ``refused``).
"""

from pathlib import Path

import pytest
from license_shapes import (
    COPIED,
    NOTICE_REL,
    collision_dest,
    copied_paths,
    license_dest,
    license_entry,
    licensed_shelf,
    repull,
)
from migrate_shapes import Q4_REL, sha256_hex
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    read_recipe,
    refused,
    staged_dirs,
    unlock,
    version_path,
)

FIRST = "@me/a"
OTHER = "@me/c"
SECOND = "@me/b"
FIRST_VIA = f"{FIRST}/v1"
OTHER_VIA = f"{OTHER}/v1"
HUB_INPUT = f"{MODEL_ID}/{Q4_REL}"
REPULLED_NOTICE = b"# NOTICE\n\nRe-pulled terms, new wording.\n" * 3


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The licensed shelf with ``@me/a`` v1 admitted from ``acme/tiny-chat``."""
    shelf = licensed_shelf(tmp_path)
    admit(shelf.root, admit_request(shelf, make_output(tmp_path), produced_id=FIRST))
    return shelf


def admit_from(arch: Shelf, tmp_path: Path, produced_id: str, *inputs: str) -> object:
    """Admit ``produced_id`` v1 made from ``inputs``; its output bytes are its own."""
    subdir = f"run-{produced_id.strip('@').replace('/', '-')}"
    local = make_output(tmp_path, "out.gguf", f"made for {produced_id}".encode(), subdir=subdir)
    return admit(
        arch.root, admit_request(arch, local, produced_id=produced_id, inputs=list(inputs))
    )


def second_request(arch: Shelf, tmp_path: Path) -> object:
    local = make_output(tmp_path, "b.gguf", b"bytes made from a", subdir="b-run")
    return admit_request(arch, local, produced_id=SECOND, inputs=[f"{FIRST_VIA}/{OUTPUT_REL}"])


def by_dest(entries: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        grouped.setdefault(str(entry["stored_as"]), []).append(entry)
    return grouped


def entry_key(entry: dict) -> str:
    return f"{entry['stored_as']}|{entry['via']}"


# --- Carried through a produced input. ---


def test_a_produced_input_carries_its_license_copies_at_the_same_path_marked_via_it(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, second_request(arch, tmp_path))

    vdir = version_path(arch.root, 1, SECOND)
    assert copied_paths(vdir) == sorted(license_dest(rel) for rel in COPIED)
    for rel, content in COPIED.items():
        assert (vdir / license_dest(rel)).read_bytes() == content, rel
    expected = [
        license_entry(rel, content, license_dest(rel), via=FIRST_VIA)
        for rel, content in COPIED.items()
    ]
    listed = read_recipe(vdir)["license_files"]
    assert sorted(listed, key=entry_key) == sorted(expected, key=entry_key)


def _remove_copy(path: Path) -> None:
    assert path.is_file(), f"@me/a v1 holds no license copy to remove: {path}"
    path.unlink()


def _change_copy(path: Path) -> None:
    assert path.is_file(), f"@me/a v1 holds no license copy to change: {path}"
    unlock(path)
    path.write_bytes(bytes(reversed(path.read_bytes())))  # same size


@pytest.mark.parametrize("damage", [_remove_copy, _change_copy], ids=["missing", "changed"])
def test_a_carried_copy_missing_or_not_matching_its_input_recipe_refuses_at_exit_five(
    arch: Shelf, tmp_path: Path, damage: object
) -> None:
    damage(version_path(arch.root, 1, FIRST) / license_dest(NOTICE_REL))  # type: ignore[operator]

    error = refused(arch.root, second_request(arch, tmp_path))

    assert error.exit_code == 5  # type: ignore[attr-defined]
    naming = [p for p in error.problems if NOTICE_REL in f"{p.input} {p.detail}"]  # type: ignore[attr-defined]
    assert [p.code for p in naming] == [5], error.problems  # type: ignore[attr-defined]
    argvs = [step.argv for step in error.next_steps]  # type: ignore[attr-defined]
    assert any("verify" in argv and "--repo" in argv and FIRST in argv for argv in argvs), argvs
    assert not version_path(arch.root, 1, SECOND).exists()
    assert staged_dirs(arch.root, SECOND) == []


# --- The same license file from two inputs. ---


def test_the_same_file_direct_and_carried_is_written_once_with_one_entry_per_route(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_from(arch, tmp_path, SECOND, HUB_INPUT, f"{FIRST_VIA}/{OUTPUT_REL}")

    vdir = version_path(arch.root, 1, SECOND)
    # Same SHA-256 at the same destination: one copy, no <sha12>/ directory.
    assert copied_paths(vdir) == sorted(license_dest(rel) for rel in COPIED)
    grouped = by_dest(read_recipe(vdir)["license_files"])
    assert sorted(grouped) == sorted(license_dest(rel) for rel in COPIED)
    for rel, content in COPIED.items():
        routes = sorted(grouped[license_dest(rel)], key=entry_key)
        assert routes == sorted(
            [
                license_entry(rel, content, license_dest(rel)),
                license_entry(rel, content, license_dest(rel), via=FIRST_VIA),
            ],
            key=entry_key,
        ), rel


def test_a_direct_copy_takes_the_plain_path_and_a_different_carried_one_goes_under_its_sha12(
    arch: Shelf, tmp_path: Path
) -> None:
    carried = COPIED[NOTICE_REL]  # what @me/a v1 copied before the re-pull
    repull(arch.root, NOTICE_REL, REPULLED_NOTICE)

    admit_from(arch, tmp_path, SECOND, f"{FIRST_VIA}/{OUTPUT_REL}", HUB_INPUT)

    vdir = version_path(arch.root, 1, SECOND)
    plain, kept = license_dest(NOTICE_REL), collision_dest(NOTICE_REL, carried)
    assert {plain, kept} <= set(copied_paths(vdir)), copied_paths(vdir)
    assert (vdir / plain).read_bytes() == REPULLED_NOTICE
    assert (vdir / kept).read_bytes() == carried
    notices = [e for e in read_recipe(vdir)["license_files"] if e["source_path"] == NOTICE_REL]
    assert sorted(notices, key=entry_key) == sorted(
        [
            license_entry(NOTICE_REL, REPULLED_NOTICE, plain),
            license_entry(NOTICE_REL, carried, kept, via=FIRST_VIA),
        ],
        key=entry_key,
    )


def test_two_carried_copies_that_differ_keep_the_lower_sha256_on_the_plain_path(
    arch: Shelf, tmp_path: Path
) -> None:
    first = COPIED[NOTICE_REL]
    repull(arch.root, NOTICE_REL, REPULLED_NOTICE)
    admit_from(arch, tmp_path, OTHER, HUB_INPUT)  # @me/c v1 copies the re-pulled NOTICE

    admit_from(arch, tmp_path, SECOND, f"{OTHER_VIA}/{OUTPUT_REL}", f"{FIRST_VIA}/{OUTPUT_REL}")

    vdir = version_path(arch.root, 1, SECOND)
    low, high = sorted(
        [(first, FIRST_VIA), (REPULLED_NOTICE, OTHER_VIA)], key=lambda item: sha256_hex(item[0])
    )
    expected = [
        license_entry(NOTICE_REL, low[0], license_dest(NOTICE_REL), via=low[1]),
        license_entry(NOTICE_REL, high[0], collision_dest(NOTICE_REL, high[0]), via=high[1]),
    ]
    notices = [e for e in read_recipe(vdir)["license_files"] if e["source_path"] == NOTICE_REL]
    assert sorted(notices, key=entry_key) == sorted(expected, key=entry_key)
    for entry, content in zip(expected, (low[0], high[0]), strict=True):
        assert (vdir / str(entry["stored_as"])).read_bytes() == content
