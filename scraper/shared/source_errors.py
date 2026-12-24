"""VRK's own verified data-entry errors in the declarations, by candidacy.

The stored value is byte-faithful to the page, and the page itself is wrong:
each entry here was re-traced to the retained HTML in `samples-full/` and
fails an internal consistency check of its own declaration (issue #97). They
would dominate any ranking, so a reader of the money flags them -- the
candidacy table as `quality_flags: saltinio-klaida`, the person index as `me`
-- and never drops or corrects them. An outlier that is merely large
(Karbauskis's 16.4M, Romanov's 52M) is not here: big and consistent is data.
"""

from __future__ import annotations

from typing import NamedTuple


class SourceError(NamedTuple):
    #: The keys of `turto-ir-pajamu-deklaracijos` whose figure is the error.
    fields: tuple[str, ...]
    why: str


#: (election id, candidateId) -> what is wrong with the declaration.
SOURCE_ERRORS: dict[tuple[str, str], SourceError] = {
    ("2000-kovo-19-savivaldybiu-tarybu", "budrys-kazimieras-algirdas-89555"): SourceError(
        ("gautos-pajamos",),
        "the page prints income 334,017,647.47 Lt against 11,283.19 Lt employment"
        " income and 66,034.57 Lt year-end wealth on the same form",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "pilipaviciene-stefa-93146"): SourceError(
        ("gautos-pajamos",),
        "the page prints income 172,087,745.59 Lt against 13,896.77 Lt employment"
        " income and 19,900 Lt wealth at both ends of the year",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "korotajeva-nina"): SourceError(
        ("turtas-ir-pinigines-lesos-metu-pabaigoje",),
        "the page prints year-end wealth 355,397,021 Lt against 3,553 Lt at the"
        " start of the year and zero declared income",
    ),
}
