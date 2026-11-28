r"""Lesson 2: scripted client answers the busiest_ports form 6 ways, on the OLD (legacy handshake)
and NEW (2026-07-28) MCP protocol. Usage: .venv\Scripts\python.exe evals\elicitation_test.py"""
import asyncio, sys
from mcp import Client, types
from mcp.client.stdio import StdioServerParameters
sys.stdout.reconfigure(encoding="utf-8")
PROJ = r"V:\Projects\GitHub-Projects\AskSkySea"
CASES = [
  ("calls/seagoing", types.ElicitResult(action="accept", content={"rank_by": "calls", "seagoing_only": True})),
  ("ships/seagoing", types.ElicitResult(action="accept", content={"rank_by": "ships", "seagoing_only": True})),
  ("calls/ALL", types.ElicitResult(action="accept", content={"rank_by": "calls", "seagoing_only": False})),
  ("decline", types.ElicitResult(action="decline")),
  ("bad 'speed'", types.ElicitResult(action="accept", content={"rank_by": "speed", "seagoing_only": True})),
  ("no elicitation", None),
]
async def main():
    p = StdioServerParameters(command=PROJ + r"\.venv\Scripts\python.exe", args=[PROJ + r"\roundB\server_b.py"])
    for mode in ["legacy", "2026-07-28"]:
        for name, ans in CASES:
            asked = []
            async def cb(ctx, params, ans=ans):
                asked.append(params.message); return ans
            kw = {"elicitation_callback": cb} if ans else {}
            try:
                async with Client(p, mode=mode, **kw) as c:
                    r = await c.call_tool("busiest_ports", {"n": 3})
                    txt = " / ".join(getattr(x, "text", str(x)) for x in r.content).replace("\n", " / ")
                    print(f"[{mode:10}] {name:15} form_shown={len(asked)} isError={r.is_error} :: {txt[:170]}")
            except Exception as e:
                print(f"[{mode:10}] {name:15} EXCEPTION {type(e).__name__}: {str(e)[:170]}")
asyncio.run(main())
