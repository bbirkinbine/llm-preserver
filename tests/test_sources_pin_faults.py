"""How a partial ``sources pin`` closure picks its exit code (spec 0031, decisions A and E).

Pass 2 review decision A: a link the walk cannot follow is still listed
in ``unfetchable`` and every pin already made is kept, but the run
exits with the most severe code among its failures: 5 (a submodule
repo failed the config check) over 3 (a submodule repo's claim is held,
or another local-environment fault) over 4 (an upstream failure). The
envelope's ``fault_domain`` follows the chosen code.

Decision E: a submodule URL that differs from a declared source only in
letter case is listed as unfetchable with a reason naming the case
difference; the tool never assumes a host is case-insensitive.

Expected red (test-first): every partial closure exits 4 today, so the
held-claim and altered-repo cases fail on the exit code
(behavior-level AssertionError).
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from git_shapes import Upstream, git, gitmodules, make_upstream, refs_of
from pull_claim_shapes import OTHER_USER_PID, holder, install_kill, pin_host, plant
from sources_shapes import add_upstream, file_policy, new_archive, pin, pin_ref, source_dir
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

CLAIM = ".llm-preserver-pull.json"
LEGACY_URL = "http://example.test/acme/legacy"  # plain http: never fetched
LEGACY_SHA = "cd" * 20
# A key `git init` never writes and the allowlist refuses; harmless to set.
FOREIGN_KEY = "user.name"


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["sources", *argv])

    return invoke


def with_submodules(upstream: Upstream, links: dict[str, tuple[str, str]]) -> str:
    """Commit a tree whose gitlinks are ``{path: (url, sha)}``; return its SHA."""
    return upstream.commit(
        files={
            "README.md": f"{upstream.repo} with submodules\n".encode(),
            ".gitmodules": gitmodules({path: url for path, (url, _) in links.items()}),
        },
        gitlinks={path: sha for path, (_, sha) in links.items()},
    )


def declared_submodule(archive: Path, tmp_path: Path, repo: str) -> tuple[Upstream, str]:
    """A submodule upstream already declared in ``archive``, with a new commit to link."""
    upstream = make_upstream(tmp_path, repo=repo, with_history=False)
    upstream.commit()
    add_upstream(archive, upstream.url)
    return upstream, upstream.commit()  # not fetched yet: the walk must touch the repo


def hold_claim_on(
    upstream: Upstream, archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Plant another live run's claim on ``upstream``'s bare repo; return the marker."""
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    marker = source_dir(archive, upstream) / CLAIM
    plant(marker, holder(tmp_path, pid=OTHER_USER_PID, repo_id=upstream.url))
    return marker


def alter_config(upstream: Upstream, archive: Path) -> None:
    """Give ``upstream``'s bare repo a config key this tool never writes."""
    git("config", "--file", str(source_dir(archive, upstream) / "config"), FOREIGN_KEY, "x")


def envelope(result: Result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def test_a_held_claim_on_a_submodule_repo_exits_three_and_lists_the_link(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cli: Callable[..., Result]
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml, g2 = declared_submodule(archive, tmp_path, "ggml")
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", g2)})
    add_upstream(archive, engine.url)
    marker = hold_claim_on(ggml, archive, tmp_path, monkeypatch)

    result = pin(archive, engine.url, e1)
    as_json = cli("pin", engine.url, e1, str(archive), "--json")

    assert (result.complete, result.exit_code) == (False, 3)  # type: ignore[attr-defined]
    (failed,) = result.unfetchable  # type: ignore[attr-defined]
    assert (failed.path, failed.sha) == ("ggml", g2)
    assert "another pin of" in failed.reason
    assert refs_of(source_dir(archive, engine))[pin_ref(e1)] == e1  # the pin made is kept
    assert marker.exists()
    assert as_json.exit_code == 3, as_json.output
    doc = envelope(as_json)
    assert (doc["exit_code"], doc["fault_domain"]) == (3, "local-environment")
    assert [link["path"] for link in doc["data"]["unfetchable"]] == ["ggml"]


def test_a_submodule_repo_with_a_disallowed_config_key_exits_five_and_lists_the_link(
    archive: Path, tmp_path: Path, cli: Callable[..., Result]
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml, g2 = declared_submodule(archive, tmp_path, "ggml")
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", g2)})
    add_upstream(archive, engine.url)
    alter_config(ggml, archive)

    result = pin(archive, engine.url, e1)
    as_json = cli("pin", engine.url, e1, str(archive), "--json")

    assert (result.complete, result.exit_code) == (False, 5)  # type: ignore[attr-defined]
    (failed,) = result.unfetchable  # type: ignore[attr-defined]
    assert (failed.path, failed.sha) == ("ggml", g2)
    assert FOREIGN_KEY in failed.reason
    assert refs_of(source_dir(archive, engine))[pin_ref(e1)] == e1
    assert as_json.exit_code == 5, as_json.output
    doc = envelope(as_json)
    assert (doc["exit_code"], doc["fault_domain"]) == (5, "integrity")
    assert [link["path"] for link in doc["data"]["unfetchable"]] == ["ggml"]


def test_the_most_severe_failure_decides_the_exit_code(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One link of each kind: upstream (4), held claim (3), altered repo (5).
    engine = make_upstream(tmp_path, with_history=False)
    busy, b2 = declared_submodule(archive, tmp_path, "busy")
    altered, a2 = declared_submodule(archive, tmp_path, "altered")
    links = {
        "legacy": (LEGACY_URL, LEGACY_SHA),
        "busy": ("../busy.git", b2),
        "altered": ("../altered.git", a2),
    }
    without_altered = with_submodules(engine, {k: v for k, v in links.items() if k != "altered"})
    e1 = with_submodules(engine, links)
    add_upstream(archive, engine.url)
    hold_claim_on(busy, archive, tmp_path, monkeypatch)

    held_and_upstream = pin(archive, engine.url, without_altered)
    alter_config(altered, archive)
    all_three = pin(archive, engine.url, e1)

    assert held_and_upstream.exit_code == 3  # type: ignore[attr-defined]
    assert all_three.exit_code == 5  # type: ignore[attr-defined]
    assert {link.path for link in all_three.unfetchable} == set(links)  # type: ignore[attr-defined]


def test_an_upstream_only_failure_still_exits_four(archive: Path, tmp_path: Path) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    e1 = with_submodules(engine, {"legacy": (LEGACY_URL, LEGACY_SHA)})
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1)

    assert (result.complete, result.exit_code) == (False, 4)  # type: ignore[attr-defined]


def test_a_url_differing_from_a_declared_source_only_by_case_is_unfetchable(
    archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml, g2 = declared_submodule(archive, tmp_path, "ggml")
    e1 = with_submodules(engine, {"ggml": ("../GGML.git", g2)})
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1)

    assert (result.complete, result.exit_code) == (False, 4)  # type: ignore[attr-defined]
    (failed,) = result.unfetchable  # type: ignore[attr-defined]
    assert (failed.path, failed.sha) == ("ggml", g2)
    assert failed.url.endswith("/GGML.git")
    assert "letter case" in failed.reason
    assert ggml.url in failed.reason
    assert pin_ref(g2) not in refs_of(source_dir(archive, ggml))
