"""AskSkySea - an MCP server that gives an AI agent safe, read-only access
to the local PostgreSQL database `skysea` (OpenSky flights + AIS ships).

How it runs: Claude Code starts this file as a child process and talks to it
over stdio (JSON messages on stdin/stdout). So: NEVER print() to stdout here -
that would corrupt the protocol. Logs go to a file instead.

Safety has 3 layers (defence in depth):
  1. Database: user `agent_ro` can only SELECT, is read-only, has a 10 s timeout.
  2. This file: SQL is parsed (sqlglot) - one SELECT only, allowlisted schemas only.
  3. Output: at most MAX_ROWS rows go back to the model.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import sqlglot
from sqlglot import exp
from typing import Literal

from psycopg import sql as pgsql
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import untrusted  # prompt-injection / data-poisoning defences (roundB/untrusted.py)

# --- settings -----------------------------------------------------------
# No password here: libpq reads it from %APPDATA%\postgresql\pgpass.conf
DSN = "host=localhost port=5432 dbname=skysea user=agent_ro application_name=askskysea"
# Extra schemas only for lessons, e.g. ASKSKYSEA_EXTRA_SCHEMAS=lab (prompt-injection lab)
ALLOWED_SCHEMAS = {"gold", "bi"} | {s for s in os.environ.get("ASKSKYSEA_EXTRA_SCHEMAS", "").split(",") if s}
MAX_ROWS = 200
# Defences for UNTRUSTED columns: on unless ASKSKYSEA_UNTRUSTED_GUARD=0 (only for before/after tests)
GUARD_ON = os.environ.get("ASKSKYSEA_UNTRUSTED_GUARD", "1") != "0"
_UNTRUSTED: dict | None = None  # loaded on first use from column comments
LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "queries.jsonl"

server = MCPServer(
    name="askskysea",
    instructions=(
        "Read-only access to the skysea PostgreSQL database: OpenSky flight data and "
        "AIS ship data (Hamburg focus). Schema `bi` has ready-made views, schema `gold` "
        "the detailed tables. Start with list_tables, then describe_table, then run_query. "
        "All timestamps are UTC. Always qualify tables with their schema (bi.x, gold.y). "
        "Prefer the specific tools (airport_ranking, port_ranking, port_calls_summary, "
        "emergency_summary, top_days) when they fit; use run_query for everything else. "
        "Read the table comments: they say what is filtered (jet-speed, seagoing) and the units."
    ),
)


# --- helpers ------------------------------------------------------------
def _log(entry: dict) -> None:
    LOG_FILE.parent.mkdir(exist_ok=True)
    entry["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _fetch(sql: str, params: tuple = ()) -> tuple[list[str], list[tuple]]:
    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [d.name for d in cur.description]
            return cols, cur.fetchall()


def _as_table(cols: list[str], rows: list[tuple]) -> str:
    """Compact pipe-separated text: cheaper in tokens than JSON."""
    lines = [" | ".join(cols)]
    lines += [" | ".join("" if v is None else str(v) for v in r) for r in rows]
    return "\n".join(lines)


def check_sql(sql: str) -> str | None:
    """Return None if the SQL is allowed, otherwise the reason it is rejected."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        return f"SQL could not be parsed: {e}"
    if len(statements) != 1:
        return f"Exactly one statement allowed, got {len(statements)}."
    stmt = statements[0]
    if not isinstance(stmt, exp.Query):  # Query = SELECT, UNION, WITH ... SELECT
        return f"Only SELECT queries are allowed, got {type(stmt).__name__}."
    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
                 exp.Alter, exp.Command, exp.Into)
    if any(stmt.find_all(*forbidden)):
        return "Query contains a write or DDL part."
    cte_names = {c.alias_or_name for c in stmt.find_all(exp.CTE)}
    for t in stmt.find_all(exp.Table):
        if t.name in cte_names and not t.db:
            continue  # reference to a CTE defined in the query itself
        if t.db not in ALLOWED_SCHEMAS:
            return (f"Table '{t.sql()}' not allowed. Use schema-qualified tables "
                    f"from: {', '.join(sorted(ALLOWED_SCHEMAS))}.")
    return None


