"""Names a Windows (SMB) file server will not store as typed.

``CON``, ``PRN``, ``AUX``, ``NUL``, ``COM1``-``COM9`` and ``LPT1``-``LPT9``
are reserved device names on Windows, with or without an extension and
in any case. An archive served over SMB may store such a name but list
it under a mangled short name (``aux`` listed as ``AHY9U3~9``), so a
walk of the directory no longer matches what the tool wrote. Spec
0038's live check hit this with the stored-aux directory, which is now
``recipe/auxiliary/``. ``admit`` refuses a reserved name wherever the
owner chooses a path in the archive: a ``--store-aux`` or ``--config``
base name, any segment of an ``--output`` archived path, and the NAME of
``@NAMESPACE/NAME`` (``@NAMESPACE`` starts with ``@``, so it never is
one). Hub-derived paths (``owner/repo`` directories, pulled file names,
license copies into a version) are not checked yet (TODO.md, "Reserved
Windows names").

Only device names are listed. A Linux CIFS client mounted with
``mapposix`` (the default) remaps the characters Windows forbids
(``? : | *`` and a trailing dot or space) so they round-trip; it does
not remap reserved device names.
"""

# Source: "Naming Files, Paths, and Namespaces" (Win32 apps), Naming
# Conventions, https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file
# (page updated_at 2025-04-11), retrieved 2026-12-13. Microsoft Learn docs
# content, CC BY 4.0 (the license is Microsoft Learn's; the page text does
# not state it). Only the list of names is used. The page lists CON, PRN,
# AUX, NUL, COM1-COM9, LPT1-LPT9 and the superscript COM¹-COM³, LPT¹-LPT³,
# and says a name followed by an extension (NUL.txt, NUL.tar.gz) is
# equivalent to the bare name. COM0 and LPT0 are not on it.
_DIGITS = [str(digit) for digit in range(1, 10)] + ["\u00b9", "\u00b2", "\u00b3"]
_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{digit}" for digit in _DIGITS}
    | {f"lpt{digit}" for digit in _DIGITS}
)


def is_windows_reserved(name: str) -> bool:
    """Whether a file or directory base name is a reserved Windows device name.

    Args:
        name: A base name, with or without an extension.

    Returns:
        True when the part before the first dot, lowercased, is a
        reserved device name (``aux``, ``Con.txt``, ``com1.gguf``).
    """
    return name.split(".", 1)[0].lower() in _DEVICE_NAMES


RESERVED_PATH_DETAIL = (
    "is a reserved Windows device name (con, prn, aux, nul, com1-9, lpt1-9, any extension), "
    "which an SMB file server lists under a mangled name; choose another name"
)
