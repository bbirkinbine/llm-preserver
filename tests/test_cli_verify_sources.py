"""CLI wiring for ``verify`` over engine sources (spec 0031 criterion 8).

The checks themselves are pinned in ``test_verify_sources.py``. These
tests pin only where ``verify`` runs them and what that does to its
exit code and human output (``--json`` is pinned in
``test_cli_verify_json_sections.py``): any source
failure exits 5 and names the repo and the pin; ``--quick`` reaches the
source pass as quick; an archive with sources and no models still runs
it; undeclared repo directories are named. ``--repo`` and ``--staging``
skip sources, and an archive with no ``sources/`` verifies as before:
those three pass today and guard against the change breaking them.

"Names the repo" is checked as the layout key ``<host>/<owner>/<repo>``,
which the declared URL, the bare repo's path, and the key itself all
contain. Output is ``click.unstyle``d before substring asserts.

Expected red (test-first): ``verify`` ignores ``sources/`` and returns
early on an archive with no models (behavior-level AssertionError).
"""

import hashlib
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import Upstream, git, make_upstream
from sources_shapes import (
    add_upstream,
    corrupt_a_blob,
    new_archive,
    pin_ref,
    record_pin,
    source_dir,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

PAYLOAD_REL = "gguf/tiny-chat-Q4_K_M.gguf"
PAYLOAD = b"good payload bytes"


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return new_archive(tmp_path)


@pytest.fixture
def valid_model(
    write_model: Callable[..., Path], sample_record_dict: Callable[..., dict]
) -> Callable[[Path], None]:
    """Put one model that verifies ``valid`` (``acme/tiny-chat``) in an archive."""

    def build(archive: Path) -> None:
        record = sample_record_dict()
        record["artifacts"][0]["files"] = [
            {
                "path": PAYLOAD_REL,
                "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
                "size": len(PAYLOAD),
                "source": "original",
            }
        ]
        model_dir = write_model(archive, record)
        (model_dir / PAYLOAD_REL).parent.mkdir(parents=True, exist_ok=True)
        (model_dir / PAYLOAD_REL).write_bytes(PAYLOAD)

    return build


def broken_pin(archive: Path, tmp_path: Path) -> tuple[Upstream, str]:
    """A declared source whose recorded pin has lost its ref."""
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sha = upstream.tip("main")
    assert sha is not None
    record_pin(archive, upstream, sha)
    git("--git-dir", str(source_dir(archive, upstream)), "update-ref", "-d", pin_ref(sha))
    return upstream, sha


def verify(*argv: str) -> Result:
    return runner.invoke(app, ["verify", *argv])


def text(result: Result) -> str:
    return click.unstyle(result.output)


def test_a_broken_pin_exits_five_naming_the_repo_and_the_pin(
    archive: Path, tmp_path: Path, valid_model: Callable[[Path], None]
) -> None:
    valid_model(archive)
    upstream, sha = broken_pin(archive, tmp_path)

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 5, out
    assert upstream.key in out
    assert sha in out
    assert "acme/tiny-chat" in out  # the model audit still ran and reported


def test_a_sources_only_archive_still_runs_the_source_checks(archive: Path, tmp_path: Path) -> None:
    upstream, sha = broken_pin(archive, tmp_path)

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 5, out
    assert upstream.key in out
    assert sha in out


def test_quick_reaches_the_source_pass_as_quick(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    corrupt_a_blob(source_dir(archive, upstream))

    full = verify(str(archive))
    quick = verify(str(archive), "--quick")

    assert full.exit_code == 5, text(full)
    assert upstream.key in text(full)
    assert quick.exit_code == 0, text(quick)


def test_verify_names_undeclared_repo_directories_and_keeps_them(
    archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    stray = archive / "sources" / "other.test" / "someone" / "stray.git"
    stray.mkdir(parents=True)

    result = verify(str(archive))

    assert str(stray) in text(result)
    assert stray.is_dir()


# --- current behavior the change must keep (these pass before it) ---


def test_verify_repo_audits_one_model_and_skips_sources(
    archive: Path, tmp_path: Path, valid_model: Callable[[Path], None]
) -> None:
    valid_model(archive)
    _, sha = broken_pin(archive, tmp_path)

    result = verify(str(archive), "--repo", "acme/tiny-chat")

    assert result.exit_code == 0, text(result)
    assert sha not in text(result)


def test_verify_staging_skips_sources(archive: Path, tmp_path: Path) -> None:
    _, sha = broken_pin(archive, tmp_path)

    result = verify(str(archive), "--staging")

    assert result.exit_code == 0, text(result)
    assert sha not in text(result)


def test_an_archive_without_sources_verifies_as_before_and_creates_none(archive: Path) -> None:
    result = verify(str(archive))

    assert result.exit_code == 0, text(result)
    assert text(result) == "archive is empty (no models)\n"
    assert not (archive / "sources").exists()


# --- one repo that cannot be checked must not hide another's damage ---


def fsck_times_out_for(monkeypatch: pytest.MonkeyPatch, repo: Path) -> None:
    """Make ``git fsck`` on ``repo`` (only) hit the runner's real timeout path."""
    from llm_preserver.verify import sources as checks

    real = checks.run_git

    def run(args: list[str], *, timeout: float, **kwargs: object) -> object:
        if "fsck" in args and str(repo) in args:
            timeout = 1e-6
        return real(args, timeout=timeout, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(checks, "run_git", run)


def test_an_fsck_timeout_on_one_repo_does_not_hide_a_broken_pin_in_another(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = make_upstream(tmp_path, repo="slow")
    add_upstream(archive, slow.url)  # declared first: its timeout comes before the damage
    broken, sha = broken_pin(archive, tmp_path)
    fsck_times_out_for(monkeypatch, source_dir(archive, slow))

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 5, out
    assert slow.key in out
    assert "timed out" in out
    assert broken.key in out
    assert sha in out


def test_a_repo_that_could_not_be_checked_exits_three_naming_it(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = make_upstream(tmp_path, repo="slow")
    add_upstream(archive, slow.url)
    intact = make_upstream(tmp_path, repo="intact")
    add_upstream(archive, intact.url)
    fsck_times_out_for(monkeypatch, source_dir(archive, slow))

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 3, out
    assert slow.key in out
    assert "timed out" in out
    assert intact.key in out
