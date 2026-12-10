"""Spec 0028 through the CLI: composed commands, Ctrl-C, and the over-limit stop.

Criterion 9: the resume hint after a Ctrl-C, the ``--plan`` follow-up,
and the spec 0020 / 0027 recovery lines carry ``--max-rate <canonical>``
when a cap is in effect (an env-supplied cap is written as the explicit
flag) and nothing new when uncapped. Criterion 8's Ctrl-C half: an
interrupt inside a throttle sleep, driven through the REAL ``HubClient``
offline, exits 130 with that hint as the final line. Criterion 11 at
the CLI: a ``PullUserError`` on the second of three files exits 2 with
the message, no traceback, and the first file still staged.

Uncapped-vs-capped pairs are differentials, never bare absence checks.
"""

import hashlib

import click
import pytest
from fake_hub import DEFAULT_HUB_FILES
from hf_offline_shapes import COMMIT, FILENAME, FakeResolveEndpoint, install_offline_hub
from hf_offline_shapes import REPO_ID as PROBE_REPO
from max_rate_cli_shapes import (
    DOC_REFRESH,
    ENV_NAME,
    RATE_TEXT,
    RESUME,
    TYPED,
    clear_env,
    command_of,
    install_recorder,
    normalized,
    pull,
    rate_pair_at,
    sole_hint,
    without_rate_pair,
)
from progress_cli_shapes import (
    Q4_BYTES,
    Q4_NAME,
    README_NAME,
    HookedHub,
    new_archive,
    reset_cli_logging,
    runner,
)
from staging_shapes import staging_leaf

import llm_preserver.hub as hub
from llm_preserver.cli import app
from llm_preserver.hub import PullUserError, RepoFile, RepoInfo

PROBE_RATE = 100 * 1024
PROBE_BODY = b"\x5a" * (3 * PROBE_RATE + 100)


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


def rate_value(argv):
    at = rate_pair_at(argv)
    assert at is not None, argv
    return argv[at + 1]


def final_line(result):
    return click.unstyle(result.output).rstrip().splitlines()[-1]


def interrupting_hub():
    return HookedHub(download_error=KeyboardInterrupt(), fail_after_downloads=0)


# --- Ctrl-C: the resume hint carries the cap --------------------------------


def test_ctrl_c_on_a_capped_pull_ends_with_a_resume_hint_carrying_the_flag(tmp_path, monkeypatch):
    install_recorder(monkeypatch, interrupting_hub())

    result = pull(new_archive(tmp_path), "--max-rate", RATE_TEXT, *TYPED)

    assert result.exit_code == 130, click.unstyle(result.output)
    last = final_line(result)
    assert last.startswith(f"{RESUME}: ")
    assert rate_value(command_of(last)) == RATE_TEXT


def test_an_env_supplied_lowercase_cap_is_written_as_an_explicit_uppercase_flag(
    tmp_path, monkeypatch
):
    install_recorder(monkeypatch, interrupting_hub())
    monkeypatch.setenv(ENV_NAME, "20m")

    result = pull(new_archive(tmp_path), *TYPED)

    assert result.exit_code == 130, click.unstyle(result.output)
    last = final_line(result)
    assert last.startswith(f"{RESUME}: ")
    argv = command_of(last)
    assert rate_value(argv) == RATE_TEXT
    assert ENV_NAME not in last


def test_capped_and_uncapped_resume_hints_differ_only_by_the_rate_pair(tmp_path, monkeypatch):
    install_recorder(monkeypatch, interrupting_hub())
    plain, capped = new_archive(tmp_path / "plain"), new_archive(tmp_path / "capped")

    without = pull(plain, *TYPED)
    with_cap = pull(capped, "--max-rate", RATE_TEXT, *TYPED)

    assert without.exit_code == with_cap.exit_code == 130
    plain_argv = normalized(command_of(final_line(without)), plain)
    capped_argv = normalized(command_of(final_line(with_cap)), capped)
    assert "--max-rate" not in plain_argv
    assert without_rate_pair(capped_argv) == plain_argv


# --- Ctrl-C inside a throttle sleep, through the real client ----------------


class OfflineProbeClient(hub.HubClient):
    """The real client with metadata canned; its download runs offline for real."""

    def repo_info(self, repo_id, revision=None):
        return RepoInfo(
            commit=COMMIT,
            files=[
                RepoFile(
                    path=FILENAME,
                    size=len(PROBE_BODY),
                    sha256=hashlib.sha256(PROBE_BODY).hexdigest(),
                )
            ],
            base_model=None,
            pipeline_tag="text-generation",
            license="apache-2.0",
        )


def test_ctrl_c_during_a_throttle_sleep_exits_130_with_the_capped_resume_hint(
    tmp_path, monkeypatch
):
    import llm_preserver.cli as cli_module

    slept: list[float] = []

    def interrupted_sleep(seconds: float) -> None:
        slept.append(seconds)
        raise KeyboardInterrupt

    def build(*args, **kwargs):
        return OfflineProbeClient(*args, clock=lambda: 0.0, sleep=interrupted_sleep, **kwargs)

    monkeypatch.setattr(cli_module, "HubClient", build)

    def probe_pull(archive, *extra):
        reset_cli_logging()
        argv = ["pull", PROBE_REPO, str(archive), "--include", "*probe*", "--yes", *extra]
        return runner.invoke(app, argv)

    with install_offline_hub(tmp_path, monkeypatch, FakeResolveEndpoint(PROBE_BODY)):
        # Control: the same harness, uncapped, runs the real download to
        # completion and never sleeps, so a 130 below is the throttle's.
        control = probe_pull(new_archive(tmp_path / "control"))
        assert control.exit_code == 0, click.unstyle(control.output)
        assert slept == []

        result = probe_pull(new_archive(tmp_path / "capped"), "--max-rate", "100K")

    assert result.exit_code == 130, click.unstyle(result.output)
    assert slept  # the interrupt came from the throttle's sleep
    last = final_line(result)
    assert last.startswith(f"{RESUME}: ")
    assert rate_value(command_of(last)) == "100K"
    assert "Traceback" not in click.unstyle(result.output)


