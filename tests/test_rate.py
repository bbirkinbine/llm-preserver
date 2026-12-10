"""Rate parsing for ``pull --max-rate`` (spec 0028 criteria 2 and 3).

``parse_rate`` reads one strict grammar: a positive decimal number made
of ASCII digits with at most one decimal part, followed by exactly one
of ``K``/``M``/``G`` (either case), meaning KiB/MiB/GiB per second.
The arithmetic is exact and floors to whole bytes per second, and a
rate that floors below one byte per second is refused. ``MaxRate.text``
is the canonical form hints print: the number as typed, suffix
uppercased. ``resolve_max_rate`` applies the flag-beats-env rule and
names the source of an invalid value.

Expected red (test-first): ``llm_preserver.rate`` does not exist yet,
so each test fails on its import. Imports are inside test bodies so
that is a per-test failure rather than a collection error for the file.
"""

import dataclasses

import pytest

KIB = 1024
MIB = 1024**2
GIB = 1024**3

ENV_NAME = "LLM_PRESERVER_MAX_RATE"
FLAG_NAME = "--max-rate"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1K", KIB),
        ("1M", MIB),
        ("1G", GIB),
        ("20M", 20 * MIB),
        ("1.5G", 1610612736),
        ("0.5K", 512),
        ("20k", 20 * KIB),
        ("20m", 20 * MIB),
        ("2g", 2 * GIB),
    ],
)
def test_a_number_with_a_binary_suffix_is_bytes_per_second(text: str, expected: int) -> None:
    from llm_preserver.rate import parse_rate

    assert parse_rate(text).bytes_per_second == expected


def test_a_fractional_byte_rate_rounds_down() -> None:
    from llm_preserver.rate import parse_rate

    # 1.9999 KiB/s = 2047.8976 B/s.
    assert parse_rate("1.9999K").bytes_per_second == 2047


def test_arithmetic_is_exact_not_float_for_a_long_fraction() -> None:
    from llm_preserver.rate import parse_rate

    # float("1.99999999999999999999") == 2.0, which would give 2048.
    assert parse_rate("1.99999999999999999999K").bytes_per_second == 2047


def test_arithmetic_is_exact_not_float_for_a_large_integer() -> None:
    from llm_preserver.rate import parse_rate

    # 2**53 + 1 is the first integer a float cannot hold.
    assert parse_rate("9007199254740993K").bytes_per_second == 9007199254740993 * KIB


def test_a_rate_of_exactly_one_byte_per_second_is_accepted() -> None:
    from llm_preserver.rate import parse_rate

    # 0.0009765625 * 1024 == 1 exactly.
    assert parse_rate("0.0009765625K").bytes_per_second == 1


@pytest.mark.parametrize("text", ["0.0001K", "0.0009765624K", "0.00097656249999999999999K"])
def test_a_rate_that_floors_below_one_byte_per_second_is_refused(text: str) -> None:
    # The last value is 1 B/s under float arithmetic and 0 under exact.
    from llm_preserver.rate import RateError, parse_rate

    with pytest.raises(RateError):
        parse_rate(text)


@pytest.mark.parametrize(
    ("text", "canonical"), [("1.5g", "1.5G"), ("20m", "20M"), ("8k", "8K"), ("20M", "20M")]
)
def test_canonical_text_uppercases_the_suffix(text: str, canonical: str) -> None:
    from llm_preserver.rate import parse_rate

    assert parse_rate(text).text == canonical


def test_canonical_text_keeps_the_number_as_typed() -> None:
    from llm_preserver.rate import parse_rate

    assert parse_rate("1.50g").text == "1.50G"


@pytest.mark.parametrize("text", ["  20M", "20M  ", "\t20m\n", " 20M "])
def test_surrounding_whitespace_is_stripped(text: str) -> None:
    from llm_preserver.rate import parse_rate

    rate = parse_rate(text)

    assert (rate.bytes_per_second, rate.text) == (20 * MIB, "20M")


def test_parse_returns_an_equal_max_rate_value() -> None:
    from llm_preserver.rate import MaxRate, parse_rate

    assert parse_rate("20m") == MaxRate(bytes_per_second=20 * MIB, text="20M")


def test_max_rate_is_immutable() -> None:
    from llm_preserver.rate import MaxRate

    rate = MaxRate(bytes_per_second=MIB, text="1M")

    with pytest.raises(dataclasses.FrozenInstanceError):
        rate.bytes_per_second = 2 * MIB  # type: ignore[misc]


def test_rate_error_is_a_value_error() -> None:
    from llm_preserver.rate import RateError

    assert issubclass(RateError, ValueError)


