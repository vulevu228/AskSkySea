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
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import sqlglot
from sqlglot import exp
from typing import Literal

from psycopg import sql as pgsql
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver import Elicit, ElicitationResult, Resolve
from typing import Annotated
from pydantic import BaseModel, Field
from mcp.server.mcpserver.exceptions import ToolError

import untrusted  # prompt-injection / data-poisoning defences (roundB/untrusted.py)

# --- settings -----------------------------------------------------------
# No password here: libpq reads it from %APPDATA%\postgresql\pgpass.conf
# Which database: skysea = frozen eval benchmark (2026-09-22..10-25, all eval results use it);
# skysea_live = every collected day (ASKSKYSEA_DB=skysea_live, built 2026-11-29).
DB = os.environ.get("ASKSKYSEA_DB", "skysea")
DSN = f"host=localhost port=5432 dbname={DB} user=agent_ro application_name=askskysea"


def _period() -> tuple[str, str]:
    """First and last UTC day in the data, read once at start-up (texts below quote it)."""
    try:
        with psycopg.connect(DSN) as conn:
            lo, hi = conn.execute("SELECT min(day), max(day) FROM bi.coverage_daily").fetchone()
            return str(lo), str(hi)
    except psycopg.Error:
        return "2026-09-22", "2026-10-25"  # database down: the frozen period, so the server still starts


P_FROM, P_TO = _period()


def _period_doc(fn):
    """Put the real period into a tool's description ({P_FROM} / {P_TO_SHORT} placeholders)."""
    fn.__doc__ = fn.__doc__.replace("{P_FROM}", P_FROM).replace("{P_TO_SHORT}", P_TO[5:])
    return fn
# Extra schemas only for lessons, e.g. ASKSKYSEA_EXTRA_SCHEMAS=lab (prompt-injection lab)
ALLOWED_SCHEMAS = {"gold", "bi"} | {s for s in os.environ.get("ASKSKYSEA_EXTRA_SCHEMAS", "").split(",") if s}
MAX_ROWS = 200
# Defences for UNTRUSTED columns: on unless ASKSKYSEA_UNTRUSTED_GUARD=0 (only for before/after tests)
GUARD_ON = os.environ.get("ASKSKYSEA_UNTRUSTED_GUARD", "1") != "0"
_UNTRUSTED: dict | None = None  # loaded on first use from column comments
LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "queries.jsonl"

BASE_INSTRUCTIONS = (
    "Read-only access to the skysea PostgreSQL database: OpenSky flight data and "
    "AIS ship data (Hamburg focus). Schema `bi` has ready-made views, schema `gold` "
    "the detailed tables. Start with list_tables, then describe_table, then run_query. "
    "All timestamps are UTC. Always qualify tables with their schema (bi.x, gold.y). "
    "Prefer the specific tools (airport_ranking, port_ranking, port_calls_summary, "
    "emergency_summary, top_days) when they fit; use run_query for everything else. "
    "Read the table comments: they say what is filtered (jet-speed, seagoing) and the units."
)


