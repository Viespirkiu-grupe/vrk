"""Read the corpus in several processes.

The builders and the gates each read all 113,073 records under `data/`, half
a minute of one core or more, and keep little of each. No record depends on
another, so the reading is shared out and only what was kept comes back, in
the order of the tasks: what is built does not depend on how many processes
built it.

A worker imports the script afresh. It needs a module-level function and
plain data, and it sees nothing the parent patched or loaded, so every
function with a `jobs` parameter defaults to 1, which stays in this process,
and only the scripts' `main()` asks for more.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

#: More than this and a laptop has nothing left for anybody else.
MAX_JOBS = 5
#: Records in one task of a builder: some 450 tasks, so nobody waits long for
#: the last one, and few enough that handing them over costs nothing.
CHUNK = 250
#: Below this many records the reading is over before the workers have started.
WORTH_SHARING = 2_000


def add_jobs_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--jobs",
        type=int,
        default=None,
        help=f"Processes to read the corpus with (default: one per core up to {MAX_JOBS}, or 1 for a few elections).",
    )


def record_count(election_dir: Path) -> int:
    """How many records an election holds, and so how long it takes to read."""
    return sum(name.endswith(".json") for name in os.listdir(election_dir)) if election_dir.is_dir() else 0


def jobs_for(data_root: Path, election_ids: Iterable[str] | None, asked: int | None) -> int:
    """How many processes to read these elections (or all) with: what `--jobs`
    says, or without it what pays off."""
    if asked is not None:
        return asked
    election_dirs = [data_root / eid for eid in election_ids] if election_ids else data_root.glob("*")
    worth_it = sum(map(record_count, election_dirs)) >= WORTH_SHARING
    return min(os.cpu_count() or 1, MAX_JOBS) if worth_it else 1


def record_chunks(election_dir: Path) -> Iterator[list[Path]]:
    """An election's records in reading order, CHUNK at a time."""
    paths = sorted(election_dir.glob("*.json"))
    for start in range(0, len(paths), CHUNK):
        yield paths[start : start + CHUNK]


def _end_with_parent() -> None:
    """A worker whose script is killed outright would wait for tasks for good."""
    parent = multiprocessing.parent_process()

    def watch() -> None:
        parent.join()
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


def pool_map(
    function: Callable[[Any], Any],
    tasks: Iterable[Any],
    jobs: int = 1,
    weight: Callable[[Any], int] | None = None,
) -> Iterator[Any]:
    """`function` over `tasks`, the results in the order of the tasks.

    `weight` says how long a task takes, for tasks that differ: the longest
    start first, so the largest election is not begun when the rest are done.
    """
    tasks = list(tasks)
    if min(jobs, len(tasks)) <= 1:
        yield from map(function, tasks)
        return
    order = list(range(len(tasks)))
    if weight is not None:
        order.sort(key=lambda i: -weight(tasks[i]))
    pool = ProcessPoolExecutor(max_workers=min(jobs, len(tasks)), initializer=_end_with_parent)
    try:
        futures = {i: pool.submit(function, tasks[i]) for i in order}
        for i in range(len(tasks)):
            yield futures.pop(i).result()
    finally:
        # A record that fails to read stops the run now, not after the rest.
        pool.shutdown(cancel_futures=True)
