"""A commit's submodule links, read from its tree (spec 0031 criterion 3).

A link is a gitlink (tree entry mode 160000) in the commit's tree. Its
URL comes from the commit's own ``.gitmodules``: the entry whose
``path`` is the gitlink's path. ``.gitmodules`` is untrusted upstream
data. A URL this tool would not fetch as a source (anything but
anonymous ``https://<host>/<owner>/<repo>`` under the policy), and a
gitlink with no ``.gitmodules`` entry, are returned with a reason and
never rewritten. Nothing here fetches.

External references (retrieved 2026-12-10; git documentation is
GPL-2.0, consulted and paraphrased, never copied):

- gitmodules(5), https://git-scm.com/docs/gitmodules (manual last
  updated in git 2.54.0): ``.gitmodules`` uses git-config syntax with
  one ``submodule.<name>`` subsection per submodule holding ``path``
  and ``url``; a ``url`` starting with ``./`` or ``../`` is relative to
  the superproject's origin repository.
- git-submodule(1), https://git-scm.com/docs/git-submodule (2.54.0):
  relative URLs are evaluated like relative directories against the
  superproject's default remote URL, so a sibling of ``bar.git`` is
  ``../foo.git``, while ``./foo.git`` lies inside ``bar.git``.
- git-config(1), https://git-scm.com/docs/git-config (2.56.1):
  ``--blob=<blob>`` reads config from a blob as ``--file`` reads a
  file; ``include.*`` directives are off by default for a specific file
  (``--no-includes`` is passed anyway, so no ``include.path`` in an
  upstream ``.gitmodules`` is ever followed).
"""

from dataclasses import dataclass
from pathlib import Path

from llm_preserver.references import FULL_SHA_RE
from llm_preserver.sources.errors import SourceArchiveError, SourceError
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git
from llm_preserver.sources.urls import UrlPolicy, parse_source_url

GITLINK_MODE = "160000"
GITMODULES = ".gitmodules"
_REGULAR_BLOB_MODES = frozenset({"100644", "100755"})


@dataclass(frozen=True)
class SubmoduleLink:
    """One gitlink in a commit's tree.

    Attributes:
        path: The gitlink's path in the tree.
        url: The submodule URL, relative forms resolved against the
            parent's URL and userinfo redacted; empty when the gitlink
            has no ``.gitmodules`` entry or it names no URL.
        sha: The gitlinked commit, lowercase 40-hex.
        reason: None when the URL can be fetched as a source; else why
            it will not be.
    """

    path: str
    url: str
    sha: str
    reason: str | None


def resolve_submodule_url(parent_url: str, url: str) -> str:
    """Resolve a ``./`` or ``../`` submodule URL against ``parent_url``.

    Leading ``./`` segments are dropped and each leading ``../`` strips
    one trailing component of the parent URL (a trailing ``/`` on the
    parent is ignored), as git evaluates relative directories. Any URL
    that does not start with ``./`` or ``../`` is returned unchanged.

    Raises:
        ValueError: The ``../`` segments climb above the parent URL's
            first component.
    """
    if not url.startswith(("./", "../")):
        return url
    scheme, sep, body = parent_url.rstrip("/").partition("://")
    prefix, parts = (f"{scheme}://", body.split("/")) if sep else ("", parent_url.split("/"))
    rest = url
    while rest.startswith(("./", "../")):
        segment, _, rest = rest.partition("/")
        if segment == "..":
            if not parts:
                raise ValueError("the relative URL climbs above its parent's URL")
            parts.pop()
    return prefix + "/".join([*parts, rest] if rest else parts)


def submodule_links(
    repo: Path, sha: str, parent_url: str, *, policy: UrlPolicy | None = None
) -> list[SubmoduleLink]:
    """Every gitlink in ``sha``'s tree, with the URL its ``.gitmodules`` gives.

    Args:
        repo: The bare repo holding ``sha`` (absolute path).
        sha: A commit present in ``repo``, full 40-hex.
        parent_url: The URL ``repo`` was declared with; relative
            submodule URLs resolve against it.
        policy: Which URLs count as fetchable; HTTPS-only when None.

    Returns:
        One link per gitlink, in tree order.

    Raises:
        SourceArchiveError: git could not list the commit's tree.
        SourceEnvError: git is missing, too old, or timed out.
    """
    gitlinks, gitmodules_blob = _tree_entries(repo, sha, policy)
    if not gitlinks:
        return []
    urls, unreadable = _gitmodules_urls(repo, gitmodules_blob, policy)
    links: list[SubmoduleLink] = []
    for path, link_sha in gitlinks:
        if unreadable is not None:
            links.append(SubmoduleLink(path=path, url="", sha=link_sha, reason=unreadable))
            continue
        links.append(_link(path, link_sha, urls.get(path), parent_url, policy))
    return links