REFUSED = [
    pytest.param("20", id="bare-number"),
    pytest.param("1024", id="bare-number-large"),
    pytest.param("0", id="zero-bare"),
    pytest.param("0M", id="zero"),
    pytest.param("0.0M", id="zero-decimal"),
    pytest.param("-20M", id="negative"),
    pytest.param("+20M", id="explicit-plus"),
    pytest.param("20Mb", id="mb-bits"),
    pytest.param("20MB/s", id="mb-per-s"),
    pytest.param("20mbit", id="mbit"),
    pytest.param("20KiB", id="kib-spelling"),
    pytest.param("20T", id="unknown-suffix"),
    pytest.param("20MM", id="double-suffix"),
    pytest.param("M20", id="suffix-first"),
    pytest.param("M", id="suffix-only"),
    pytest.param("", id="empty"),
    pytest.param("   ", id="whitespace-only"),
    pytest.param("1.2.3M", id="multiple-dots"),
    pytest.param("1e3M", id="exponent"),
    pytest.param("1E3M", id="exponent-upper"),
    pytest.param("1_000M", id="underscore-separator"),
    pytest.param("0x10M", id="hex"),
    pytest.param("20 M", id="inner-space"),
    pytest.param(chr(0x0661) + chr(0x0662) + "M", id="arabic-indic-digits"),
    pytest.param(chr(0xFF12) + chr(0xFF10) + "M", id="fullwidth-digits"),
    pytest.param(chr(0x00B2) + "M", id="superscript-digit"),
    pytest.param("infM", id="inf-suffixed"),
    pytest.param("InfinityG", id="infinity-suffixed"),
    pytest.param("nanM", id="nan-suffixed"),
    pytest.param("inf", id="inf-bare"),
    pytest.param("nan", id="nan-bare"),
]


@pytest.mark.parametrize("text", REFUSED)
def test_malformed_rates_are_refused(text: str) -> None:
    from llm_preserver.rate import RateError, parse_rate

    with pytest.raises(RateError):
        parse_rate(text)


@pytest.mark.parametrize("text", ["20", "0M", "20Mb", "", "1e3M"])
def test_the_refusal_names_the_accepted_forms(text: str) -> None:
    from llm_preserver.rate import RateError, parse_rate

    with pytest.raises(RateError) as caught:
        parse_rate(text)

    message = str(caught.value)
    for suffix in ("K", "M", "G"):
        assert suffix in message
    assert "20M" in message


@pytest.mark.parametrize(
    "text", ["9" * 400 + "G", "1" + "0" * 5000 + "G", "0." + "0" * 5000 + "1G"]
)
def test_an_extreme_number_raises_nothing_but_rate_error(text: str) -> None:
    # Accepting a huge value is fine; any exception other than RateError
    # (int-string limit, Decimal overflow, MemoryError) is a traceback.
    from llm_preserver.rate import RateError, parse_rate

    try:
        rate = parse_rate(text)
    except RateError:
        return
    assert rate.bytes_per_second >= 1


# resolve_max_rate: flag beats env; empty env is unset; errors name the source.


def test_no_flag_and_no_env_is_no_cap() -> None:
    from llm_preserver.rate import resolve_max_rate

    assert resolve_max_rate(None, None) is None


@pytest.mark.parametrize("env_value", ["", "   ", "\t\n"])
def test_an_empty_env_value_counts_as_unset(env_value: str) -> None:
    from llm_preserver.rate import resolve_max_rate

    assert resolve_max_rate(None, env_value) is None


def test_the_flag_alone_supplies_the_cap_and_names_the_flag() -> None:
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate("20m", None) == (MaxRate(20 * MIB, "20M"), FLAG_NAME)


def test_the_env_supplies_the_cap_when_the_flag_is_absent() -> None:
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate(None, "5M") == (MaxRate(5 * MIB, "5M"), ENV_NAME)


def test_the_env_value_is_whitespace_stripped() -> None:
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate(None, " 5m\n") == (MaxRate(5 * MIB, "5M"), ENV_NAME)


def test_the_flag_beats_a_valid_env_value() -> None:
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate("20M", "5M") == (MaxRate(20 * MIB, "20M"), FLAG_NAME)


def test_a_valid_flag_ignores_an_invalid_env_value() -> None:
    from llm_preserver.rate import MaxRate, resolve_max_rate

    assert resolve_max_rate("20M", "garbage") == (MaxRate(20 * MIB, "20M"), FLAG_NAME)


@pytest.mark.parametrize("env_value", [None, "5M", "garbage"])
def test_an_invalid_flag_is_refused_naming_the_flag(env_value: str | None) -> None:
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate("20mbit", env_value)

    assert FLAG_NAME in str(caught.value)
    assert "20M" in str(caught.value)


def test_an_empty_flag_is_refused_not_treated_as_absent() -> None:
    # Only the env var has the empty-means-unset rule; `--max-rate ""`
    # is an explicit, invalid value.
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate("", "5M")

    assert FLAG_NAME in str(caught.value)


def test_an_invalid_env_value_is_refused_naming_the_variable() -> None:
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate(None, "20MB/s")

    assert ENV_NAME in str(caught.value)
    assert "20M" in str(caught.value)


@pytest.mark.parametrize(
    ("flag", "env_value", "named"), [("0", None, FLAG_NAME), (None, "0", ENV_NAME)]
)
def test_zero_is_not_an_off_switch(flag: str | None, env_value: str | None, named: str) -> None:
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError) as caught:
        resolve_max_rate(flag, env_value)

    assert named in str(caught.value)


def test_a_zero_flag_cannot_turn_off_an_env_cap() -> None:
    from llm_preserver.rate import RateError, resolve_max_rate

    with pytest.raises(RateError):
        resolve_max_rate("0M", "5M")
