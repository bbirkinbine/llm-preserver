"""Engine sources: bare git repos kept inside the archive (spec 0031).

``sources/`` holds one bare repo per declared upstream at
``sources/<host>/<owner>/<repo>.git`` and the ``sources.json`` that
declares them. Fetches never prune and never touch the tool's own
``refs/llm-preserver/`` namespace. Every git call goes through
:mod:`llm_preserver.sources.git`, the one safe runner.

Submodules are imported directly (``llm_preserver.sources.add``,
``.sync``, ``.listing``, ...); this package re-exports nothing so that
importing one piece never drags in the rest.
"""
