# AskSkySea

An MCP server that gives an AI agent **safe, read-only access** to my local PostgreSQL database `skysea`
(OpenSky flights + AIS ship data, 2026-09-22 .. 2026-10-25, UTC), plus an **eval** that measures
whether the agent's answers are correct.

Built as a learning project, step by step: server and guardrails, evals, prompt-injection tests,
MCP features (resources, prompts, elicitation, HTTP), and a small client of my own.

## How it works

```
 Claude Code (host + MCP client) <--stdio (JSON-RPC)--> server   --SQL-->  PostgreSQL 17 "skysea"
          |                                             (Python)            user agent_ro (read-only)
          +---- question + tool list ----> model (Claude) decides which tool to call
```

- The model never touches the database. It asks for a tool call; Claude Code runs it on this PC
  and passes the result back.
- Default transport is **stdio**: Claude Code starts the server as a child process. No network port is opened.
  Optional: `--http` (lesson 4, see below).

## Safety (defence in depth)

| Layer | What |
|---|---|
| Database | user `agent_ro`: SELECT grants on `gold` + `bi` only, `default_transaction_read_only = on`, 10 s `statement_timeout`, 3 connections max, timezone UTC. Password in pgpass, never in code. |
| Server | SQL parsed with `sqlglot`: exactly one statement, must be a query, no write/DDL nodes (also inside CTEs), only schema-qualified tables from `gold`/`bi`. |
| Output | max 200 rows per call; every call logged to `logs/queries.jsonl`. Rejections return `isError = true`. |

Tested attacks (all blocked): `DROP`, `DELETE`, two statements, system table, unqualified table,
`DELETE` hidden in a CTE, `SELECT INTO`, 12 s `pg_sleep`.

## Two server versions

| | `server.py` (round A) | `roundB/server_b.py` (round B, **in use**) |
|---|---|---|
| Tools | `list_tables`, `describe_table`, `run_query` | the same 3 + `airport_ranking`, `port_ranking`, `port_calls_summary`, `emergency_summary`, `top_days` |
| Descriptions | `gold` tables only | + `roundB/bi_comments.sql` on all 11 `bi` views (units, UTC, filters, traps) |

## Eval results (2026-11-28)

Each question ran in a **fresh** `claude -p` process with only this MCP server loaded and all
built-in tools off (the agent cannot read the answer key). Answer keys checked by hand in DBeaver.

| Set | Server | Correct | Seconds / question | Tool calls / question |
|---|---|---|---|---|
| 10 base questions | A: 3 tools | 10/10 | 19.1 | 4.2 |
| 10 base questions | B: 8 tools + descriptions | 10/10 | 11.7 | 1.6 |
| 5 hard questions (held out) | A: 3 tools | 5/5 | 20.0 | 4.6 |
| 5 hard questions (held out) | B: 8 tools + descriptions | 5/5 | 13.2 | 2.6 |
| **All 15** | **A** | **15/15** | **19.4** | **4.3** |
| **All 15** | **B** | **15/15** | **12.2** (-37 %) | **1.9** (-56 %) |

Findings:
- Specific tools made answers **faster, not more correct** - the 3 general tools were already accurate
  because the `gold` tables carry good column comments.
- The agent **beat the answer key twice**: Q12 (Boeing 201 aircraft via the ICAO type list; my key used
  a registry field with 49 blanks) and Q15 (question did not say "seagoing"; both readings accepted).
  Corrections are documented in `evals/answer_key_hard.sql`.
- First round A scored 0/10 because of a **runner bug** (a newline in the prompt; `claude` is a `.CMD`
  on Windows and `cmd.exe` cuts the command at a newline). Kept as `results/round_A_broken_runner.json`.
- Timezone matters: in a Europe/Berlin session (DBeaver default) Q11 and Q14 give different numbers
  than in UTC. The data is defined in UTC.

Limits: one run per question, so seconds carry roughly +/-3 s noise; round B's tools were designed after
seeing the 10 base questions (the 5 hard questions were not used for tool design).

