# Deploying vrk.viespirkiai.org

The site is one Docker container, with a Cloudflare tunnel in front.

## First time

On the server, with Docker, `gh` and `python3`:

1. **Get the code.**

   ```bash
   git clone https://github.com/Viespirkiu-grupe/vrk && cd vrk
   ```

2. **Get the data** from the latest
   [release](https://github.com/Viespirkiu-grupe/vrk/releases). This writes
   `data/` and `portraits/`.

   ```bash
   gh release download corpus-YYYY-MM-DD --clobber --pattern 'vrk-corpus.sqlite.gz' --pattern 'vrk-web-portraits.tar'
   tar -xf vrk-web-portraits.tar
   python3 scripts/unpack_corpus.py vrk-corpus.sqlite.gz --no-photos --compact --prune --web-portraits vrk-web-portraits.tar
   ```

   `--prune` deletes the records and portraits an older release had and this
   one does not, so that a person removed from the release leaves the site
   too. It prints each one. The script needs only Python's standard library:
   there is nothing to install.

   Releases after `corpus-2026-10-24` also have the database as
   `vrk-corpus.sqlite.xz`, a third of the size. Name it in both commands
   instead.

3. **Copy the settings.** Then check `.env`: the user ID in it must be able
   to read `data/` and `portraits/` and write `dashboard/`.

   ```bash
   cp compose.sample.yml compose.yml && cp .env.sample .env
   ```

4. **Create the Docker network** the tunnel and the site share.

   ```bash
   docker network create proxy
   ```

5. **Build the person index** from `data/` into `dashboard/`.

   ```bash
   docker compose run --rm vrk-app python scripts/build_person_index.py
   ```

6. **Start the site.**

   ```bash
   docker compose up -d
   ```

   The image is pulled from `ghcr.io/viespirkiu-grupe/vrk`. If the pull is
   refused, the package is still private: make it public in its GitHub
   settings, or run `docker login ghcr.io`.

7. **Point the Cloudflare tunnel** at `http://vrk-app:8080`.

## Updating

```bash
git pull --ff-only
docker compose pull
docker compose run --rm vrk-app python scripts/build_person_index.py
docker compose up -d
python3 scripts/smoke_check.py https://vrk.viespirkiai.org
```

The index is rebuilt because its format belongs to the code: a new page
cannot read an old index. An unchanged one costs a minute and no visitor's
cache. The last command checks the live site and prints what failed, if
anything.

For a new corpus, repeat step 2 first.

A `compose.yml` copied before December 2026 lacks the `init` and `logging`
lines of `compose.sample.yml`; copy them over.

## Rolling back

Every push to main whose tests pass builds an image tagged with its commit.
In `compose.yml`, set `image:` to an older one, e.g.
`ghcr.io/viespirkiu-grupe/vrk:sha-1a2b3c4`, then let that image build the
index it can read, and start it:

```bash
docker compose run --rm vrk-app python scripts/build_person_index.py
docker compose up -d
```

Without the first command an older page meets a newer index and shows no data.
`smoke_check.py` goes with the code it came with: run the older commit's.

## Cloudflare

Add one cache rule (Caching → Cache Rules):

- **When:** the path starts with `/people`.
- **Then:** Eligible for cache, Edge TTL "use cache-control header", Browser
  TTL "respect origin".

CSS, JS and portraits are cached without a rule. JSON is not, so the index
files need it. Old data is never served: the page asks for them by content
hash (`?v=…`), and the one it asks for without, `people-version.json`, says
`no-cache`, which the rule respects.

To check the rule, run this twice. The second run should print
`cf-cache-status: HIT`.

```bash
v=$(curl -s https://vrk.viespirkiai.org/people-version.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["list"])')
curl -sI "https://vrk.viespirkiai.org/people-list.json?v=$v" | grep -i cf-cache-status
```

Don't add a "Cache Everything" rule. It would serve old pages after an
update.

## Access

Code and releases: [Viespirkiu-grupe](https://github.com/Viespirkiu-grupe).
Server and Cloudflare: [Viespirkiai](https://github.com/Viespirkiai).