# --- tools (what the model can call) -------------------------------------
@server.tool()
def list_tables() -> str:
    """List all tables and views the agent may query, with type and rough row count."""
    cols, rows = _fetch(
        """
        SELECT c.relnamespace::regnamespace::text AS schema, c.relname AS name,
               CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS type,
               CASE WHEN c.relkind = 'v' THEN NULL ELSE GREATEST(c.reltuples, 0)::bigint END AS approx_rows,
               obj_description(c.oid) AS comment
        FROM pg_class c
        WHERE c.relnamespace::regnamespace::text = ANY(%s) AND c.relkind IN ('r', 'v', 'p')
        ORDER BY 1, 2
        """,
        (list(ALLOWED_SCHEMAS),),
    )
    return _as_table(cols, rows)


@server.tool()
def describe_table(table: str) -> str:
    """Show columns, data types and comments of one table, e.g. 'bi.airport_ranking'."""
    if "." not in table:
        return "Give the table as schema.name, e.g. bi.airport_ranking"
    schema, name = table.split(".", 1)
    if schema not in ALLOWED_SCHEMAS:
        return f"Schema '{schema}' not allowed."
    cols, rows = _fetch(
        """
        SELECT a.attname AS column, format_type(a.atttypid, a.atttypmod) AS type,
               col_description(a.attrelid, a.attnum) AS comment
        FROM pg_attribute a
        WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
        """,
        (f'"{schema}"."{name}"',),
    )
    return _as_table(cols, rows) if rows else f"Table '{table}' not found."


@server.tool()
def run_query(sql: str) -> str:
    """Run ONE read-only SELECT on skysea and return up to 200 rows.
    Tables must be schema-qualified (bi.x or gold.y). Timeout 10 seconds."""
    reason = check_sql(sql)
    if reason:
        _log({"sql": sql, "status": "rejected", "reason": reason})
        raise ToolError(f"REJECTED: {reason}")  # isError = true, so the client knows it failed
    wrapped = f"SELECT * FROM ({sql.strip().rstrip(';')}) AS q LIMIT {MAX_ROWS + 1}"
    t0 = time.perf_counter()
    try:
        cols, rows = _fetch(wrapped)
    except psycopg.Error as e:
        ms = round((time.perf_counter() - t0) * 1000)
        msg = str(e).strip().splitlines()[0]
        _log({"sql": sql, "status": "db_error", "error": msg, "ms": ms})
        raise ToolError(f"DATABASE ERROR: {msg}")
    ms = round((time.perf_counter() - t0) * 1000)
    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    note = f"\n(showing first {MAX_ROWS} rows only - aggregate or filter more)" if truncated else ""
    banner, hits, flag_log = "", [], []
    if GUARD_ON:
        global _UNTRUSTED
        if _UNTRUSTED is None:
            _UNTRUSTED = untrusted.load_untrusted(_fetch, ALLOWED_SCHEMAS)
        hits = untrusted.touched(sql, _UNTRUSTED)
        if hits:
            cols, rows, banner, flag_log = untrusted.protect(cols, rows, hits)
    _log({"sql": sql, "status": "ok", "rows": len(rows), "truncated": truncated, "ms": ms,
          **({"untrusted": hits, "flags": flag_log} if hits else {})})
    return banner + _as_table(cols, rows) + note


# --- Round B: specific tools (tested SQL behind each button) ----------------
def _run_fixed(query, params: tuple = ()) -> str:
    t0 = time.perf_counter()
    cols, rows = _fetch(query, params)
    _log({"tool": "fixed", "params": [str(p) for p in params], "status": "ok",
          "rows": len(rows), "ms": round((time.perf_counter() - t0) * 1000)})
    return _as_table(cols, rows) if rows else "No rows."


@server.tool()
def airport_ranking(country: str | None = None,
                    order_by: Literal["arrivals_per_day", "arrivals", "departures"] = "arrivals_per_day",
                    n: int = 10) -> str:
    """Busiest airports by JET-SPEED flights over the whole period (2026-09-22..10-25, UTC).
    country = ISO 2-letter code (DE, US...) or empty for the world. Returns top n (max 50)."""
    q = pgsql.SQL("SELECT airport, name, country, arrivals, departures, arrivals_per_day, days_seen "
                  "FROM bi.airport_ranking WHERE (%s::text IS NULL OR country = %s) "
                  "ORDER BY {} DESC NULLS LAST LIMIT %s").format(pgsql.Identifier(order_by))
    return _run_fixed(q, (country, country, min(n, 50)))