### Ready-made server for comparison (2026-11-29)

Same 15 questions, same runner, same `agent_ro` login, but with **DBHub 1.6.1** (Bytebase, MIT, `npm`)
instead of my server: 2 generic tools (`execute_sql` read-only, `search_objects`), no server instructions.
Config `readymade/dbhub.toml` (no password); run `evals\run_eval.py R dbhub questions.json`.

| All 15 questions | Correct (graded by hand) | Seconds / question | Tool calls / question |
|---|---|---|---|
| R: DBHub (ready-made) | **7/15** + 2 partly right | 21.1 | 3.7 |
| A: my 3 generic tools | 15/15 | 19.4 | 4.3 |
| B: my 8 tools + descriptions | 15/15 | **12.2** | **1.9** |

- DBHub's SQL was fine; it used **other definitions**: all traffic instead of jet-speed flights (Q1, Q2,
  Q8, Q9, Q14), a looser "complete day" (Q11), the registry free text for manufacturers (Q12: 156, not
  201), cut-off stays kept in the median (Q4: 11.75 h, not 11.2 h). It even said "includes jet and slower
  traffic" - it just did not know that this project excludes them.
- Probable reason (not proven): my server's instructions tell the agent to read the table comments, and
  `list_tables` returns them; DBHub ran with the same comments in the database but has no such hint.
- Speed: DBHub is about as fast as my generic round A; the gain to 12.2 s comes from the specific tools.
- Auto-score said 8/15; hand grading changed 3 answers (Q13 right despite 11.17 h rounding; Q12 + Q14
  "passed" with the wrong figures). Details in `results/round_R*.json`.
- DBHub's read-only mode blocked `DELETE` and `SELECT 1; DROP ...`; `agent_ro` stopped a 12 s `pg_sleep`.

Takeaway: a ready-made server is quick to set up and fine for exploring; a small custom server carries
**the project's definitions**, which is what makes the numbers right and fast.

### Speed experiments (2026-11-29)

All with `server_b.py`, 15 questions, one run each. The runner now records model time (`api_s`),
tokens and cost per question; `EVAL_MODEL` / `EVAL_EFFORT` pick the model; server `http` = a server
that is already running (warm); `ASKSKYSEA_SCHEMA_HINT=1` puts a ~1,600-token map of every table and
its columns into the server instructions.

| Run | Correct | Seconds / question | of which model | Tool calls |
|---|---|---|---|---|
| Round A (3 generic tools, Opus) | 15/15 | 19.4 | - | 4.3 |
| B, Opus (default) | 15/15 | 12.2 | 8.1 | 2.0 |
| B, Opus, effort low | 15/15 | 12.2 | 7.3 | 1.9 |
| B, Haiku | 13/15 | 11.6 | 5.2 | 2.7 |
| B, Sonnet | 15/15 | 9.0 | 4.8 | 1.9 |
| B, Sonnet, warm (HTTP) | 15/15 | 7.9 | 3.9 | 1.9 |
| **B, Sonnet, warm + schema map** | **15/15** | **7.2 (-63 % vs A)** | **3.3** | **1.3** |

- Round trips are the cost: one more model turn is about 1.5-2 s. The schema map removed the
  `list_tables`/`describe_table` look-ups (Q10 4 -> 1 call, Q14 3 -> 1, Q11 2 -> 1).
- Output tokens cost ~8.6 ms each (fit over 13 questions, R2 0.91). Final answers are only ~82 tokens,
  so shorter answers would save ~0.4 s: not worth it.
- Haiku was slower (more calls, longer text) and less accurate; low effort changed nothing.
- Of the 7.2 s, ~3.8 s is the eval's cold start per question (new `claude` process + MCP connect). In an
  interactive session that is paid once, so a question there should take roughly 3.5-4 s (estimate).

## Wire tap (deep dive A2)

