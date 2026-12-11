"""The secret scan's pattern table (spec 0033 criterion 5).

Prefix rules recognise a token by its published prefix and a body of
at least some length; the floors are deliberately lower than any exact
length a source gives, because the scan has no override flag and must
not miss a longer or newer variant (spec External references). The
rules that need a key or header around the value (``Authorization:
Bearer``, a secret-named key's value) live in
:mod:`llm_preserver.pairings.secret_scan`, which also defines what a
non-trivial value is.

Every pattern is matched against text whose shell quoting has been
removed and whose backslash-newline continuations have been joined.
No pattern, and no finding built from one, ever carries a value.
"""

import re
from dataclasses import dataclass

_START = r"(?<![A-Za-z0-9])"
"""A token starts where no letter or digit precedes it (``=``, space, quote)."""


@dataclass(frozen=True)
class SecretPattern:
    """One prefix rule.

    Attributes:
        kind: What the match looks like, as named in a refusal.
        regex: The compiled pattern.
        hints: Lowercase literals, one of which a line must hold for the
            pattern to be tried (a fast pre-filter; empty means always).
    """

    kind: str
    regex: re.Pattern[str]
    hints: tuple[str, ...]


def _rule(kind: str, pattern: str, hints: tuple[str, ...], flags: int = 0) -> SecretPattern:
    return SecretPattern(kind, re.compile(pattern, flags), hints)


# Hugging Face: https://huggingface.co/docs/hub/security-tokens,
# retrieved 2026-12-11, no license stated: user tokens start "hf_", OAuth
# tokens "hf_oauth_"; no length or alphabet is published. Organization
# API tokens "api_org_" come from gitleaks' huggingface-organization-api-token
# rule (https://raw.githubusercontent.com/gitleaks/gitleaks/master/config/gitleaks.toml,
# retrieved 2026-12-11, MIT, Copyright (c) 2019 Zachary Rice), which gives
# 34 letters for both; the floor here is 30 letters or digits.
_HUGGING_FACE = [
    _rule("a Hugging Face OAuth token", _START + r"hf_oauth_[A-Za-z0-9]{30,}", ("hf_oauth_",)),
    _rule("a Hugging Face token", _START + r"hf_[A-Za-z0-9]{30,}", ("hf_",)),
    _rule("a Hugging Face organization token", _START + r"api_org_[A-Za-z0-9]{30,}", ("api_org_",)),
]

# GitHub: https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github,
# retrieved 2026-12-11, no license stated: ghp_ (classic PAT), github_pat_
# (fine-grained PAT), gho_ (OAuth), ghu_ (App user), ghs_ (installation),
# ghr_ (refresh); since 2026-04-27 some ghs_ tokens are the stateless
# ghs_<appid>_<jwt> form, so no fixed body length is assumed. gitleaks'
# github-* rules (source and license as above) give 36 characters for the
# short prefixes and 82 word characters for github_pat_; the floors here
# are 30 and 40.
_GITHUB = [
    _rule(
        "a GitHub fine-grained token", _START + r"github_pat_[A-Za-z0-9_]{40,}", ("github_pat_",)
    ),
    _rule("a GitHub installation token", _START + r"ghs_[0-9]+_[A-Za-z0-9_.-]{30,}", ("ghs_",)),
    _rule("a GitHub token", _START + r"gh[pousr]_[A-Za-z0-9]{30,}", ("gh",)),
]

# OpenAI and Anthropic: gitleaks' openai-api-key, anthropic-api-key and
# anthropic-admin-api-key rules (source and license as above). openai:
# sk-proj-/sk-svcacct-/sk-admin- with 58 or 74 characters either side of
# the "T3BlbkFJ" marker, and legacy sk- + 20 + marker + 20. anthropic:
# sk-ant-api03- or sk-ant-admin01- + 93 characters + "AA". Adapted with
# floors: a prefixed OpenAI key needs 40 body characters (marker not
# required), and an Anthropic key any api/admin version number and 40.
_OPENAI_MARKER = "T3Blbk" + "FJ"
_API_VENDORS = [
    _rule("an OpenAI API key", _START + r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}", ("sk-",)),
    _rule(
        "an OpenAI API key",
        _START + r"sk-[A-Za-z0-9]{20,}" + _OPENAI_MARKER + r"[A-Za-z0-9]{20,}",
        ("sk-",),
    ),
    _rule(
        "an Anthropic API key",
        _START + r"sk-ant-(?:api|admin)[0-9]+-[A-Za-z0-9_-]{40,}",
        ("sk-ant-",),
    ),
]

# AWS: https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html,
# retrieved 2026-12-11, no license stated: AKIA (access key) and ASIA
# (temporary STS access key) among the unique-id prefixes. gitleaks'
# aws-access-token rule (source and license as above) adds A3T?, ABIA and
# ACCA and gives 16 of [A-Z2-7] after the prefix; 16 is a floor here.
_AWS = [
    _rule(
        "an AWS access key id",
        _START + r"(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16,}",
        ("a3t", "akia", "asia", "abia", "acca"),
    ),
]

# PEM: RFC 7468 section 3, https://www.rfc-editor.org/rfc/rfc7468,
# retrieved 2026-12-11, IETF Trust (code components under the Simplified
# BSD License): the pre-encapsulation boundary is five hyphens, "BEGIN",
# one space, the label, five hyphens; private-key labels are in sections
# 10-11. gitleaks' private-key rule (source and license as above) widens
# the label to any [ A-Z0-9_-] prefix and an optional " BLOCK", case
# ignored, which also covers RSA, EC and OPENSSH keys. The BEGIN line
# alone is enough: a key's body is never needed to refuse it.
_PRIVATE_KEY = [
    _rule(
        "a private key block",
        r"-{5}BEGIN[ A-Z0-9_-]{0,100}PRIVATE[ ]KEY(?:[ ]BLOCK)?-{5}",
        ("begin",),
        re.IGNORECASE,
    ),
]

PREFIX_PATTERNS: tuple[SecretPattern, ...] = (
    *_HUGGING_FACE,
    *_GITHUB,
    *_API_VENDORS,
    *_AWS,
    *_PRIVATE_KEY,
)
"""Every prefix rule, most specific first within a vendor."""
