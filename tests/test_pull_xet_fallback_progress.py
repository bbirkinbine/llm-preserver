"""Spec 0030 pass 4: the ``--progress`` meter across a mismatch and retry.

Criterion 16 with checkpoint answer 3. The meter restarts a retried file
rather than double-counting it: done and archived bytes count the file
once, its first attempt's bytes are excluded from progress and bytes
left, yet still counted as network bytes (the rate and the estimate's
average cover the clock time the failed attempt took). The summary line
says how much was discarded.

Pinned at the meter's public surface (``snapshot()``, ``render_summary``)
through a real ``RecordingProgress``; the name of the restart hook the
transfer loop calls is the implementer's, so it is not pinned here.
"""

from pathlib import Path
from typing import Any

from fake_hub import FakeHubClient
from staging_shapes import new_archive
from xet_fallback_shapes import (
    CORRUPT,
    HUB_FILES,
    Q4_BYTES,
    Q4_NAME,
    README_BYTES,
    RecordingProgress,
    do_pull,
)

from llm_preserver.pull_preflight import human_size
from llm_preserver.pull_progress import ProgressSnapshot, render_summary

SELECTED = len(Q4_BYTES) + len(README_BYTES)  # 37 B: Q4 + the README riding along
DISCARDED_CLAUSE = f"discarded {human_size(len(CORRUPT))} after a sha256 mismatch"


class _SnapshotAtRetry(FakeHubClient):
    """Captures the meter's state at the moment the retry starts."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.at_retry: list[ProgressSnapshot] = []

    def download_plain_http(self, repo_id, filename, revision, dest_dir, progress=None):
        if progress is not None:
            self.at_retry.append(progress.snapshot())
        return super().download_plain_http(repo_id, filename, revision, dest_dir, progress)


def _retried_pull(tmp_path: Path) -> tuple[RecordingProgress, Any]:
    meter = RecordingProgress()
    client = _SnapshotAtRetry(files=HUB_FILES, served_bytes={Q4_NAME: CORRUPT})
    do_pull(new_archive(tmp_path), client, progress=meter)
    return meter, client


def test_the_retry_receives_the_meter_as_its_transfer_sink(tmp_path: Path) -> None:
    meter, client = _retried_pull(tmp_path)

    (call,) = client.plain_http_kwargs
    assert call["progress"] is meter


def test_the_discarded_attempt_is_out_of_done_bytes_when_the_retry_starts(
    tmp_path: Path,
) -> None:
    _, client = _retried_pull(tmp_path)

    (snap,) = client.at_retry
    assert snap.done_bytes == 0  # Q4 is the first file; its corrupt bytes do not count
    assert snap.network_bytes == len(CORRUPT)  # but they did cross the network


def test_a_retried_file_counts_once_in_done_and_archived_bytes(tmp_path: Path) -> None:
    meter, _ = _retried_pull(tmp_path)

    snap = meter.snapshot()
    assert snap.archived_bytes == SELECTED
    assert snap.done_bytes == SELECTED


def test_the_discarded_attempt_still_counts_as_network_bytes(tmp_path: Path) -> None:
    # Checkpoint answer 3: the rate and the estimate's average include it.
    meter, _ = _retried_pull(tmp_path)

    assert meter.snapshot().network_bytes == SELECTED + len(CORRUPT)


def test_a_retried_file_is_finished_once_after_it_verifies(tmp_path: Path) -> None:
    meter, _ = _retried_pull(tmp_path)

    finishes = [event for event in meter.events if event[0] == "finish_file"]
    assert finishes == [("finish_file", len(Q4_BYTES)), ("finish_file", len(README_BYTES))]


def test_the_summary_says_how_much_was_discarded(tmp_path: Path) -> None:
    meter, _ = _retried_pull(tmp_path)

    assert DISCARDED_CLAUSE in render_summary(meter.snapshot())


def test_a_clean_pull_summary_carries_no_discarded_clause(tmp_path: Path) -> None:
    meter = RecordingProgress()
    do_pull(new_archive(tmp_path), FakeHubClient(files=HUB_FILES), progress=meter)

    assert "discarded" not in render_summary(meter.snapshot())
