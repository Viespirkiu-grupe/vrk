"""Turn a released corpus database back into `data/`.

`README.md` and `docs/DATA_GUIDE.md` offer the release as the alternative to a
27-hour scrape, and until issue #156 nothing in the repository could read one:
`grep -rn 'vrk-corpus.sqlite|candidacies.csv.gz|vrk.sqlite' scripts/ scraper/
dashboard/` named those files only in the two writers. Every other script
reads `data/`, and the dashboard fetches one record file per person. So the
download was a dead end — the assets existed, and the corpus they came from
could not be reassembled from them.

This is the return path. `vrk-corpus.sqlite` holds one row per record with
the whole envelope in it, and the `vrk-photos-N.sqlite` parts downloaded
beside it hold the portraits (issue #130), so:

    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz            # -> ./data
    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz --into /tmp/corpus
    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz 2016-seimo # one election
    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz --no-photos
    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz --photos ~/Downloads
    python scripts/unpack_corpus.py vrk-corpus.sqlite.gz --compact --prune # a server's

writes `data/<election-id>/<record-file>.json`, the election's
`anomalies.jsonl`, and every portrait sidecar the records name, in the same
layout a scrape produces. After it, `scripts/build_person_index.py` and
`scripts/build_candidacy_table.py` both run against the unpacked tree.

The `.gz`, the `.xz` and a plain `.sqlite` all do. A compressed one is
unpacked to a temporary file among the election directories, 2.4 GB for the
whole corpus, which is removed at the end. A run that was killed leaves its
copy there; the next one replaces it.

**What the release no longer holds.** A person's record is dropped from the
next release when they ask for it (DATA_TERMS.md), but unpacking over an older
tree writes files and removes none, and `build_person_index.py` reads every
`*.json` it finds. So the records on disk that the database lacks are reported
and the script exits non-zero; `--prune` deletes them and their portraits, and
prints each one. Without it nothing is ever deleted: on a scraper's own
machine `data/` may be ahead of the release. Naming elections looks inside
those alone. An election the database lacks altogether goes only when
`scraper/elections.json` has no entry for it either: a release holds every
registered one, so otherwise it is newer than the release, not removed.

`tar -xf vrk-web-portraits.tar` removes no picture either. `--web-portraits`
with that tar's name, once it is unpacked, treats the pictures it does not
list the same way.

**What comes back.** Under the `full` profile, the corpus: same records, same
key order, same bytes. Verified on a real election — a `full` build of
`2019-prezidento` unpacked into an empty directory and `diff -r` against
`data/2019-prezidento` reports nothing, records, portraits and the anomaly
file alike. (The database stores the JSON compact and `write_json` writes it
back at the scraper's own two-space indent, which is what makes the files
identical rather than merely equivalent. `--compact` leaves the indent out:
a third less disk and the same JSON, for a server that only reads it.) An
*empty* `anomalies.jsonl` — "scraped, nothing to report" — comes back too:
the elections that had one are named in the database's `meta` table, because
no anomaly row can carry that.

Under the `public` profile the redacted paths are *absent*, not nulled, which
is what `MANIFEST.json`'s `redaction` block lists; the tree is then a real
corpus minus those values, and every gate but the re-parse one runs on it.

A portrait's bytes come from the part the corpus database's `photos` row
names, looked for beside the database or under `--photos`; a release built
before issue #130 (schema 1) carried them in the database itself, and reads
the same. An election whose portraits sit in a part that is not at hand is
refused, naming the part, rather than unpacked without them -- `--no-photos`
is how to ask for the records alone. A record whose portrait was a URL the
fetch never reached has no sidecar to write, exactly as in the corpus it was
built from.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import lzma
import os
import shutil
import sqlite3
import sys
import tarfile
import zlib
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_distribution import reconstruct_record  # noqa: E402
from build_person_index import load_registry  # noqa: E402
from scraper.shared.files import PORTRAIT_KEYS, write_json  # noqa: E402

REGISTRY = Path(__file__).resolve().parents[1] / "scraper" / "elections.json"
ANOMALIES_NAME = "anomalies.jsonl"
PHOTOS_DIR = "photos"

#: The directory inside vrk-web-portraits.tar, unpacked beside `data/`.
WEB_PORTRAITS_DIR = "portraits"

#: How a release's database is compressed, by its suffix.
COMPRESSED = {".gz": gzip.open, ".xz": lzma.open}

#: The decompressed copy, while the script runs.
COPY_NAME = ".unpacking.sqlite"


@contextmanager
def plain_database(database: Path, into: Path) -> Iterator[Path]:
    """A database SQLite can open: the file itself, or a decompressed copy
    that is gone afterwards. The copy goes into the output directory, which
    has to be writable and roomy anyway, under one fixed name: a dropped ssh
    session ends the script before it can clean up, and copies named at
    random would pile up unseen at 2.4 GB each."""
    opener = COMPRESSED.get(database.suffix)
    if opener is None:
        yield database
        return
    into.mkdir(parents=True, exist_ok=True)
    copy = into / COPY_NAME
    copy.unlink(missing_ok=True)
    try:
        try:
            with opener(database, "rb") as packed, open(copy, "xb") as plain:
                shutil.copyfileobj(packed, plain, 1024 * 1024)
        except (EOFError, gzip.BadGzipFile, zlib.error, lzma.LZMAError) as error:
            raise SystemExit(f"{database} does not decompress ({error}). Download it again.") from error
        yield copy
    finally:
        copy.unlink(missing_ok=True)


def read_meta(connection: sqlite3.Connection) -> dict[str, str]:
    """The database's own account of itself, or {} for one built before #156."""
    try:
        return {key: value for key, value in connection.execute("SELECT key, value FROM meta")}
    except sqlite3.OperationalError:
        return {}