# --- the --plan follow-up ----------------------------------------------------


def test_a_capped_interactive_plan_follow_up_carries_the_flag(tmp_path, monkeypatch):
    client = HookedHub()
    install_recorder(monkeypatch, client)

    plain = pull(new_archive(tmp_path / "plain"), "--plan", stdin="*Q4_K_M*\n")
    capped = pull(
        new_archive(tmp_path / "capped"), "--plan", "--max-rate", "20m", stdin="*Q4_K_M*\n"
    )

    assert plain.exit_code == capped.exit_code == 0, click.unstyle(capped.output)
    plain_hint = sole_hint(plain)
    capped_hint = sole_hint(capped)
    capped_argv = command_of(capped_hint)
    assert rate_value(capped_argv) == RATE_TEXT
    assert "--plan" not in capped_argv
    assert normalized(without_rate_pair(capped_argv), tmp_path / "capped" / "archive") == (
        normalized(command_of(plain_hint), tmp_path / "plain" / "archive")
    )
    assert client.download_calls == []


# --- the spec 0020 / 0027 recovery lines -------------------------------------


def doc_changed_archive(tmp_path, monkeypatch):
    archive = new_archive(tmp_path)
    v1 = [(Q4_NAME, Q4_BYTES, True), (README_NAME, b"# card\n", False)]
    install_recorder(monkeypatch, HookedHub(files=v1))
    assert pull(archive, *TYPED).exit_code == 0
    v2 = [(Q4_NAME, Q4_BYTES, True), (README_NAME, b"# card, revised upstream\n", False)]
    install_recorder(monkeypatch, HookedHub(files=v2))
    return archive


def test_a_doc_refresh_stop_on_a_capped_pull_prints_a_command_with_the_flag(tmp_path, monkeypatch):
    plain_archive = doc_changed_archive(tmp_path / "plain", monkeypatch)
    plain = pull(plain_archive, *TYPED)
    capped_archive = doc_changed_archive(tmp_path / "capped", monkeypatch)
    capped = pull(capped_archive, "--max-rate", RATE_TEXT, *TYPED)

    assert plain.exit_code == capped.exit_code == 5, click.unstyle(capped.output)
    plain_line = sole_hint(plain, DOC_REFRESH)
    capped_line = sole_hint(capped, DOC_REFRESH)
    capped_argv = normalized(command_of(capped_line), capped_archive)
    assert rate_value(capped_argv) == RATE_TEXT
    assert without_rate_pair(capped_argv) == normalized(command_of(plain_line), plain_archive)


def test_a_replace_stop_on_a_capped_pull_prints_a_command_with_the_flag(
    tmp_path, monkeypatch, fake_hub_factory
):
    from replace_shapes import COMMIT_B, TEMPLATE, TEMPLATE_V2, archived, hub_files, pin_today
    from replace_shapes import REPO_ID as REPLACE_REPO

    from llm_preserver.cli.resume_hint import REPLACE_LEAD_IN

    pin_today(monkeypatch)
    archive = archived(tmp_path, fake_hub_factory)
    install_recorder(
        monkeypatch, fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)
    )

    def invoke(*extra):
        reset_cli_logging()
        return runner.invoke(app, ["pull", REPLACE_REPO, str(archive), "--include", "*", *extra])

    plain = invoke("--yes")
    capped = invoke("--yes", "--max-rate", RATE_TEXT)

    assert plain.exit_code == capped.exit_code == 5, click.unstyle(capped.output)
    plain_line = sole_hint(plain, REPLACE_LEAD_IN)
    capped_line = sole_hint(capped, REPLACE_LEAD_IN)
    capped_argv = command_of(capped_line)
    assert rate_value(capped_argv) == RATE_TEXT
    assert without_rate_pair(capped_argv) == command_of(plain_line)


# --- criterion 11 at the CLI: an over-limit file stops the pull cleanly ------


def test_an_over_limit_second_file_exits_2_and_leaves_the_first_staged(tmp_path, monkeypatch):
    message = "tiny-chat-Q8_0.gguf is larger than plain HTTP allows; --max-rate cannot apply"
    # A Q6 left unselected keeps the every-weight confirmation out of the way.
    files = [*DEFAULT_HUB_FILES, ("tiny-chat-Q6_K.gguf", b"q6 weight bytes", True)]
    client = HookedHub(files=files, download_error=PullUserError(message), fail_after_downloads=1)
    install_recorder(monkeypatch, client)
    archive = new_archive(tmp_path)

    result = pull(
        archive, "--include", "*Q4_K_M*", "--include", "*Q8_0*", "--yes", "--max-rate", RATE_TEXT
    )

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert message in out
    assert "Traceback" not in out
    assert len(client.download_calls) == 2  # stopped at the second; the third never ran
    first = client.download_calls[0]
    staged = [p for p in staging_leaf(archive).rglob(first) if p.is_file()]
    assert staged, f"{first} should stay staged for a resume"
