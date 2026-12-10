"""Spec 0029 criterion 9's worked example: a double shaped like the live trigger repo.

``alesha-pro/Hy4-flash-Uncensored-GGUF`` holds four shards over the
50 GB plain-HTTP limit (both shards of ``IQ2_XXS`` and ``Q3_K``,
245.9 GiB together; the smallest is 47.6 GiB, which is 51.1 GB and so
over the limit) and small files under it. A capped ``--whole-repo``
pull defers exactly the four and archives the rest, including
``mmproj-Hy4-flash-bf16.gguf``, which counts as a weight (the ``.gguf``
suffix is ``selection.is_weight_file``'s only test). ``--include
'*Q3_K*'`` leaves only README and LICENSE to fetch, so it is refused at
exit 2 with one line, ``to run this pull without the cap``, replaying
``--include '*Q3_K*'`` with nothing after it.

Only the four shards declare huge sizes; every other file is honest and
tiny, so the downloads run for real. Sizes are exact binary multiples
so ``human_size`` renders them as the spec quotes them.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    LIMIT_TEXT,
    RERUN_CAPPED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    assert_uncapped_rerun,
    deferred_command_lines,
    lines_under,
    planning_warning_lines,
    recovery_argv,
)
from http_limit_sized_hub import ROOMY_DISK, SizedHub, fresh, recorded_paths, resume_line_with_cap
from max_rate_cli_shapes import RATE_TEXT, clear_env, install_recorder, lines_of
from progress_cli_shapes import reset_cli_logging, runner

from llm_preserver.cli import app

HY4 = "alesha-pro/Hy4-flash-Uncensored-GGUF"
GIB = 2**30
IQ2_1 = "Hy4-flash-IQ2_XXS-00001-of-00002.gguf"
IQ2_2 = "Hy4-flash-IQ2_XXS-00002-of-00002.gguf"
Q3_1 = "Hy4-flash-Q3_K-00001-of-00002.gguf"
Q3_2 = "Hy4-flash-Q3_K-00002-of-00002.gguf"
MMPROJ = "mmproj-Hy4-flash-bf16.gguf"
SHARDS = {
    IQ2_1: round(47.6 * GIB),  # 51,110,110,822 bytes: 51.1 GB, over 50,000,000,000
    IQ2_2: round(59.0 * GIB),
    Q3_1: round(80.3 * GIB),
    Q3_2: round(59.0 * GIB),
}
SMALL_FILES = [
    (MMPROJ, b"mmproj weight bytes", True),
    ("config.json", b"{}", False),
    ("tokenizer.json", b'{"model": {}}', False),
    ("tokenizer_config.json", b"{}", False),
    ("README.md", b"# Hy4-flash Uncensored GGUF\n", False),
    ("LICENSE", b"license text\n", False),
]
FILES = [*((path, b"shard placeholder", True) for path in SHARDS), *SMALL_FILES]


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def hy4_pull(tmp_path, monkeypatch, *args):
    archive = fresh(tmp_path, "hy4")
    client = SizedHub(SHARDS, files=FILES, download_error=None, repo_id=HY4)
    install_recorder(monkeypatch, client)
    reset_cli_logging()
    argv = ["pull", HY4, str(archive), "--max-rate", RATE_TEXT, *args]
    return archive, client, runner.invoke(app, argv)


def test_a_whole_repo_capped_pull_defers_exactly_the_four_shards(tmp_path, monkeypatch):
    archive, client, result = hy4_pull(tmp_path, monkeypatch, "--whole-repo", "--yes")

    assert result.exit_code == 0, click.unstyle(result.output)
    assert sorted(client.download_calls) == sorted(path for path, _b, _l in SMALL_FILES)
    model_dir = archive / "models" / "alesha-pro" / "Hy4-flash-Uncensored-GGUF"
    paths = recorded_paths(model_dir)
    assert any(path.endswith(MMPROJ) for path in paths), paths
    assert not any(path.endswith(shard) for path in paths for shard in SHARDS), paths


def test_the_warning_block_names_the_four_shards_in_plan_order(tmp_path, monkeypatch):
    _archive, _client, result = hy4_pull(tmp_path, monkeypatch, "--whole-repo", "--yes")

    block = planning_warning_lines(lines_of(result))
    assert block == [
        f"4 files are over the {LIMIT_TEXT}-byte limit of the plain HTTP path --max-rate needs, "
        "so this pull will not download them (245.9 GiB deferred):",
        f"  {IQ2_1} (47.6 GiB, {SHARDS[IQ2_1]:,} bytes)",
        f"  {IQ2_2} (59.0 GiB, {SHARDS[IQ2_2]:,} bytes)",
        f"  {Q3_1} (80.3 GiB, {SHARDS[Q3_1]:,} bytes)",
        f"  {Q3_2} (59.0 GiB, {SHARDS[Q3_2]:,} bytes)",
    ], click.unstyle(result.output)


def test_the_end_lines_summarize_and_follow_up_with_whole_repo(tmp_path, monkeypatch):
    archive, _client, result = hy4_pull(tmp_path, monkeypatch, "--whole-repo", "--yes")

    lines = lines_of(result)
    assert lines[-3] == (
        "WARNING: deferred 4 files (245.9 GiB) over the plain-HTTP limit; they are not archived yet"
    )
    rerun = resume_line_with_cap(lines[-2], RERUN_CAPPED_LEAD_IN)
    assert "--whole-repo" in rerun
    (deferred,) = deferred_command_lines(lines)
    assert lines[-1] == deferred
    argv = recovery_argv(deferred)
    assert argv is not None
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH, argv=argv, repo_id=HY4, archive=archive, select_all=True
    )


def test_a_q3_k_only_capped_pull_is_refused_with_one_command_for_both_shards(tmp_path, monkeypatch):
    archive, client, result = hy4_pull(tmp_path, monkeypatch, "--include", "*Q3_K*", "--yes")

    lines = lines_of(result)
    assert result.exit_code == 2, click.unstyle(result.output)
    assert "Traceback" not in click.unstyle(result.output)
    assert client.download_calls == []
    assert deferred_command_lines(lines) == []
    found = lines_under(lines, RERUN_UNCAPPED_LEAD_IN)
    assert len(found) == 1, "\n".join(lines)
    argv = recovery_argv(found[0])
    assert argv is not None
    assert_uncapped_rerun(argv, repo_id=HY4, archive=archive, include=["*Q3_K*"])
    assert lines[-1] == found[0]  # nothing after it: no capped resume
