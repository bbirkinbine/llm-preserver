"""Whether this tool may read a versioned archive file (spec 0034 criterion 7).

The archive marker's ``min_reader_version`` rule (spec 0031), applied to
``sources.json`` and ``pairing.json``: ``min_reader_version`` is the
oldest schema a reader must understand to use the file, and absent it
equals ``schema_version``. A file no newer than the tool is
``current``; a newer file whose ``min_reader_version`` the tool meets is
``readable``; any other newer file is ``newer``. A malformed
``min_reader_version`` (not an int, below 1, or above the file's own
``schema_version``) reads as ``newer``, never as corrupt. A
``schema_version`` that is not an int is ``current``: validation then
reports the file invalid.

API pinned here (planned ``llm_preserver.file_versions``):
``reader_verdict(loaded, tool_version)`` takes the parsed JSON and the
tool's schema version and returns ``"current"``, ``"readable"`` or
``"newer"``.

Expected red (test-first): ``llm_preserver.file_versions`` does not
exist (ModuleNotFoundError naming the planned module).
"""

import pytest

TOOL = 2


@pytest.mark.parametrize(
    ("loaded", "verdict"),
    [
        ({"schema_version": 2}, "current"),
        ({"schema_version": 1}, "current"),
        ({"schema_version": 2, "min_reader_version": 2}, "current"),
        ({"schema_version": 3, "min_reader_version": 2}, "readable"),
        ({"schema_version": 3, "min_reader_version": 1}, "readable"),
        ({"schema_version": 9, "min_reader_version": 2}, "readable"),
        # Absent, min_reader_version equals schema_version.
        ({"schema_version": 3}, "newer"),
        ({"schema_version": 3, "min_reader_version": 3}, "newer"),
        ({"schema_version": 4, "min_reader_version": 3}, "newer"),
    ],
    ids=[
        "same",
        "older",
        "same-with-min",
        "newer-min-met",
        "newer-min-below",
        "much-newer-min-met",
        "newer-no-min",
        "newer-min-newer",
        "newer-min-newer-than-tool",
    ],
)
def test_the_verdict_follows_schema_and_min_reader_version(loaded: object, verdict: str) -> None:
    from llm_preserver.file_versions import reader_verdict

    assert reader_verdict(loaded, TOOL) == verdict


@pytest.mark.parametrize(
    "min_reader",
    ["2", None, 2.0, True, 0, -1, 4],
    ids=["string", "null", "float", "bool", "zero", "negative", "above-schema"],
)
def test_a_malformed_min_reader_version_on_a_newer_file_reads_as_newer(
    min_reader: object,
) -> None:
    from llm_preserver.file_versions import reader_verdict

    assert reader_verdict({"schema_version": 3, "min_reader_version": min_reader}, TOOL) == "newer"


@pytest.mark.parametrize(
    "loaded",
    [
        {"schema_version": "3", "min_reader_version": 1},
        {"schema_version": None},
        {"schema_version": 3.0, "min_reader_version": 1},
        {"sources": []},
        ["not", "an", "object"],
        "not an object",
    ],
    ids=["string", "null", "float", "missing", "list", "string-document"],
)
def test_a_schema_version_that_is_not_an_int_is_current_so_validation_judges_it(
    loaded: object,
) -> None:
    from llm_preserver.file_versions import reader_verdict

    assert reader_verdict(loaded, TOOL) == "current"