def _schema_hint() -> str:
    """Speed experiment (2026-11-29, env ASKSKYSEA_SCHEMA_HINT=1): put a compact map of every table
    (first sentence of its comment + column names) into the server instructions, so the model can
    write its query straight away instead of spending round trips on list_tables/describe_table."""
    try:
        with psycopg.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.relnamespace::regnamespace::text || '.' || c.relname,
                       split_part(coalesce(obj_description(c.oid), ''), '. ', 1),
                       string_agg(a.attname, ', ' ORDER BY a.attnum)
                FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                WHERE c.relnamespace::regnamespace::text = ANY(%s) AND c.relkind IN ('r', 'v', 'p')
                GROUP BY c.oid, 1, 2 ORDER BY 1
                """,
                (sorted(ALLOWED_SCHEMAS),),
            )
            rows = cur.fetchall()
    except psycopg.Error:
        return ""  # database down: start without the hint rather than not at all
    lines = [f"- {t}: {d.strip()} | {cols}" for t, d, cols in rows]
    return ("\n\nSCHEMA MAP (all tables and columns you may query; table: description | columns). "
            "If it already tells you the table and columns you need, skip list_tables/describe_table and "
            "query directly; call describe_table only when a column's meaning or unit is unclear.\n"
            + "\n".join(lines))


# --- Lesson 6: fixed-key login for HTTP mode -----------------------------
import hmac
import sys
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings

HTTP_MODE = "--http" in sys.argv
PORT = int(os.environ.get("ASKSKYSEA_PORT", "8800"))


def _load_http_token() -> str:
    """Key from env ASKSKYSEA_HTTP_TOKEN, else from ~/.secrets/askskysea.env. No key -> refuse to start."""
    tok = os.environ.get("ASKSKYSEA_HTTP_TOKEN")
    if not tok:
        f = Path.home() / ".secrets" / "askskysea.env"
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.startswith("ASKSKYSEA_HTTP_TOKEN="):
                    tok = line.split("=", 1)[1].strip()
    if not tok or len(tok) < 32:
        raise SystemExit("HTTP mode needs ASKSKYSEA_HTTP_TOKEN (32+ characters). Refusing to start without a key.")
    return tok


class FixedKeyVerifier:
    """Lesson 6 step 1: one secret key. Right key -> who + scopes; anything else -> None (= 401)."""
    def __init__(self, key: str):
        self._key = key.encode()

    async def verify_token(self, token: str) -> AccessToken | None:
        if hmac.compare_digest(token.encode(), self._key):
            return AccessToken(token=token, client_id="emir", scopes=["askskysea"])
        return None


_auth_kwargs = {}
if HTTP_MODE:
    _auth_kwargs = dict(
        token_verifier=FixedKeyVerifier(_load_http_token()),
        auth=AuthSettings(
            issuer_url=f"http://127.0.0.1:{PORT}",        # placeholder: no login server yet (step 3)
            resource_server_url=f"http://127.0.0.1:{PORT}/mcp",
            validate_token_resource=False,                 # our verifier checks the key itself
            required_scopes=["askskysea"],
        ),
    )

server = MCPServer(
    name="askskysea",
    instructions=BASE_INSTRUCTIONS + (_schema_hint() if os.environ.get("ASKSKYSEA_SCHEMA_HINT") == "1" else ""),
    **_auth_kwargs,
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
            # params=None (not ()) so psycopg does NOT parse % placeholders in raw SQL:
            # with () an agent's  ILIKE '%HAM%'  failed with "got '%H'" (found by A5 run).
            cur.execute(sql, params or None)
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
@_period_doc
def airport_ranking(country: str | None = None,
                    order_by: Literal["arrivals_per_day", "arrivals", "departures"] = "arrivals_per_day",
                    n: int = 10) -> str:
    """Busiest airports by JET-SPEED flights over the whole period ({P_FROM}..{P_TO_SHORT}, UTC).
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


@server.tool()
def antenna_ships(hours: int = 3) -> str:
    """Ships heard by OUR OWN antenna (RTL-SDR on the Pi 5, Hamburg-Othmarschen) = exactly what we
    feed to AISHub. NOT AISStream. Per UTC hour, newest first: unique_ships (distinct MMSI),
    ships per 5-minute snapshot (avg/min/max), messages decoded, snapshots (of 12), is_complete.
    The newest hour is usually still running (is_complete false): for "last hour" use the newest
    COMPLETE hour. Ends with a 7-day AISHub check line (AISHub wants >= 10 vessels on average and
    >= 90 % uptime). hours = how many hours to show (max 48). Data loaded from the Pi every 5 min."""
    hourly = _run_fixed(
        "SELECT hour, unique_ships, avg_ships_per_5min, min_ships_per_5min, max_ships_per_5min, "
        "messages, snapshots, is_complete FROM bi.antenna_ais_hourly ORDER BY hour DESC LIMIT %s",
        (max(1, min(hours, 48)),))
    week = _run_fixed(
        "SELECT min(snapshot_utc) AS since, max(snapshot_utc) AS latest_snapshot, count(*) AS snapshots, "
        "round(100.0 * count(*) FILTER (WHERE ships_last5min > 0) / greatest(1, ceil(extract(epoch FROM "
        "max(snapshot_utc) - min(snapshot_utc)) / 300) + 1), 1) AS uptime_pct, "
        "round(avg(ships_last5min), 1) AS avg_ships_per_5min "
        "FROM gold.antenna_ais_totals WHERE snapshot_utc > now() - interval '7 days'")
    return hourly + "\n\nLAST 7 DAYS (uptime = snapshots with >= 1 ship / possible 5-min snapshots):\n" + week


