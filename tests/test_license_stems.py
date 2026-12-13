"""License-file names: admit's copying rule and pull's unchanged doc rule (spec 0038).

A file's stem is its base name before the first dot, lowercased.
Admit copies a file whose stem is in ``LICENSE_STEMS`` or starts with
one followed by ``-`` or ``_`` (``LICENSE-MODEL``, ``LICENSE_GEMMA``).
Pull's doc selection (``selection.is_doc_file``) still takes only an
exact stem; review round 1 widened admit alone.
"""

import pytest

from llm_preserver.license_stems import is_license_file
from llm_preserver.selection import is_doc_file


@pytest.mark.parametrize(
    "path",
    [
        "LICENSE",
        "LICENSE.md",
        "licence.txt",
        "NOTICE",
        "COPYING",
        "USE_POLICY.md",
        "License.MD",
        "docs/LICENSE.txt",
        "LICENSE.tools.txt",
    ],
)
def test_a_license_stem_before_the_first_dot_is_a_license_file(path):
    assert is_license_file(path)


@pytest.mark.parametrize(
    "path",
    [
        "LICENSE-MODEL",
        "LICENSE_GEMMA",
        "NOTICE-THIRD-PARTY.md",
        "LICENSE-CODE",
        "gguf/license-tools.py",
        "COPYING_LESSER.txt",
    ],
)
def test_a_license_stem_followed_by_a_dash_or_underscore_is_copied_by_admit(path):
    assert is_license_file(path)


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "licenses/MIT.txt",
        "my.LICENSE",
        "licensed.txt",
        "LICENSEMODEL",
        "notices.md",
        "model.safetensors",
    ],
)
def test_a_stem_that_only_contains_a_license_word_is_not_a_license_file(path):
    assert not is_license_file(path)


@pytest.mark.parametrize(
    ("path", "pulled"),
    [
        ("LICENSE", True),
        ("licence.txt", True),
        ("USE_POLICY.md", True),
        ("README.md", True),
        ("LICENSE-MODEL", False),
        ("LICENSE_GEMMA", False),
        ("NOTICE-THIRD-PARTY.md", False),
        ("LICENSE-tools.py", False),
    ],
)
def test_pull_s_doc_rule_still_takes_only_an_exact_stem(path, pulled):
    assert is_doc_file(path) is pulled


def test_a_readme_is_a_doc_file_but_not_a_license_file():
    assert is_doc_file("README.md")
    assert not is_license_file("README.md")