def shown_url(url: str) -> str:
    """``url`` with everything before its last '@' (after any scheme) as ``***``.

    Stricter than :func:`llm_preserver.envelope.redact_userinfo`, which
    stops at whitespace and needs a scheme: an upstream ``.gitmodules``
    can hold an scp-style ``user:token@host:path`` or a password with a
    space in it, and neither may be echoed.
    """
    if "@" not in url:
        return url
    scheme, sep, rest = url.partition("://")
    if sep and scheme and scheme.replace("+", "").replace("-", "").replace(".", "").isalnum():
        return f"{scheme}://***@{rest.rpartition('@')[2]}"
    return f"***@{url.rpartition('@')[2]}"


def _link(
    path: str, sha: str, url: str | None, parent_url: str, policy: UrlPolicy | None
) -> SubmoduleLink:
    if url is None:
        reason = f"the gitlink has no {GITMODULES} entry naming its URL"
        return SubmoduleLink(path=path, url="", sha=sha, reason=reason)
    try:
        resolved = resolve_submodule_url(parent_url, url)
    except ValueError as exc:
        return SubmoduleLink(path=path, url=shown_url(url), sha=sha, reason=str(exc))
    return SubmoduleLink(
        path=path, url=shown_url(resolved), sha=sha, reason=_unfetchable(resolved, policy)
    )


def _unfetchable(url: str, policy: UrlPolicy | None) -> str | None:
    """Why ``url`` is not a source this tool fetches, or None when it is."""
    only = "only anonymous https:// sources are fetched"
    scheme, sep, _ = url.partition("://")
    if not sep:
        if url.startswith("-"):
            return f"an option-shaped URL; {only}"
        if url.startswith("ext::"):
            return f"an ext:: (remote-helper command) URL; {only}"
        if ":" in url.split("/", 1)[0]:
            return f"an scp-style (ssh) URL; {only}"
        return f"not an https:// URL; {only}"
    allowed = {"https", "file"} if policy is not None and policy.allow_file else {"https"}
    if scheme.lower() not in allowed:
        # The scheme alone, never the URL: it may carry userinfo.
        shown = scheme.lower() if scheme.isascii() and scheme.isalnum() else "non-https"
        return f"a {shown} URL; {only}"
    try:
        parse_source_url(url, policy)
    except SourceError as exc:
        return str(exc)
    return None


def _tree_entries(
    repo: Path, sha: str, policy: UrlPolicy | None
) -> tuple[list[tuple[str, str]], str | None]:
    """``([(path, sha)] of gitlinks, the root .gitmodules blob id or None)``."""
    result = run_git(
        ["--git-dir", str(repo), "ls-tree", "-r", "-z", "--end-of-options", sha],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    if result.returncode != 0:
        raise SourceArchiveError(
            f"cannot read the tree of {sha} in {repo}: {result.stderr.strip() or 'git failed'}"
        )
    gitlinks: list[tuple[str, str]] = []
    gitmodules_blob: str | None = None
    for record in result.stdout.split("\0"):
        meta, tab, path = record.partition("\t")
        fields = meta.split(" ")
        if not tab or len(fields) != 3:
            continue
        mode, kind, oid = fields
        if mode == GITLINK_MODE and kind == "commit" and FULL_SHA_RE.fullmatch(oid.lower()):
            gitlinks.append((path, oid.lower()))
        elif path == GITMODULES and kind == "blob" and mode in _REGULAR_BLOB_MODES:
            # A symlinked .gitmodules (mode 120000) is ignored, as git does.
            gitmodules_blob = oid
    return gitlinks, gitmodules_blob


def _gitmodules_urls(
    repo: Path, blob: str | None, policy: UrlPolicy | None
) -> tuple[dict[str, str], str | None]:
    """``({path: url}, None)``, or ``({}, reason)`` when the file is unusable."""
    if blob is None:
        return {}, None
    result = run_git(
        [
            "--git-dir",
            str(repo),
            "config",
            f"--blob={blob}",
            "--no-includes",
            "-z",
            "--list",
        ],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    if result.returncode != 0:
        return {}, f"the commit's {GITMODULES} cannot be parsed"
    paths: dict[str, str] = {}
    urls: dict[str, str] = {}
    for item in result.stdout.split("\0"):
        key, _, value = item.partition("\n")
        section, _, rest = key.partition(".")
        name, _, variable = rest.rpartition(".")
        if section.lower() != "submodule" or not name:
            continue
        if variable.lower() == "path":
            paths.setdefault(name, value)
        elif variable.lower() == "url":
            urls.setdefault(name, value)
    by_path: dict[str, str] = {}
    for name, path in paths.items():
        if name in urls:
            by_path.setdefault(path, urls[name])
    return by_path, None
