"""Shapes for the ``pair test`` tests (spec 0035).

A "pair shelf" is the pairings shelf (``pairing_shapes.shelf``) with one
recorded pairing of ``acme/tiny-chat`` whose primary file is the Q4
GGUF. The script tests run under :class:`PassthroughSandbox`, a
test-only sandbox that wraps nothing, so they run on any OS; only
``test_loadtest_bwrap_live.py`` runs the real bubblewrap sandbox.

Planned API these helpers call (spec 0035 pass 1, imported lazily per
the ``*_shapes.py`` convention, so collection never depends on it):

* ``llm_preserver.loadtest.request.PairTestRequest(pairing, script,
  prompt, expect_contains, expect_regex, timeout)``: ``pairing`` is the
  qualified id ``OWNER/REPO/PAIRING_ID`` (or ``@NAMESPACE/NAME/PAIRING_ID``
  for a pairing filed under a produced id, spec 0037); ``script`` the path of the
  script file; ``timeout`` whole seconds; exactly one ``expect_*`` is
  set (the other None).
* ``llm_preserver.loadtest.run.run_pair_test(root, request, *, plan=False,
  opener=None) -> PairTestReport``. ``opener`` is called as
  ``opener(root)`` with the absolute archive root and returns a
  ``Sandbox``; None resolves ``llm_preserver.loadtest.sandbox.open_sandbox``
  at call time (the CLI test seam).
* ``PairTestReport.to_dict()`` is the envelope ``data``: ``{pairing, plan,
  outcome, result_path, result}``; ``PairTestReport.exit_code`` the
  process exit code.
* The ``Sandbox`` protocol (``llm_preserver.loadtest.sandbox``): an
  ``isolation`` mapping (``{"mechanism": "bwrap", "version": ...}``) and
  ``wrap(command: list[str], cwd: Path) -> list[str]``, the argv to run.
  The runner passes ``cwd`` to ``Popen`` as well, so a sandbox that
  wraps nothing still runs the script in the fresh empty directory.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, model_pairings, pair, request, shelf

PASSTHROUGH_ISOLATION = {"mechanism": "bwrap", "version": "0.0-passthrough"}
"""What :class:`PassthroughSandbox` reports; the result copies it verbatim."""


@dataclass
class PassthroughSandbox:
    """A test-only ``Sandbox``: runs the command as given, unwrapped.

    No network or PID isolation: a ``setsid`` child escapes its process
    group here; only the live ``bwrap`` tests prove cleanup across it.

    Attributes:
        isolation: Reported into the result's ``isolation`` field.
        wrapped: Every ``(command, cwd)`` passed to :meth:`wrap`.
        reports_start: False: no status fd, so the run judges no start
            status (``test_loadtest_status_fd.py`` covers one that does).
    """

    isolation: dict[str, str] = field(default_factory=lambda: dict(PASSTHROUGH_ISOLATION))
    wrapped: list[tuple[list[str], Path]] = field(default_factory=list)
    reports_start: bool = False

    def wrap(self, command: list[str], cwd: Path) -> list[str]:
        """Return ``command`` unchanged (recording the call)."""
        self.wrapped.append((list(command), Path(cwd)))
        return list(command)


def fake_opener(root: Path) -> PassthroughSandbox:
    """An ``opener`` that always succeeds with a :class:`PassthroughSandbox`."""
    assert Path(root).is_absolute(), f"opener called with a relative root: {root}"
    return PassthroughSandbox()


@dataclass
class RecordingOpener:
    """An ``opener`` that records each call, then opens or refuses.

    Attributes:
        calls: Every archive root it was called with.
        refusal: Raised instead of opening when set (an exit-3 fault).
    """

    calls: list[Path] = field(default_factory=list)
    refusal: Exception | None = None

    def __call__(self, root: Path) -> PassthroughSandbox:
        """Record ``root``; raise :attr:`refusal` or open a passthrough sandbox."""
        self.calls.append(Path(root))
        if self.refusal is not None:
            raise self.refusal
        return PassthroughSandbox()


@dataclass
class PairShelf:
    """The pairings shelf plus one recorded pairing.

    Attributes:
        shelf: The archive and its declared engine sources.
        pairing_dir: ``pairings/acme/tiny-chat/<id>``.
        qualified_id: ``acme/tiny-chat/<id>``, the form ``pair test`` takes.
        primary: The pairing's primary file (the Q4 GGUF), absolute.
    """

    shelf: Shelf
    pairing_dir: Path
    qualified_id: str
    primary: Path

    @property
    def root(self) -> Path:
        """The archive root."""
        return self.shelf.root


def pair_shelf(tmp_path: Path, files: list[str] | None = None) -> PairShelf:
    """An archive with one recorded pairing (see module docstring).

    ``files`` overrides the pairing's ``--file`` arguments (default: the
    Q4 GGUF as primary).
    """
    arch = shelf(tmp_path)
    pair(arch.root, request(arch) if files is None else request(arch, files=files))
    (pairing_dir,) = model_pairings(arch.root)
    return PairShelf(
        shelf=arch,
        pairing_dir=pairing_dir,
        qualified_id=f"{MODEL_ID}/{pairing_dir.name}",
        primary=arch.root / "models" / MODEL_ID / Q4_REL,
    )


def produced_pair_shelf(tmp_path: Path) -> PairShelf:
    """An archive whose pairing is filed under a produced id (spec 0037 criterion 6).

    ``@acme/tiny-chat-q4`` v1 is admitted (``produced_shapes``) and
    paired under that id with its one file, ``v1/<path>``, as primary.
    ``qualified_id`` is ``@acme/tiny-chat-q4/<id>``; ``primary`` the file
    inside ``models/@acme/tiny-chat-q4/v1/``.
    """
    from produced_shapes import (
        OUTPUT_REL,
        PRODUCED_ID,
        admit,
        admit_request,
        make_output,
        version_path,
    )

    arch = shelf(tmp_path)
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"]))
    (pairing_dir,) = model_pairings(arch.root, PRODUCED_ID)
    return PairShelf(
        shelf=arch,
        pairing_dir=pairing_dir,
        qualified_id=f"{PRODUCED_ID}/{pairing_dir.name}",
        primary=version_path(arch.root) / OUTPUT_REL,
    )


def write_script(directory: Path, body: str, name: str = "load-test.sh") -> Path:
    """Write ``body`` (UTF-8, verbatim) as a script file under ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(body, encoding="utf-8")
    return path


