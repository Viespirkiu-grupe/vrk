# For AI assistants

`https://vrk.viespirkiai.org/mcp` is a [Model Context
Protocol](https://modelcontextprotocol.io) server: an assistant such as Claude
can search the candidates and read their questionnaires by itself (issue
#223). It is read-only, needs no account, and gives what the site gives, from
the same files.

## Connecting

In a browser the same address is a page for people
(`frontend/src/pages/mcp.astro`), linked from the menu and the footer. It has
the steps, an example, and questions that Claude has answered through this
server; try a new one before adding it.

- **Claude:** Customize → Connectors → Add custom connector, on any plan; the
  free one holds a single such connector.
- **ChatGPT** (Business, Enterprise, Edu): Plugins → + → Add custom MCP server.
- **Claude Code:**

  ```bash
  claude mcp add --transport http vrk https://vrk.viespirkiai.org/mcp
  ```

- **Trying it locally:** `python3 scripts/serve_dashboard.py`, then
  `http://127.0.0.1:8791/mcp`.

## The tools

| Tool | Returns |
|---|---|
| `search_kandidatai` | people by any mix of name, election, nominator, municipality, constituency, office and outcome |
| `get_kandidatas` | a person and all their candidacies: nominator, outcome, votes, declared amounts in euro |
| `get_kandidato_anketa` | one questionnaire: the record's `normalized` part ([DATA_GUIDE.md](DATA_GUIDE.md)) |
| `get_rinkimai` | the elections, with their ids and how many stood and were elected |

- Descriptions and answers are in Lithuanian, like those of the Viešpirkiai
  server at `https://viespirkiai.org/mcp`.
- An election stands for its term, as on the page: `2020-seimo` includes the
  by-elections of that Seimas.
- A search says which nominators and municipalities its words matched: all of
  those are counted. A matched party's other predecessors and coalitions are
  named as not counted. Any spelling in `scraper/parties.json` finds its
  party.
- A search by outcome says how many candidacies met the other conditions but
  have no published result (`be_rezultatu`). `pastabos` says what the
  election's records leave out, and when a total of 0 only means that they do
  not have the field: a Seimas candidacy names no municipality.
- `null` means there is no answer: VRK published none, or the candidate gave
  none. It is neither „ne“ nor zero.
- Nearly every candidacy has its votes; the largest gap is the councils of
  1997, for which VRK published the lists' votes only. Where a candidate has
  none, the answer says that this is not a zero (`balsu_pastaba`); the reasons
  are in [CANDIDACIES.md](CANDIDACIES.md).
- Amounts that must not be compared carry a note (`pastabos`), with the
  page's reasons.
- A long questionnaire leaves its largest parts out and names them; ask for
  one with `dalis`. A list is cut to 100 rows, of donations the largest, and
  says out of how many.

## How it works

`scripts/serve_dashboard.py` hands `POST /mcp` to `scripts/mcp_server.py`. It
needs no other service and no packages. The first call reads the index's
tables and list, about 45 MB in memory; a rebuilt index is read again by
itself.

A GET is answered with the page, unless it asks for `text/event-stream`: that
is an older client looking for a stream of notifications, and 405 tells it
there is none.

It speaks revision 2026-07-28 of the protocol, which has no handshake, and
2025-11-25 and 2025-06-18, which most clients still use. It keeps no sessions
and opens no streams.

`/mcp` is the only address that accepts a request body: up to 64 KB of JSON,
with one plain `Content-Length` or, as .NET clients send it, chunked. The
connection closes after each answer. The reason is in `_guard` in
`serve_dashboard.py`.

One tool works at a time, because the page is served by the same process. A
call that waits five seconds for its turn is told to try again.

`tests/test_mcp_server.py` holds all of this, and `scripts/smoke_check.py`
asks the live site for a person through it.

To add a tool, write its function and its entry in `TOOLS`. Say what it does
and what its answer leaves out: the description is all the assistant knows.
