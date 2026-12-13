"""Archive shapes for the produced-artifact tests (spec 0036).

Built on the pairings ``shelf`` (``pairing_shapes``): an archive holding
``acme/tiny-chat`` and ``other/tiny-chat-GGUF`` with real payload, and
two declared, fetched ``file://`` sources; ``ggml-org/llama.cpp`` is the
tool every recipe here names. A produced output is a file the owner's
quantizer wrote outside the archive (``make_output``).

Planned API these helpers call (spec 0036 pass 1, imported lazily per
the ``*_shapes.py`` convention):

* ``llm_preserver.produced.request.AdmitRequest(produced_id, outputs,
  inputs, tool, command=None, command_file=None, note=None)``: the
  flags as declared, raw text, as ``PairRequest`` holds them
  (``outputs``: ``LOCAL:ARCHIVED`` texts; ``inputs``: ``OWNER/REPO/PATH``
  texts; ``tool``: ``URL@SHA``). Pass 2 adds ``configs`` and ``aux``
  (lists of ``Path``, one per ``--config`` / ``--aux``, default empty)
  and ``reproducible`` (the ``--reproducible`` text, default
  ``"unknown"``); pass 3 lets an input be ``@NAMESPACE/NAME/v<N>/PATH``.
* ``llm_preserver.produced.admit.admit(root, request, *, plan=False,
  policy=None, on_event=None) -> AdmitResult``, mirroring
  ``pairings.add.add_pairing``. ``AdmitResult`` has ``id``, ``version``
  (the integer ``N``), ``path`` (the version directory, absolute),
  ``recipe_sha256``, ``plan``, ``exit_code`` and ``to_dict()`` (the
  envelope ``data``, holding at least ``id``, ``version``, ``path``,
  ``recipe_sha256``, ``plan``).
* A refusal raises a ``SourceError`` (as ``PairingRefusedError`` is)
  carrying ``problems`` (each ``Problem(code, input, detail)``),
  ``exit_code`` (5 when any problem is 5, else 2) and ``next_steps``.
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from migrate_shapes import Q4_REL, record_dict
from pairing_shapes import MODEL_ID, Shelf, shelf
from sources_shapes import file_policy, new_archive

PRODUCED_ID = "@acme/tiny-chat-q4"
NAMESPACE_DIR = "@acme"
NAME_DIR = "tiny-chat-q4"
OUTPUT_REL = "gguf/tiny-chat-mine-Q4_K_M.gguf"
OUTPUT = b"my own q4 weight bytes"
INPUT_ARG = f"{MODEL_ID}/{Q4_REL}"
"""The hub input every default request names (``OWNER/REPO/PATH``)."""
COMMAND = './llama-quantize --imatrix imatrix.dat "$IN" "$OUT"  Q4_K_M'
"""Quotes, ``$VAR`` and a double space: stored verbatim, never parsed."""
LICENSE = "apache-2.0"
"""What ``migrate_shapes.record_dict`` records for every hub model."""


def produced_shelf(tmp_path: Path) -> Shelf:
    """The archive every produced-artifact test starts from (module docstring)."""
    return shelf(tmp_path)


def make_output(
    tmp_path: Path, name: str = "out.gguf", content: bytes = OUTPUT, subdir: str = "work"
) -> Path:
    """A file the owner's tool wrote outside the archive."""
    local = tmp_path / subdir / name
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(content)
    return local


def tool_arg(arch: Shelf) -> str:
    """``--tool URL@SHA`` for the shelf's engine."""
    return f"{arch.engine.url}@{arch.engine_sha}"


def admit_request(arch: Shelf, local: Path, **overrides: object) -> object:
    """A valid ``AdmitRequest`` for ``PRODUCED_ID`` with one output, with overrides."""
    from llm_preserver.produced.request import AdmitRequest

    fields: dict[str, object] = {
        "produced_id": PRODUCED_ID,
        "outputs": [f"{local}:{OUTPUT_REL}"],
        "inputs": [INPUT_ARG],
        "tool": tool_arg(arch),
        "command": COMMAND,
        "command_file": None,
        "note": None,
    }
    fields.update(overrides)
    return AdmitRequest(**fields)  # type: ignore[arg-type]


