"""hf_xet's bare ``RuntimeError`` on an uncapped pull.

hf_xet raises some failures as ``OSError`` subclasses, which the client
already maps. A failed download task arrives as a plain ``RuntimeError``
whose message starts with one of four prefixes (cancellation and session
misuse are ``RuntimeError`` too, and are not mapped).
Those must stop the pull as a local-environment fault that keeps
hf_xet's text; a ``RuntimeError`` from anywhere else is a bug and must
propagate unchanged.

Message shapes: https://github.com/huggingface/xet-core tag v1.8.2,
``xet_pkg/src/error.rs`` and
``xet_data/src/file_reconstruction/error.rs`` (Apache-2.0), retrieved
2026-12-18. ``_OBSERVED`` is the message a real pull died with when the
archive's network share stalled; ``_DISK_FULL`` and ``_VOLUME_GONE`` were
captured from real hf_xet 1.8.2 downloads to a small disk image that
filled up, and to one detached mid-download (2026-12-18).

Only ``hf_hub_download`` is replaced here, so the real
``HubClient.download`` is under test and no network is touched.
"""

from pathlib import Path
from typing import Any, NoReturn

import pytest
from fake_hub import DEFAULT_HUB_FILES, FakeHubClient
from hf_offline_shapes import COMMIT, FILENAME, REPO_ID, RecordingSink
from progress_cli_shapes import TYPED, lines_of, new_archive, pull

import llm_preserver.hub as hub
from llm_preserver.hub import client as hub_client

_OBSERVED = (
    "Task error: File reconstruction error: Internal Writer Error: Background writer channel closed"
)
_WRITER_INTERNAL = "Internal error: Internal Writer Error: Background writer channel closed"
_DISK_FULL = (
    "Task error: File reconstruction error: IO Error: No space left on device (os error 28)"
)
_VOLUME_GONE = "Task error: File reconstruction error: IO Error: Input/output error (os error 5)"


def _fail_download_with(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def failing_download(**_: Any) -> NoReturn:  # Any: the client's heterogeneous kwargs
        raise error

    monkeypatch.setattr(hub_client, "hf_hub_download", failing_download)


def _mapped_message(
    monkeypatch: pytest.MonkeyPatch, staging: Path, text: str, sink: RecordingSink | None = None
) -> str:
    """The message of the ``PullEnvError`` a download failing with ``text`` raises."""
    error = RuntimeError(text)
    _fail_download_with(monkeypatch, error)
    with pytest.raises(hub.PullEnvError) as caught:
        hub.HubClient().download(REPO_ID, FILENAME, COMMIT, staging, progress=sink)
    assert caught.value.__cause__ is error
    return str(caught.value)


def _own_words(message: str, text: str, staging: Path) -> str:
    """The message without hf_xet's text or the path, so neither can satisfy an assert."""
    return message.replace(text, "").replace(str(staging), "").lower()


@pytest.mark.parametrize("with_sink", [False, True], ids=["no-progress", "progress"])
@pytest.mark.parametrize(
    "text",
    [_OBSERVED, _WRITER_INTERNAL, _DISK_FULL, _VOLUME_GONE],
    ids=["task", "internal", "disk-full", "volume-gone"],
)
def test_a_writer_failure_names_the_staging_directory_and_what_to_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str, with_sink: bool
) -> None:
    staging = tmp_path / "staging"

    message = _mapped_message(monkeypatch, staging, text, RecordingSink() if with_sink else None)

    assert text in message
    assert str(staging) in message
    own_words = _own_words(message, text, staging)
    assert "could not write" in own_words
    assert "check" in own_words
    assert "storage" in own_words
    assert "rerun" in own_words


@pytest.mark.parametrize(
    "text",
    [
        "Task error: File reconstruction error: Corrupted Reconstruction: bad range",
        "Previous task error: File reconstruction error: Corrupted Reconstruction: bad range",
        "Internal error: unexpected state",
        "Data integrity error: hash mismatch",
        "Task error: File reconstruction error: CAS Client Error: IO error: connection reset",
    ],
    ids=["task", "previous-task", "internal", "data-integrity", "network"],
)
def test_a_xet_failure_that_does_not_name_the_writer_does_not_blame_the_storage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    staging = tmp_path / "staging"

    message = _mapped_message(monkeypatch, staging, text)

    assert text in message
    own_words = _own_words(message, text, staging)
    assert "could not write" not in own_words
    assert "storage" not in own_words


@pytest.mark.parametrize(
    "text",
    [
        "etag is empty due to uncovered problems",
        "cannot schedule new futures after shutdown",
        "Event loop is closed",
    ],
)
def test_a_runtime_error_that_is_not_from_xet_propagates_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    error = RuntimeError(text)
    _fail_download_with(monkeypatch, error)

    with pytest.raises(RuntimeError) as caught:
        hub.HubClient().download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert caught.value is error


@pytest.mark.parametrize(
    "prefix",
    ["Task error: Internal Writer Error: ", "Task error: "],
    ids=["writer", "not-writer"],
)
def test_control_characters_in_xets_text_do_not_reach_the_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, prefix: str
) -> None:
    message = _mapped_message(monkeypatch, tmp_path / "staging", f"{prefix}\x1b[31mbad\x07 range")

    assert "\x1b" not in message
    assert "\x07" not in message
    assert "bad" in message  # the text survives, the escapes do not


def test_a_pull_whose_xet_writer_dies_exits_3_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Through the real client: only the metadata call and the transfer are replaced."""
    monkeypatch.delenv("LLM_PRESERVER_MAX_RATE", raising=False)  # a cap turns Xet off
    repo = FakeHubClient(files=DEFAULT_HUB_FILES, base_model=None)
    monkeypatch.setattr(
        hub.HubClient,
        "repo_info",
        lambda _self, repo_id, revision=None: repo.repo_info(repo_id, revision),
    )
    _fail_download_with(monkeypatch, RuntimeError(_OBSERVED))
    archive = new_archive(tmp_path)

    result = pull(archive, *TYPED)

    out = "\n".join(lines_of(result))
    # An escaped error is what prints a traceback outside the test runner.
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
    assert result.exit_code == 3, out
    assert "Traceback" not in out
    error_line = next(line for line in lines_of(result) if line.startswith("error ["))
    assert error_line.startswith("error [local environment]: ")
    assert _OBSERVED in error_line
    assert str(archive / ".staging") in error_line
