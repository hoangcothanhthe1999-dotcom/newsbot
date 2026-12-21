"""Pure text-identity helpers for the EventStore (H6-MVP, spec §3.14 and §10.1).

No I/O. The alias lookup key is a *search key only*: the original alias text is always stored
unchanged next to it, and nothing here translates, transliterates or equates languages.
"""
from __future__ import annotations

import re
import unicodedata

from event_store_bcp47_data import (
    EXTLANG,
    GRANDFATHERED,
    LANGUAGE,
    REGION,
    REGISTRY_FILE_DATE,
    REPLACED,
    SCRIPT,
    VARIANT,
)

ALIAS_KEY_VERSION = "alias-key-nfc-v1"

# Invisible formatting characters removed from the normalized KEY only (never from the original):
# soft hyphen, zero-width space, word joiner, BOM/zero-width no-break space, bidi direction marks.
# ZWJ (U+200D) and ZWNJ (U+200C) are deliberately kept: they change the written form in Khmer,
# Persian, Indic scripts and emoji sequences.
_INVISIBLE: dict[int, str | int | None] = dict.fromkeys(
    (0x00AD, 0x200B, 0x2060, 0xFEFF, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E)
)

# BCP-47 (RFC 5646) validity against the IANA Language Subtag Registry snapshot in
# event_store_bcp47_data (File-Date in REGISTRY_FILE_DATE). Policy on top of RFC "valid": one code
# per language, so subtags that are deprecated or have a Preferred-Value (including every extlang)
# are refused with the preferred code in the message. Tags are compared case-insensitively and
# stored as given; nothing here maps or equates two different valid tags (km and km-KH stay apart).
# Not checked: variant Prefix fields and the contents of -u-/-t- extensions (their own registries).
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


def _replaced(kind: str, code: str) -> str | None:
    preferred = REPLACED.get(f"{kind}:{code}")
    if preferred is None:
        return None
    noun = "tag" if kind in {"grandfathered", "redundant"} else "subtag"
    return f"{kind} {noun} {code!r} is deprecated" + (f"; use {preferred!r}" if preferred else "")


def language_tag_problem(value: str) -> str | None:
    """Why ``value`` is not an acceptable BCP-47 tag, or None when it is."""
    if not isinstance(value, str) or not value or not value.isascii():
        return "not an ASCII language tag"
    low = value.lower()
    if low in GRANDFATHERED:
        return _replaced("grandfathered", low)
    redundant = _replaced("redundant", low)
    if redundant:
        return redundant
    parts = low.split("-")
    if any(not part.isalnum() for part in parts):
        return "malformed (empty or non-alphanumeric subtag)"
    if parts[0] == "x":
        return None if len(parts) > 1 and all(len(p) <= 8 for p in parts[1:]) else "malformed private-use tag"
    language, i = parts[0], 1
    if not language.isalpha() or not (2 <= len(language) <= 3 or 5 <= len(language) <= 8):
        return f"malformed primary language subtag {language!r}"
    if language not in LANGUAGE:
        return f"primary language subtag {language!r} is not registered"
    problem = _replaced("language", language)
    if problem:
        return problem
    if i < len(parts) and len(parts[i]) == 3 and parts[i].isalpha():
        if parts[i] in EXTLANG:
            return f"extended language subtag {parts[i]!r}; use {parts[i]!r} as the primary language subtag"
        return f"unknown subtag {parts[i]!r}"
    if i < len(parts) and len(parts[i]) == 4 and parts[i].isalpha():
        if parts[i] not in SCRIPT:
            return f"script subtag {parts[i]!r} is not registered"
        problem = _replaced("script", parts[i])
        if problem:
            return problem
        i += 1
    if i < len(parts) and ((len(parts[i]) == 2 and parts[i].isalpha()) or (len(parts[i]) == 3 and parts[i].isdigit())):
        if parts[i] not in REGION:
            return f"region subtag {parts[i]!r} is not registered"
        problem = _replaced("region", parts[i])
        if problem:
            return problem
        i += 1
    variants: set[str] = set()
    while i < len(parts) and (5 <= len(parts[i]) <= 8 or (len(parts[i]) == 4 and parts[i][0].isdigit())):
        if parts[i] not in VARIANT:
            return f"variant subtag {parts[i]!r} is not registered"
        if parts[i] in variants:
            return f"duplicate variant {parts[i]!r}"
        problem = _replaced("variant", parts[i])
        if problem:
            return problem
        variants.add(parts[i])
        i += 1
    singletons: set[str] = set()
    while i < len(parts) and len(parts[i]) == 1 and parts[i] != "x":
        if parts[i] in singletons:
            return f"duplicate extension singleton {parts[i]!r}"
        singletons.add(parts[i])
        i += 1
        start = i
        while i < len(parts) and 2 <= len(parts[i]) <= 8:
            i += 1
        if i == start:
            return f"empty extension {parts[i - 1]!r}"
    if i < len(parts) and parts[i] == "x":
        i += 1
        start = i
        while i < len(parts) and len(parts[i]) <= 8:
            i += 1
        if i == start:
            return "empty private-use section"
    if i != len(parts):
        return f"unexpected subtag {parts[i]!r}"
    return None


def validate_language_tag(value: str, field: str = "language") -> str:
    problem = language_tag_problem(value)
    if problem:
        raise ValueError(
            f"{field} must be a valid BCP-47 language tag (IANA registry {REGISTRY_FILE_DATE}): {problem}; got {value!r}"
        )
    return value


def validate_script(value: str, field: str = "script") -> str:
    if not isinstance(value, str) or not _SCRIPT.fullmatch(value) or value.lower() not in SCRIPT:
        raise ValueError(f"{field} must be an ISO 15924 script code such as Khmr, Thai, Latn, Hans, Hant; got {value!r}")
    return value
