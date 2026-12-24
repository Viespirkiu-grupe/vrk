"""Start the site image over a tiny corpus and smoke-check it.

    docker build -t vrk . && python3 tests/check_image.py vrk

What .github/workflows/build-image.yml runs on an image before pushing it. The
corpus is synthetic_repo's two records and one portrait. The index is built
inside the container, as docs/DEPLOY.md has it built on the server, and
scripts/smoke_check.py asks the running server the rest. It needs Docker and
Python 3.8+; the container and its files are removed afterwards.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import synthetic_repo  # noqa: E402

SMOKE_CHECK = Path(__file__).resolve().parents[1] / "scripts" / "smoke_check.py"


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def wait_for(url: str, seconds: float = 30) -> None:
    """Return when the URL answers, or after `seconds`: the smoke check says the rest."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=5).close()
            return
        except OSError:
            time.sleep(0.2)


def check(image: str, root: Path) -> int:
    synthetic_repo.make_corpus(root)
    # The mounts, the user and the init of compose.sample.yml.
    options = ["--init", "--user", f"{os.getuid()}:{os.getgid()}"]
    for name, mode in (("data", ":ro"), ("portraits", ":ro"), ("dashboard", "")):
        options += ["-v", f"{root / name}:/app/{name}{mode}"]
    # The reviewed merges name people of the real corpus, and the builder
    # refuses one that matches nobody.
    overrides = root / "overrides.json"
    overrides.write_text('{"decisions": []}')
    mount = f"{overrides}:/app/scraper/person_overrides.json:ro"
    print(docker("run", "--rm", *options, "-v", mount, image, "python", "scripts/build_person_index.py"), flush=True)

    container = docker("run", "-d", "-p", "127.0.0.1::8080", *options, image)
    code = 1
    try:
        base = "http://" + docker("port", container, "8080").splitlines()[0]
        wait_for(base + "/people-version.json")
        code = subprocess.run([sys.executable, str(SMOKE_CHECK), base]).returncode
        return code
    finally:
        if code:
            subprocess.run(["docker", "logs", container])
        docker("rm", "-f", container)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", help="a local image, e.g. vrk")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        return check(args.image, Path(tmp).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