def pair_test_request(qualified_id: str, script: Path, **overrides: object) -> object:
    """A ``PairTestRequest`` that passes on ``answer: 4`` (contains), with overrides."""
    from llm_preserver.loadtest.request import PairTestRequest

    fields: dict[str, object] = {
        "pairing": qualified_id,
        "script": script,
        "prompt": "What is 2 + 2? Reply as 'answer: N'.",
        "expect_contains": "answer: 4",
        "expect_regex": None,
        "timeout": 60,
    }
    fields.update(overrides)
    return PairTestRequest(**fields)  # type: ignore[arg-type]


def run_loadtest(root: Path, req: object, *, plan: bool = False, opener: object = None) -> object:
    """``run_pair_test`` under the passthrough sandbox unless ``opener`` is given."""
    from llm_preserver.loadtest.run import run_pair_test

    chosen = fake_opener if opener is None else opener
    return run_pair_test(root, req, plan=plan, opener=chosen)  # type: ignore[arg-type]


def refused_test(root: Path, req: object, *, plan: bool = False) -> object:
    """The ``PairingRefusedError`` of a run whose sandbox must never open.

    Asserts the opener was not called: input problems are found before
    the sandbox, so one run never reports both 2 and 3.
    """
    import pytest

    from llm_preserver.pairings.checks import PairingRefusedError

    opener = RecordingOpener()
    with pytest.raises(PairingRefusedError) as info:
        run_loadtest(root, req, plan=plan, opener=opener)
    assert opener.calls == [], "the sandbox opened although an input problem was found"
    return info.value


def report_data(report: object) -> dict:
    """The report's envelope ``data`` (``to_dict()``)."""
    data: dict = report.to_dict()  # type: ignore[attr-defined]
    return data


def result_files(pairing_dir: Path) -> list[Path]:
    """Every ``*.json`` under the pairing's ``tests/``, sorted by name."""
    tests = pairing_dir / "tests"
    return sorted(tests.glob("*.json")) if tests.is_dir() else []


def read_json(path: Path) -> dict:
    """A JSON file as a dict."""
    loaded: dict = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def key_values(text: str) -> dict[str, str]:
    """``key=value`` lines of a script's stdout as a dict (first ``=`` splits)."""
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key: value for key, value in pairs}


def result_content(
    pairing_dir: Path, *, outcome: str = "pass", started_at: str = "2026-12-01T12:00:00Z"
) -> dict:
    """A valid result file's content for the pairing at ``pairing_dir`` (criterion 8).

    Built by hand, not by running a script, for the derived-state tests
    (spec 0035 pass 3). ``engine`` is copied from the pairing.
    """
    pairing = json.loads((pairing_dir / "pairing.json").read_text(encoding="utf-8"))
    return {
        "schema_version": 1,
        "pairing_id": pairing_dir.name,
        "model_id": pairing["model_id"],
        "engine": pairing["engine"],
        "started_at": started_at,
        "finished_at": started_at,
        "outcome": outcome,
        "reason": None if outcome == "pass" else f"the test ended with {outcome}",
        "exit_code": {"pass": 0, "fail": 1}.get(outcome),
        "match": {"kind": "contains", "value": "answer: 4"},
        "prompt": "What is 2 + 2? Reply as 'answer: N'.",
        "script": "#!/usr/bin/env bash\necho 'answer: 4'\n",
        "stdout_tail": "answer: 4\n",
        "stderr_tail": "",
        "isolation": dict(PASSTHROUGH_ISOLATION),
        "tool_version": "0.0.0",
        "platform": {"os": "Linux", "machine": "x86_64"},
    }


def stamp_name(started_at: str) -> str:
    """The store's file name for ``started_at``: ``20261201T120000Z.json`` for 12:00 UTC."""
    from datetime import UTC, datetime

    moment = datetime.fromisoformat(started_at).astimezone(UTC)
    return moment.strftime("%Y%m%dT%H%M%SZ") + ".json"


def plant_result(pairing_dir: Path, content: dict | str, name: str | None = None) -> str:
    """Write one file into the pairing's ``tests/``; return its name.

    ``content`` is a result dict (written as JSON) or raw text (a junk
    file). ``name`` defaults to the store's name for the dict's
    ``started_at``.
    """
    if name is None:
        assert isinstance(content, dict), "a raw-text file needs an explicit name"
        name = stamp_name(content["started_at"])
    tests = pairing_dir / "tests"
    tests.mkdir(exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content, indent=2) + "\n"
    (tests / name).write_text(text, encoding="utf-8")
    return name


def plant_outcome(pairing_dir: Path, outcome: str, started_at: str) -> str:
    """Plant a valid result with ``outcome`` started at ``started_at``; return its name."""
    content = result_content(pairing_dir, outcome=outcome, started_at=started_at)
    return plant_result(pairing_dir, content)
