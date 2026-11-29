@echo off
rem AskSkySea "analyst mode": a lean Claude Code session for questions about the skysea data.
rem Why each piece (measured 2026-11-29: a normal session took 23 s for one question, the eval 7.2 s):
rem   --model sonnet            same accuracy as Opus on the 15 eval questions, ~40 %% less model time
rem   empty working folder      no project memory index / CLAUDE.md -> ~14k instead of ~55k context tokens
rem   --strict-mcp-config       only the askskysea server (schema map on), no Linear/Docs/countdown tools
rem   --tools ""                no file/shell tools: nothing to load, nothing the data could misuse
rem   ENABLE_TOOL_SEARCH=false  askskysea tools loaded up front, so no extra ToolSearch round trip
rem   --append-system-prompt    short answers: ~1,400 output tokens cost ~10 s, 2-4 sentences ~1 s
rem Extra arguments are passed on, e.g.  askskysea -p "question"  for a one-shot answer.
setlocal
set "HERE=%~dp0"
set "WORK=%LOCALAPPDATA%\askskysea-session"
if not exist "%WORK%" mkdir "%WORK%"
cd /d "%WORK%"
set ENABLE_TOOL_SEARCH=false
claude --model sonnet --strict-mcp-config --mcp-config "%HERE%askskysea.mcp.json" --tools "" --allowedTools "mcp__askskysea" --append-system-prompt "You answer questions about the skysea database (OpenSky flights + AIS ships, 2026-09-22..2026-10-25, UTC) with the askskysea tools only. Answer in 2-4 sentences: the key numbers with units, the names or codes, and the definition you used (for example jet-speed flights, seagoing ships, complete days). No tables, headings or extra background unless the user asks for more detail." %*
endlocal
