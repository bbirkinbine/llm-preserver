"""The 64 KiB/s floor on the download cap (spec 0028 criterion 2, as amended).

Below 64 KiB/s the pauses between reads grow long enough for a server
to drop the connection mid-file, so a cap under ``64K`` (65536 B/s) is
refused at exit 2 with a message naming the minimum and the source it
came from. The floor lives where the source is resolved
(``resolve_max_rate``), not in the parser: ``parse_rate`` alone still
accepts anything that floors to at least 1 B/s, which the tests below
pin so the floor is not moved into the parser by accident.

Every refusal is paired with an acceptance on the same path (``64K``,
and ``0.0625M``, its MiB spelling), so none passes on a resolver that
refuses everything. CLI archives live in ``tmp_path``; never a real one.
"""

import click
import pytest
from max_rate_cli_shapes import (
    ENV_NAME,
    TYPED,
    clear_env,
    install_recorder,
    max_rate,
    pull,
)
from progress_cli_shapes import HookedHub, new_archive
from test_cli_discover_max_rate import discover, searchable_hub

FLOOR = 64 * 1024
FLOOR_TEXT = "64K"
FLAG_NAME = "--max-rate"
BELOW_FLOOR = ["63.99K", "1K", "10K", "0.0624M", "63.9990234375K"]  # last: exactly 65535 B/s


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


# --- the parser is unchanged ------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [("1K", 1024), ("63.99K", 65525)])
def test_parse_rate_alone_still_accepts_a_rate_below_the_floor(text, expected):
    from llm_preserver.rate import parse_rate

    assert parse_rate(text).bytes_per_second == expected


# --- resolve_max_rate enforces the floor -------------------------------------


@pytest.mark.parametrize(
    ("text", "canonical"), [("64K", "64K"), ("64k", "64K"), ("0.0625M", "0.0625M")]
)
def test_a_cap_of_exactly_64k_is_accepted_from_the_flag(text, canonical):
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate(text, None) == (MaxRate(FLOOR, canonical), FLAG_NAME)


def test_a_cap_of_exactly_64k_is_accepted_from_the_env():
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate(None, FLOOR_TEXT) == (MaxRate(FLOOR, FLOOR_TEXT), ENV_NAME)


@pytest.mark.parametrize("text", BELOW_FLOOR)
def test_a_flag_below_64k_is_refused_naming_the_minimum_and_the_flag(text):
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate(text, None)

    message = str(caught.value)
    assert FLOOR_TEXT in message
    assert FLAG_NAME in message
    assert ENV_NAME not in message


@pytest.mark.parametrize("text", BELOW_FLOOR)
def test_an_env_value_below_64k_is_refused_naming_the_minimum_and_the_variable(text):
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate(None, text)

    message = str(caught.value)
    assert FLOOR_TEXT in message
    assert ENV_NAME in message


def test_a_below_floor_flag_does_not_fall_back_to_a_valid_env_cap():
    """The flag wins even when it is refused: the env is not a silent fallback."""
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError, match=FLOOR_TEXT):
        resolve_max_rate("10K", "5M")


def test_a_valid_flag_ignores_a_below_floor_env_value():
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate("5M", "10K") == (MaxRate(5 * 1024**2, "5M"), FLAG_NAME)


# --- through the CLI: exit 2 before the archive check, both sources ---------


def test_pull_accepts_a_64k_flag_and_builds_the_client_with_it(tmp_path, monkeypatch):
    """Control for the refusals below: the same command at the floor itself."""
    recorder = install_recorder(monkeypatch, HookedHub())

    result = pull(new_archive(tmp_path), "--max-rate", FLOOR_TEXT, *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert recorder.calls == [((), {"max_rate": max_rate(FLOOR, FLOOR_TEXT)})]


@pytest.mark.parametrize("source", ["flag", "env"])
def test_pull_refuses_a_cap_below_64k_at_exit_2_naming_minimum_and_source(
    tmp_path, monkeypatch, source
):
    recorder = install_recorder(monkeypatch, HookedHub())
    args = [f"--max-rate={BELOW_FLOOR[0]}"] if source == "flag" else []
    if source == "env":
        monkeypatch.setenv(ENV_NAME, BELOW_FLOOR[0])

    # No archive exists: exit 2 (not the archive's exit 1) proves the floor
    # is checked with the rest of the rate, before anything else.
    result = pull(tmp_path / "no-archive", *args, *TYPED)

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert FLOOR_TEXT in out
    assert (FLAG_NAME if source == "flag" else ENV_NAME) in out
    assert "Traceback" not in out
    assert recorder.calls == []


@pytest.mark.parametrize("source", ["flag", "env"])
def test_discover_refuses_a_cap_below_64k_at_exit_2_naming_minimum_and_source(
    tmp_path, monkeypatch, source
):
    recorder = install_recorder(monkeypatch, searchable_hub())
    args = [f"--max-rate={BELOW_FLOOR[0]}"] if source == "flag" else []
    if source == "env":
        monkeypatch.setenv(ENV_NAME, BELOW_FLOOR[0])

    result = discover(tmp_path / "no-archive", *args)

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert FLOOR_TEXT in out
    assert (FLAG_NAME if source == "flag" else ENV_NAME) in out
    assert "Traceback" not in out
    assert recorder.calls == []
