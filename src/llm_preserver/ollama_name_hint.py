"""A recovery hint for a rejected repo id that is shaped like an Ollama name.

Someone who runs models through Ollama pastes ``name:tag`` or
``hf.co/OWNER/REPO:TAG`` into ``pull``. The hub's validator refuses
both; this module names the command that does what they meant. It reads
no Ollama store and knows nothing of its layout (spec 0040 removed the
store reader): the hint is derived from the typed text alone.

The name grammar ``[registry/][namespace/]model[:tag]`` is an
external-authority fact. Source: github.com/ollama/ollama
``types/model/name.go`` (fetched in-session 2026-07-31; Ollama is
MIT-licensed, consulted not copied). Citation carried over from the
removed ``ollama_layout`` module.
"""

import re

from llm_preserver.hub_discovery import looks_like_repo_id

# Ollama's own name alphabet, first character alphanumeric: a leading
# dash would put a flag-shaped token into pasteable output. Every token
# echoed into a hint is validated against it, never merely quoted.
_SAFE_COMPONENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

_HF_REGISTRY_PREFIX = "hf.co/"

# An Ollama name is [registry/][namespace/]model[:tag].
_MAX_NAME_SEGMENTS = 3


def ollama_shape_hint(raw_id: str) -> str | None:
    """A recovery hint when a rejected repo id is Ollama-shaped.

    Detection only, on an id the hub's validator already refused: the
    id is never rewritten, and every token echoed into a pasteable
    command is validated against Ollama's name alphabet first. A
    component outside it means no hint at all.

    Args:
        raw_id: The repo id exactly as the user typed it.

    Returns:
        A hint naming the deterministic recovery command, or None when
        the id is not Ollama-shaped (or unsafe to echo). Never raises.
    """
    base, colon, tag = raw_id.partition(":")
    if base.startswith(_HF_REGISTRY_PREFIX):
        repo_id = base.removeprefix(_HF_REGISTRY_PREFIX)
        if "/" not in repo_id or not looks_like_repo_id(repo_id):
            return None
        translation = (
            "hint: this is Ollama's hf.co pull syntax — the direct equivalent is: "
            f"llm-preserver pull {repo_id}"
        )
        if not colon:
            return translation
        if not _SAFE_COMPONENT_RE.fullmatch(tag):
            return None
        return f"{translation} --include '*{tag}*' (the tag names the quantization)"
    if not colon:
        return None
    segments = base.split("/")
    if (
        not base
        or len(segments) > _MAX_NAME_SEGMENTS
        or not all(_SAFE_COMPONENT_RE.fullmatch(part) for part in [*segments, tag])
    ):
        return None
    return (
        f"hint: '{raw_id}' looks like an Ollama model name, which has no direct "
        f"Hugging Face equivalent — search the hub by name: llm-preserver discover "
        f"{segments[-1]}"
    )
