"""The spec 0025 claim names the activity holding it (spec 0031 criterion 9c).

A ``sources`` sync, add, or pin of a repo holds the same claim a pull
does, on the repo's own directory (not under ``.staging/``). Its
messages must name what is running — "another sync of ..." — instead of
saying "pull", and the create-failure hint names the marker's directory
rather than "the archive's .staging directory". ``activity`` is a
keyword defaulting to ``"pull"``, so every existing pull message is
unchanged (the ``test_pull_claim_*`` suite keeps pinning those).

Markers are planted, never mocked (``pull_claim_shapes``).

Expected red (test-first): ``claim_pull`` takes no ``activity`` keyword
yet (TypeError at the call is the missing-planned-parameter red).
"""

import os
import stat
from pathlib import Path

import pytest
from pull_claim_shapes import OTHER_USER_PID, holder, install_kill, pin_host, plant

from llm_preserver.pull_claim import PULL_MARKER_FILENAME, claim_pull
from llm_preserver.pull_marker import PullInProgressError

SOURCE = "https://github.com/ggml-org/llama.cpp"


def test_a_held_claim_names_the_activity_that_wanted_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    leaf = tmp_path / "sources" / "github.com" / "ggml-org" / "llama.cpp.git"
    plant(leaf / PULL_MARKER_FILENAME, holder(tmp_path, pid=OTHER_USER_PID, repo_id=SOURCE))

    with pytest.raises(PullInProgressError) as info, claim_pull(leaf, SOURCE, activity="sync"):
        pass

    message = str(info.value)
    assert f"another sync of {SOURCE}" in message
    assert "another pull" not in message
    assert "no pull of" not in message


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_failed_create_names_the_marker_directory_not_staging(tmp_path: Path) -> None:
    from llm_preserver.hub import PullEnvError

    leaf = tmp_path / "sources" / "github.com" / "ggml-org" / "llama.cpp.git"
    leaf.mkdir(parents=True)
    leaf.chmod(stat.S_IRUSR | stat.S_IXUSR)  # read-only: the exclusive create fails
    try:
        with pytest.raises(PullEnvError) as info, claim_pull(leaf, SOURCE, activity="sync"):
            pass
    finally:
        leaf.chmod(stat.S_IRWXU)

    message = str(info.value)
    assert str(leaf) in message
    assert ".staging" not in message
