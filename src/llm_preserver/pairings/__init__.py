"""Pairings: which engine commit ran which archived model files (spec 0033).

A pairing lives at ``pairings/<owner>/<repo>/<YYYY-MM-DD>-<engine>[-N]/``
and holds ``pairing.json`` (the source of truth), a generated
``PAIRING.md``, and, from a later pass, ``patch.diff`` and ``files/``.
It is immutable once written: a changed route is a new pairing.

Submodules are imported directly (``llm_preserver.pairings.add``,
``.models``, ...), as in :mod:`llm_preserver.sources`; this package
re-exports only the file format.
"""

from .models import (
    PAIRING_SCHEMA_VERSION,
    PairingFile,
    PairingNewerError,
    PairingReadError,
    load_pairing,
)

__all__ = [
    "PAIRING_SCHEMA_VERSION",
    "PairingFile",
    "PairingNewerError",
    "PairingReadError",
    "load_pairing",
]
