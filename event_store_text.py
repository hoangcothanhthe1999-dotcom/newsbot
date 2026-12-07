"""Pure text-identity helpers for the EventStore (H6-MVP, spec §3.14 and §10.1).

No I/O. The alias lookup key is a *search key only*: the original alias text is always stored
unchanged next to it, and nothing here translates, transliterates or equates languages.
"""
from __future__ import annotations

import re
import unicodedata

ALIAS_KEY_VERSION = "alias-key-nfc-v1"

# Invisible formatting characters removed from the normalized KEY only (never from the original):
# soft hyphen, zero-width space, word joiner, BOM/zero-width no-break space, bidi direction marks.
# ZWJ (U+200D) and ZWNJ (U+200C) are deliberately kept: they change the written form in Khmer,
# Persian, Indic scripts and emoji sequences.
_INVISIBLE: dict[int, str | int | None] = dict.fromkeys(
    (0x00AD, 0x200B, 0x2060, 0xFEFF, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E)
)

# Structural BCP-47 check (language[-script][-region][-variant...]); it does not consult the IANA
# registry, and it does not map between tags: "km" and "khm" are accepted but stay different.
_BCP47 = re.compile(
    r"^[A-Za-z]{2,3}(?:-[A-Za-z]{4})?(?:-(?:[A-Za-z]{2}|[0-9]{3}))?(?:-(?:[0-9A-Za-z]{5,8}|[0-9][0-9A-Za-z]{3}))*$"
)
# ISO 15924 script code: four letters, first upper case (Khmr, Thai, Latn, Hans, Hant, ...).
_SCRIPT = re.compile(r"^[A-Z][a-z]{3}$")


def normalize_alias_key(alias: str) -> str:
    """Unicode NFC, invisible formatting characters removed, whitespace collapsed."""
    if not isinstance(alias, str):
        raise TypeError("alias must be text")
    text = unicodedata.normalize("NFC", alias).translate(_INVISIBLE)
    text = unicodedata.normalize("NFC", " ".join(text.split()))
    if not text:
        raise ValueError("alias is empty after normalization")
    return text


def validate_language_tag(value: str, field: str = "language") -> str:
    if not isinstance(value, str) or not _BCP47.fullmatch(value):
        raise ValueError(f"{field} must be a BCP-47 language tag, got {value!r}")
    return value


def validate_script(value: str, field: str = "script") -> str:
    if not isinstance(value, str) or not _SCRIPT.fullmatch(value):
        raise ValueError(f"{field} must be an ISO 15924 script code such as Khmr, Thai, Latn, Hans, Hant; got {value!r}")
    return value
