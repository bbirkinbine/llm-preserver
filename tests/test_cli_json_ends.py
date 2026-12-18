"""How a ``--json`` read ends when it cannot finish normally (spec 0041 criterion 12).

Ctrl-C, a signal, and a disk error each end in exactly one envelope, and
what ``verify`` had checked by then stays in it, inside the section it was
working on as well. Also the version's own lineage findings, which belong to
no input.
"""

import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from json_read_shapes import ENVELOPE_KEYS, invoke, read_json
from pairing_shapes import COMPANION_ID, MODEL_ID, Shelf, pair, request
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    produced_shelf,
    unlock,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf with two versions of one produced id."""
    shelf = produced_shelf(tmp_path)
    admit_version(shelf, tmp_path)
    admit_version(shelf, tmp_path, content=b"a second admission")
    return shelf


def _stop_at(monkeypatch: pytest.MonkeyPatch, marker: str, stop: Callable[[], None]) -> None:
    """Call ``stop`` when ``verify`` starts to hash a path holding ``marker``."""
    from llm_preserver import hashing

    real = hashing.sha256_of

    def stopping(path: Path, progress: Callable[[int], None] | None = None) -> str:
        if marker in Path(path).as_posix():
            stop()
        return real(path, progress)

    monkeypatch.setattr(hashing, "sha256_of", stopping)


def _ctrl_c() -> None:
    raise KeyboardInterrupt


def test_an_interrupt_keeps_the_versions_already_checked(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(monkeypatch, f"{PRODUCED_ID}/v2/", _ctrl_c)

    envelope = read_json("verify", str(arch.root), code=130)

    assert "produced-version checks incomplete" in envelope["message"]
    section = envelope["data"]["produced"]
    assert [version["version"] for version in section["versions"]] == [1]
    assert (section["error"], section["strays"], section["os_metadata"]) == (None, None, None)
    assert envelope["data"]["engine_sources"] is None


def test_an_interrupt_keeps_the_pairings_already_checked(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.verify import pairings as checks

    pair(arch.root, request(arch))
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"]))
    real = checks._check
    seen: list[str] = []

    def stopping(root: Path, entry: object, declared: object, book: object) -> object:
        if seen:
            raise KeyboardInterrupt
        seen.append("one")
        return real(root, entry, declared, book)  # type: ignore[arg-type]

    monkeypatch.setattr(checks, "_check", stopping)

    result = invoke("verify", str(arch.root), "--json")

    assert result.exit_code == 130
    data = json.loads(result.stdout)["data"]
    assert data["finished"] is False
    assert len(data["pairings"]["pairings"]) == 1
    assert [model["model_id"] for model in data["models"]] == [MODEL_ID, COMPANION_ID]


def test_a_kill_during_the_audit_is_one_envelope_with_its_own_exit_code(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(monkeypatch, f"models/{COMPANION_ID}/", lambda: os.kill(os.getpid(), signal.SIGTERM))

    result = invoke("verify", str(arch.root), "--json")

    assert result.exit_code == 143
    envelope = json.loads(result.stdout)
    assert list(envelope) == ENVELOPE_KEYS
    assert (envelope["exit_code"], envelope["fault_domain"]) == (143, "terminated")
    assert "SIGTERM" in envelope["message"]
    assert [model["model_id"] for model in envelope["data"]["models"]] == [MODEL_ID]


@pytest.mark.parametrize("argv", [("status",), ("show", MODEL_ID)], ids=["status", "show"])
def test_a_disk_error_is_one_envelope(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    def failing(parent: Path) -> list[Path]:
        raise OSError(5, "Input/output error", str(parent))

    monkeypatch.setattr("llm_preserver.archive.real_subdirs", failing)

    result = invoke(*argv, str(arch.root), "--json")

    assert result.exit_code == 1
    envelope = json.loads(result.stdout)
    assert envelope["data"] == {}
    assert "Input/output error" in envelope["message"]
    assert invoke(*argv, str(arch.root)).exit_code == 1


def test_a_version_whose_own_recipe_changed_says_so_beside_its_inputs(arch: Shelf) -> None:
    recipe = version_path(arch.root) / "recipe" / "recipe.json"
    unlock(recipe)
    recipe.write_text(recipe.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    data = read_json("show", PRODUCED_ID, str(arch.root))["data"]

    lineage = data["versions"][0]["lineage"]
    assert lineage["verdict"] == "broken"
    assert lineage["inputs"] == []
    (problem,) = lineage["problems"]
    assert "recipe" in problem
    assert lineage["unchecked"] == []


def test_a_disk_error_keeps_what_verify_had_checked(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(root: Path, **options: object) -> object:
        raise PermissionError(13, "Permission denied", str(root))

    monkeypatch.setattr("llm_preserver.cli.verify_cmd.sources.verify_sources", failing)

    result = invoke("verify", str(arch.root), "--json")

    assert result.exit_code == 1
    envelope = json.loads(result.stdout)
    assert "Permission denied" in envelope["message"]
    data = envelope["data"]
    assert data["finished"] is False
    assert [model["model_id"] for model in data["models"]] == [MODEL_ID, COMPANION_ID]
    assert len(data["produced"]["versions"]) == 2
    assert invoke("verify", str(arch.root)).exit_code == 1


def test_an_unknown_repo_lists_the_hub_ids_when_the_produced_ones_cannot_be_read(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(root: Path) -> list[object]:
        raise PermissionError(13, "Permission denied", str(root))

    monkeypatch.setattr("llm_preserver.cli.model_errors.produced_ids", failing)

    envelope = read_json("verify", str(arch.root), "--repo", "typo/x", code=2)

    assert envelope["data"] == {"known_ids": [MODEL_ID, COMPANION_ID]}


@pytest.mark.parametrize("target", [MODEL_ID, PRODUCED_ID], ids=["model", "produced"])
def test_shown_pairing_paths_are_absolute_for_a_relative_archive(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    pair(arch.root, request(arch))
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"]))
    monkeypatch.chdir(arch.root.parent)

    data = read_json("show", target, arch.root.name)["data"]

    holder = data if target == MODEL_ID else data["versions"][0]
    assert holder["pairings"]
    assert all(Path(entry["path"]).is_absolute() for entry in holder["pairings"])


def test_a_produced_id_with_no_versions_still_has_a_message(arch: Shelf) -> None:
    (arch.root / "models" / "@acme" / "empty").mkdir()

    envelope = read_json("verify", str(arch.root), "--repo", "@acme/empty")

    assert envelope["message"] == "no produced versions"
    assert envelope["data"]["produced"]["versions"] == []


def test_a_closed_stderr_does_not_stop_the_audit(arch: Shelf) -> None:
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(  # noqa: S603  (fixed argv, our own interpreter)
            [
                sys.executable,
                "-c",
                "from llm_preserver.cli import app; app()",
                "verify",
                str(arch.root),
                "--json",
            ],
            stdout=subprocess.PIPE,
            stderr=writer,
            check=False,
        )
    finally:
        os.close(writer)

    envelope = json.loads(result.stdout)
    assert (envelope["exit_code"], envelope["data"]["finished"]) == (0, True)
    assert result.returncode == 0
