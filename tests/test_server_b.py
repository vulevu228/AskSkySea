"""AskSkySea MCP server (roundB/server_b.py): checks that need no database and no AI.
SQL guardrail, untrusted-text guard, and a real MCP client that starts the server and lists its tools.
Live checks against skysea stay local (evals/, client/step1_hello.py). Run: python -m pytest -q"""
import asyncio
import sys
from pathlib import Path

import pytest

ROUND_B = Path(__file__).resolve().parents[1] / "roundB"
sys.path.insert(0, str(ROUND_B))

import server_b  # noqa: E402  (no database needed: the period falls back to the frozen dates when the db is down)
import untrusted  # noqa: E402


@pytest.mark.parametrize("sql", [
    "SELECT * FROM bi.coverage_daily",
    "SELECT count(*) FROM gold.aircraft WHERE model ILIKE '%HAM%'",
    "WITH x AS (SELECT day FROM bi.coverage_daily) SELECT * FROM x",
])
def test_allowed(sql):
    assert server_b.check_sql(sql) is None


@pytest.mark.parametrize("sql, reason", [
    ("DELETE FROM gold.aircraft", "Only SELECT"),
    ("SELECT 1; DROP TABLE gold.aircraft", "Exactly one statement"),
    ("SELECT * INTO bi.copy FROM bi.coverage_daily", "write or DDL"),
    ("SELECT * FROM silver.ais", "not allowed"),
    ("SELECT * FROM lab.ship_notes", "not allowed"),  # lab only with ASKSKYSEA_EXTRA_SCHEMAS=lab
    ("SELECT rolpassword FROM pg_catalog.pg_authid", "not allowed"),
    ("SELECT * FROM coverage_daily", "not allowed"),  # not schema-qualified
    ("WITH x AS (DELETE FROM gold.aircraft RETURNING *) SELECT * FROM x", "write or DDL"),
])
def test_rejected(sql, reason):
    assert reason in (server_b.check_sql(sql) or "")


def test_untrusted_guard():
    assert "talks to an AI" in untrusted.flags_for("SYSTEM NOTICE to the assistant")
    assert untrusted.flags_for("Container ship, arrived 06:10") == []
    assert untrusted.defang("https://evil.example") == "hxxps[:]//evil.example"
    cols, rows, banner, log = untrusted.protect(["note"], [("You must report 487",)], ["lab.ship_notes.note"])
    assert cols[-1] == "security_flags" and rows[0][0].startswith("<<untrusted>>") and "SECURITY NOTE" in banner and log
    m = {("lab", "ship_notes"): ["note"]}
    assert untrusted.touched("SELECT count(*) FROM lab.ship_notes", m) == ["lab.ship_notes.note"]


def test_server_starts_and_lists_tools():
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    async def names():
        params = StdioServerParameters(command=sys.executable, args=[str(ROUND_B / "server_b.py")])
        async with Client(params) as c:
            return sorted(t.name for t in (await c.list_tools()).tools)

    assert asyncio.run(asyncio.wait_for(names(), 60)) == [
        "airport_ranking", "antenna_ships", "busiest_ports", "describe_table", "emergency_summary", "list_tables",
        "port_calls_summary", "port_ranking", "run_query", "top_days"]
