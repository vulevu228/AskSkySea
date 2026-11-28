# AskSkySea

An MCP server that gives an AI agent **safe, read-only access** to my local PostgreSQL database `skysea`
(OpenSky flights + AIS ship data, 2026-09-22 .. 2026-10-25, UTC), plus an **eval** that measures
whether the agent's answers are correct.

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
