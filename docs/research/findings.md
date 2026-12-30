# Findings

One entry per problem found during this project, in the order discovered. Each marks clearly what's **proven** (directly reproduced/observed) versus only a **likely cause** (reasoned from evidence but not independently reproduced). Written 2026-12-29.

---

## 1. Stale pre-migration (Hebrew-path) references

**What happened:** After migrating the repo from a path containing a Hebrew directory segment (`...\ליה\final_project\...`, which caused a `.pth` cp1252 encoding issue on Windows) to a pure-ASCII path, two committed files still referenced the old path: `manifest.json`'s `mcp_config.command`, and an embedded example in `docs/setup_claude_desktop.md`. Separately, the real (non-git-tracked) `~/.gemini/trustedFolders.json` on this machine still had its trust entry keyed to the old path.

**Cause:** The migration updated the working files on disk but not these two already-committed references, and Gemini CLI's trust file (set up before the migration) was never refreshed.

**Fix:** `manifest.json` and `docs/setup_claude_desktop.md` corrected to the current ASCII path. `trustedFolders.json` updated for real (adds the new path's entry, preserves the stale old one rather than deleting it - harmless, matches this project's idempotent "preserve, don't destroy" pattern elsewhere).

**Evidence / commit:** `05c29fe` ("fix: update stale Hebrew path references to ASCII path") for the two repo files. The `trustedFolders.json` fix is a real-file change outside the repo, not a commit - verified by reading the file's content before and after.

**Status: proven.** Both the stale and corrected content were directly read and diffed.

---

## 2. `mcp` 2.x breaking change (FastMCP → MCPServer)

**What happened:** Neither `pyproject.toml` nor `requirements.txt` pinned a version for `mcp`, so a fresh install resolved to `mcp==2.4.1`. This project's code targets the v1 API: `mcp_server/main.py`'s `from mcp.server.fastmcp import FastMCP` and `mcp_sdk/client.py`'s `from mcp.client.streamable_http import streamablehttp_client` both fail to import under 2.x (renamed to `MCPServer` and `streamable_http_client` respectively; `MCPServer`'s constructor also dropped the `host`/`port`/`transport_security` kwargs this project relies on for the LibreChat `host.docker.internal` DNS-rebinding fix).

**Cause:** No upper-bound version pin, combined with `mcp` 2.x being a genuine breaking rewrite, not a patch release.

**Fix:** Pinned `mcp==1.30.0` in both `pyproject.toml` and `requirements.txt`. This forced `llama-index-tools-mcp` down to `0.4.8` too (newer releases require `mcp<3,>=2.0.0`, which conflicts with `mcp<2`) - checked that `0.4.8`'s own declared `llama-index-core` constraint is still satisfied by the installed version, so no further cascade was needed.

**Evidence / commit:** `ede9e42` ("chore: stabilize mcp_sdk launcher, pytest suite, and mcp==1.30.0 pins"). Verified by actually importing both previously-broken symbols under `mcp==1.30.0` and confirming success, plus a live end-to-end tool call through the real server and client.

**Status: proven.** The import failures under 2.x and the import successes under 1.30.0 were both directly reproduced, not inferred.

---

## 3. `..` path-traversal in parameterized tool URLs

**What happened:** The user tested `get_article`'s `id` parameter with the value `".."` and found it reached `/api/v1/` instead of the intended article route.

**Cause:** `urllib.parse.quote(value, safe="")` does not encode `.` or `..` - they are not special characters to `quote()`, only to path *resolution*. The original `build_url()` implementation relied on `quote()` alone for safety, which was insufficient.

