"""Lithuanian personal codes (asmens kodas) in text, found and masked (issue #251).

VRK's pages carry a few hundred: some it printed itself, some a declarant
typed into a free-text field. Nobody meant to publish them, so the public
release masks each one, in whatever field it stands. There is deliberately no
list of fields: a list would miss the next one.

A code is eleven digits: a century-and-sex digit (1-6), a birth date
(YYMMDD), a serial number and a check digit. Requiring a real date *and* the
check digit is what tells one from a phone number, an account or a document
number. Two exceptions, both measured on the corpus:

* Latvian company numbers (40003…, 40103…, 40203…) read as women born in March
  1900-1902, so one in ten passes. They are left alone: nobody here is that old.
* A code mistyped on the page fails the check and is still somebody's. One
  written right after "a. k." is masked as it stands, with ten digits too.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

#: What a code becomes. As long as the code, and safe inside a URL.
MASK = "x" * 11

_ELEVEN_DIGITS = re.compile(r"(?<!\d)[1-6]\d{10}(?!\d)")
_LABELLED = re.compile(r"(?i)(?<!\w)a\.\s*k\.\s*:?\s*(\d{10,11})(?!\d)")
_LATVIAN_COMPANY = re.compile(r"40[012]03")
#: A file hash can hold eleven digits that pass by chance, and changing one
#: would break the checksum it is there for.
_HASH = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{32,}(?![0-9A-Za-z])")

_CENTURY = {"1": 1800, "2": 1800, "3": 1900, "4": 1900, "5": 2000, "6": 2000}
_WEIGHTS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 1)
_SECOND_WEIGHTS = (3, 4, 5, 6, 7, 8, 9, 1, 2, 3)


def is_personal_code(digits: str) -> bool:
    """Whether eleven digits hold a real date and the right check digit, and
    are not a Latvian company's number."""
    if len(digits) != 11 or not (digits.isascii() and digits.isdigit()) or digits[0] not in _CENTURY:
        return False
    if _LATVIAN_COMPANY.match(digits):
        return False
    try:
        date(_CENTURY[digits[0]] + int(digits[1:3]), int(digits[3:5]), int(digits[5:7]))
    except ValueError:
        return False
    numbers = [int(digit) for digit in digits]
    check = sum(n * w for n, w in zip(numbers, _WEIGHTS)) % 11
    if check == 10:
        check = sum(n * w for n, w in zip(numbers, _SECOND_WEIGHTS)) % 11 % 10
    return check == numbers[10]


def mask_text(text: str) -> tuple[str, int]:
    """`text` with every personal code masked, and how many there were."""
    found = {m.span() for m in _ELEVEN_DIGITS.finditer(text) if is_personal_code(m[0])}
    if found:
        hashes = [m.span() for m in _HASH.finditer(text)]
        found = {span for span in found if not any(start <= span[0] < end for start, end in hashes)}
    found |= {m.span(1) for m in _LABELLED.finditer(text)}
    for start, end in sorted(found, reverse=True):
        text = text[:start] + MASK + text[end:]
    return text, len(found)


def mask_value(value: Any) -> tuple[Any, int]:
    """A JSON value with every code in it masked, keys and numbers included.
    Lists and dicts are changed in place."""
    if isinstance(value, str):
        return mask_text(value) if len(value) >= 11 else (value, 0)
    if isinstance(value, int) and not isinstance(value, bool):
        return (MASK, 1) if is_personal_code(str(value)) else (value, 0)
    masked = 0
    if isinstance(value, list):
        for index, child in enumerate(value):
            value[index], count = mask_value(child)
            masked += count
    elif isinstance(value, dict):
        for key, child in value.items():
            value[key], count = mask_value(child)
            masked += count
        if any(len(key) >= 11 and mask_text(key)[1] for key in value):
            entries = [(mask_text(key), child) for key, child in value.items()]
            value.clear()
            for (key, count), child in entries:
                value[key] = child
                masked += count
    return value, masked
