"""Deep dive A2: the wire tap.

A stdio "man in the middle" between Claude Code (the client) and server_b.py (the server).

    Claude Code  --stdin-->  proxy.py  --stdin-->  server_b.py
    Claude Code  <-stdout--  proxy.py  <-stdout--  server_b.py

stdio MCP = one JSON-RPC message per line. The proxy passes every line through unchanged
and also appends it to tap/logs/tap_<start time>.jsonl with a timestamp and a direction:
    "C->S"  client to server   (Claude Code asks / answers)
    "S->C"  server to client   (server_b.py answers / notifies)
The server's stderr (its own log prints) is passed through and logged as "S-err".

Nothing is changed, so Claude Code cannot tell the proxy is there.
Read a log with:  .venv\\Scripts\\python tap\\read_tap.py            (newest log)
"""
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
PY = PROJ / ".venv" / "Scripts" / "python.exe"
SERVER = PROJ / "roundB" / "server_b.py"
LOG_DIR = PROJ / "tap" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG = LOG_DIR / f"tap_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.jsonl"

_lock = threading.Lock()
_t0 = time.monotonic()


def log(direction: str, raw: bytes) -> None:
    text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
    if not text:
        return
    try:
        msg = json.loads(text)
    except ValueError:
        msg = None
    rec = {
        "t": round(time.monotonic() - _t0, 3),              # seconds since the proxy started
        "utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "dir": direction,
        "bytes": len(raw),
        "msg": msg if msg is not None else text,
    }
    with _lock, LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def pump(src, dst, direction: str, close_dst: bool) -> None:
    """Copy src to dst line by line, logging each line. Binary, so Windows does not touch \\n."""
    try:
        for line in iter(src.readline, b""):
            log(direction, line)
            dst.write(line)
            dst.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        if close_dst:
            try:
                dst.close()
            except OSError:
                pass


def main() -> int:
    child = subprocess.Popen(
        [str(PY), str(SERVER), *sys.argv[1:]],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    log("tap", f'proxy started, server pid {child.pid}'.encode())
    threads = [
        # client -> server: when Claude Code closes our stdin, close the server's stdin (= hang up)
        threading.Thread(target=pump, args=(sys.stdin.buffer, child.stdin, "C->S", True), daemon=True),
        threading.Thread(target=pump, args=(child.stdout, sys.stdout.buffer, "S->C", False), daemon=True),
        threading.Thread(target=pump, args=(child.stderr, sys.stderr.buffer, "S-err", False), daemon=True),
    ]
    for t in threads:
        t.start()
    code = child.wait()
    threads[1].join(timeout=2)
    log("tap", f"server exited with code {code}".encode())
    return code


if __name__ == "__main__":
    sys.exit(main())