class PhotoSource:
    """Where a portrait's bytes are.

    In the `vrk-photos-N.sqlite` part the corpus database's `photos` row
    names (schema 2, issue #130), or in that row's own `data` column for a
    release built before the parts existed (schema 1, `corpus-2026-08-30`).
    """

    def __init__(self, connection: sqlite3.Connection, directory: Path) -> None:
        self.connection = connection
        self.directory = directory
        columns = {row[1] for row in connection.execute("PRAGMA table_info(photos)")}
        self.inline = "data" in columns
        self._parts: dict[str, sqlite3.Connection] = {}

    def missing_parts(self, election_ids: list[str]) -> list[str]:
        """The parts these elections' portraits need that are not at hand."""
        if self.inline or not election_ids:
            return []
        marks = ", ".join("?" * len(election_ids))
        needed = [
            row[0]
            for row in self.connection.execute(
                "SELECT DISTINCT p.part FROM records r JOIN photos p ON p.sha256 = r.photo_sha256"
                f" WHERE r.election_id IN ({marks}) ORDER BY p.part",
                election_ids,
            )
        ]
        return [name for name in needed if not (self.directory / name).is_file()]

    def fetch(self, digest: str) -> sqlite3.Row | None:
        """(data, stripped, stripped_sha256) of one image, or None."""
        query = "SELECT data, stripped, stripped_sha256 FROM photos WHERE sha256 = ?"
        if self.inline:
            return self.connection.execute(query, (digest,)).fetchone()
        located = self.connection.execute("SELECT part FROM photos WHERE sha256 = ?", (digest,)).fetchone()
        if located is None:
            return None
        return self._part(located[0]).execute(query, (digest,)).fetchone()

    def _part(self, name: str) -> sqlite3.Connection:
        if name not in self._parts:
            part = sqlite3.connect(self.directory / name)
            part.row_factory = sqlite3.Row
            self._parts[name] = part
        return self._parts[name]

    def close(self) -> None:
        for part in self._parts.values():
            part.close()
        self._parts = {}


def photo_reference(record: dict) -> str | None:
    """The `photos/<name>` the record points at, or None.

    Both spellings the corpus uses (`photoSrc` everywhere,
    `photoUrl` in the 1996-1999 archive family) and both places it can sit:
    `rawData.profile` and `normalized.profilis.nuotrauka`.
    """
    profile = (record.get("rawData") or {}).get("profile") or {}
    for key in PORTRAIT_KEYS:
        value = profile.get(key)
        if isinstance(value, str) and value.startswith(f"{PHOTOS_DIR}/"):
            return value
    value = ((record.get("normalized") or {}).get("profilis") or {}).get("nuotrauka")
    if isinstance(value, str) and value.startswith(f"{PHOTOS_DIR}/"):
        return value
    return None


def remove(path: Path, root: Path) -> bool:
    """Delete one file and say so, unless a symlink led out of `root` to it."""
    if not path.parent.resolve().is_relative_to(root.resolve()):
        return False
    path.unlink()
    print(f"removed {path}")
    return True


