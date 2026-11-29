"""Lesson 5, step 2: a terminal client where YOU are the brain.

Step 1 hard-coded the order. Here the client builds everything from the server's menu at run
time: it does not know any tool name in advance. It shows the tools, reads each argument's
JSON schema (type, enum, default) and asks you for the value. That is exactly the job Claude
does in step 3 - read the schema, choose a tool, fill in the arguments, read the result.

It also answers the server's questions back (elicitation, lesson 2): when busiest_ports asks
"calls or ships?", this client shows the form in the terminal and you fill it in.

Run:  .venv\\Scripts\\python client\\step2_you_are_the_brain.py
Keys: a number = pick a tool, q = quit, Enter on an argument = use its default.
"""
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import Client, types
from mcp.client.stdio import StdioServerParameters

sys.stdout.reconfigure(encoding="utf-8")
PROJ = Path(__file__).resolve().parent.parent
SERVER = StdioServerParameters(
    command=str(PROJ / ".venv" / "Scripts" / "python.exe"),
    args=[str(PROJ / "roundB" / "server_b.py")],
)


def ask_value(name, schema, required):
    """Ask for one argument, using its JSON schema to show the type / choices / default."""
    # Optional args come as anyOf [{type: string}, {type: null}] - take the non-null part
    for alt in schema.get("anyOf", []):
        if alt.get("type") != "null":
            schema = {**alt, **{k: v for k, v in schema.items() if k != "anyOf"}}
    kind = schema.get("type", "string")
    hint = f"one of {schema['enum']}" if "enum" in schema else kind
    if schema.get("default") is not None:
        hint += f", Enter = {schema['default']!r}"
    elif not required:
        hint += ", Enter = leave out"
    while True:
        raw = input(f"    {name} ({hint}): ").strip()
        if raw == "":
            if "default" in schema or not required:
                return None                      # None = don't send it, server uses its default
            print("      required - please type a value")
            continue
        try:                                     # turn the text into the type the schema wants
            if kind == "integer":
                val = int(raw)
            elif kind == "number":
                val = float(raw)
            elif kind == "boolean":
                val = raw.lower() in ("y", "yes", "true", "1", "j", "ja")
            else:
                val = raw
        except ValueError:
            print(f"      not a valid {kind}")
            continue
        if "enum" in schema and val not in schema["enum"]:
            print(f"      must be one of {schema['enum']}")
            continue
        return val


async def answer_server_question(ctx, params):
    """Elicitation: the SERVER asks the HUMAN something. Show its form, return the answers."""
    print(f"\n  ** the server asks you: {params.message}")
    schema = getattr(params, "requested_schema", None) or {}
    if input("     answer it? (Enter = yes, n = decline): ").strip().lower() == "n":
        return types.ElicitResult(action="decline")
    props, req = schema.get("properties", {}), set(schema.get("required", []))
    content = {}
    for name, s in props.items():
        v = ask_value(name, s, name in req)
        if v is not None:
            content[name] = v
    return types.ElicitResult(action="accept", content=content)


async def main():
    async with Client(SERVER, elicitation_callback=answer_server_question) as c:
        tools = (await c.list_tools()).tools
        print(f"connected to {c.server_info.name}: {len(tools)} tools\n")
        while True:
            for i, t in enumerate(tools, 1):
                first = (t.description or "").splitlines()[0][:85]
                print(f"  {i:>2}  {t.name:<20} {first}")
            pick = input("\ntool number (q = quit): ").strip().lower()
            if pick in ("q", "quit", "exit"):
                break
            if not pick.isdigit() or not 1 <= int(pick) <= len(tools):
                print("  no such tool\n")
                continue
            t = tools[int(pick) - 1]
            print(f"\n  {t.name}: {t.description.strip()[:400]}\n")
            props = t.input_schema.get("properties", {})
            req = set(t.input_schema.get("required", []))
            args = {}
            for name, s in props.items():
                v = ask_value(name, s, name in req)
                if v is not None:
                    args[name] = v
            print(f"\n  -> tools/call {t.name} {json.dumps(args, ensure_ascii=False)}")
            t0 = time.perf_counter()
            r = await c.call_tool(t.name, args)
            ms = (time.perf_counter() - t0) * 1000
            tag = "ERROR (the AI would read this and try again)" if r.is_error else "ok"
            print(f"  <- {tag}, {ms:.0f} ms\n")
            for block in r.content:
                print("  " + getattr(block, "text", str(block)).replace("\n", "\n  ")[:3000])
            print("\n" + "-" * 90)


if __name__ == "__main__":
    asyncio.run(main())
