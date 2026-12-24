"""Declared figures that another figure of the same form contradicts.

The stored value is byte-faithful to the page, and the page contradicts
itself: each entry was re-traced to the retained HTML in `samples-full/`
(issue #97). Such figures would dominate any ranking, so a reader of the
money flags them -- the candidacy table as `quality_flags: saltinio-klaida`,
the person index as `me` -- and never drops or corrects them. The form proves
that two of its figures cannot both be right and not always which one is
wrong, so nothing built on this list may say more than that. An outlier that
is merely large (Karbauskis's 16.4M, Romanov's 52M) is not here: big and
consistent is data.

Three kinds, all on the 1996-2000 forms:

* **a total income** many times what the wages and the wealth beside it allow;
* **wages** above the total income they are a part of, where the tax agrees
  with the total. Tax is 11-47% of the wages after tax on nine forms in ten
  of 2000, and 0.1-7% on these. The parser refuses the lower total, so the
  wages are what `deklaruotos_pajamos` reads. The other 37 forms with wages
  above a printed total are not here: the tax agrees with the wages, or proves
  neither;
* **a year-end wealth** near the year-start one with a digit too many or the
  decimal point lost, while the form declares nothing acquired or earned that
  comes near the difference. The scan that listed them is not a gate rule,
  since wealth can grow tenfold (scripts/value_plausibility.py says why the
  pair is not checked).

Left out of the third kind for want of proof:

* what a round purchase would explain as well -- 33,212 to 333,212 Lt
  (piskinas-almantas-86422), or 6,731 to 66,731 Lt (sabatauskas-julius, whose
  next form opens at 53,762);
* start figures of one or two digits and noughts, such as 46,000 to 460,000;
* 31,912 to 755,000 Lt with 60,000 acquired and 57,331 earned
  (simaitis-kestutis-91136);
* 649.21 to 64,921 Lt (eigelis-jonas-84068) and 10,987.80 to 109,878 Lt
  (kucevicius-alfonsas-90333): every other amount on the two forms is in whole
  litas, so the start figure is the odd one and the year-end may be right.
"""

from __future__ import annotations

from typing import NamedTuple


class SourceError(NamedTuple):
    #: The keys of `turto-ir-pajamu-deklaracijos` whose figure is contradicted.
    fields: tuple[str, ...]
    why: str


YEAR_END = ("turtas-ir-pinigines-lesos-metu-pabaigoje",)
WAGES = ("gautos-pajamos-darbo-santykiu",)

#: (election id, candidateId) -> what the declaration contradicts.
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
    ("2000-seimo", "gecevicius-kestutis"): SourceError(
        ("gautos-pajamos",),
        "the page prints income 1,396,159 Lt against 13,961.59 Lt employment income with the same tax, 7,080.11 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "paliakas-juozapas-91090"): SourceError(
        WAGES,
        "wages 8,112,436 Lt against a total income of 96,295.36 Lt, with tax 39,505.47 Lt on the wages and 45,702.47 Lt on the total",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "zukas-julius-antanas-92877"): SourceError(
        WAGES,
        "wages 332,772 Lt against a total income of 41,486.22 Lt, with tax 14,084.70 Lt on the wages and 17,437 Lt on the total",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "kebeikis-henrikas-adolfas-91835"): SourceError(
        WAGES,
        "wages 330,505.90 Lt against a total income of 33,050.90 Lt, with the same tax, 15,309.24 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "vainauskas-jonas-94828"): SourceError(
        WAGES,
        "wages 296,100 Lt against a total income of 2,961 Lt, with the same tax, 242 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "puplauskas-vytautas-adolfas-91651"): SourceError(
        WAGES,
        "wages 223,333.70 Lt against a total income of 38,964.96 Lt, with the same tax, 10,221.26 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "audickas-albertas-87527"): SourceError(
        WAGES,
        "wages 153,087.51 Lt against a total income of 25,308.51 Lt, with the same tax, 6,064.41 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "tverskis-jonas-92496"): SourceError(
        WAGES,
        "wages 124,960 Lt against a total income of 18,190 Lt, with the same tax, 8,159 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "vaitkeviciene-roma-89417"): SourceError(
        WAGES,
        "wages 105,854 Lt against a total income of 10,585 Lt, with the same tax, 4,163 Lt",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "ledzius-vytautas-91677"): SourceError(
        WAGES,
        "wages 74,696.39 Lt against a total income of 7,469.39 Lt, with the same tax, 3,135.91 Lt",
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
    ("2000-kovo-19-savivaldybiu-tarybu", "kazlovas-valentinas-89883"): SourceError(
        YEAR_END,
        "year-end wealth 69,840 Lt against 6,984 Lt at the start, 0 Lt acquired and 14,814.23 Lt earned",
    ),
    ("1997-kovo-23-savivaldybiu-tarybu", "sakenas-bernardas"): SourceError(
        YEAR_END,
        "year-end wealth 281,458 Lt against 27,926 Lt at the start, 0 Lt acquired and 4,380 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "murza-adomas-julius-91236"): SourceError(
        YEAR_END,
        "year-end wealth 2,245,930 Lt against 236,241 Lt at the start, 2,300 Lt acquired and 98,988 Lt earned",
    ),
    ("2000-kovo-19-savivaldybiu-tarybu", "simaitiene-janina-91189"): SourceError(
        YEAR_END,
        "year-end wealth 67,570 Lt against 6,575 Lt at the start, 0 Lt acquired and 0 Lt earned",
    ),
}
