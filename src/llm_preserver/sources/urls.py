"""Source URL rules: what may be declared, and where it lives on disk.

Spec 0031 criteria 1 and 9a. A declared URL is anonymous HTTPS of the
exact shape ``https://<host>/<owner>/<repo>[.git][/]``, is stored with
its scheme lowercased, and maps to the layout key ``<host>/<owner>/<repo>``: host lowercased (DNS is
case-insensitive), owner and repo kept as written, a trailing ``.git``
or ``/`` stripped. The bare repo lives at ``sources/<key>.git``.

Everything else is refused at exit 2 before any git runs: another
scheme (``http``, ``ssh``, scp-style ``git@``, ``git``, ``file``,
``ext::``), userinfo, a port, a query, a fragment, any other path depth
(GitLab subgroups), ``.`` / ``..`` segments, and characters outside the
plain repo-name set. Any '@' is refused first, and that refusal echoes
only the scheme and the host after the last '@': never userinfo, even a
malformed one holding '@', '/', spaces, or quotes.

:class:`UrlPolicy` is the test seam (plan: an injected policy, not a
public flag). The default is HTTPS-only; ``UrlPolicy(allow_file=True)``
also admits ``file://`` upstreams and keys them by their last three
path segments, so tests get the same layout an HTTPS URL produces.
"""

import re
from dataclasses import dataclass

from llm_preserver.envelope import REDACTED_USERINFO, redact_userinfo
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceUserError

__all__ = [
    "SOURCES_DIRNAME",
    "SourceUrl",
    "UrlPolicy",
    "key_from_layout_path",
    "layout_path",
    "parse_source_url",
    "redact_userinfo",
]

