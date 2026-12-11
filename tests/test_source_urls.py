"""Source URL rules: validation, the layout key, redaction (spec 0031 1, 9a).

A declared URL maps to the layout key ``<host>/<owner>/<repo>``: host
lowercased, a trailing ``.git`` or ``/`` stripped, owner and repo case
kept. Everything else is refused at exit 2: a non-HTTPS scheme,
userinfo, a port, a query, a fragment, or any other path depth. The
refusal never echoes the userinfo. ``UrlPolicy`` is the test seam
(default HTTPS-only); ``UrlPolicy(allow_file=True)`` admits ``file://``
upstreams and keys them by their last three path segments.

The case-collision refusal needs the declared set, so it is pinned
through ``add_source`` in ``test_sources_add.py``.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import pytest
from sources_shapes import USERINFO_LEAKS


def parse(url: str, **policy: bool) -> object:
    from llm_preserver.sources.urls import UrlPolicy, parse_source_url

    return parse_source_url(url, UrlPolicy(**policy))


def refused(url: str, **policy: bool) -> object:
    from llm_preserver.sources.errors import SourceError

    with pytest.raises(SourceError) as info:
        parse(url, **policy)
    return info.value


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://github.com/ggml-org/llama.cpp", "github.com/ggml-org/llama.cpp"),
        ("https://github.com/ggml-org/llama.cpp.git", "github.com/ggml-org/llama.cpp"),
        ("https://github.com/ggml-org/llama.cpp/", "github.com/ggml-org/llama.cpp"),
        ("https://GitHub.COM/ggml-org/llama.cpp", "github.com/ggml-org/llama.cpp"),
        # Owner and repo keep their case: only the host is case-insensitive.
        ("https://github.com/GGML-org/Llama.cpp", "github.com/GGML-org/Llama.cpp"),
    ],
)
def test_an_https_url_maps_to_its_layout_key(url: str, key: str) -> None:
    assert parse(url).key == key  # type: ignore[attr-defined]


def test_the_url_is_kept_as_supplied_minus_a_trailing_slash() -> None:
    parsed = parse("https://github.com/ggml-org/llama.cpp.git/")

    assert parsed.url == "https://github.com/ggml-org/llama.cpp.git"  # type: ignore[attr-defined]


@pytest.mark.parametrize("scheme", ["HTTPS", "Https"])
def test_the_scheme_is_stored_lowercased(scheme: str) -> None:
    # Criterion 9a (Checkpoint 1 amendment 7); owner and repo keep their case.
    parsed = parse(f"{scheme}://github.com/Acme/Engine")

    assert parsed.url == "https://github.com/Acme/Engine"  # type: ignore[attr-defined]
    assert parsed.key == "github.com/Acme/Engine"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/acme/engine",
        "ssh://git@github.com/acme/engine.git",
        "git@github.com:acme/engine.git",
        "git://github.com/acme/engine",
        "file:///srv/upstreams/github.com/acme/engine.git",
        "ext::sh -c touch% /tmp/pwned",
        "https://alice:s3cret@github.com/acme/engine",
        "https://s3cret@github.com/acme/engine",
        "https://github.com:8443/acme/engine",
        "https://github.com/acme/engine?tab=readme",
        "https://github.com/acme/engine#readme",
        "https://gitlab.com/group/subgroup/engine",
        "https://github.com/acme",
        "https://github.com/",
        "https://github.com/acme/.git",
        "https://github.com/../engine",
        "https://github.com/acme/..",
        "",
    ],
)
def test_anything_but_a_plain_https_owner_repo_url_is_refused_at_exit_two(url: str) -> None:
    assert refused(url).exit_code == 2  # type: ignore[attr-defined]


@pytest.mark.parametrize(("url", "secrets"), USERINFO_LEAKS)
def test_a_userinfo_refusal_never_echoes_the_userinfo(url: str, secrets: list[str]) -> None:
    error = refused(url)
    message = str(error)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    for secret in secrets:
        assert secret not in message


def test_the_default_policy_refuses_file_urls_and_the_test_policy_admits_them() -> None:
    url = "file:///srv/upstreams/Example.Test/acme/engine.git"

    assert refused(url).exit_code == 2  # type: ignore[attr-defined]
    assert parse(url, allow_file=True).key == "example.test/acme/engine"  # type: ignore[attr-defined]


def test_the_test_policy_still_applies_the_https_rules() -> None:
    assert parse("https://github.com/acme/engine", allow_file=True).key == (  # type: ignore[attr-defined]
        "github.com/acme/engine"
    )
    assert refused("http://github.com/acme/engine", allow_file=True).exit_code == 2  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "text",
    [
        "fatal: unable to access 'https://alice:s3cret@github.com/acme/engine/': 403",
        "fatal: unable to access 'https://s3cret@github.com/acme/engine/': 403",
        "two: https://a:s3cret@h1.test/x/y and https://b:s3cret@h2.test/x/y",
        # Greedy to the last '@': '@', '/' and quotes inside the password.
        "fatal: 'https://u:p@s3cret@github.com/acme/engine' not found",
        "fatal: 'https://u:pa/s3cret@github.com/acme/engine' not found",
        "fatal: 'https://u:p'\"<s3cret@github.com/acme/engine' not found",
    ],
)
def test_redaction_strips_userinfo_and_keeps_the_rest_of_the_url(text: str) -> None:
    from llm_preserver.sources.urls import redact_userinfo

    redacted = redact_userinfo(text)

    assert "s3cret" not in redacted
    assert "alice" not in redacted
    assert "/x/y" in redacted or "github.com/acme/engine" in redacted


def test_redaction_leaves_text_without_userinfo_unchanged() -> None:
    from llm_preserver.sources.urls import redact_userinfo

    text = "fatal: unable to access 'https://github.com/acme/engine/': 403"

    assert redact_userinfo(text) == text