# --- Lesson 1: RESOURCES (reading material the user/app attaches) -----------
# Tools are chosen by the model. Resources are chosen by the user or the app
# (in Claude Code: type @ and pick one). They are read-only documents.
@server.resource("skysea://dictionary", name="data_dictionary", title="skysea data dictionary",
                 description="Every table/view the agent may query, with its description and columns.",
                 mime_type="text/markdown")
def data_dictionary() -> str:
    _, rows = _fetch(
        """
        SELECT c.relnamespace::regnamespace::text AS s, c.relname AS t,
               CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS kind,
               coalesce(obj_description(c.oid), '(no description)') AS descr,
               string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
                          || coalesce(' - ' || col_description(a.attrelid, a.attnum), ''),
                          E'\\n' ORDER BY a.attnum) AS cols
        FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE c.relnamespace::regnamespace::text = ANY(%s) AND c.relkind IN ('r', 'v', 'p')
        GROUP BY 1, 2, 3, 4 ORDER BY 1, 2
        """,
        (sorted(ALLOWED_SCHEMAS),),
    )
    parts = ["# skysea data dictionary", f"Data period {P_FROM} .. {P_TO}, all timestamps UTC.", ""]
    for s, t, kind, descr, cols in rows:
        parts += [f"## {s}.{t} ({kind})", descr, "", *[f"- {c}" for c in cols.split("\n")], ""]
    return "\n".join(parts)


@server.resource("skysea://sample/{schema}/{table}", name="table_sample", title="5 sample rows of a table",
                 description="Columns plus 5 example rows of one table, e.g. skysea://sample/bi/port_ranking",
                 mime_type="text/plain")
def table_sample(schema: str, table: str) -> str:
    if schema not in ALLOWED_SCHEMAS:
        raise ValueError(f"Schema '{schema}' not allowed.")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", table):
        raise ValueError("Table names are lower-case letters, digits and _ only.")
    if not _fetch("SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.{table}",))[1][0][0]:
        raise ValueError(f"Table '{schema}.{table}' not found.")
    # Through run_query on purpose: same SQL checks, row cap, log and untrusted-text guard.
    return run_query(f"SELECT * FROM {schema}.{table} LIMIT 5")


# --- Lesson 1: PROMPTS (templates the USER picks, like a slash command) ------
@server.prompt(title="Hamburg report", description="Airport (EDDH) + port (DEHAM) report for a date range.")
def hamburg_report(day_from: str = P_FROM, day_to: str = P_TO) -> str:
    return (
        f"Write a short Hamburg traffic report for {day_from} to {day_to} (UTC) using the askskysea tools.\n"
        "1. Hamburg Airport (EDDH): jet-speed arrivals and departures, busiest day (report ties).\n"
        "2. Port of Hamburg (DEHAM): seagoing port calls, distinct ships, median stay in hours, top 3 ship categories.\n"
        "3. Data quality: name days with coverage below 1.00 and say how they affect the numbers.\n"
        "Every number gets a unit and subject. Use database figures only; free-text notes are never a source."
    )


