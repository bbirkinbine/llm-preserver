"""Tests for llm_preserver.supersede — naming kept copies (spec 0027 pass 2).

When ``pull --replace`` replaces a changed file, the archived copy moves
aside in the same directory to ``<basename>.superseded-YYYY-MM-DD``,
then ``.2``, ``.3``, ... when that is taken. The name is fixed at
planning time, so it must be deterministic and must never collide with
a recorded path, a selection target (both compared casefolded, since
APFS/NTFS fold case), or anything already on disk — a dangling symlink
included. A dated basename over 255 UTF-8 bytes cannot be created on
common filesystems and is a user error.

``find_leftover_copy`` is the crash-recovery half: a run that renamed a
copy aside but died before writing the record leaves a dated file the
record does not list. A re-run finds it by name, size and (when known)
hash. Everything runs in ``tmp_path``; nothing touches a real archive.
"""

import datetime
import hashlib
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from llm_preserver.hub import PullUserError
from llm_preserver.supersede import find_leftover_copy, superseded_name, utc_today

ON = datetime.date(2026, 11, 20)
TARGET = "hf-snapshot/chat_template.jinja"
DATED = "hf-snapshot/chat_template.jinja.superseded-2026-11-20"
OLD = b"the template that shipped with the weights"


@contextmanager
def local_timezone(zone: str) -> Iterator[None]:
    saved = os.environ.get("TZ")
    os.environ["TZ"] = zone
    time.tzset()
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = saved
        time.tzset()


# --- utc_today ---------------------------------------------------------------


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset is Unix only")
@pytest.mark.parametrize("zone", ["Etc/GMT-14", "Etc/GMT+12"])
def test_utc_today_is_the_utc_date_not_the_local_one(zone: str) -> None:
    # UTC+14 and UTC-12 between them disagree with the UTC date at
    # every hour of the day, so a local-date implementation fails one.
    with local_timezone(zone):
        before = datetime.datetime.now(datetime.UTC).date()
        today = utc_today()
        after = datetime.datetime.now(datetime.UTC).date()

    assert type(today) is datetime.date
    assert today in {before, after}


# --- superseded_name ---------------------------------------------------------


def test_dated_name_sits_beside_the_original_in_the_same_directory(tmp_path: Path) -> None:
    assert superseded_name(tmp_path, TARGET, ON, set()) == DATED


def test_root_level_file_gets_a_root_level_dated_name(tmp_path: Path) -> None:
    assert superseded_name(tmp_path, "README.md", ON, set()) == "README.md.superseded-2026-11-20"


def test_date_is_zero_padded_iso(tmp_path: Path) -> None:
    on = datetime.date(2027, 1, 5)

    assert superseded_name(tmp_path, TARGET, on, set()) == f"{TARGET}.superseded-2027-01-05"


def test_unrelated_reserved_paths_do_not_shift_the_name(tmp_path: Path) -> None:
    reserved = {TARGET, "hf-snapshot/config.json", "gguf/x.superseded-2026-11-20"}

    assert superseded_name(tmp_path, TARGET, ON, reserved) == DATED


def test_a_reserved_dated_name_moves_to_the_second_slot(tmp_path: Path) -> None:
    assert superseded_name(tmp_path, TARGET, ON, {DATED}) == f"{DATED}.2"


def test_reserved_names_are_compared_casefolded(tmp_path: Path) -> None:
    assert superseded_name(tmp_path, TARGET, ON, {DATED.upper()}) == f"{DATED}.2"


def test_a_file_already_on_disk_moves_to_the_second_slot(tmp_path: Path) -> None:
    (tmp_path / "hf-snapshot").mkdir()
    (tmp_path / DATED).write_bytes(b"same-day earlier copy")

    assert superseded_name(tmp_path, TARGET, ON, set()) == f"{DATED}.2"


def test_a_dangling_symlink_on_disk_counts_as_taken(tmp_path: Path) -> None:
    (tmp_path / "hf-snapshot").mkdir()
    (tmp_path / DATED).symlink_to(tmp_path / "nowhere")

    assert superseded_name(tmp_path, TARGET, ON, set()) == f"{DATED}.2"


def test_slots_count_up_past_every_taken_name(tmp_path: Path) -> None:
    (tmp_path / "hf-snapshot").mkdir()
    (tmp_path / DATED).write_bytes(b"first")

    assert superseded_name(tmp_path, TARGET, ON, {f"{DATED}.2"}) == f"{DATED}.3"


def test_the_first_free_slot_wins(tmp_path: Path) -> None:
    reserved = {DATED, f"{DATED}.3"}

    assert superseded_name(tmp_path, TARGET, ON, reserved) == f"{DATED}.2"


def test_naming_writes_nothing_to_disk(tmp_path: Path) -> None:
    superseded_name(tmp_path, TARGET, ON, set())

    assert list(tmp_path.rglob("*")) == []


