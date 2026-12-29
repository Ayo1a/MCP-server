# Test Results

Saved evidence from real `pytest` runs. Each run produces two files, named `<date>_<short-commit-hash>_pytest.txt` (full verbose output) and `<date>_<short-commit-hash>_junit.xml` (JUnit XML). Earlier runs are never overwritten — a new run always gets a new file pair.

**No API keys or secrets are ever saved here.** Every run's output is scanned for key-shaped strings before being kept.

| Date | Commit | Passed | Failed | Command |
|---|---|---|---|---|
| 2026-12-29 | 05c29fe | 71 | 0 | `pytest tests/ -v --junitxml=docs/research/test_results/2026-12-29_05c29fe_junit.xml` (baseline, before the gated-access design's implementation) |
| 2026-12-29 | beca12a | 79 | 0 | same command (step: core_api_mock gated article endpoints + demo keys) |
| 2026-12-29 | 3b0937f | 101 | 0 | same command (step: mcp_server parameterized tools, key forwarding, safe URL building) |
| 2026-12-29 | 414a5e8 | 110 | 0 | same command (step: McpClient key support + real end-to-end gating tests, incl. concurrent different-key connections) |
