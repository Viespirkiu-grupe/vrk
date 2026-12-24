"""VRK's own verified data-entry errors in the declarations, by candidacy.

The stored value is byte-faithful to the page, and the page itself is wrong:
each entry here was re-traced to the retained HTML in `samples-full/` and
fails an internal consistency check of its own declaration (issue #97). They
would dominate any ranking, so a reader of the money flags them -- the
candidacy table as `quality_flags: saltinio-klaida`, the person index as `me`
-- and never drops or corrects them. An outlier that is merely large
(Karbauskis's 16.4M, Romanov's 52M) is not here: big and consistent is data.

Nineteen year-end totals of the 1997 and 2000 forms are here because they are
an amount near the year-start one with a digit too many or the decimal point
lost, while the same form declares nothing acquired or earned that comes near
the difference. The scan that listed them is not a gate rule, since wealth can
grow tenfold (scripts/value_plausibility.py says why the pair is not checked).
Left out for want of proof are the ones a round purchase would explain as well
-- 33,212 to 333,212 Lt (piskinas-almantas-86422), or 6,731 to 66,731 Lt
(sabatauskas-julius, whose next form opens at 53,762) -- and start figures of
one or two digits and noughts, such as 46,000 to 460,000 Lt.
"""

from __future__ import annotations

from typing import NamedTuple


class SourceError(NamedTuple):
    #: The keys of `turto-ir-pajamu-deklaracijos` whose figure is the error.
    fields: tuple[str, ...]
    why: str


YEAR_END = ("turtas-ir-pinigines-lesos-metu-pabaigoje",)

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
        YEAR_END,
        "the page prints year-end wealth 355,397,021 Lt against 3,553 Lt at the"
        " start of the year and zero declared income",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "liubinas-kestutis"): SourceError(
        YEAR_END,
        "year-end wealth 31,131,650 Lt against 3,131,650 Lt at the start, 0 Lt acquired and 16,232 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "sukeliene-vale"): SourceError(
        YEAR_END,
        "year-end wealth 741,173 Lt against 74,173 Lt at the start, 0 Lt acquired and 468 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "valickiene-nijole-anzelma"): SourceError(
        YEAR_END,
        "year-end wealth 240,850 Lt against 24,085 Lt at the start, 0 Lt acquired and 918 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "lauciuviene-aldona"): SourceError(
        YEAR_END,
        "year-end wealth 175,920 Lt against 17,592 Lt at the start, 0 Lt acquired and 664 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "guziene-nijole"): SourceError(
        YEAR_END,
        "year-end wealth 138,790 Lt against 13,879 Lt at the start, 0 Lt acquired and 844 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "ciuroviene-romute"): SourceError(
        YEAR_END,
        "year-end wealth 27,540 Lt against 2,754 Lt at the start, 0 Lt acquired and 952 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "kadys-vytautas-89469"): SourceError(
        YEAR_END,
        "year-end wealth 19,947,449 Lt against 214,141.49 Lt at the start, 2,242 Lt acquired and 88,143.16 Lt earned; 199,474.49 without its decimal point",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "sabeckis-vytautas-88854"): SourceError(
        YEAR_END,
        "year-end wealth 4,008,984 Lt against 45,000 Lt at the start, 33,666 Lt acquired and 35,756.27 Lt earned; 40,089.84 without its decimal point",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "karklius-eugenijus-91157"): SourceError(
        YEAR_END,
        "year-end wealth 2,230,620 Lt against 246,468 Lt at the start, 0 Lt acquired and 8,151 Lt earned; his form of the same October opens at 223,062",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "umbrasas-jonas-91208"): SourceError(
        YEAR_END,
        "year-end wealth 2,025,650 Lt against 202,565 Lt at the start, 0 Lt acquired and 0 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "petraitiene-dalia-91135"): SourceError(
        YEAR_END,
        "year-end wealth 1,177,100 Lt against 117,710 Lt at the start, 0 Lt acquired and 0 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "masauskas-rimantas-87564"): SourceError(
        YEAR_END,
        "year-end wealth 1,169,121.96 Lt against 116,912.96 Lt at the start, 0 Lt acquired and 0 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "franckaitis-romualdas-91190"): SourceError(
        YEAR_END,
        "year-end wealth 457,440 Lt against 45,744 Lt at the start, 0 Lt acquired and 11,488.62 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "antanaitiene-anna-91186"): SourceError(
        YEAR_END,
        "year-end wealth 362,750 Lt against 36,275 Lt at the start, 0 Lt acquired and 8,837.12 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "vasiliauskas-bronius-91133"): SourceError(
        YEAR_END,
        "year-end wealth 187,970 Lt against 18,797 Lt at the start, 0 Lt acquired and 0 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "satiene-dangira-91254"): SourceError(
        YEAR_END,
        "year-end wealth 125,520 Lt against 12,552 Lt at the start, 0 Lt acquired and 6,133 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "kucevicius-alfonsas-90333"): SourceError(
        YEAR_END,
        "year-end wealth 109,878 Lt against 10,987.80 Lt at the start, 0 Lt acquired and 12,934 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "kazlovas-valentinas-89883"): SourceError(
        YEAR_END,
        "year-end wealth 69,840 Lt against 6,984 Lt at the start, 0 Lt acquired and 14,814.23 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "eigelis-jonas-84068"): SourceError(
        YEAR_END,
        "year-end wealth 64,921 Lt against 649.21 Lt at the start, 0 Lt acquired and 23,747 Lt earned",
    ),
}