def stale_records(election_dir: Path, kept: set[str]) -> Iterator[tuple[Path, dict]]:
    """The records in `election_dir` that are not in `kept`.

    A record names its directory as its `electionId`. Any other JSON is not
    this script's to report, and above all not to delete: the output directory
    is whatever the caller said it is.
    """
    for path in sorted(election_dir.glob("*.json")):
        if path.name in kept:
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("electionId") == election_dir.name:
            yield path, record


def clear_stale(
    election_dir: Path, into: Path, kept: set[str], kept_photos: set[str], prune: bool, counts: Counter[str]
) -> list[str]:
    """Report the election's records the database lacks or, with `prune`,
    delete them. Returns the ones still there."""
    left: list[str] = []
    for path, record in stale_records(election_dir, kept):
        if not prune:
            counts["stale"] += 1
            left.append(f"{election_dir.name}/{path.name}: not in the database")
            continue
        stale = {path: "removed"}
        reference = photo_reference(record)
        if reference and reference not in kept_photos and Path(reference).parent == Path(PHOTOS_DIR):
            if (election_dir / reference).is_file():
                # The portrait first: were the run to stop between the two,
                # the next would still find it through the record.
                stale = {election_dir / reference: "photos_removed", **stale}
        for target, count in stale.items():
            if remove(target, into):
                counts[count] += 1
            else:
                left.append(f"{target}: not in the database, and not removed: a symlink leads out of {into}")
    return left


def listed_portraits(tar_path: Path) -> set[str]:
    """The `.webp` names in the release's vrk-web-portraits.tar."""
    prefix = f"{WEB_PORTRAITS_DIR}/"
    with tarfile.open(tar_path) as tar:
        names = {name[len(prefix):] for name in tar.getnames() if name.startswith(prefix) and name.endswith(".webp")}
    # A whole tar ends in two empty blocks. tarfile reads one cut off between
    # two members without a word, and --prune would drop every later picture.
    with open(tar_path, "rb") as handle:
        handle.seek(-1024, os.SEEK_END)
        whole = not any(handle.read())
    if not whole or not names:
        raise SystemExit(f"{tar_path} is cut off or holds no web portraits. Download it again.")
    return names


def clear_stale_portraits(directory: Path, listed: set[str], prune: bool, counts: Counter[str]) -> list[str]:
    """`clear_stale` for the web portraits. Returns what is still wrong.

    File by file, never by putting a new directory in the old one's place:
    the site's container has this very directory mounted (compose.sample.yml)
    and would serve the old one until it restarts.
    """
    on_disk = {path.name for path in directory.glob("*.webp")}
    root = directory.parent
    left: list[str] = []
    for name in sorted(on_disk - listed):
        if not prune:
            counts["stale"] += 1
            left.append(f"{directory / name}: not in the release's tar")
        elif remove(directory / name, root):
            counts["web_portraits_removed"] += 1
        else:
            left.append(f"{directory / name}: not in the release's tar, and not removed: a symlink leads out of {root}")
    if listed - on_disk:
        left.append(f"{directory}/ lacks {len(listed - on_disk)} portrait(s) of the tar: unpack it there first")
    return left


