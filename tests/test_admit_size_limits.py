"""``admit`` never writes a version its readers reject (spec 0036 criteria 5, 6).

A config (criterion 6) and a command (criterion 5) are each at most
1 MiB. Every reader of a version accepts whatever ``admit`` accepted:
the recipe and config read limits are at least the admit limits, and a
recipe whose bytes would exceed the recipe read limit is refused at
exit 2, naming ``--command`` / ``--note``. "Readable" here means every
reader takes the version: ``scan_recipes`` lists it as readable,
``verify_produced`` finds no problem, ``show`` exits 0, and a hub
``remove`` (which reads every recipe and fails closed on one it cannot
read) still plans.

A config of exactly 1 MiB must be admitted (the spec says "at most").
For a command, the recipe JSON is ASCII-escaped, so a command at the
limit (and a non-ASCII one, which escapes to about three times its
UTF-8 size) may be admitted and readable, or refused at exit 2 naming
``--command``; it may never be admitted unreadable.

Moved here from ``test_admit_checks.py`` and
``test_admit_recipe_inputs.py``, which only checked that ``admit``
returned.

Expected red (review round 1 fixes): the admit limits are 1 MiB and the
reader limits 1,000,000 bytes, so the version is admitted and then
unreadable (behavior-level ``AssertionError``).
"""

from pathlib import Path

import click
import pytest
from pairing_shapes import COMPANION_ID, Shelf
from produced_shapes import (
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    version_path,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

MIB = 1024 * 1024


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


def assert_every_reader_reads_v1(root: Path) -> None:
    from llm_preserver.produced.index import scan_recipes
    from llm_preserver.remove import plan_removal
    from llm_preserver.verify.produced import verify_produced

    index = scan_recipes(root)
    assert [entry.error for entry in index.unreadable] == []
    assert [entry.version for entry in index.versions] == [1]
    (check,) = verify_produced(root).versions
    assert (check.problems, check.newer) == ([], False)
    shown = CliRunner().invoke(app, ["show", PRODUCED_ID, str(root)])
    assert shown.exit_code == 0, click.unstyle(shown.output)[-500:]
    plan_removal(root, COMPANION_ID, None)  # not failed closed on an unreadable recipe


def admitted_readable_or_refused(root: Path, request: object, flag: str) -> None:
    """Admitted and readable by every reader, or refused at exit 2 naming ``flag``."""
    from llm_preserver.sources.errors import SourceError

    try:
        admit(root, request)
    except SourceError as error:
        problems = getattr(error, "problems", [])
        assert error.exit_code == 2, error
        assert any(flag in problem.input for problem in problems), problems
        assert not version_path(root).exists()
        return
    assert_every_reader_reads_v1(root)


def test_a_config_of_exactly_one_mib_is_admitted_and_readable(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    config = make_output(tmp_path, "big.yaml", b"x" * MIB, subdir="cfg")

    admit(arch.root, admit_request(arch, local, configs=[config]))

    assert (version_path(arch.root) / "recipe" / "configs" / "big.yaml").stat().st_size == MIB
    assert_every_reader_reads_v1(arch.root)


def test_a_command_file_of_exactly_one_mib_is_never_admitted_unreadable(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    command_file = tmp_path / "command.sh"
    command_file.write_bytes(b"x" * MIB)

    request = admit_request(arch, local, command=None, command_file=command_file)

    admitted_readable_or_refused(arch.root, request, "--command")


def test_a_non_ascii_command_near_one_mib_is_never_admitted_unreadable(
    arch: Shelf, local: Path
) -> None:
    command = "é" * (MIB // 2 - 8)  # just under 1 MiB of UTF-8; escapes to about 3 MiB
    assert len(command.encode("utf-8")) <= MIB

    request = admit_request(arch, local, command=command)

    admitted_readable_or_refused(arch.root, request, "--command")