def admit(root: Path, req: object, *, plan: bool = False) -> object:
    """``admit`` under the test ``file://`` policy."""
    from llm_preserver.produced.admit import admit as run_admit

    return run_admit(root, req, plan=plan, policy=file_policy(), on_event=None)  # type: ignore[arg-type]


def refused(root: Path, req: object, *, plan: bool = False) -> object:
    """The collected refusal a refused ``admit`` raises (a ``SourceError``)."""
    from llm_preserver.sources.errors import SourceError

    with pytest.raises(SourceError) as info:
        admit(root, req, plan=plan)
    assert getattr(info.value, "problems", None), f"not a collected refusal: {info.value!r}"
    return info.value


def problems_naming(error: object, text: str) -> list[object]:
    """The refusal's problems whose ``input`` contains ``text``."""
    return [p for p in error.problems if text in p.input]  # type: ignore[attr-defined]


def produced_home(root: Path, produced_id: str = PRODUCED_ID) -> Path:
    """``models/@NAMESPACE/NAME`` for ``produced_id``."""
    namespace, _, name = produced_id.partition("/")
    return root / "models" / namespace / name


def version_path(root: Path, version: int = 1, produced_id: str = PRODUCED_ID) -> Path:
    """``models/@NAMESPACE/NAME/v<version>``."""
    return produced_home(root, produced_id) / f"v{version}"


def staged_dirs(root: Path, produced_id: str = PRODUCED_ID) -> list[str]:
    """Names of the directories under the id's staging leaf; none once a run ends."""
    leaf = root / ".staging" / produced_home(Path(), produced_id).relative_to("models")
    return sorted(p.name for p in leaf.iterdir() if p.is_dir()) if leaf.is_dir() else []


def read_json(path: Path) -> dict:
    """A JSON file as a dict."""
    loaded: dict = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def read_recipe(version_dir: Path) -> dict:
    """A version's ``recipe/recipe.json`` as a dict."""
    return read_json(version_dir / "recipe" / "recipe.json")


def read_record(version_dir: Path) -> dict:
    """A version's ``model-record.json`` as a dict."""
    return read_json(version_dir / "model-record.json")


def admit_version(
    arch: Shelf, tmp_path: Path, content: bytes = OUTPUT, **overrides: object
) -> object:
    """Admit one more version whose single output holds ``content``."""
    subdir = f"work-{len(list(tmp_path.glob('work-*')))}"
    local = make_output(tmp_path, content=content, subdir=subdir)
    return admit(arch.root, admit_request(arch, local, **overrides))


def unlock(path: Path) -> None:
    """Make a locked (``a-w``) archived file writable by its owner, to tamper with it."""
    path.chmod(path.stat().st_mode | 0o200)


def version_snapshot(version_dir: Path) -> dict[str, tuple[bytes | None, int, int]]:
    """Every path under a version: (bytes or None for a directory, mode, mtime_ns)."""
    snapshot: dict[str, tuple[bytes | None, int, int]] = {}
    for path in sorted(version_dir.rglob("*")):
        info = path.lstat()
        content = None if path.is_dir() else path.read_bytes()
        snapshot[path.relative_to(version_dir).as_posix()] = (
            content,
            info.st_mode,
            info.st_mtime_ns,
        )
    return snapshot


