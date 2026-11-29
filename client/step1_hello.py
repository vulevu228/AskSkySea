"""Lesson 5, step 1: the smallest possible MCP client - no AI involved.

What a client does, in the order it happens:
  1. START the server   (stdio: the client launches server_b.py as a child process
                         and talks to it through stdin/stdout - the "intercom")
  2. HANDSHAKE          (initialize: "I speak protocol X and can do Y" <-> "me too, I'm askskysea")
  3. READ THE MENU      (tools/list: name + description + JSON schema of the arguments)
  4. ORDER              (tools/call: name + arguments -> result content, or an error flag)
  5. HANG UP            (leaving the `async with` closes the pipe; the server process exits)

Run:  .venv\\Scripts\\python client\\step1_hello.py
"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

sys.stdout.reconfigure(encoding="utf-8")
PROJ = Path(__file__).resolve().parent.parent

# 1) How to start the server. Same thing Claude Code does from `claude mcp add askskysea ...`.
SERVER = StdioServerParameters(
    command=str(PROJ / ".venv" / "Scripts" / "python.exe"),
    args=[str(PROJ / "roundB" / "server_b.py")],
)


async def main():
    async with Client(SERVER) as c:                      # 1 + 2: start + handshake
        info = c.server_info
        print("== HANDSHAKE ==")
        print("connected to:", info)

        print("\n== MENU (tools/list) ==")
        tools = (await c.list_tools()).tools             # 3: read the menu
        for t in tools:
            args = ", ".join(t.input_schema.get("properties", {}))
            print(f"  {t.name}({args})")
            print(f"      {(t.description or '').splitlines()[0][:100]}")

        print("\n== ONE TOOL'S FULL SCHEMA (what an AI reads to fill in arguments) ==")
        ar = next(t for t in tools if t.name == "airport_ranking")
        print(json.dumps(ar.input_schema, indent=2)[:900])

        print("\n== ORDER (tools/call) ==")
        r = await c.call_tool("airport_ranking", {"country": "DE", "n": 3, "order_by": "arrivals"})
        print("error flag:", r.is_error)
        print(r.content[0].text[:600])

        print("\n== A BAD ORDER (the server's guardrail answers, not the database) ==")
        r = await c.call_tool("run_query", {"sql": "DELETE FROM gold.ais_port_calls"})
        print("error flag:", r.is_error)
        print(r.content[0].text[:300])
    # 5: hung up - the server process is gone now


asyncio.run(main())
