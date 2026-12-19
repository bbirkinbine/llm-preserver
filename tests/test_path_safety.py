"""``escapes_model_dir`` lives below both ``coverage`` and ``remove`` (spec 0042).

``remove``'s partly-paired guard uses ``coverage``, and ``coverage`` once
took ``escapes_model_dir`` from ``remove``: an import cycle that shows
only in a process that has loaded neither, so each case is a fresh
interpreter. What the function refuses is pinned where it is used
(``test_remove_patterns.py``, ``test_coverage_index.py``).

Expected red (test-first): ``ModuleNotFoundError`` on
``llm_preserver.path_safety``, in the child's stderr.
"""

import subprocess
import sys

import pytest


@pytest.mark.parametrize("first", ["llm_preserver.coverage", "llm_preserver.remove"])
def test_either_package_imports_first_and_remove_still_exports_the_check(first: str) -> None:
    code = (
        f"import {first}\n"
        "import llm_preserver.coverage, llm_preserver.remove\n"
        "from llm_preserver.path_safety import escapes_model_dir\n"
        "from llm_preserver.remove.models import escapes_model_dir as exported\n"
        "assert exported is escapes_model_dir\n"
    )
    # S603: argv is sys.executable plus a hard-coded literal, nothing untrusted.
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )

    assert done.returncode == 0, done.stderr
