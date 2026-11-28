"""Lesson 4 test: askskysea over Streamable HTTP at http://127.0.0.1:8800/mcp"""
import asyncio, json, socket, sys, time, urllib.request, urllib.error
from mcp import Client, types
sys.stdout.reconfigure(encoding="utf-8")
URL = "http://127.0.0.1:8800/mcp"

for _ in range(40):                      # wait for the server's port
    try: socket.create_connection(("127.0.0.1", 8800), 0.5).close(); break
    except OSError: time.sleep(0.5)

def raw_post(host=None, origin=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    if host: req.add_header("Host", host)
    if origin: req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=5) as r: return r.status
    except urllib.error.HTTPError as e: return e.code

async def ask(ctx, params):
    return types.ElicitResult(action="accept", content={"rank_by": "ships", "seagoing_only": True})

async def one_client(tag, mode):
    async with Client(URL, mode=mode, elicitation_callback=ask) as c:
        tools = await c.list_tools()
        a = await c.call_tool("airport_ranking", {"country": "DE", "n": 1, "order_by": "arrivals"})
        q = await c.call_tool("run_query", {"sql": "SELECT locode FROM bi.port_ranking WHERE port_name ILIKE '%hamburg%'"})
        b = await c.call_tool("busiest_ports", {"n": 1})
        res = await c.read_resource("skysea://dictionary")
        txt = lambda r: r.content[0].text.replace("\n", " / ")[:110]
        print(f"[{tag} {mode}] tools={len(tools.tools)}")
        print(f"   airport_ranking DE : {txt(a)}")
        print(f"   run_query ILIKE    : {txt(q)}")
        print(f"   busiest_ports form : {txt(b)}")
        print(f"   dictionary resource: {len(res.contents[0].text)} chars")

async def main():
    await one_client("solo", "legacy")
    await one_client("solo", "2026-07-28")
    t0 = time.perf_counter()
    await asyncio.gather(one_client("A", "2026-07-28"), one_client("B", "2026-07-28"))
    print(f"2 clients in parallel: {time.perf_counter()-t0:.1f} s")
    print("SECURITY normal Host 127.0.0.1:8800       ->", raw_post())
    print("SECURITY Host evil.example (rebinding)   ->", raw_post(host="evil.example"))
    print("SECURITY Origin http://evil.example      ->", raw_post(origin="http://evil.example"))
    print("SECURITY Origin http://localhost:8800    ->", raw_post(origin="http://localhost:8800"))

asyncio.run(main())