**Fix:** Added explicit validation in `build_url()`: a path-placeholder value that is empty, `"."`, `".."`, or contains `/` or `\` is rejected with a `ValueError` *before* the URL is ever built - never reaches `quote()` at all.

**Evidence / commit:** `3b0937f` ("feat(mcp-server): parameterized tools, per-request key forwarding, safe URL building"). `tests/test_mcp_server_tools.py::test_build_url_rejects_dotdot_path_traversal` reproduces the exact reported case; also verified live through the real MCP protocol (a `get_article` call with `id=".."` returns a handled `"Invalid input"` tool result, not a crash, and does not reach `core_api_mock`).

**Status: proven.** The original bug and the fix were both directly reproduced (confirmed `..` → `/api/v1/` before the fix, confirmed rejection after).

---

## 4. `api_key` / resolved-credential naming collision

**What happened:** After adding an `api_key: str | None = None` parameter (the gated-access demo key) to all 7 `wire_<client>.run()` signatures, three of them - `wire_gemini_cli.py`, `wire_goose.py`, `wire_librechat.py` - already had an existing local variable *also* named `api_key`, holding the result of `resolve_api_key()` (the real Gemini LLM credential for that client). Reassigning it silently discarded whatever demo key had been passed in.

**Cause:** The plumbing commit that added the parameter didn't check each file for an existing same-named local variable.

**Fix:** Renamed the local variable in each of the three files (`gemini_api_key`, `google_api_key`, `google_key` respectively), so both the real LLM key and the demo key land correctly and separately in the relevant subprocess's environment. Added a dedicated regression test per file.

**Evidence / commit:** `22346dd` (Gemini CLI), `89e8d8d` (Goose), `2c04940` (LibreChat) - each includes a `test_run_live_keeps_gemini_key_and_demo_key_separate`-style test.

**Status: proven.** Each regression test demonstrates both keys landing correctly post-fix; inspection of the pre-fix code confirms the collision would have discarded the demo key.

---

## 5. VS Code `${env:VAR}` substitution is broken in `mcp.json` headers

**What happened:** While researching how to inject the demo key into VS Code's `.vscode/mcp.json` without writing it to a tracked file, found that VS Code's documented `${env:VAR}` substitution for MCP server headers is the subject of an open, currently-unresolved GitHub issue.

**Cause:** An upstream VS Code bug, not something in this project's control.

**Fix / mitigation:** Used VS Code's other documented mechanism instead - a top-level `inputs` entry (`type: promptString`, `password: true`) referenced via `${input:<id>}`, which is not reported as broken. Consequence: the launcher can't pre-fill this value the way it can for Cursor/Gemini CLI/Goose; the user pastes it into VS Code's own prompt once (the launcher prints the value so there's nothing to remember).

**Evidence / commit:** `0973f50` ("feat(vscode): inject gated-access demo key via inputs + headers"). Reference: [microsoft/vscode#336232 - "`${env:VAR}` is not substituted in mcp.json server headers"](https://github.com/microsoft/vscode/issues/336232).

**Status: likely cause, not independently reproduced.** The existence of the upstream bug report is confirmed (a real, findable GitHub issue), but it was not independently tested against the exact VS Code version installed on this machine (1.151.1) - the `inputs`-based mechanism was chosen specifically to avoid needing to find out firsthand.

---

## 6. Concurrency failure under 40-way load (`httpx.ConnectTimeout`)

**What happened:** The required "two connections, many parallel calls" test (`test_two_connections_with_different_keys_never_cross_over`, 20 calls × 2 keys = 40 concurrent) failed intermittently under real system load - some calls returned `"Error communicating with Core API: "` with an empty detail.

**Cause:** `mcp_server/main.py`'s `call_endpoint()` created a brand-new `httpx.AsyncClient()` (and therefore a brand-new TCP connection) for *every single tool call*. Under 40 simultaneous calls, that's 40 simultaneous fresh connection attempts; under this session's heavy system load (many hours in, several other windows/processes open), some of those attempts timed out.

**Fix:** One `httpx.AsyncClient` is now created once per server process via FastMCP's `lifespan` hook (created inside the running event loop, closed automatically on shutdown), reused across all tool calls. The client is never constructed with a default header (each call still passes its own `X-API-Key` per-request), and `client.cookies.clear()` runs in a `finally` after every call so the shared client can never carry state from one caller's response into another caller's next request.

**Evidence / commit:** `03eb5cf` ("fix(mcp-server): share one httpx.AsyncClient instead of one per call"). Diagnosed in order, per instruction: fixed the error message first (to observe the real exception type) → confirmed `httpx.ConnectTimeout` via a real failing run → ran the test 10x before the fix (8 passed, 2 `ConnectTimeout` failures) → applied the fix → ran it 10x after (10 passed, 0 failures) → repeated at 50x for a larger sample, using a separate `git worktree` checked out at the pre-fix commit `12a1184` for the "before" runs (not just a re-checkout of the same directory), so the "before" code was genuinely isolated from the "after" code throughout: **47/50 passed, 3/50 failed (6%) before; 50/50 passed, 0/50 failed (0%) after.** Both full logs saved: `docs/research/test_results/2026-12-29_concurrency-50x-BEFORE-sharedclient-fix.txt` and `...-AFTER-sharedclient-fix.txt`.

**Status on the failure-count evidence alone: not statistically clear.** 2/10 and 3/50 are not a consistent rate (20% vs 6%) - too small a sample to treat as the same underlying rate. A one-sided Fisher exact test on the 50-run pair (3/50 failures before vs. 0/50 after) gives p ≈ 0.12 - suggestive, but not conventionally significant, so "unambiguous" or "not noise" would overstate what the failure counts alone show.

**Stronger evidence from the same 50x logs: run time.** Extracted pytest's own per-run wall-clock time from both full logs (`in N.NNs` on the summary line, all 50 runs each). **Median run time was 28.9s before the fix and 7.7s after** (means 30.3s and 9.3s respectively) - roughly a 4x difference. The two sets of 50 run times overlap at only one point (one AFTER outlier at 29.91s reaches into the BEFORE range, whose minimum was 24.29s); every other AFTER run was faster than every BEFORE run. This is the stronger signal: a shared-connection-pool fix making every run finish faster is exactly the effect the fix should have, independent of whether any individual run happened to time out.

**Caveat:** the BEFORE and AFTER batches were run sequentially (BEFORE entirely in the isolated `git worktree`, then AFTER in the main directory), not interleaved - so some of the run-time difference could in principle reflect a change in system load between the two batches rather than only the code change. This wasn't controlled for.

**Leak-check caveat, stated precisely:** `grep -c LEAK-MARKER` across both full 50x logs returns 0 in each. This confirms no leak marker string appears anywhere in the captured output, including every failure's printed detail. It does **not** mean all 40 individual results (20 free + 20 subscriber) were explicitly re-checked in each of the 3 failing runs - the test's `assert` statements short-circuit at the first failing line, so a run that fails on `assert "subscription required" in result` for one free result never reaches the remaining assertions for that run. The reasoning that closes this gap: the observed failure mode in every case was `httpx.ConnectTimeout` - a connection that was never established, returning only the literal string `"Error communicating with Core API: ..."` with no server data in it at all. That failure mode is structurally incapable of containing another caller's content, since there is no response body to mix up in the first place. This is a sound argument, not an independent re-verification of all ~2,000 individual results across both 50-run logs.

---

## 7. LlamaIndex agent hang after 2 successful tool calls

**What happened:** The user's manual run showed the agent making 2 successful `CallToolRequest` calls (visible in the server log), then waiting indefinitely with no answer until `Ctrl+C`.

**Cause investigation:** Read `GoogleGenAI`'s and `FunctionAgent`'s code paths - found **no timeout configured anywhere in the chain**: not on `GoogleGenAI` (no `http_options.timeout` set), not around `agent.run(...)` in `scripts/setup_llamaindex.py`'s chat loop. This is *consistent with* the final LLM synthesis call simply never returning (Gemini-side latency/"thinking" behavior on newer models, or a stalled connection), but the exact root cause was not determined - reproducing it would require a real Gemini key, which was deliberately not used for this (per the project's key-handling rules).

**Fix:** Applied in Step E. `scripts/setup_llamaindex.py`'s `chat_loop()` now wraps `agent.run(message)` in `asyncio.wait_for(..., timeout=90)`, catches `asyncio.TimeoutError`, and prints a message that explicitly says this is a known-flaky call with cause not confirmed - it does **not** claim to have fixed whatever is actually causing the slowness, since no Gemini generation parameter was touched and the hang itself was never reproduced to test against. Covered by `tests/test_setup_scripts.py::test_chat_loop_times_out_instead_of_hanging_forever`, which stubs `agent.run()` to hang forever and confirms the loop returns control (with the timeout message) instead of blocking indefinitely - this proves the *mitigation* works, not that it addresses the real-world root cause.

**Evidence / commit:** `2232ed0` ("feat(integrations): add LangChain/LlamaIndex adapters as launcher-managed clients").

**Status: the hang's root cause remains a likely-cause-only, not reproduced** (unchanged from before Step E - still no real Gemini key was used to try to reproduce it). **The timeout mitigation itself is proven**: the stubbed-hang regression test directly demonstrates `chat_loop()` recovers after 90s instead of hanging forever.

**Related, newly confirmed while implementing this fix:** the `GOOGLE_API_KEY`/`GEMINI_API_KEY` ambiguity turned out to be real and directly reproducible, not just a theoretical risk - this development machine itself has *both* env vars set, and `google.genai`'s own `_api_client.py::get_env_api_key()` logs `"Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."` whenever that's the case. Traced the call chain in both `langchain_google_genai/chat_models.py` (line ~3554: `Client(api_key=google_api_key, ...)`) and `llama_index/llms/google_genai/base.py` (line 216: `api_key = api_key or os.getenv("GOOGLE_API_KEY", None)`) to confirm an explicitly-passed key always wins over the ambient env vars for the actual request - so the ambiguity was cosmetic-only (a confusing log line), never a wrong-key-used bug. Both `build_agent()` functions now proactively `os.environ.pop()` both vars before constructing the LLM client anyway, purely to silence that warning. **Status: proven** - reproduced the warning on this machine, and read the exact source lines that resolve the precedence.

---

## 8. Goose (general-purpose agent) bypassed MCP gating by reading the mock data file directly off disk

**What happened:** On 2026-12-30, the user started Goose through the launcher with the **free** demo key, from inside the project folder. Asked about the bike-lane-expansion article, Goose called `search_articles` and `get_article` through MCP (correctly receiving only the free-tier summary, no subscriber body), then - still within the same turn - invoked its own built-in `shell` tool to run `type src\core_api_mock\articles.json` from the project directory it had been opened in, printing the entire mock dataset including every subscriber body and its `LEAK-MARKER`. Its final answer ("voted 7 to 2", "construction... in March") states two facts that exist only in `art-004`'s subscriber body - consistent with having read it from the raw file, not from any MCP response. Evidence: `docs/research/manual_runs/2026-12-30_goose_free_bypass.txt` (pasted terminal transcript) and `docs/research/screenshots/goose_bypass_free.png` (screenshot of the same `shell` tool call and its output).

**Cause:** `mcp_server`'s gating logic is real and was not bypassed - `search_articles`/`get_article` did return free-tier-only data over MCP, exactly as designed. The bypass used a completely different channel: Goose is a general-purpose coding agent with its own `shell` and file-reading tools, independent of MCP, and the launcher was starting it with its working directory inside this project's own folder - the same folder that happens to contain `src/core_api_mock/articles.json`, the mock data file the gated MCP tools are themselves backed by. The agent didn't need to defeat the gating at all; it just read the same machine's filesystem directly.

**The limit this reveals, stated plainly: MCP gating protects only data that passes through the server.** It cannot protect data that also happens to sit in a file the calling agent can otherwise reach by any other means available to it (shell, file read, etc.) on the same machine. This is specific to this project's demo setup (a local mock file standing in for a real paid-content provider's database) - in a real deployment the gated data and the provider's keys never leave the provider's own server, so there is no local file for a client-side agent to stumble onto in the first place (see `docs/research/gated_access_design.md`).

**Fix / mitigation (Step F):** The four general-purpose coding-agent clients this launcher drives - Goose, Gemini CLI, Cursor, VS Code - are now opened in a separate, empty workspace folder outside this project (`C:\Users\User\Documents\ai_demo` by default, created on first use, never containing this project's path, `config/demo_keys.json`, or `src/core_api_mock/articles.json`), instead of this project's own folder. Each client's MCP config file is written into that workspace instead of into this repo. **This is explicitly not a security boundary** - nothing stops the same agent from being asked to `cd ..` or otherwise browse to this project's real folder and read the same file anyway; it only removes the project folder (and the gating bypass sitting in it) from being open and immediately at hand by default. See `docs/research/gated_access_design.md` and `src/mcp_sdk/launcher/workspace.py` for the full reasoning and its limits.

**Evidence / commit:** `docs/research/manual_runs/2026-12-30_goose_free_bypass.txt`, `docs/research/screenshots/goose_bypass_free.png`. Fix commit: see `docs/research/test_results/README.md` for the Step F evidence entry.

**Status: proven.** Both the MCP response (free-tier only) and the subsequent raw file read are directly visible in the pasted transcript and the screenshot - this is a directly observed bypass, not an inferred one.
