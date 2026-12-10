"""Pinning contract for the Xet transfer client (spec 0030, criteria 1-4).

``hf-xet`` used to reach the project only through ``huggingface-hub``'s own
requirement, and the documented tool install resolved fresh instead of from
``uv.lock``. These tests pin the direct range, its platform marker, the
locked release, the compatibility workflow's guard on the floating leg, and
the lock-honoring install command in the README.
"""

import re
import shlex

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version
from test_hf_client_compatibility import (
    COMPATIBILITY_WORKFLOW_PATH,
    README_PATH,
    _locked_version,
    _project_requirement,
    _workflow,
    _workflow_steps,
)

# Source: PyPI JSON metadata for huggingface-hub 1.33.0, ``requires_dist``
# entry for hf-xet (https://pypi.org/pypi/huggingface-hub/1.33.0/json).
# Retrieved 2026-12-10; huggingface_hub is Apache-2.0. The marker is
# reproduced here as evaluation truth values, not as a string, so an
# equivalent reordering of the same clauses still passes.
#   platform_machine == "x86_64" or platform_machine == "amd64"
#   or platform_machine == "AMD64" or platform_machine == "arm64"
#   or platform_machine == "aarch64"
MARKER_TRUTH = {
    "x86_64": True,
    "amd64": True,
    "AMD64": True,
    "arm64": True,
    "aarch64": True,
    "ARM64": False,
    "ppc64le": False,
    "s390x": False,
    "riscv64": False,
}

XET_SPECIFIER = SpecifierSet(">=1.8.2,<1.9")


def test_hf_xet_is_a_direct_dependency_bounded_to_the_1_8_line() -> None:
    """The Xet client is declared directly, at or above 1.8.2 and below 1.9."""
    requirement = _project_requirement("hf-xet")

    assert requirement.specifier == XET_SPECIFIER


@pytest.mark.parametrize(("machine", "expected"), sorted(MARKER_TRUTH.items()))
def test_hf_xet_marker_selects_the_platforms_huggingface_hub_selects(
    machine: str, expected: bool
) -> None:
    """Platforms without an hf-xet wheel still install the project."""
    requirement = _project_requirement("hf-xet")

    assert requirement.marker is not None, "hf-xet must carry huggingface-hub's platform marker"
    assert requirement.marker.evaluate({"platform_machine": machine}) is expected


def test_lock_pins_hf_xet_1_8_2() -> None:
    """Ordinary development and CI resolve the newest 1.8 patch release."""
    assert _locked_version("hf-xet") == Version("1.8.2")


def _matrix_entries() -> list[dict[str, str]]:
    job = _workflow(COMPATIBILITY_WORKFLOW_PATH)["jobs"]["compatibility"]
    entries = job["strategy"]["matrix"]["include"]
    assert isinstance(entries, list)
    return entries


def _install_requirement_tokens(entry: dict[str, str]) -> list[str]:
    """Return the requirement arguments of the install step, as run for one leg."""
    steps = _workflow_steps(_workflow(COMPATIBILITY_WORKFLOW_PATH))
    install_runs = [
        step["run"] for step in steps if "install locked project" in step.get("name", "").lower()
    ]
    assert len(install_runs) == 1
    run = re.sub(
        r"\$\{\{\s*matrix\.(\w+)\s*\}\}",
        lambda match: entry[match.group(1)],
        install_runs[0],
    )
    tokens: list[str] = []
    for line in run.splitlines():
        words = shlex.split(line)
        if words[:3] == ["uv", "pip", "install"]:
            tokens.extend(word for word in words[3:] if not word.startswith("-"))
    return tokens


@pytest.mark.parametrize("leg", ["floor", "latest-1.x"])
def test_compatibility_install_keeps_hf_xet_below_1_9(leg: str) -> None:
    """The floating client upgrade cannot carry hf-xet past the pinned line."""
    entry = next(item for item in _matrix_entries() if item["name"] == leg)
    requirements = [Requirement(token) for token in _install_requirement_tokens(entry)]
    xet_requirements = [
        requirement
        for requirement in requirements
        if canonicalize_name(requirement.name) == "hf-xet"
    ]

    assert xet_requirements, f"the {leg} install does not constrain hf-xet"
    for requirement in xet_requirements:
        assert Version("1.8.2") in requirement.specifier
        assert Version("1.9.0") not in requirement.specifier


def test_compatibility_workflow_reports_the_resolved_hf_xet_version() -> None:
    """The step naming the client version also names the Xet client version."""
    steps = _workflow_steps(_workflow(COMPATIBILITY_WORKFLOW_PATH))
    report_runs = [
        step["run"]
        for step in steps
        if "version" in step.get("name", "").lower() and "huggingface_hub" in step.get("run", "")
    ]

    assert len(report_runs) == 1
    assert re.search(r"hf[_-]xet", report_runs[0])


def _install_section_commands() -> list[list[str]]:
    """Shell commands in the README's install-on-PATH section, as argv lists."""
    readme = README_PATH.read_text(encoding="utf-8")
    heading = "### Install the command on your PATH"
    assert heading in readme
    section = readme.split(heading, 1)[1]
    section = re.split(r"\n#{1,3} ", section, maxsplit=1)[0]
    blocks = re.findall(r"```(?:bash|sh|console)?\n(.*?)```", section, flags=re.DOTALL)
    commands: list[list[str]] = []
    for block in blocks:
        for line in block.splitlines():
            words = shlex.split(line, comments=True)
            if words:
                commands.append(words)
    return commands


def _option_value(words: list[str], names: tuple[str, ...]) -> str | None:
    for index, word in enumerate(words):
        if word in names and index + 1 < len(words):
            return words[index + 1]
        for name in names:
            if name.startswith("--") and word.startswith(f"{name}="):
                return word.split("=", 1)[1]
    if ">" in words:
        return words[words.index(">") + 1]
    return None


def test_readme_install_exports_lock_constraints_and_installs_with_them() -> None:
    """The documented tool install resolves the locked hub and Xet clients."""
    commands = _install_section_commands()
    exports = [
        words
        for words in commands
        if words[:2] == ["uv", "export"] and "--frozen" in words and "--no-dev" in words
    ]
    assert exports, "README install section has no `uv export --frozen --no-dev` command"
    constraint_files = {
        value
        for words in exports
        if (value := _option_value(words, ("-o", "--output-file"))) is not None
    }
    assert constraint_files, "the uv export command does not write a constraints file"

    installs = [
        words
        for words in commands
        if words[:3] == ["uv", "tool", "install"] and "--editable" in words and "." in words
    ]
    assert installs, "README install section lost `uv tool install --editable .`"
    used = {
        value
        for words in installs
        if (value := _option_value(words, ("-c", "--constraint", "--constraints"))) is not None
    }
    assert used & constraint_files, (
        f"uv tool install does not pass the exported constraints file {constraint_files}"
    )
