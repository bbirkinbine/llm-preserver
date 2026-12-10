"""Spec 0030 pass 4: the plain-HTTP retry through ``llm-preserver pull``.

Criteria 10-14 and 16 end to end: a clean retry exits 0 as the pull
would have without the mismatch, with the warning on screen; every
stop is exit 5 (integrity), including a retry the plain-HTTP limit
refuses, which must not surface as spec 0028/0029's exit-2 limit stop
or print their uncapped follow-up command. With ``--progress`` the
summary names the discarded bytes.

Harness: ``progress_cli_shapes`` (hub double installed at the CLI seam,
driven ticker, fixed clock); archives live in ``tmp_path``.
"""

from pathlib import Path
from typing import Any

import pytest
from huggingface_hub import constants as hf_constants
from progress_cli_shapes import (
    PREFIX,
    TYPED,
    HookedHub,
    install_driven_ticker,
    install_fixed_clock,
    install_hub,
    lines_of,
    model_dir,
    new_archive,
    pull,
)
from xet_fallback_shapes import (
    CORRUPT,
    Q4_BYTES,
    Q4_NAME,
    RETRY_CORRUPT,
    pin_client_versions,
    sha,
)


@pytest.fixture(autouse=True)
def _pinned_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    pin_client_versions(monkeypatch)


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str, **hub: Any) -> Any:
    client = HookedHub(served_bytes={Q4_NAME: CORRUPT}, **hub)
    install_hub(monkeypatch, client)
    return pull(new_archive(tmp_path), *TYPED, *args)


def _out(result: Any) -> str:
    return "\n".join(lines_of(result))


# --- a clean retry -----------------------------------------------------------


def test_a_clean_retry_exits_0_with_the_pulled_line_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(tmp_path, monkeypatch)

    assert result.exit_code == 0, _out(result)
    assert lines_of(result)[-1].startswith("pulled ")
    assert (model_dir(tmp_path / "archive") / "gguf" / Q4_NAME).read_bytes() == Q4_BYTES


def test_a_clean_retry_shows_the_warning_and_the_retry_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(tmp_path, monkeypatch)

    out = _out(result)
    assert "retrying once over plain HTTP" in out
    assert f"downloading 1 of 2: {Q4_NAME} (plain HTTP, retry)" in out


# --- stops: always exit 5 ------------------------------------------------------


def test_a_second_mismatch_exits_5_naming_all_three_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(tmp_path, monkeypatch, plain_http_served_bytes={Q4_NAME: RETRY_CORRUPT})

    assert result.exit_code == 5, _out(result)
    out = _out(result)
    assert "error [integrity]" in out
    for digest in (sha(Q4_BYTES), sha(CORRUPT), sha(RETRY_CORRUPT)):
        assert digest in out
    assert "never entered the archive" in out


def test_a_mismatch_over_forced_plain_http_exits_5_without_a_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = HookedHub(served_bytes={Q4_NAME: CORRUPT}, forced_http=True)
    install_hub(monkeypatch, client)
    result = pull(new_archive(tmp_path), *TYPED)

    assert result.exit_code == 5, _out(result)
    assert client.plain_http_calls == []
    assert f"downloading 1 of 2: {Q4_NAME} (plain HTTP)" in _out(result)
    assert "retry the pull" in _out(result)  # the unchanged message


def test_a_mismatch_over_the_plain_http_limit_exits_5_saying_the_fallback_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(Q4_BYTES) - 1)
    result = _run(tmp_path, monkeypatch)

    assert result.exit_code == 5, _out(result)
    out = _out(result)
    assert "error [integrity]" in out
    assert "unavailable" in out
    assert "llm-preserver pull" not in out  # no follow-up command to paste


def test_a_retry_refused_by_the_plain_http_limit_exits_5_not_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(tmp_path, monkeypatch, plain_http_too_large={Q4_NAME})

    assert result.exit_code == 5, _out(result)
    out = _out(result)
    assert "error [integrity]" in out
    assert "error [user input]" not in out
    assert "unavailable" in out


def test_a_retry_refused_by_the_plain_http_limit_prints_no_uncapped_follow_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spec 0028/0029's PullHttpLimitError carrier composes "pull this
    # file uncapped" commands; this pull was never capped.
    result = _run(tmp_path, monkeypatch, plain_http_too_large={Q4_NAME})

    out = _out(result)
    assert "llm-preserver pull" not in out
    assert "--max-rate" not in out


# --- criterion 16 through the CLI ------------------------------------------------


def test_the_progress_summary_names_the_discarded_bytes_and_counts_the_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_driven_ticker(monkeypatch)
    install_fixed_clock(monkeypatch)
    result = _run(tmp_path, monkeypatch, "--progress")

    assert result.exit_code == 0, _out(result)
    (summary,) = [line for line in lines_of(result) if line.startswith(PREFIX + "transferred ")]
    # 15 B discarded + 15 B retried + 22 B README crossed the network;
    # 37 B were archived.
    assert summary.startswith(PREFIX + "transferred 52 B (archived 37 B)")
    assert "discarded 15 B after a sha256 mismatch" in summary
