"""Run the 10 eval questions, each in its own fresh `claude -p` run, and score them.

Usage:  .venv\\Scripts\\python.exe evals\\run_eval.py A        (round label: A, B, ...)
Output: evals\\results\\round_A.json + a summary table on screen.

Fairness rules:
- Every question gets a brand-new Claude Code process (no memory of earlier questions).
- Only the askskysea MCP server is loaded (--strict-mcp-config) and ALL built-in tools
  are switched off (--tools ""), so the AI cannot read files - e.g. this answer key.
- Runs in an empty folder, so no project files or CLAUDE.md are nearby.
- Scoring is automatic (key facts must appear in the answer); misses get reviewed by hand.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
PROJECT = HERE.parent
PY = PROJECT / ".venv" / "Scripts" / "python.exe"
# Which server to test: round A = server.py, round B = roundB\server_b.py,
# or the word "dbhub" = the ready-made DBHub 1.6.1 server (readymade/dbhub.toml, same agent_ro login)
SERVER_ARG = sys.argv[2] if len(sys.argv) > 2 else "server.py"
READYMADE = PROJECT / "readymade"
if SERVER_ARG == "dbhub":
    SERVER_NAME = "dbhub"
    SERVER_CFG = {"type": "stdio", "command": "node",
                  "args": [str(READYMADE / "node_modules" / "@bytebase" / "dbhub" / "dist" / "index.js"),
                           "--transport", "stdio", "--config", str(READYMADE / "dbhub.toml")]}
elif SERVER_ARG.startswith("http"):
    # WARM: a server already running (`roundB\server_b.py --http`), so no Python start per question
    SERVER_NAME = "askskysea"
    SERVER_CFG = {"type": "http", "url": SERVER_ARG if "://" in SERVER_ARG else "http://127.0.0.1:8800/mcp"}
else:
    SERVER_NAME = "askskysea"
    SERVER_CFG = {"type": "stdio", "command": str(PY), "args": [str(PROJECT / SERVER_ARG)]}
TOOLS = [f"mcp__{SERVER_NAME}"]  # every tool of the tested server
CLAUDE = shutil.which("claude") or "claude"
# No newlines anywhere in the prompt: claude is a .CMD file, so Windows runs it via
# cmd.exe, and cmd.exe cuts the command line at the first newline (Round A bug, 2026-11-28).
SUFFIX = " Answer in 1-3 sentences and include the key numbers and names/codes."


def score(answer: str, must_contain: list[list[str]]) -> bool:
    # "6,245" / "6 245" -> "6245", so thousands separators never cause a miss
    a = re.sub(r"(?<=\d)[, ](?=\d{3}\b)", "", answer.lower())
    return all(any(alt.lower() in a for alt in group) for group in must_contain)


def ask(question: str, workdir: Path, mcp_config: Path) -> dict:
    prompt = " ".join((question + SUFFIX).split())  # guarantees a single line
    cmd = [CLAUDE, "-p", prompt,
           "--strict-mcp-config", "--mcp-config", str(mcp_config),
           "--tools", "",
           "--allowedTools", ",".join(TOOLS),
           "--output-format", "stream-json", "--verbose",
           "--no-session-persistence"]
    # Speed experiments (2026-11-29): EVAL_MODEL=haiku|sonnet|opus, EVAL_EFFORT=low|medium|high
    if os.environ.get("EVAL_MODEL"):
        cmd += ["--model", os.environ["EVAL_MODEL"]]
    if os.environ.get("EVAL_EFFORT"):
        cmd += ["--effort", os.environ["EVAL_EFFORT"]]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True,
                          encoding="utf-8", timeout=600)
    wall_s = round(time.perf_counter() - t0, 1)
    tool_calls, sqls, final, model = 0, [], {}, None
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "system" and ev.get("model"):
            model = ev["model"]
        if ev.get("type") == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    tool_calls += 1
                    if "sql" in block.get("input", {}):
                        sqls.append(block["input"]["sql"])
        elif ev.get("type") == "result":
            final = ev
    return {"answer": final.get("result", proc.stderr[-500:]), "seconds": wall_s,
            "tool_calls": tool_calls, "turns": final.get("num_turns"), "sql": sqls,
            "error": final.get("is_error", True),
            # time breakdown: api = waiting for the model; the rest = Claude Code start, MCP server
            # start, tool execution and local work
            "model": model, "api_s": round(final.get("duration_api_ms", 0) / 1000, 1),
            "claude_s": round(final.get("duration_ms", 0) / 1000, 1),
            "usage": {k: v for k, v in (final.get("usage") or {}).items() if k.endswith("tokens")},
            "cost_usd": final.get("total_cost_usd")}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # answers can contain arrows etc.
    label = sys.argv[1] if len(sys.argv) > 1 else "A"
    qfile = sys.argv[3] if len(sys.argv) > 3 else "questions.json"  # e.g. questions_hard.json
    questions = json.loads((HERE / qfile).read_text(encoding="utf-8"))
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="askskysea_eval_"))
    mcp_config = workdir / "mcp.json"
    mcp_config.write_text(json.dumps({"mcpServers": {SERVER_NAME: SERVER_CFG}}), encoding="utf-8")

    out_file = out_dir / f"round_{label}.json"
    # Resume: keep answers already saved for this round label, ask only the rest
    results = json.loads(out_file.read_text(encoding="utf-8")) if out_file.exists() else []
    done = {r["id"] for r in results}
    for q in questions:
        if q["id"] in done:
            continue
        print(f"Q{q['id']}: {q['question']}", flush=True)
        r = ask(q["question"], workdir, mcp_config)
        if r["turns"] is None:  # no 'result' event = the harness failed, not the AI
            print(f"   RUNNER ERROR - no answer came back. Raw text: {r['answer'][:300]}")
            sys.exit(1)
        r.update(id=q["id"], question=q["question"], expected=q["expected"],
                 correct=score(r["answer"], q["must_contain"]))
        results.append(r)
        print(f"   {'OK ' if r['correct'] else 'MISS'} | {r['seconds']} s | {r['tool_calls']} tool calls"
              f" | {r['answer'][:160].replace(chr(10), ' ')}", flush=True)
        (out_dir / f"round_{label}.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    n_ok = sum(r["correct"] for r in results)
    print(f"\nRound {label}: {n_ok}/{len(results)} correct | "
          f"avg {sum(r['seconds'] for r in results) / len(results):.1f} s per question | "
          f"avg {sum(r['tool_calls'] for r in results) / len(results):.1f} tool calls per question")


if __name__ == "__main__":
    main()