SOURCES_DIRNAME = "sources"
_SEGMENT_RE = re.compile(r"[A-Za-z0-9._-]+")
_HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")
_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")
_UNSAFE_CHARS = re.compile(r"[\s\x00-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class UrlPolicy:
    """Which URL schemes a ``sources`` command accepts and git may use.

    Attributes:
        allow_file: Also admit ``file://`` upstreams (tests only).
    """

    allow_file: bool = False

    def allowed_protocols(self) -> tuple[str, ...]:
        """The git transports this policy allows, for ``GIT_ALLOW_PROTOCOL``."""
        return ("https", "file") if self.allow_file else ("https",)

    def protocol_overrides(self) -> list[str]:
        """git ``-c`` overrides allowing exactly this policy's protocols."""
        overrides = ["-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]
        if self.allow_file:
            overrides += ["-c", "protocol.file.allow=always"]
        return overrides


@dataclass(frozen=True)
class SourceUrl:
    """A validated source URL.

    Attributes:
        url: The URL as supplied, scheme lowercased, minus trailing ``/``.
        key: The layout key ``<host>/<owner>/<repo>``.
    """

    url: str
    key: str


def parse_source_url(url: str, policy: UrlPolicy | None = None) -> SourceUrl:
    """Validate ``url`` and compute its layout key.

    Args:
        url: The URL the human or agent supplied.
        policy: Which schemes to accept; HTTPS-only when None.

    Returns:
        The URL (scheme lowercased, trailing ``/`` trimmed) and its
        layout key.

    Raises:
        SourceUserError: The URL is not one this tool will fetch (exit 2).
    """
    active = policy if policy is not None else UrlPolicy()
    if "@" in url:
        # Checked first, before any echo: everything up to the last '@'
        # may be a credential, whatever characters it holds.
        raise SourceUserError(
            f"refusing {_userinfo_free(url)}: the URL carries '@' (userinfo or "
            "credentials); sources are fetched anonymously from "
            "https://<host>/<owner>/<repo>"
        )
    shown = clean_text(redact_userinfo(url), single_line=True)
    if not url or _UNSAFE_CHARS.search(url):
        raise SourceUserError(f"not a usable source URL: {shown!r}")
    scheme, sep, rest = url.partition("://")
    scheme = scheme.lower()
    if not sep or scheme not in ({"https", "file"} if active.allow_file else {"https"}):
        raise SourceUserError(
            f"refusing {shown}: only anonymous https:// URLs of the form "
            "https://<host>/<owner>/<repo> are supported"
        )
    if "?" in rest or "#" in rest:
        raise SourceUserError(f"refusing {shown}: a source URL takes no query or fragment")
    trimmed = f"{scheme}://{rest}".rstrip("/")  # the scheme is stored lowercased (9a)
    authority, _, path = rest.rstrip("/").partition("/")
    if scheme == "file":
        key = _file_key(authority, path, shown)
    else:
        key = _https_key(authority, path, shown)
    return SourceUrl(url=trimmed, key=key)


def layout_path(key: str) -> str:
    """The archive-relative path of a key's bare repo: ``sources/<key>.git``."""
    return f"{SOURCES_DIRNAME}/{key}.git"


def key_from_layout_path(path: str) -> str | None:
    """The layout key a stored ``sources/<host>/<owner>/<repo>.git`` names.

    Returns:
        The key, or None when ``path`` is not exactly that shape (so a
        hand-edited ``sources.json`` cannot point outside ``sources/``).
    """
    prefix = SOURCES_DIRNAME + "/"
    if not path.startswith(prefix) or not path.endswith(".git"):
        return None
    parts = path.removeprefix(prefix).removesuffix(".git").split("/")
    if len(parts) != 3 or not _HOST_RE.fullmatch(parts[0]):
        return None
    if not all(_valid_segment(part) for part in parts[1:]):
        return None
    return "/".join(parts)


def _https_key(authority: str, path: str, shown: str) -> str:
    if ":" in authority:
        raise SourceUserError(f"refusing {shown}: a source URL takes no port")
    host = authority.lower()
    if not _HOST_RE.fullmatch(host):
        raise SourceUserError(f"refusing {shown}: {host!r} is not a host name")
    segments = path.split("/") if path else []
    if len(segments) != 2:
        raise SourceUserError(
            f"refusing {shown}: the path must be exactly <owner>/<repo> "
            "(subgroups and bare hosts are not supported)"
        )
    owner, repo = segments[0], segments[1].removesuffix(".git")
    if not _valid_segment(owner) or not _valid_segment(repo):
        raise SourceUserError(f"refusing {shown}: owner and repo must be plain names")
    return f"{host}/{owner}/{repo}"


def _file_key(authority: str, path: str, shown: str) -> str:
    if authority:
        raise SourceUserError(f"refusing {shown}: a file:// URL takes no host")
    segments = [segment for segment in path.split("/") if segment]
    if len(segments) < 3:
        raise SourceUserError(f"refusing {shown}: need <host>/<owner>/<repo> at the path's end")
    host, owner, repo = segments[-3].lower(), segments[-2], segments[-1].removesuffix(".git")
    if not _HOST_RE.fullmatch(host) or not _valid_segment(owner) or not _valid_segment(repo):
        raise SourceUserError(f"refusing {shown}: the path does not end in <host>/<owner>/<repo>")
    return f"{host}/{owner}/{repo}"


def _userinfo_free(url: str) -> str:
    """What a refusal may show of a URL holding '@': scheme and host only.

    Nothing between ``://`` and the last ``@`` is ever echoed; the host
    after it is shown only when it is a plain host name.
    """
    scheme, sep, rest = url.partition("://")
    host = re.split(r"[/:]", (rest if sep else url).rpartition("@")[2], maxsplit=1)[0].lower()
    shown = f"{scheme.lower()}://" if sep and _SCHEME_RE.fullmatch(scheme) else ""
    shown += f"{REDACTED_USERINFO}@"
    return shown + host if _HOST_RE.fullmatch(host) else shown + "..."


def _valid_segment(segment: str) -> bool:
    return bool(_SEGMENT_RE.fullmatch(segment)) and segment not in {".", ".."}
