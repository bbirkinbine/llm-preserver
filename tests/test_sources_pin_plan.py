"""``sources pin --plan`` predicts, it never fails (spec 0031, decision B).

Pass 2 review decision B: a plan that finds links it would not fetch
lists them in ``unfetchable``, reports ``complete: false``, and exits 0;
its human output is a plan, not an ``error:``. That covers a gitlink
naming an annotated tag object in a repo the archive already holds,
which the plan checks read-only. Refusals of the request itself (a
SHA that is not a full SHA, an undeclared URL, an unfetched commit,
the id of a tag object as the SHA to pin) still exit 2.

Expected red (test-first): a plan with an unfetchable link exits 4
today, and a plan lists a gitlink naming a tag object as a commit it
would pin (behavior-level AssertionError).
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import Upstream, gitmodules, make_upstream, refs_of
from sources_shapes import add_upstream, file_policy, new_archive, pin, source_dir
from typer.testing import CliRunner, Result

from llm_preserver.sources.errors import SourceError

runner = CliRunner()

LEGACY_URL = "http://example.test/acme/legacy"  # plain http: never fetched
LEGACY_SHA = "cd" * 20


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>`` under the test ``file://`` policy."""
    from llm_preserver.cli import app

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


def sources_bytes(archive: Path) -> bytes:
    return (archive / "sources" / "sources.json").read_bytes()


def test_a_plan_with_an_unfetchable_link_exits_zero_and_lists_it(
    archive: Path, tmp_path: Path, cli: Callable[..., Result]
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    e1 = with_submodules(engine, {"legacy": (LEGACY_URL, LEGACY_SHA)})
    add_upstream(archive, engine.url)
    before = sources_bytes(archive)

    result = pin(archive, engine.url, e1, plan=True)
    as_json = cli("pin", engine.url, e1, str(archive), "--plan", "--json")
    as_text = cli("pin", engine.url, e1, str(archive), "--plan")

    assert (result.complete, result.exit_code) == (False, 0)  # type: ignore[attr-defined]
    assert [link.path for link in result.unfetchable] == ["legacy"]  # type: ignore[attr-defined]
    assert as_json.exit_code == as_text.exit_code == 0, as_text.output
    doc = json.loads(as_json.stdout)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    assert (doc["data"]["complete"], doc["data"]["plan"]) == (False, True)
    assert [link["path"] for link in doc["data"]["unfetchable"]] == ["legacy"]
    text = click.unstyle(as_text.output)
    assert not text.startswith("error:"), text
    assert "error:" not in text
    assert LEGACY_SHA in text
    assert sources_bytes(archive) == before
    assert not [ref for ref in refs_of(source_dir(archive, engine)) if "llm-preserver" in ref]


def test_a_plan_lists_a_gitlink_naming_a_tag_object_as_unfetchable(
    archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml")
    g1 = ggml.tip("main")
    assert g1 is not None
    tag_object = ggml.tag("g1-annotated", g1, annotated=True)
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", tag_object)})
    add_upstream(archive, ggml.url)  # the archive holds the tag object already
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1, plan=True)

    assert (result.complete, result.exit_code) == (False, 0)  # type: ignore[attr-defined]
    (failed,) = result.unfetchable  # type: ignore[attr-defined]
    assert (failed.path, failed.sha) == ("ggml", tag_object)
    assert g1 in failed.reason
    assert tag_object not in {p.sha for p in result.pinned}  # type: ignore[attr-defined]


def test_a_plan_still_lists_a_submodule_it_would_fetch_as_pinned(
    archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    g1 = ggml.commit()
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", g1)})
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1, plan=True)

    assert (result.complete, result.exit_code) == (True, 0)  # type: ignore[attr-defined]
    assert (ggml.url, g1) in {(p.url, p.sha) for p in result.pinned}  # type: ignore[attr-defined]


@pytest.mark.parametrize("request_kind", ["abbreviated", "undeclared", "unfetched", "tag-object"])
def test_a_plan_still_refuses_a_bad_request_at_exit_two(
    archive: Path, tmp_path: Path, request_kind: str
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    tip = upstream.tip("main")
    assert tip is not None
    stranger = make_upstream(tmp_path, repo="stranger")
    url, sha = {
        "abbreviated": (upstream.url, tip[:12]),
        "undeclared": (stranger.url, str(stranger.tip("main"))),
        "unfetched": (upstream.url, upstream.commit()),
        "tag-object": (upstream.url, refs_of(upstream.bare)["refs/tags/v1-annotated"]),
    }[request_kind]

    with pytest.raises(SourceError) as refused:
        pin(archive, url, sha, plan=True)

    assert refused.value.exit_code == 2
