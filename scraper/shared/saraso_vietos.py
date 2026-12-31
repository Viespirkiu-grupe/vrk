"""Who got a list's seats because of the voters (issue #231).

A party hands its list in in one order. Voters mark the people they prefer,
VRK publishes the final order, and the list's seats follow that one. Here the
same number of seats is given out by the party's order instead, and the two
answers are compared.

    1. N is the number of people elected *from the list*.
    2. Whoever won another way -- a constituency, the mayor's office -- is
       taken out: they need no list seat in either order.
    3. So is whoever was not elected although their final place is above the
       last seated one. They could not take the seat, whatever the order.
    4. The first N of the rest, in the party's order, would have got the seats.

The first N of the rest by the *final* order are the people marked as
elected, in every list of the corpus. So a list has as many people who got a
seat because of the voters as people who missed one.

The final order is VRK's own and is never rebuilt from the votes: it is not
always the vote order. In the 2000 Seimas election 8 seats would move.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Hashable, Iterable

from scraper.shared.kandidatura import ROLE_COUNCIL

#: The final order starts here. In 1996 voters marked for and against, and in
#: 1997 they could not mark anybody.
FIRST_YEAR = "2000"

#: Neither order gives this person a seat of a list that won some.
NO_SEAT = 0
#: Both orders do.
SEAT_EITHER_WAY = 1
#: Only the voters' order does.
SEAT_BY_VOTERS = 2
#: Only the party's order does.
SEAT_LOST_BY_VOTERS = 3
#: Not compared: passed over when the seats were given out, or seated later in
#: another member's place.
LEFT_OUT = 4

#: The people who are LEFT_OUT, each looked up. The build reports anybody else
#: (scripts/build_person_index.py), because the page must not say that voters
#: took a seat from somebody who could not take it.
REVIEWED_LEFT_OUT = {
    # Took Kazimira Prunskienė's seat after the vote: the record says so.
    ("2004-ep", "gintaras-didziokas"),
    # Died before the second round.
    ("2016-seimo", "juras-pozela"),
    # Fourth in the final order of a list with five seats, and not seated.
    ("2016-seimo", "kestas-komskis"),
}


def list_seat(record: dict[str, Any]) -> bool:
    """Was this person elected from a party's list, and not another way?

    `isrinktas` comes first: 48 wins of March 2015 were declared void, and
    their records still name the seat.
    """
    root = record.get("kandidatavimas")
    if not isinstance(root, dict) or root.get("isrinktas") is not True:
        return False
    if root.get("isrinktasKaip") in ("daugiamandate", ROLE_COUNCIL):
        return True
    # 2019 and 2023 name no seat and mark each office apart. One person, in
    # Visaginas in 2023, is marked in both: they keep the list seat.
    council = root.get("tarybosNarys")
    return isinstance(council, dict) and council.get("elected") is True


def is_replacement(record: dict[str, Any]) -> bool:
    """Seated after the vote in place of another member, not by the vote."""
    root = record.get("kandidatavimas")
    return isinstance(root, dict) and bool(root.get("pakeiteNari"))


def seat_changes(people: list[dict[str, Any]]) -> list[int | None]:
    """One answer per person of one list: a constant above, or None.

    Each of `people` has `party` and `final`, their places in the two orders,
    `seat` (`list_seat`), `elected` (to anything) and `replacement`. None is
    for a list that won no seat and for a person without a final place: they
    were struck off the list, mostly before the vote, and could take no seat.
    """
    answers: list[int | None] = [None] * len(people)
    ranked = [i for i, p in enumerate(people) if p["party"] is not None and p["final"] is not None]
    seated = {i for i in ranked if people[i]["seat"] and not people[i]["replacement"]}
    if not seated:
        return answers
    last = max(people[i]["final"] for i in seated)
    rest = []
    for i in ranked:
        person = people[i]
        answers[i] = NO_SEAT
        if person["replacement"] or (not person["elected"] and person["final"] < last):
            answers[i] = LEFT_OUT
        elif i in seated or not person["elected"]:
            rest.append(i)
    by_party = set(sorted(rest, key=lambda i: people[i]["party"])[: len(seated)])
    for i in rest:
        if i in seated:
            answers[i] = SEAT_EITHER_WAY if i in by_party else SEAT_BY_VOTERS
        elif i in by_party:
            answers[i] = SEAT_LOST_BY_VOTERS
    return answers


def mark_lists(people: Iterable[tuple[Hashable, dict[str, Any]]]) -> None:
    """Set `change` on every person, `people` being (list, person) pairs."""
    lists: dict[Hashable, list[dict[str, Any]]] = defaultdict(list)
    for key, person in people:
        lists[key].append(person)
    for members in lists.values():
        for person, change in zip(members, seat_changes(members)):
            person["change"] = change