def _write_json(path: Path, content: dict) -> bytes:
    data = (json.dumps(content, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode()
    unlock(path)
    path.write_bytes(data)
    return data


def _refresh_manifest(version_dir: Path) -> None:
    """Rewrite ``manifest-sha256.txt`` as the newer tool that wrote the version would."""
    manifest = version_dir / "manifest-sha256.txt"
    lines = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        _, _, rel = line.partition("  ")
        lines.append(f"{hashlib.sha256((version_dir / rel).read_bytes()).hexdigest()}  {rel}")
    unlock(manifest)
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def plant_newer_recipe(version_dir: Path) -> None:
    """Make a version look admitted by a newer tool: a recipe needing a newer reader.

    The recipe gets ``schema_version`` / ``min_reader_version`` one past
    this tool's ``RECIPE_SCHEMA_VERSION`` and an unknown field; the
    record's version block and the manifest are updated to match, so
    nothing but the recipe's newness differs.
    """
    from llm_preserver.produced.recipe import RECIPE_SCHEMA_VERSION

    newer = RECIPE_SCHEMA_VERSION + 1
    recipe = read_recipe(version_dir)
    recipe.update(schema_version=newer, min_reader_version=newer, future_field={"from": "later"})
    data = _write_json(version_dir / "recipe" / "recipe.json", recipe)
    record = read_record(version_dir)
    record["produced"].update(
        recipe_sha256=hashlib.sha256(data).hexdigest(), recipe_schema_version=newer
    )
    _write_json(version_dir / "model-record.json", record)
    _refresh_manifest(version_dir)


def rewrite_recipe(version_dir: Path, **fields: object) -> str:
    """Rewrite a version's recipe with ``fields`` changed, consistently; return its new SHA-256.

    The record's ``recipe_sha256`` and the manifest are updated to
    match, so the version itself verifies clean: only a pin taken
    before the rewrite (a pairing's ``version`` pin) can see it.
    """
    recipe = read_recipe(version_dir)
    recipe.update(fields)
    data = _write_json(version_dir / "recipe" / "recipe.json", recipe)
    record = read_record(version_dir)
    record["produced"]["recipe_sha256"] = hashlib.sha256(data).hexdigest()
    _write_json(version_dir / "model-record.json", record)
    _refresh_manifest(version_dir)
    return str(record["produced"]["recipe_sha256"])


def plant_newer_record(version_dir: Path) -> None:
    """Make a version's record one a newer tool wrote (schema + 1, an unknown field)."""
    record = read_record(version_dir)
    record.update(
        record_schema_version=record["record_schema_version"] + 1,
        future_field={"from": "later"},
    )
    _write_json(version_dir / "model-record.json", record)
    _refresh_manifest(version_dir)


def edit_hub_record(root: Path, **fields: object) -> None:
    """Rewrite ``MODEL_ID``'s record with ``fields`` changed, as another tool run left it."""
    path = root / "models" / MODEL_ID / "model-record.json"
    record = read_json(path)
    record.update(fields)
    unlock(path)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def admit_cli(monkeypatch: pytest.MonkeyPatch, arch: Shelf, local: Path, *extra: str) -> object:
    """``llm-preserver admit PRODUCED_ID`` of ``local`` into ``arch``, with ``extra`` flags.

    Under the test ``file://`` policy; returns the ``CliRunner`` result.
    """
    from typer.testing import CliRunner

    from llm_preserver.cli import app

    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
    argv = [PRODUCED_ID, "--output", f"{local}:{OUTPUT_REL}", "--input", INPUT_ARG]
    argv += ["--tool", tool_arg(arch), "--command", COMMAND, *extra, str(arch.root)]
    return CliRunner().invoke(app, ["admit", *argv])


def produced_only_archive(arch: Shelf, base: Path) -> Path:
    """A second archive holding only ``arch``'s produced tree and its marker.

    No hub models, no ``sources/``, no ``pairings/``: every recipe input
    and the tool commit are therefore missing from it.
    """
    root = new_archive(base)
    (root / "archive.json").write_bytes((arch.root / "archive.json").read_bytes())
    shutil.copytree(arch.root / "models" / NAMESPACE_DIR, root / "models" / NAMESPACE_DIR)
    return root


def hand_laid_version(root: Path, version: int = 1, produced_id: str = PRODUCED_ID) -> Path:
    """A version directory laid down by hand, without ``admit``.

    For the walks that must skip ``@`` directories whatever they hold:
    a payload file under ``gguf/`` and a record naming the produced id.
    The marker is left alone.
    """
    directory = version_path(root, version, produced_id)
    (directory / "gguf").mkdir(parents=True)
    (directory / OUTPUT_REL).write_bytes(OUTPUT)
    record = record_dict(produced_id, [])
    (directory / "model-record.json").write_text(json.dumps(record, indent=2) + "\n")
    return directory
