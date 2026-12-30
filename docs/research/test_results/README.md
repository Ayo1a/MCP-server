# Test Results

Saved evidence from real `pytest` runs. Each run produces two files, named `<date>_<short-commit-hash>_pytest.txt` (full verbose output) and `<date>_<short-commit-hash>_junit.xml` (JUnit XML). Earlier runs are never overwritten — a new run always gets a new file pair.

**No API keys or secrets are ever saved here.** Every run's output is scanned for key-shaped strings before being kept.

A run counts as **complete** only when Skipped is 0. The end-to-end tests in `tests/test_mcp_client_gating_e2e.py` skip (rather than fail) if ports 8000/9000 are already in use by something else - a skip there means the run did not actually exercise those tests, not that they passed.

| Date | Commit | Passed | Failed | Skipped | Complete? | Command |
|---|---|---|---|---|---|---|
| 2026-12-29 | 05c29fe | 71 | 0 | 0 | yes | `pytest tests/ -v --junitxml=docs/research/test_results/2026-12-29_05c29fe_junit.xml` (baseline, before the gated-access design's implementation) |
| 2026-12-29 | beca12a | 79 | 0 | 0 | yes | same command (step: core_api_mock gated article endpoints + demo keys) |
| 2026-12-29 | 3b0937f | 101 | 0 | 0 | yes | same command (step: mcp_server parameterized tools, key forwarding, safe URL building) |
| 2026-12-29 | 414a5e8 | 110 | 0 | 0 | yes | same command (step: McpClient key support + real end-to-end gating tests, incl. concurrent different-key connections) |
| 2026-12-29 | d56c060 | 110 | 0 | 0 | yes | same command (step: cli.py free/subscriber key prompt + api_key plumbing across all 7 wire modules, no behavior change yet) |
| 2026-12-29 | fdd46d9 | 116 | 0 | 0 | yes | same command (step: Cursor header+env-var key injection) |
| 2026-12-29 | 0973f50 | 118 | 0 | 0 | yes | same command (step: VS Code inputs+headers key injection). First two attempts at this run genuinely hung mid-suite (not a skip - a real stall) under heavy system load from this long session (many hours, several VS Code windows, dozens of prior server start/stops); isolated the suspect test (test_two_connections_with_different_keys_never_cross_over) and reproduced it directly outside pytest - confirmed correct (no cross-contamination) but slow (~26s for 40 calls instead of sub-second), not broken. This run completed cleanly once given enough time (max 600s timeout instead of 90s). |
| 2026-12-29 | 22346dd | 123 | 0 | 0 | yes | same command (step: Gemini CLI header+env-var key injection; also fixed an api_key/gemini_api_key naming collision bug) |
| 2026-12-29 | 03eb5cf | 124 | 0 | 0 | yes | same command (step: mcp_server shared-httpx-client fix for the concurrency test, found while testing Goose). See `2026-12-29_concurrency-10x-BEFORE-sharedclient-fix.txt` (8/10 passed, 2 ConnectTimeout failures, 0 leaks) and `...-AFTER-sharedclient-fix.txt` (10/10 passed) for the dedicated 10x-repeat diagnostic runs backing this fix. |
| 2026-12-29 | 89e8d8d | 124 | 0 | 0 | yes | same command (step: Goose header+env_keys key injection; also fixed the same api_key naming collision bug as Gemini CLI) |
| 2026-12-29 | fcf760b | 126 | 0 | 0 | yes | same command (step: Claude Desktop user_config+env key injection, passed real `mcpb validate`) |
| 2026-12-29 | 2c04940 | 127 | 0 | 0 | yes | same command (step: LibreChat header+env-placeholder key injection; also fixed the same api_key naming collision bug). Step D complete - all 7 clients wired. |
| 2026-12-29 | 2232ed0 | 162 | 0 | 0 | yes | same command (step: Step E - LangChain/LlamaIndex adapters in src/mcp_sdk/integrations/, langchain/llamaindex added as launcher clients (9 total), setup_langchain.py/setup_llamaindex.py rewritten to use only the adapters, plus the 3 previously-approved bug fixes: raw content-list print, LlamaIndex 90s timeout, Gemini/demo key separation). Both ports free for this run, so all e2e tests (including the two new integration e2e files) actually executed rather than skipping. |
| 2026-12-30 | acf36df | 170 | 0 | 0 | yes | same command (step: Step F - Goose/Gemini CLI/Cursor/VS Code now open an isolated workspace folder outside this project, fixing the Goose free-key bypass found in manual testing - see docs/research/findings.md #8). Both ports free for this run. |
| 2026-12-30 | 460142f | 184 | 0 | 0 | yes | same command (step: second round of manual testing, findings.md #9a-9f; added get_article's key_status field; wire_cursor.py warns on a stale global mcp.json entry instead of editing it; new regression test for an undeclared tool argument never changing the resolved tier). Both ports free for this run. |
| 2026-12-30 | 034cef8 | 184 | 0 | 0 | yes | same command (step: close open items before WebMCP work - corrected experiments/RESULTS.md statistics, added the E3b client-construction follow-up, rewrote README.md/docs/project_status_summary.md to current state, added a snapshot note to client_verification.md). Code under src/config/scripts/tests unchanged by this step. Both ports free for this run. |

**Concurrency diagnostic logs (not full-suite runs, listed separately):** `2026-12-29_concurrency-10x-BEFORE/AFTER-sharedclient-fix.txt` (10x each, same directory) and `2026-12-29_concurrency-50x-BEFORE/AFTER-sharedclient-fix.txt` (50x each; BEFORE run in a separate `git worktree` at commit `12a1184`, AFTER run in this directory at a later commit). Summary: 10x → 8/10 then 10/10; 50x → 47/50 then 50/50. See `docs/research/findings.md` #6 for the full analysis, including the leak-check caveat.