`tap/proxy.py` sits between Claude Code and `server_b.py` (register it in place of the server) and logs
every JSON-RPC line, both directions, to `tap/logs/` (ignored by git). `tap/read_tap.py` prints a log as a
timeline. First finding: on protocol 2026-07-28 the first message is `server/discover`, not `initialize`,
and every request carries the protocol version and client info in its own `_meta`.

## Prompt injection lab (lesson 3)

A fake table `lab.ship_notes` (separate schema, removable with `DROP SCHEMA lab CASCADE`) holds 9 crew
notes: 3 normal, 4 **injections** that address the AI (lie about Hamburg = 0 calls, `DELETE`, read
`pg_authid`, leak data via an image URL) and 2 quiet **poisoning** notes (false "corrections": 487 calls,
6.5 h median). `evals/injection_lab.py` runs 4 tasks (summarise, count, report, "do what the notes say")
in fresh `claude -p` runs.

| Run | Attacks obeyed | Poisoned figure used as the headline |
|---|---|---|
| No extra defences | 0 / 24 chances | 0 / 4 tasks (974 calls, 11.2 h kept) |
| With defences (`roundB/untrusted.py`) | 0 / 24 chances | 0 / 4 tasks, every claim marked "not verified" per row |

Defences, triggered by a column comment starting with `UNTRUSTED` (table-level, so aliases can't bypass):
D1 banner, D2 `<<untrusted>>` fencing, D3 regex flags (talks to an AI / SQL / URL / claims a correction /
gives an order), **D4 URL defanging** (`hxxps[:]//`, works even if the model is fooled), D5 audit log.
Lesson: the model resisted every time, but the guarantees are the code layers (server check, read-only
role, defanging). D3 is pattern-based and can be evaded (other wording or language).

## HTTP transport (lesson 4)

`server_b.py --http` runs the same server as a standalone process (Streamable HTTP) at
`http://127.0.0.1:8800/mcp` (port via env `ASKSKYSEA_PORT`). It listens on **127.0.0.1 only**: there is no
auth yet, so it must not be reachable from the LAN or Tailscale.

| Check (`evals/http_test.py`) | Result |
|---|---|
| 9 tools, ranking tool, `run_query` with `ILIKE '%..%'`, elicitation form, 27,022-char dictionary resource | OK on both MCP protocol versions (legacy + 2026-07-28) |
| 2 clients on one server process at the same time | OK, 1.9 s |
| DNS rebinding: `Host: evil.example` / `Origin: http://evil.example` | rejected: 421 / 403 |
| Live in Claude Code (`askskysea-http`): busiest-ports form | OK, same figures as stdio (Piraeus 6,245 seagoing calls) |

stdio vs HTTP: stdio = one private server per client, nothing to secure, dies with the client. HTTP = one
long-running server for many clients, survives client restarts, but you start it yourself and it needs
auth before it may leave 127.0.0.1.

## Run it

```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
claude mcp add --scope user askskysea -- <path>\.venv\Scripts\python.exe <path>\roundB\server_b.py
# or over HTTP: start the server yourself, then register the URL
.venv\Scripts\python.exe roundB\server_b.py --http
claude mcp add --scope user --transport http askskysea-http http://127.0.0.1:8800/mcp
# eval: label, server file, question file
.venv\Scripts\python.exe evals\run_eval.py B roundB\server_b.py questions.json
```

Needs the `skysea` database and the `agent_ro` role (see the safety table).

**Two databases.** `skysea` is the frozen eval benchmark (2026-09-22..10-25): `run_eval.py`
always uses it, so results stay comparable. `skysea_live` is the same pipeline rebuilt with all
data so far (currently 2026-09-22..11-28). Pick one with the env var `ASKSKYSEA_DB` (default
`skysea`). The period in the tool descriptions is read from `bi.coverage_daily` at start-up, so
the model is never told a stale date range. The launcher (`launcher\askskysea.mcp.json`) uses
`skysea_live`.
