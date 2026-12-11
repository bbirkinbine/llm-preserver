"""``pair test``: run a declared script offline against a pairing (spec 0035).

The script runs once under bubblewrap with the network denied
(:mod:`.sandbox`, :mod:`.masks`, :mod:`.probe`), its output is judged
against one declared match rule (:mod:`.run`), and the result is
written into the pairing's ``tests/`` directory (:mod:`.store`).

Submodules are imported directly (``llm_preserver.loadtest.run``, ...).
Nothing here is named ``test_*`` or ``Test*``, so pytest never collects
it.
"""