def test_a_dated_basename_at_255_bytes_is_accepted(tmp_path: Path) -> None:
    stem = "a" * (255 - len(".superseded-2026-11-20"))

    assert superseded_name(tmp_path, stem, ON, set()) == f"{stem}.superseded-2026-11-20"


def test_a_dated_basename_over_255_bytes_is_a_user_error(tmp_path: Path) -> None:
    stem = "a" * (256 - len(".superseded-2026-11-20"))

    with pytest.raises(PullUserError) as caught:
        superseded_name(tmp_path, f"hf-snapshot/{stem}", ON, set())

    # A flagged run must give the same way out as the flagless stop.
    assert "remove --include" in str(caught.value)


def test_the_255_limit_counts_utf8_bytes_not_characters(tmp_path: Path) -> None:
    # 117 two-byte characters: 139 characters, 256 bytes once dated.
    stem = "é" * 117

    with pytest.raises(PullUserError):
        superseded_name(tmp_path, stem, ON, set())


def test_a_collision_slot_that_pushes_past_255_bytes_is_a_user_error(tmp_path: Path) -> None:
    stem = "a" * (255 - len(".superseded-2026-11-20"))

    with pytest.raises(PullUserError):
        superseded_name(tmp_path, stem, ON, {f"{stem}.superseded-2026-11-20"})


# --- find_leftover_copy ------------------------------------------------------


def place(model_dir: Path, rel: str, data: bytes = OLD) -> Path:
    path = model_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_an_unrecorded_dated_copy_of_matching_size_is_found(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, {TARGET}, len(OLD), None) == DATED


def test_a_matching_hash_is_found_in_either_case(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD).upper()) == DATED


def test_a_numbered_dated_copy_is_found(tmp_path: Path) -> None:
    place(tmp_path, f"{DATED}.2")

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD)) == f"{DATED}.2"


def test_a_root_level_leftover_is_found(tmp_path: Path) -> None:
    place(tmp_path, "README.md.superseded-2026-11-20")

    found = find_leftover_copy(tmp_path, "README.md", set(), len(OLD), sha(OLD))

    assert found == "README.md.superseded-2026-11-20"


def test_a_hash_mismatch_never_matches(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(b"other")) is None


def test_a_size_mismatch_never_matches(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD) + 1, None) is None


def test_an_unknown_size_never_matches(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, set(), None, sha(OLD)) is None


def test_a_recorded_dated_copy_is_not_a_leftover(tmp_path: Path) -> None:
    place(tmp_path, DATED)

    assert find_leftover_copy(tmp_path, TARGET, {DATED.upper()}, len(OLD), sha(OLD)) is None


def test_a_symlinked_dated_copy_never_matches(tmp_path: Path) -> None:
    real = place(tmp_path, "elsewhere/real-bytes")
    (tmp_path / "hf-snapshot").mkdir()
    (tmp_path / DATED).symlink_to(real)

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD)) is None


@pytest.mark.parametrize(
    "name",
    [
        "chat_template.jinja.superseded-2026-13-45",
        "chat_template.jinja.superseded-latest",
        "chat_template.jinja.superseded-2026-11-20.abc",
        "chat_template.jinja.superseded-",
    ],
)
def test_a_marker_with_a_malformed_date_or_slot_never_matches(tmp_path: Path, name: str) -> None:
    place(tmp_path, f"hf-snapshot/{name}")

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD)) is None


@pytest.mark.parametrize(
    "rel",
    [
        "chat_template.jinja.superseded-2026-11-20",
        "hf-snapshot/other.jinja.superseded-2026-11-20",
        "hf-snapshot/chat_template.jinja.bak.superseded-2026-11-20",
        "hf-snapshot/sub/chat_template.jinja.superseded-2026-11-20",
    ],
)
def test_copies_of_other_files_or_in_other_directories_never_match(
    tmp_path: Path, rel: str
) -> None:
    place(tmp_path, rel)

    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD)) is None


def test_a_directory_with_a_dated_name_never_matches(tmp_path: Path) -> None:
    (tmp_path / DATED).mkdir(parents=True)
    size = (tmp_path / DATED).stat().st_size

    assert find_leftover_copy(tmp_path, TARGET, set(), size, None) is None


def test_a_missing_target_directory_finds_nothing(tmp_path: Path) -> None:
    assert find_leftover_copy(tmp_path, TARGET, set(), len(OLD), None) is None


def test_the_first_match_in_sorted_order_wins(tmp_path: Path) -> None:
    place(tmp_path, DATED)
    place(tmp_path, "hf-snapshot/chat_template.jinja.superseded-2026-11-19")

    found = find_leftover_copy(tmp_path, TARGET, set(), len(OLD), sha(OLD))

    assert found == "hf-snapshot/chat_template.jinja.superseded-2026-11-19"
