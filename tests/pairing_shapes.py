"""Archive shapes for the pairings tests (spec 0033).

A "shelf" is an initialized archive holding two models with real
payload bytes (``migrate_shapes.build_directory``) and two declared,
fetched ``file://`` engine sources (``git_shapes`` upstreams added
through ``sources_shapes.add_upstream``):

* ``acme/tiny-chat`` — the paired model: a Q4 GGUF and a projector, plus
  a file at ``other/tiny-chat-GGUF/gguf/tiny-chat-Q8_0.gguf`` (GGUF repos
  use subdirectories), which also reads as a companion path: the
  ambiguity case of the plan read-back.
* ``other/tiny-chat-GGUF`` — a companion model holding that Q8 GGUF
  (the ambiguous reading) and a Q6 GGUF only it holds.
* ``ggml-org/llama.cpp`` — the engine; ``acme/gpu-helper`` — a
  dependency.

Planned API these helpers call (spec 0033 pass 1, imported lazily per
the ``*_shapes.py`` convention): ``llm_preserver.pairings.add`` with
``PairRequest(model_id, engine, commit, files, depends, launch,
launch_file, note)`` and ``add_pairing(root, request, *, plan, policy,
on_event) -> PairResult``; a refusal raises
``llm_preserver.pairings.checks.PairingRefusedError`` (a
``SourceError``) carrying every ``Problem(code, input, detail)``.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from git_shapes import Upstream, make_upstream
from migrate_shapes import Q4, Q4_REL, Q8, Q8_REL, build_directory
from sources_shapes import add_upstream, file_policy, new_archive

MODEL_ID = "acme/tiny-chat"
COMPANION_ID = "other/tiny-chat-GGUF"
MMPROJ_REL = "gguf/mmproj-tiny-chat-f16.gguf"
MMPROJ = b"projector bytes"
NESTED_REL = f"{COMPANION_ID}/{Q8_REL}"
"""A path inside ``MODEL_ID`` whose first two segments name the companion."""
NESTED = b"nested q8 bytes"
COMPANION_REL = "gguf/tiny-chat-Q6_K.gguf"
"""Only the companion holds this path."""
COMPANION = b"q6 draft bytes"
COMPANION_ARG = f"{COMPANION_ID}/{COMPANION_REL}"

LAUNCH = './llama-server -m "$MODEL" --ctx-size 8192  -ngl 99 --jinja'
"""Quotes, a ``$VAR`` and a double space: stored verbatim, never parsed."""


@dataclass
class Shelf:
    """An archive with two models and two declared engine sources."""

    root: Path
    engine: Upstream
    engine_sha: str
    dep: Upstream
    dep_sha: str


def shelf(tmp_path: Path) -> Shelf:
    """The archive every pairings test starts from (see module docstring)."""
    root = new_archive(tmp_path)
    build_directory(
        root,
        MODEL_ID,
        [("gguf", MODEL_ID, {Q4_REL: Q4, MMPROJ_REL: MMPROJ, NESTED_REL: NESTED})],
    )
    build_directory(
        root, COMPANION_ID, [("gguf", COMPANION_ID, {Q8_REL: Q8, COMPANION_REL: COMPANION})]
    )
    engine = make_upstream(tmp_path, owner="ggml-org", repo="llama.cpp")
    dep = make_upstream(tmp_path, owner="acme", repo="gpu-helper")
    add_upstream(root, engine.url)
    add_upstream(root, dep.url)
    engine_sha, dep_sha = engine.tip("main"), dep.tip("main")
    assert engine_sha is not None
    assert dep_sha is not None
    return Shelf(root=root, engine=engine, engine_sha=engine_sha, dep=dep, dep_sha=dep_sha)


def request(shelf: Shelf, **overrides: object) -> object:
    """A valid ``PairRequest`` for ``MODEL_ID`` on the engine, with overrides."""
    from llm_preserver.pairings.add import PairRequest

    fields: dict[str, object] = {
        "model_id": MODEL_ID,
        "engine": shelf.engine.url,
        "commit": shelf.engine_sha,
        "files": [f"{Q4_REL}:primary"],
        "depends": [],
        "launch": LAUNCH,
        "launch_file": None,
        "note": None,
    }
    fields.update(overrides)
    return PairRequest(**fields)  # type: ignore[arg-type]


def pair(root: Path, req: object, *, plan: bool = False) -> object:
    """``add_pairing`` under the test ``file://`` policy."""
    from llm_preserver.pairings.add import add_pairing

    return add_pairing(root, req, plan=plan, policy=file_policy(), on_event=None)  # type: ignore[arg-type]


def refused(root: Path, req: object, *, plan: bool = False) -> object:
    """The ``PairingRefusedError`` a refused ``add_pairing`` raises."""
    from llm_preserver.pairings.checks import PairingRefusedError

    with pytest.raises(PairingRefusedError) as info:
        pair(root, req, plan=plan)
    return info.value


def problem_inputs(error: object) -> list[str]:
    """Every problem's ``input`` text, in the order reported."""
    return [problem.input for problem in error.problems]  # type: ignore[attr-defined]


def model_pairings(root: Path, model_id: str = MODEL_ID) -> list[Path]:
    """Every entry under ``pairings/<owner>/<repo>/`` (temp dirs included), sorted."""
    home = root / "pairings" / model_id
    return sorted(home.iterdir()) if home.is_dir() else []


def read_pairing(directory: Path) -> dict:
    """A pairing directory's ``pairing.json`` as a dict."""
    loaded: dict = json.loads((directory / "pairing.json").read_text(encoding="utf-8"))
    return loaded


def set_record_file(model_dir: Path, rel: str, **fields: object) -> None:
    """Overwrite fields of one file entry in a model's record."""
    path = model_dir / "model-record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for artifact in record["artifacts"]:
        for entry in artifact["files"]:
            if entry["path"] == rel:
                entry.update(fields)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