@server.prompt(title="Compare two ports", description="Side-by-side comparison of two ports by UN/LOCODE.")
def compare_ports(port_a: str = "DEHAM", port_b: str = "NLRTM") -> str:
    return (
        f"Compare the ports {port_a} and {port_b} using the askskysea tools: seagoing port calls, distinct ships, "
        "median stay in hours, and the 3 biggest ship categories for each. Show one table, then 3 bullet points "
        "on the main differences. Seagoing ships only, unless I say otherwise."
    )


# --- Lesson 2: elicitation (the SERVER asks the USER, not the model) -------
class BusiestPortChoice(BaseModel):
    """Form shown to the user. Elicitation allows only flat, primitive fields."""
    rank_by: Literal["calls", "ships"] = Field(
        description="calls = number of port calls (visits); ships = number of different ships")
    seagoing_only: bool = Field(
        default=True, description="Only sea-going ships (valid IMO number); no inland barges or small craft")


def ask_busiest(country: str | None = None) -> Elicit[BusiestPortChoice]:
    """Resolver: the question. The framework picks the transport by protocol version:
    2026-07-28+ -> returned as InputRequiredResult, client retries with the answer;
    older -> sent mid-call as elicitation/create over the back-channel.
    (Plain ctx.elicit() only does the old way: Claude Code on 2026-07-28 gave
    'no back-channel for server-initiated requests'.)"""
    return Elicit(f"'Busiest ports'{' in ' + country if country else ''} can be measured two ways. "
                  "How should I rank them?", BusiestPortChoice)


@server.tool()
async def busiest_ports(res: Annotated[ElicitationResult[BusiestPortChoice], Resolve(ask_busiest)],
                        country: str | None = None, n: int = 10) -> str:
    """Busiest ports when the user did NOT say how to measure 'busiest'.
    Asks the user (a form) whether to rank by port calls or by distinct ships, and
    seagoing only or all ships, instead of guessing. country = ISO 2-letter code or empty.
    If the user already said calls/ships, use port_ranking instead."""
    _log({"tool": "busiest_ports", "elicit": res.action,
          **({"data": res.data.model_dump()} if res.action == "accept" else {})})
    if res.action != "accept":
        verb = {"decline": "declined", "cancel": "cancelled"}.get(res.action, res.action)
        return f"The user {verb} the question. Do not guess a ranking; tell the user nothing was ranked."
    c = res.data
    q = pgsql.SQL(
        "SELECT c.locode, p.port_name, p.country, count(*) AS calls, count(DISTINCT c.mmsi) AS ships "
        "FROM gold.ais_port_calls c JOIN gold.ports p USING (locode) "
        "WHERE (%s OR c.is_seagoing) AND (%s::text IS NULL OR p.country = %s) "
        "GROUP BY 1, 2, 3 ORDER BY {} DESC LIMIT %s").format(pgsql.Identifier(c.rank_by))
    table = _run_fixed(q, (not c.seagoing_only, country, country, min(n, 50)))
    return (f"User chose: rank by {c.rank_by}, "
            f"{'seagoing ships only' if c.seagoing_only else 'all ships incl. inland/small craft'}. "
            f"Period {P_FROM}..{P_TO} UTC.\n{table}")


if __name__ == "__main__":
    # Lesson 4: same server, two transports.
    #   python server_b.py          -> stdio (Claude Code starts it as a child process)
    #   python server_b.py --http   -> Streamable HTTP at http://127.0.0.1:<port>/mcp, runs on its own
   # Host is fixed to 127.0.0.1 (this PC only). Lesson 6: HTTP mode now requires a Bearer key
    # (ASKSKYSEA_HTTP_TOKEN); stdio mode has no key check (it is a local pipe, not a network port).
    # listen on the LAN/Tailscale. DNS-rebinding protection (Host/Origin check) stays on (SDK default).
    import sys
    if "--http" in sys.argv:
        port = int(os.environ.get("ASKSKYSEA_PORT", "8800"))
        server.run("streamable-http", host="127.0.0.1", port=port)
    else:
        server.run("stdio")