def unpack(
    database: Path,
    into: Path,
    election_ids: list[str] | None = None,
    *,
    photos_dir: Path | None = None,
    with_photos: bool = True,
    compact: bool = False,
    prune: bool = False,
) -> tuple[Counter[str], list[str]]:
    """Write the database's records under `into`. Returns (counts, problems).

    Portraits are read from the parts in `photos_dir`, by default the
    database's own directory; `with_photos=False` writes the records alone.
    `compact` writes them without the scraper's indent. A record under `into`
    that the database lacks is a problem, or with `prune` is deleted.
    """
    layout = {"indent": None, "separators": (",", ":")} if compact else {}
    counts: Counter[str] = Counter()
    problems: list[str] = []
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    photos = PhotoSource(connection, photos_dir or database.parent)
    try:
        # Which elections had an `anomalies.jsonl` at build time, empty or
        # not: an empty one says "scraped, nothing to report" and no file at
        # all says nothing, so the two are kept apart.
        meta = read_meta(connection)
        had_anomaly_file = set(filter(None, meta.get("anomalyFiles", "").split(",")))
        try:
            connection.execute("SELECT 1 FROM records LIMIT 1")
        except sqlite3.OperationalError as error:
            raise SystemExit(
                "no `records` table — this is not a corpus database."
                " The release's `vrk-corpus.sqlite` is the one that carries the"
                f" records ({error})"
            ) from error

        available = [row[0] for row in connection.execute("SELECT DISTINCT election_id FROM records ORDER BY 1")]
        if not available:
            raise SystemExit("the `records` table is empty: there is nothing to unpack")
        wanted = election_ids or available
        unknown = sorted(set(wanted) - set(available))
        if unknown:
            raise SystemExit(
                f"the database holds no records for: {', '.join(unknown)}."
                f" It carries {len(available)} election(s)."
            )

        if with_photos:
            missing = photos.missing_parts(wanted)
            if missing:
                raise SystemExit(
                    f"the portraits of these elections are in {', '.join(missing)},"
                    f" which {'is' if len(missing) == 1 else 'are'} not in {photos.directory}."
                    " Download the part(s) beside the database, name their directory with"
                    " --photos, or pass --no-photos to unpack the records alone."
                )

        for election_id in wanted:
            election_dir = into / election_id
            election_dir.mkdir(parents=True, exist_ok=True)
            kept: set[str] = set()
            kept_photos: set[str] = set()
            for row in connection.execute(
                "SELECT * FROM records WHERE election_id = ? ORDER BY candidate_id", (election_id,)
            ):
                record = reconstruct_record(row)
                write_json(election_dir / row["record_file"], record, **layout)
                counts["records"] += 1
                kept.add(row["record_file"])
                reference = photo_reference(record)
                if reference:
                    kept_photos.add(reference)

                if not with_photos:
                    counts["photos_skipped"] += bool(row["photo_sha256"])
                    continue
                digest = row["photo_sha256"]
                if reference is None:
                    if digest:
                        problems.append(
                            f"{election_id}/{row['candidate_id']}: a photo row with no"
                            " `photos/…` reference in the record"
                        )
                    continue
                if not digest:
                    problems.append(
                        f"{election_id}/{row['candidate_id']}: names {reference} and the"
                        " database holds no photo for it"
                    )
                    continue
                blob = photos.fetch(digest)
                if blob is None:
                    problems.append(f"{election_id}/{row['candidate_id']}: photo {digest[:12]}… is not in the database")
                    continue
                actual = hashlib.sha256(blob["data"]).hexdigest()
                if actual != blob["stripped_sha256"]:
                    problems.append(
                        f"{election_id}/{row['candidate_id']}: photo bytes hash {actual[:12]}…,"
                        f" the row says {blob['stripped_sha256'][:12]}…"
                    )
                    continue
                target = election_dir / reference
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob["data"])
                counts["photos"] += 1
                counts["photos_stripped"] += int(blob["stripped"])

            events = [
                row[0]
                for row in connection.execute(
                    "SELECT event_json FROM anomalies WHERE election_id = ?", (election_id,)
                )
            ]
            if events or election_id in had_anomaly_file:
                (election_dir / ANOMALIES_NAME).write_text(
                    "\n".join(events) + "\n" if events else "", encoding="utf-8"
                )
                counts["anomalies"] += len(events)
                counts["anomaly_files"] += 1
            counts["elections"] += 1
            problems += clear_stale(election_dir, into, kept, kept_photos, prune, counts)

        if not election_ids and not meta.get("subset"):
            # The whole archive, so an election it lacks is stale entirely.
            registered = {entry["id"] for entry in load_registry(REGISTRY)}
            for election_dir in sorted(p for p in into.iterdir() if p.is_dir() and p.name not in available):
                if election_dir.name in registered:
                    # No full build lacks a registered election
                    # (build_distribution.py refuses it), so none dropped this
                    # one: it was scraped after the release, or the database
                    # is a subset from before `meta` said so.
                    if any(stale_records(election_dir, set())):
                        problems.append(
                            f"{election_dir}/: left alone. The database lacks an election that"
                            " scraper/elections.json has, so it is older than the election or a subset"
                        )
                    continue
                removed_before = counts["removed"]
                problems += clear_stale(election_dir, into, set(), set(), prune, counts)
                if counts["removed"] > removed_before and not any(election_dir.glob("*.json")):
                    # Its log names the same people, and the index builder
                    # takes an empty directory for an election.
                    if (election_dir / ANOMALIES_NAME).is_file():
                        remove(election_dir / ANOMALIES_NAME, into)
                    for directory in (election_dir / PHOTOS_DIR, election_dir):
                        with suppress(OSError):
                            directory.rmdir()
    finally:
        photos.close()
        connection.close()
    return counts, problems


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "database", type=Path, help="vrk-corpus.sqlite from a release: as .gz, as .xz or already unpacked."
    )
    parser.add_argument(
        "election_id", nargs="*", help="Elections to write. Defaults to every one the database holds."
    )
    parser.add_argument(
        "--into",
        type=Path,
        default=Path("data"),
        help="Where the election directories go. Defaults to ./data.",
    )
    parser.add_argument(
        "--photos",
        type=Path,
        default=None,
        help="Directory holding the vrk-photos-N.sqlite parts. Defaults to the database's own.",
    )
    parser.add_argument(
        "--no-photos",
        action="store_true",
        help="Unpack the records and anomaly logs only; write no portrait sidecars.",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Write the records without indentation, about 1.3 GB less for the whole corpus."
        " Every script here parses the JSON, so all of them read such a tree; it is only"
        " no longer byte-identical to a scraped one.",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Delete the records the database does not hold, with their portraits, and print"
        " each. Without it they are reported and the script exits non-zero.",
    )
    parser.add_argument(
        "--web-portraits",
        type=Path,
        metavar="TAR",
        help=f"The release's vrk-web-portraits.tar, already unpacked: treat the {WEB_PORTRAITS_DIR}/*.webp"
        " beside the output directory that it does not list as --prune says.",
    )
    args = parser.parse_args()

    if not args.database.is_file():
        print(f"No such file: {args.database}", file=sys.stderr)
        return 2

    listed = listed_portraits(args.web_portraits) if args.web_portraits else None
    with plain_database(args.database, args.into) as database:
        return run(args, database, listed)


