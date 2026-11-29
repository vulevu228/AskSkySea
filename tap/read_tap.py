"""Deep dive A2: read a wire-tap log as a conversation.

    .venv\\Scripts\\python tap\\read_tap.py                 newest log, short view
    .venv\\Scripts\\python tap\\read_tap.py --full          print every message in full
    .venv\\Scripts\\python tap\\read_tap.py path\\to.jsonl  a specific log

Each line: seconds since start | direction | message kind | method/id | summary.
Message kinds in JSON-RPC:
    REQUEST       has "method" + "id"  -> the other side MUST answer with the same id
    NOTIFICATION  has "method", no id  -> fire and forget, no answer
    RESULT        has "id" + "result"  -> the answer to request <id>
    ERROR         has "id" + "error"   -> a protocol-level failure for request <id>
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
LOG_DIR = Path(__file__).resolve().parent / "logs"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
FULL = "--full" in sys.argv
path = Path(args[0]) if args else max(LOG_DIR.glob("tap_*.jsonl"), key=lambda p: p.stat().st_mtime)
print(f"log: {path}\n")

pending = {}  # (direction of request, id) -> method, to label results


def kind(m):
    if not isinstance(m, dict):
        return "TEXT"
    if "method" in m:
        return "REQUEST" if "id" in m else "NOTIFICATION"
    return "ERROR" if "error" in m else "RESULT"


def summary(m, method):
    if not isinstance(m, dict):
        return str(m)[:150]
    p = m.get("params") or {}
    r = m.get("result") or {}
    if method == "initialize" and "params" in m:
        return f"client={p.get('clientInfo')} protocol={p.get('protocolVersion')} caps={list((p.get('capabilities') or {}).keys())}"
    if method == "initialize":
        return f"server={r.get('serverInfo', {}).get('name')} protocol={r.get('protocolVersion')} caps={list((r.get('capabilities') or {}).keys())}"
    if method == "server/discover" and "params" in m:
        meta = p.get("_meta") or {}
        return f"client={meta.get('io.modelcontextprotocol/clientInfo')} protocol={meta.get('io.modelcontextprotocol/protocolVersion')}"
    if method == "server/discover":
        return f"versions={r.get('supportedVersions')} caps={list((r.get('capabilities') or {}).keys())} ttlMs={r.get('ttlMs')}"
    if method == "tools/call" and "params" in m:
        return f"{p.get('name')}({json.dumps(p.get('arguments'), ensure_ascii=False)})"
    if method == "tools/list" and "result" in m:
        return f"{len(r.get('tools', []))} tools: " + ", ".join(t["name"] for t in r.get("tools", []))
    if method in ("resources/list", "prompts/list") and "result" in m:
        key = "resources" if method.startswith("res") else "prompts"
        return f"{len(r.get(key, []))} {key}"
    if "error" in m:
        return f"code {m['error'].get('code')}: {m['error'].get('message')}"[:200]
    if "result" in m and "content" in r:
        txt = " ".join(c.get("text", f"<{c.get('type')}>") for c in r["content"])
        flag = " isError=TRUE" if r.get("isError") else ""
        return f"{flag} {txt[:140]!r}"
    if "result" in m and r.get("resultType") or "inputRequests" in r:
        return f"resultType={r.get('resultType')} keys={list(r.keys())}"
    body = p if "params" in m else r
    return json.dumps(body, ensure_ascii=False)[:150]


for line in path.read_text(encoding="utf-8").splitlines():
    rec = json.loads(line)
    m, d = rec["msg"], rec["dir"]
    if d in ("tap", "S-err"):
        print(f"{rec['t']:8.3f}  {d:5}  {str(m)[:150]}")
        continue
    k = kind(m)
    if k == "REQUEST":
        pending[m["id"]] = m["method"]
        method = m["method"]
    elif k in ("RESULT", "ERROR"):
        method = pending.get(m.get("id"), "?")
    else:
        method = m.get("method", "") if isinstance(m, dict) else ""
    mid = f"#{m.get('id')}" if isinstance(m, dict) and "id" in m else ""
    print(f"{rec['t']:8.3f}  {d:5}  {k:12} {method:28} {mid:5} {rec['bytes']:>7} B  {summary(m, method)}")
    if FULL:
        print(json.dumps(m, indent=2, ensure_ascii=False))
        print()