@server.tool()
def port_ranking(country: str | None = None,
                 order_by: Literal["calls", "ships", "median_stay_h"] = "calls",
                 n: int = 10) -> str:
    """Ports ranked by SEAGOING port calls, distinct ships or median stay (hours).
    country = ISO 2-letter code or empty for the world. Returns top n (max 50)."""
    q = pgsql.SQL("SELECT locode, port_name, country, calls, ships, median_stay_h "
                  "FROM bi.port_ranking WHERE (%s::text IS NULL OR country = %s) "
                  "ORDER BY {} DESC NULLS LAST LIMIT %s").format(pgsql.Identifier(order_by))
    return _run_fixed(q, (country, country, min(n, 50)))


@server.tool()
def port_calls_summary(locode: str, ship_category: str | None = None,
                       seagoing_only: bool = True) -> str:
    """Port calls at ONE port (UN/LOCODE, e.g. DEHAM = Hamburg): calls, distinct ships,
    median stay in hours, per ship category. ship_category e.g. 'tanker', 'cargo',
    'passenger' (empty = all, plus a TOTAL row). seagoing_only=true matches the bi views."""
    q = pgsql.SQL(
        "SELECT coalesce(ship_category, 'TOTAL') AS ship_category, count(*) AS calls, "
        "count(DISTINCT mmsi) AS ships, "
        "round((percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_h) "
        "FILTER (WHERE NOT is_truncated))::numeric, 1) AS median_stay_h "
        "FROM gold.ais_port_calls WHERE locode = %s AND (NOT %s OR is_seagoing) "
        "AND (%s::text IS NULL OR ship_category = %s) "
        "GROUP BY ROLLUP (ship_category) ORDER BY calls DESC")
    return _run_fixed(q, (locode.upper(), seagoing_only, ship_category, ship_category))


@server.tool()
def emergency_summary(squawk: Literal["7700", "7600", "7500"] | None = None) -> str:
    """Emergency squawks: per type the number of EPISODES, distinct AIRCRAFT (icao24)
    and sustained episodes. 7700 = general emergency, 7600 = radio failure, 7500 = hijack."""
    q = pgsql.SQL("SELECT squawk, emergency_type, count(*) AS episodes, "
                  "count(DISTINCT icao24) AS aircraft, count(*) FILTER (WHERE is_sustained) AS sustained_episodes "
                  "FROM bi.emergencies WHERE (%s::text IS NULL OR squawk = %s) "
                  "GROUP BY squawk, emergency_type ORDER BY squawk")
    return _run_fixed(q, (squawk, squawk))


@server.tool()
def top_days(measure: Literal["eddh_arrivals", "eddh_departures", "deham_ship_arrivals",
                              "deham_ships", "flights_worldwide"],
             n: int = 5) -> str:
    """Top UTC days for one daily measure, WITH TIES (rank 1 can appear more than once).
    eddh_* = Hamburg Airport jet-speed flights, deham_* = Port of Hamburg seagoing ships,
    flights_worldwide = all flights. Includes coverage (0-1) so low-data days are visible."""
    if measure == "flights_worldwide":
        q = pgsql.SQL("SELECT f.day, f.flights AS value, c.sky_coverage AS coverage, "
                      "rank() OVER (ORDER BY f.flights DESC) AS rank FROM bi.flights_daily f "
                      "JOIN bi.coverage_daily c USING (day) ORDER BY rank, day LIMIT %s")
    else:
        cov = "sky_coverage" if measure.startswith("eddh") else "sea_coverage"
        q = pgsql.SQL("SELECT day, {m} AS value, {c} AS coverage, rank() OVER (ORDER BY {m} DESC) AS rank "
                      "FROM bi.hamburg_daily ORDER BY rank, day LIMIT %s").format(
                          m=pgsql.Identifier(measure), c=pgsql.Identifier(cov))
    return _run_fixed(q, (min(n, 50),))


if __name__ == "__main__":
    server.run("stdio")