def run(args: argparse.Namespace, database: Path, listed: set[str] | None) -> int:
    """The unpacking itself, from a `database` SQLite can open."""
    connection = sqlite3.connect(database)
    try:
        meta = read_meta(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()
    if meta:
        print(
            f"{args.database.name}: schema {meta.get('schemaVersion', version or '?')},"
            f" profile {meta.get('profile', '?')}, built {meta.get('builtAt', '?')}"
            f" at {meta.get('buildCommit', '?')}"
        )
    else:
        print(
            f"{args.database.name}: no `meta` table — a build from before issue #156,"
            " so what profile it is and what it was built from are not recorded",
            file=sys.stderr,
        )
    if meta.get("profile") == "public":
        print(
            "  the public profile: the redacted paths are absent from these records,"
            " so this tree is the archive less those values (MANIFEST.json lists them)"
        )

    counts, problems = unpack(
        database,
        args.into,
        args.election_id or None,
        photos_dir=args.photos or args.database.parent,
        with_photos=not args.no_photos,
        compact=args.compact,
        prune=args.prune,
    )
    if listed is not None:
        problems += clear_stale_portraits(args.into.parent / WEB_PORTRAITS_DIR, listed, args.prune, counts)
    print(
        f"wrote {counts['records']} record(s) across {counts['elections']} election(s)"
        f" into {args.into}/"
        + (f", {counts['photos']} portrait(s)" if counts["photos"] else "")
        + (f" ({counts['photos_stripped']} with metadata stripped)" if counts["photos_stripped"] else "")
        + (f", {counts['photos_skipped']} portrait(s) not written (--no-photos)" if counts["photos_skipped"] else "")
        + (f", {counts['anomalies']} anomaly event(s)" if counts["anomalies"] else "")
        + (f"; removed {counts['removed']} record(s) the database lacks" if counts["removed"] else "")
        + (f" and {counts['photos_removed']} portrait(s)" if counts["photos_removed"] else "")
        + (f"; removed {counts['web_portraits_removed']} web portrait(s)" if counts["web_portraits_removed"] else "")
    )
    if counts["stale"]:
        print(
            f"{counts['stale']} file(s) here are not in the release."
            " If they were removed from it, --prune deletes them.",
            file=sys.stderr,
        )
    for problem in problems[:20]:
        print(f"    {problem}", file=sys.stderr)
    if len(problems) > 20:
        print(f"    ... and {len(problems) - 20} more", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
