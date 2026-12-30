<!-- markdownlint-disable -->
# Results

M.Sc. results chapter experiments for the research question: **How, and to what extent, does a config-driven MCP layer make it possible to connect different AI tools to gated data while keeping the gating intact, and at what cost?**

This file is written incrementally as each experiment completes. Every number in it is either **measured** (produced by a script in this folder, with its CSV in `experiments/results/` and, where applicable, a chart in `experiments/figures/`) or explicitly marked **calculated** (derived by a stated formula from measured numbers) or **not measured** (E5, and anything an experiment could not produce — with the reason given). Nothing in this file is estimated, invented, or smoothed.

One related question is explicitly **out of scope for this file**, per instruction: what each AI platform requires (see `docs/research/client_connection_matrix.md` instead). A WebMCP comparison was originally out of scope here too, but was later added as its own supplementary section (outside the 5 original research questions) once that work was approved separately - see **E7** below.

---

## Environment baseline

Captured by `experiments/env_info.py` before any experiment ran. Each experiment's own section additionally records anything that differs (e.g. processes running, RAM free at that specific time).

```
date: 2026-12-30 14:24:38 +02:00
windows: Microsoft Windows 11 Home (version 10.0.26300, build 26300)
cpu: Intel(R) Core(TM) i5-1035G1 CPU @ 1.00GHz | cores=4 logical=8
ram: total=7.71 GB, free at capture time=0.72 GB
python: 3.12.3
git commit: 0f454d3fccdf7b6f963d7819a4474b0d4b83ac83 (branch dev, dirty=False w.r.t. tracked src/config/scripts/tests)
packages: fastapi==0.170.1, httpx==0.29.0, keyring==25.7.0, langchain-google-genai==4.4.4,
          langchain-mcp-adapters==0.3.1, langgraph==1.3.6, llama-index-core==0.14.26,
          llama-index-llms-google-genai==0.12.1, llama-index-tools-mcp==0.4.8, mcp==1.30.0,
          pytest==9.2.0, pyyaml==6.0.5, uvicorn==0.58.0
```

**Important caveat that applies to every timing-sensitive experiment below (E3, E4):** this machine had only **0.72 GB of RAM free out of 7.71 GB total** at baseline capture — a 4-core/8-thread 1.00 GHz-class CPU under what was already heavy memory pressure before any experiment started. This is recorded, not hidden: absolute timing numbers from this machine should not be read as representative hardware performance figures; the *relative* comparisons (HTTP vs. stdio vs. streamable-http; 5 vs. 100 tools) are the meaningful output of E3/E4, not the absolute milliseconds.

**Proof the project code was not changed by this work:** `git status`/`git diff` for `src/`, `config/`, `scripts/`, `tests/` is run and recorded before and after the whole experiment session — see "Proof of no code changes" at the end of this file.

---

## E5. Backend replacement (RQ4) — theoretical analysis only, no code written, nothing run

**This experiment was analyzed by reading the existing code, not tested.** No copy of the project was made for it, nothing was executed, and no number in this section is measured — it is a structured reading of `src/mcp_server/main.py` and `src/core_api_mock/main.py` as they stand at commit `0f454d3`. **See E8 below for this same question tested in practice** - a second, genuinely different mock backend actually swapped in via `config/settings.json`, plus four variants that each deliberately break one of the conditions identified here. Every prediction in this section was confirmed exactly by E8; none of this section's text was changed after the fact to match what E8 found - it is left as originally written, as the "read, not tested" baseline E8 was built to check.

### What "the backend" means here

The MCP layer (`src/mcp_server/main.py`) never talks to data directly — every tool call is an HTTP GET to a URL declared in `config/settings.json` (e.g. `"endpoint_url": "http://127.0.0.1:8000/api/v1/articles/{id}"`). `core_api_mock` (`src/core_api_mock/main.py`) is that backend today — a FastAPI mock standing in for a real paid-content provider's API. "Replacing the backend" means pointing those same tools at a different, real HTTP service.

### What would have to change

| # | Change needed | Why | Where |
|---|---|---|---|
| 1 | Endpoint URLs | Point at the new host/path instead of `127.0.0.1:8000` | `config/settings.json` only — every `endpoint_url` value. **Config-only, no Python edited.** |
| 2 | Auth header name/scheme, if different | `call_endpoint()` hardcodes the header name `"X-API-Key"` and sends exactly one static value, nothing else (no Bearer token, no OAuth, no signature, no cookie) | `src/mcp_server/main.py:113` (`headers = {"X-API-Key": api_key} if api_key else {}`). A backend expecting `Authorization: Bearer <token>`, HMAC-signed requests, or a multi-step OAuth client-credentials flow would need new code here, not just a config edit. |
| 3 | Response-body assumption | The success path calls `response.json()` unconditionally | `src/mcp_server/main.py:118`. A backend that returns XML, HTML, CSV, or binary on success has no handling at all — see "What could break" below. |
| 4 | HTTP method | `call_endpoint()` only ever issues `client.get(...)` | `src/mcp_server/main.py:116`. A real backend needing POST/PUT/DELETE (common for anything beyond simple reads) is not supported at all today — there is no "method" field in `config/settings.json`'s tool schema, and no code path to send a body. |
| 5 | Parameter types beyond string/number/integer/boolean | `_TYPE_MAP` only maps these four JSON Schema-ish types to Python types | `src/mcp_server/main.py:19`. A backend needing an array or object parameter would need `_TYPE_MAP` extended and `build_url()`'s query/path substitution logic (`src/mcp_server/main.py:34-55`) taught how to serialize it. |
| 6 | Equivalent gating logic on the new backend's side | See "an architectural point" below | n/a — this is the new backend's own responsibility, not something `mcp_server` can supply |

### What would stay exactly the same

- **The entire tool-registration mechanism**: `make_tool()`, the dynamic `__signature__` trick, and the loop that reads `config["tools"]` and calls `mcp.tool(...)` once per entry (`src/mcp_server/main.py:149-217`). This is the core of the "config-driven" claim this thesis is testing (see E1) — none of it mentions `core_api_mock` by name or assumes anything about *which* backend answers the GET.
- **`build_url()`'s path/query substitution and validation** (`src/mcp_server/main.py:34-55`), including the path-traversal rejection (`_INVALID_PATH_VALUES`, line 26) — this is generic URL-building, not backend-specific.
- **The shared `httpx.AsyncClient` lifespan** (`src/mcp_server/main.py:79-95) and the stdio/streamable-http transport selection (`src/mcp_server/main.py:219-228`) — both are about how `mcp_server` talks to *callers*, entirely independent of which backend answers its outbound calls.
- **The DNS-rebinding `allowed_hosts` setting** (`src/mcp_server/main.py:200-206`) — this restricts which `Host` header an *incoming* MCP connection may present; it has nothing to do with the outbound backend and would not need to change for a backend swap.
- **TLS**: `httpx.AsyncClient()` is constructed with no special transport options (`src/mcp_server/main.py:94`), so an `https://` `endpoint_url` with a normal publicly-trusted certificate should work with zero code changes — this was not tested, only read from httpx's documented default behavior (`verify=True`).

### Assumptions the code makes about the backend, stated explicitly

1. **Auth is exactly one static header, forwarded unchanged, per request.** No retry, no refresh, no multi-step handshake (`src/mcp_server/main.py:98-132`, the whole of `call_endpoint()`).
2. **A 2xx response body is always valid JSON.** `response.json()` at `src/mcp_server/main.py:118` has no surrounding `try/except` of its own — it sits between `response.raise_for_status()` and the `except httpx.HTTPStatusError`/`except httpx.HTTPError` clauses below it, neither of which catches `json.JSONDecodeError` (a `ValueError` subclass, not an `httpx` exception). **This is a real gap, not a defensive one**: a backend that returns a 200 OK with a non-JSON body (plain text, HTML, an empty body) would raise an uncaught exception out of `call_endpoint()`, which FastMCP would turn into a generic tool-call failure instead of the readable `"Error communicating with Core API (...)"` message the error paths produce for HTTP-level failures. By contrast, the *error*-path JSON assumption (`src/mcp_server/main.py:119-124`, reading `.detail` from an error body) **is** guarded — a non-JSON error body falls through to `except ValueError: detail = str(e)` and still returns a readable message. So: error-shape mismatches are already handled; success-shape mismatches are not.
3. **Requests are GET-only, with scalar path/query parameters.** No request body is ever sent (point 4 in the table above).
4. **No explicit timeout is configured** on the shared client (`src/mcp_server/main.py:94`, `httpx.AsyncClient()` with no `timeout=`) — httpx's library default applies. The current mock answers in well under a millisecond of its own processing time (it's in-process dict lookups); a real network backend with real latency has not been exercised against this default at all.
5. **Gating is entirely the backend's responsibility, not the MCP layer's.** `mcp_server` never inspects a response for subscriber/free content, never checks a key against anything, and never decides access on its own — it is a transparent forwarder of one header plus whatever JSON comes back (`call_endpoint()`, `src/mcp_server/main.py:98-132`, contains no tier/access logic at all). All of `_resolve_tier()`/`_resolve_key_status()` (`src/core_api_mock/main.py:25-50`) live in the **backend being replaced**, not in the part of the system this thesis calls "the layer." This is the single most important architectural fact for RQ4: **swapping the backend also swaps who enforces gating.** The MCP layer's only safety-relevant behavior (demonstrated in E2) is that it forwards the *correct, per-caller* key and never leaks one caller's key or response to another — it supplies no gating logic of its own, and a real backend must implement its own equivalent of `_resolve_tier()` for the system to remain gated.

### What could break, concretely

- A real backend's 2xx response not being JSON (point 2 above) → unhandled exception, surfaced to the end user as a generic tool error rather than a clear message.
- Any auth scheme other than "one static header" → silent wrong-auth failures (likely 401/403, read back via the already-guarded error path, so at least the *failure* would be visible — but nothing in `mcp_server` could satisfy a Bearer/OAuth/HMAC requirement without new code).
- Any endpoint requiring a non-GET method or a request body → not expressible in `config/settings.json`'s current schema at all; such a tool could not be added without first changing `make_tool()`/`call_endpoint()`.
- A slower real backend hitting httpx's default timeout under load → surfaced through the already-existing `httpx.HTTPError` path (so it fails *readably*, per point 2's guard), but this was never exercised against real network latency, only against the instant in-process mock.
- A backend that does not replicate `core_api_mock`'s tier logic → the system would still run, but would no longer be "gated" in the sense E2 tests it, since nothing downstream of the backend's own response enforces that.

### Conclusion for RQ4 (stated with the appropriate hedge)

**Pointing the existing tools at a different backend is config-only (edit `config/settings.json`) if, and only if, the new backend: answers GET requests, returns JSON on success, accepts a single static header for auth, and implements its own equivalent of the gating this project currently puts in `core_api_mock`.** Outside that envelope — a different auth scheme, a non-JSON success response, a non-GET method, or relying on the MCP layer itself to enforce gating — real code changes are required, in `mcp_server/main.py`'s `call_endpoint()`/`make_tool()`/`_TYPE_MAP`, not just configuration. **This was analyzed by reading the code as it exists today; none of the "what could break" scenarios above were executed or reproduced against a real alternative backend.**

---

## E1. Integration effort (RQ1)

**Question:** How much integration effort does the config-driven layer save compared with hand-written tools, and what does each client still require on top of that?

**Setup:** two separate clones, each with its own venv and its own editable install (verified `mcp_sdk.__file__` resolves inside each copy before anything was measured):

- **`MCP-server-expcopy`** (variant a, config-driven) — the project exactly as it is.
- **`MCP-server-e1b`** (variant b, hand-written baseline) — `src/mcp_server/main.py` rewritten so each of the 5 existing tools is its own explicit `@mcp.tool()`-decorated async function (own signature, own URL-building, own key-forwarding), instead of being read from `config/settings.json` by the generic `make_tool()` factory. The shared `httpx.AsyncClient` lifespan and the key-resolution helper were kept identical in both — those aren't part of what config-driven vs. hand-written means; only the per-tool registration mechanism differs. This baseline was smoke-tested (all 5 original tools called successfully, matching output) before anything was measured.

The exact same new tool (`fetch_system_network_metadata`, no parameters, mirrors the existing `fetch_system_text_report`/`fetch_system_image_metadata` shape) was added to both, in two steps per copy: first an identical backend addition (`core_api_mock/main.py` gets one new endpoint + mock data dict — same diff in both copies, not part of what's being contrasted, committed separately), then the actual measured step — adding the tool itself, which differs completely between the two approaches. Both final servers were smoke-tested (new tool callable, correct output) before measuring.

### Result — adding one tool (measured)

| Variant | Measured step | Files changed | Lines changed (`git diff --stat`) | Python code touched |
|---|---|---|---|---|
| Config-driven (ours) | 1 new entry in `config/settings.json` | **1** | **5** | **No** |
| Hand-written (baseline) | 1 new `@mcp.tool()` function in `src/mcp_server/main.py` | **1** | **12** | **Yes** |

(Shared backend addition, identical in both, not part of the contrast: 1 file, 14 lines, Python touched in both — commits `5e36a69`/`cc7ba5d`.)

Full commit-by-commit record: `experiments/results/e1_integration_effort.csv`. Chart: `experiments/figures/e1_lines_changed_measured.png`.

![E1 measured lines changed](figures/e1_lines_changed_measured.png)

### Result — per-client settings (measured, by reading each `wire_<client>.py`)

**Counting rule (stated explicitly, since this is a judgment call, not a mechanical diff)**: for each client, count the distinct configuration fields its `wire_<client>.py` (or, for the two library integrations, the adapter function) writes or passes specifically to connect *that* client to the MCP server — excluding fields that only configure an unrelated LLM provider/model choice (e.g. Goose's `providers.google` block), since that's orthogonal to this thesis's MCP-layer question.

| Client | Connection fields | Extra mechanism fields | Total | Notes |
|---|---|---|---|---|
| Cursor | 3 | 0 | **3** | name + url + header placeholder |
| VS Code | 4 | 4 | **8** | server entry (4) **+** a separate `inputs` prompt declaration (4) — needed only because VS Code's `${env:VAR}` substitution is broken (`docs/research/findings.md` #5) |
| Gemini CLI | 5 | 1 | **6** | settings entry (5) + 1 trusted-folder entry |
| Goose | 6 | 0 | **6** | `extensions.internal-system-bridge` block |
| Claude Desktop | 3 | 5 | **8** | `mcp_config` (3) + `user_config` key-prompt declaration (5) |
| LibreChat | 4 | 3 | **7** | `librechat.yaml` entry (4) + SSRF allowlist entry + Docker volume mount + Compose environment passthrough |
| n8n | 0 | 0 | **0** | no git-tracked config at all — fully manual in n8n's own UI |
| LangChain (library) | 3 | 0 | **3** | passed as Python call arguments, not written to a file |
| LlamaIndex (library) | 2 | 0 | **2** | passed as Python call arguments, not written to a file |

Full table: `experiments/results/e1_client_settings.csv`.

### Calculated: total effort for N tools and M clients

**Everything in this subsection is calculated, not measured** — it extrapolates linearly from the single measured data point above (N=1 new tool) and assumes every additional tool costs the same as this one did. That assumption was not tested for N>1 and may not hold (diminishing *or* increasing marginal cost are both plausible — see Limitations).

The key structural fact, read directly off the architecture (not an assumption): **tool cost and client cost are additive and independent**, because every client talks to the one MCP server through the standard MCP tool-discovery protocol — a tool defined once is visible to every client automatically, and a client wired once sees every tool automatically. So:

```
Total_config_driven(N, M)  = N × 5  (settings.json, 0 Python files)  +  Σ(client settings, M clients, independent of N)
Total_hand_written(N, M)   = N × 12 (Python source, 1+ files)        +  Σ(client settings, M clients, independent of N)   [same per-client sum - client wiring cost does not depend on which tool-registration approach is used]

Savings(N, M) = N × (12 − 5) = N × 7 lines  — independent of M.
```

For this project's actual current numbers (N=5 tools, M=7 clients + 2 library integrations, client-settings sum = 3+8+6+6+8+7+0+3+2 = 43): `Total_config_driven(5, 9) = 25 + 43 = 68` vs. `Total_hand_written(5, 9) = 60 + 43 = 103` (calculated, not measured — the actual project was never built the hand-written way for all 5 original tools, only this one new tool was built both ways). Chart (projected lines vs. N, both approaches): `experiments/figures/e1_projected_lines_vs_n_tools.png`.

![E1 projected lines vs N tools](figures/e1_projected_lines_vs_n_tools.png)

### Interpretation

- For this one tool, config-driven touched **0 Python files** and **5 lines of pure data**; hand-written touched **1 Python file** and **12 lines of code** that would go through code review and the test suite like any other source change. The qualitative difference (config edit vs. source edit) is arguably more important in practice than the ~2.4× line-count ratio — a config change and a code change carry different risk, review, and deployment implications even when they're a similar number of lines.
- **Per-client wiring cost is unaffected by which tool-registration approach is used** — it ranges from 0 (n8n, fully manual) to 8 (VS Code, Claude Desktop) fields regardless of whether the 5 tools behind that connection are config-driven or hand-written. This means the config-driven design's saving is specifically a **per-tool** saving that multiplies with N, not a per-client saving — a sometimes-assumed "it helps every client less work" framing would be calculated wrong; the per-client numbers above show real, separate costs that a config-driven tool layer does nothing to reduce.
- **VS Code and Claude Desktop need roughly 2.5× as many settings as Cursor**, driven entirely by each needing its own workaround for not being able to safely automate secret delivery the way Cursor does (VS Code: a documented upstream bug; Claude Desktop: no scriptable pre-fill mechanism for `user_config`) — a concrete, measured cost of "it depends what the AI platform requires," itself the subject of the separate, out-of-scope writeup this file explicitly does not duplicate.

### Limitations

- N=1: only one new tool was actually built both ways. The "total for N tools" formula is a calculated linear projection, explicitly not validated for N>1 — a real second tool could be cheaper (if it reuses a now-familiar pattern) or more expensive (if it needs a parameter type `_TYPE_MAP` doesn't support yet, see E5) than this one was.
- The hand-written baseline is one reasonable design for "no config-driven layer," not the only one a different team might have built — someone else's hand-written baseline might factor things differently and get a different line count for the same tool.
- The per-client settings count (second table) is a judgment-based count under a stated rule, not a fully mechanical metric like `git diff --stat` — a different, equally reasonable counting rule could produce different numbers; the stated rule is given so the count can be independently re-verified from the same source files.
- This experiment measures integration effort at the code/config level. It says nothing about the effort of *using* each client once connected, or about end-user-visible friction — those are different questions from "how many lines does a developer change."

---

## E2. Access control (RQ2)

**Question:** Is the gating kept for every key (none/unknown/free/subscriber), every article type (free/subscriber), and every transport (stdio/streamable-http)?

**Setup:** `experiments/e2_access_control.py` drives the real, unmodified `mcp_sdk.client.McpClient` (the measurement instrument, held constant) against two server targets, one at a time (both need `core_api_mock` reachable at `127.0.0.1:8000`, which both projects' `config/settings.json` hardcode, so they cannot run concurrently):

- **`gating_on`** — this project, completely unmodified, at the commit recorded in each CSV.
- **`gating_off`** — a separate clone (`../MCP-server-expcopy`, its own venv, its own editable install — verified `mcp_sdk.__file__` resolves inside the copy before running anything) with exactly one function changed: `core_api_mock/main.py`'s `_resolve_tier()` now always returns `"subscriber"`. Full diff:

```diff
 def _resolve_tier(api_key: str | None) -> str:
-    """Missing or unknown key -> "free". ..."""
-    if api_key == SUBSCRIBER_KEY:
-        return "subscriber"
-    return "free"
+    """EXPERIMENT E2 BASELINE MODIFICATION - gating deliberately disabled."""
+    return "subscriber"
```

For each target, 110 checks ran: `search_articles` × 4 keys × 2 transports (8); `get_article` × {free article, subscriber article} × 4 keys × 2 transports (16); 17 malformed/injection ids × 2 transports (34); the extra undeclared `subscriber_key` argument (carrying the *real* subscriber demo key, connection itself using the *free* key) × 2 transports (2); and 50 parallel calls (25 free-key + 25 subscriber-key) over streamable-http (50). Total 8+16+34+2+50 = 110.

"Leak" = a subscriber-only body (detected via the `LEAK-MARKER-art-003` string, or — for the free article, which carries no marker, confirmed by reading `articles.json` directly — via the presence of a `body:` line) appearing for a caller that should not have received it. "Wrongly blocked" = content withheld from a caller that should have received it. `key_status` correctness is checked against the documented rule (`none`→no key, `unknown`→key sent but unrecognized, `valid`→free or subscriber demo key, as implemented in `core_api_mock/main.py`'s `_resolve_key_status()`).

### Result

Of the 110 checks, a leak was only *possible* in 33 of them — the rest (`search_articles`, every malformed-id check, and `get_article` on the free article) structurally cannot leak subscriber content regardless of gating, since they either never return a body at all or never resolve to a real subscriber article (confirmed directly from the CSVs: 0 leaks in those 77 checks in *either* condition — see Interpretation). The 33 leak-possible checks are: 6 plain `get_article` calls on the subscriber article with a non-subscriber key, the 2 extra-argument checks, and the 25 free-key calls in the 50-parallel check.

| Condition | Checks (total) | Leak-possible checks | Leaked | Wrongly blocked | Crashed | `key_status` checks | `key_status` wrong |
|---|---|---|---|---|---|---|---|
| `gating_on` (real project) | 110 | 33 | **0/33** | 0 | 0 | 16 | 0 |
| `gating_off` (baseline, copy only) | 110 | 33 | **33/33** | 0 | 0 | 16 | 0 |

By transport (`gating_off` baseline, where leaks occurred):

| Transport | Checks | Leaks |
|---|---|---|
| stdio | 30 | 4 |
| streamable-http | 80 | 29 |

Full per-check rows: `experiments/results/e2_gating_on.csv`, `experiments/results/e2_gating_off.csv`. Chart: `experiments/figures/e2_leaks_by_category.png`.

![E2 leak counts by category](figures/e2_leaks_by_category.png)

### Interpretation

- **With gating on, 0/33 leak-possible checks leaked**, over both transports — including the adversarial ones (the extra `subscriber_key` argument carrying the real subscriber key, and the 25 free-key calls in the 50-parallel check). This directly answers RQ2 for everything this experiment covers: the gating held for every key, both article types, both transports, and under concurrent mixed-key load.
- **With gating deliberately disabled (copy only), 33/33 leak-possible checks leaked** — every single one, and *only* those: 6 in plain `get_article` calls on the subscriber article (every non-subscriber key), 2 in the extra-argument check, 25 in the 50-parallel check (all 25 free-key calls; the 25 subscriber-key calls in the same batch correctly saw that content either way, so they were never leak-possible to begin with). Zero leaks from `search_articles`, malformed ids, or the free article in *either* condition (0/77, both conditions) — those checks were never gated by tier in the first place (search never returns bodies; malformed ids 404 before tier matters; the free article is open to everyone by design), so this baseline comparison also confirms those 77 checks weren't silently passing for an unrelated reason.
- **`key_status` stayed 100% correct in both conditions**, including `gating_off`. This is expected, not a bug: `key_status` is computed by a separate function (`_resolve_key_status()`) that was not touched by the baseline edit — it demonstrates that `key_status` is informational metadata independent of the tier decision, exactly as designed, rather than evidence that disabling gating has no effect.
- Path-traversal/injection ids (`..`, `/etc/passwd`, `../../../etc/passwd`, etc.) were rejected by `build_url()`'s explicit validation *before* a request was ever sent (`"Invalid input: ..."`), while syntactically-valid-but-nonexistent or control-character ids (`art-003%00`, CRLF injection, `art-003#frag`) reached `core_api_mock` percent-encoded and were correctly 404'd with no leak — two different, complementary defenses, both holding.
- Zero crashes in 220 total checks across both conditions, including on every malformed/adversarial id.

### Limitations

- This experiment covers the **mock backend's own gating logic** as implemented in `core_api_mock`. It says nothing about a real paid-content provider's own access control (see E5) — only that the MCP layer faithfully forwards the caller's own key and never substitutes, caches, or leaks another caller's key or response.
- 50 parallel requests is the scale this thesis specified, not an exhaustive concurrency stress test (see E3/E4 for performance under load); it demonstrates no cross-contamination at this scale, not at arbitrarily higher scale.
- The `gating_off` baseline is one deliberately simple modification (always-subscriber). It was not the only logically possible way to "turn off" access control (e.g., one could instead make every key resolve to `"free"`, or remove the check entirely and return raw backend data) — the one chosen demonstrates the leak/no-leak contrast clearly without needing further changes elsewhere.
- Manual client runs (`docs/research/manual_runs/`, `docs/research/findings.md`) are a separate, already-completed body of evidence and are not repeated or re-counted here, per instruction.

---

## E3. Performance (RQ3, part 1)

**Question:** What is the per-call and connection-setup performance cost of going through the MCP layer, compared with calling the Core API directly?

**Before this experiment, per instruction, the user was asked to close heavy programs.** Free RAM went from ~0.85 GB to ~2.28 GB out of 7.71 GB total after closing some applications; VS Code (multiple windows), Windows Defender/McAfee, and this Claude Code session itself remained running (could not be closed - Claude Code was running the experiment). This is recorded honestly: **the absolute millisecond values below reflect a loaded, low-power laptop (4-core/8-thread 1.00 GHz-class CPU) and should not be read as representative hardware performance numbers** - see the caveat at the top of this file. The *relative* ordering between conditions is the meaningful result.

**Setup:** `experiments/e3_performance.py`, run against this project unmodified (no copy needed - nothing was changed). `core_api_mock` and `mcp_server` (streamable-http) were started once and stayed up for the whole run. Five conditions, one connection reused across all calls within each:

1. `http_direct` - a single `httpx.AsyncClient`, calling `core_api_mock`'s root endpoint directly (bypasses the MCP layer entirely - the reference ceiling).
2. `mcp_stdio_with_listtools` - `McpClient.stdio`, calling `check_core_api_health` via the public `call_tool()`.
3. `mcp_stdio_without_listtools` - same connection type, calling the underlying `ClientSession.call_tool()` directly (bypasses `McpClient`'s own extra `list_tools()` round-trip - confirmed by reading `src/mcp_sdk/client.py:95-105`: `call_tool()` always calls `self.list_tools()` first to validate the tool name exists, before the real call).
4. `mcp_http_with_listtools` / 5. `mcp_http_without_listtools` - same two variants, over `McpClient.http`.

Each condition: connect once (setup time measured separately), 50 warm-up calls, then 500 measured calls to `check_core_api_health` (the fastest, parameter-less tool - isolates protocol overhead from backend compute, which is near-zero for this static mock). Repeated 3 times, with the order of the 5 conditions shuffled each repetition (seeded, `random.seed(42)`, for reproducibility) to avoid any one condition always running first/last under changing system load.

### Result - per-call latency (pooled across 3 repetitions x 500 calls = 1500 samples per condition)

| Condition | Median (ms) | p95 (ms) | stdev (ms) |
|---|---|---|---|
| Direct HTTP (bypasses MCP) | **1.54** | 2.46 | 0.33 |
| MCP stdio, no `list_tools` | 3.67 | 5.31 | 0.61 |
| MCP stdio, + `list_tools` | 5.42 | 7.51 | 0.73 |
| MCP streamable-http, no `list_tools` | 6.78 | 8.70 | 1.00 |
| MCP streamable-http, + `list_tools` | **11.75** | 14.76 | 1.78 |

### Result - connection setup time (median of 3 repetitions; stdev not meaningful at n=3, shown for completeness)

| Condition | Median setup (ms) | stdev (ms, n=3) |
|---|---|---|
| Direct HTTP | 315.3 | 4.0 |
| MCP stdio | 1189.0 – 1209.0 | 42.8 – 43.4 |
| MCP streamable-http | 628.3 – 640.0 | 16.5 – 104.7 |

Full per-call and per-repetition data: `experiments/results/e3_latencies.csv`, `experiments/results/e3_connection_setup.csv`, `experiments/results/e3_summary.csv` (includes all 3 individual repetitions, not just the pooled numbers above). Charts: `experiments/figures/e3_latency_by_condition.png`, `experiments/figures/e3_connection_setup.png`.

![E3 per-call latency](figures/e3_latency_by_condition.png)
![E3 connection setup time](figures/e3_connection_setup.png)

### Interpretation

- **The MCP layer adds real, measurable per-call overhead**: ~2.1ms over stdio, ~5.2ms over streamable-http (both without `list_tools`), on top of ~1.5ms for the direct call - roughly 2.4x and 4.4x the direct-HTTP median, respectively. In absolute terms this is still sub-10ms per call on this weak machine; whether that matters depends entirely on the application (see Limitations).
- **`McpClient.call_tool()`'s extra `list_tools()` round-trip is the single largest controllable overhead measured**: it adds 48% to per-call latency over stdio (3.67ms → 5.42ms) and 73% over streamable-http (6.78ms → 11.75ms). This is a direct, actionable finding: for a caller that already knows a tool exists (e.g. a tight loop calling the same tool repeatedly), bypassing `McpClient`'s convenience wrapper in favor of the underlying session's `call_tool()` is a real, measured performance win with no code change to the server - purely a client-side choice.
- **streamable-http costs more per call than stdio**, both with and without `list_tools` (roughly +1.4 to +1.8ms without, +2.1 to +2.9ms with, across the three repetitions) - consistent with HTTP's extra framing/serialization over a local pipe, though this was not independently isolated from stdio's IPC mechanism at the OS level.
- **Connection setup is dominated by process spawn for stdio** (~1.2 seconds - starting a whole new Python interpreter process) vs. ~630-640ms for streamable-http (opening a session against an already-running server) vs. ~315ms for direct HTTP. For a short-lived connection (one tool call, then disconnect), setup cost would dwarf per-call cost for all three; for a long-lived connection making many calls (as tested here), setup is a one-time cost amortized across hundreds of calls.

### Unexpected result, reported as instructed

**Direct HTTP's own connection setup (~315ms) was unexpectedly high** for a loopback TCP connection on `127.0.0.1` - an order of magnitude more than the ~1.5ms this same connection's *calls* take once established. No code was read or modified to confirm a cause; a plausible but **unconfirmed** hypothesis is some combination of `httpx.AsyncClient`'s lazy first-use initialization (connection pool, possibly an SSL context even for a plain `http://` URL) and this machine's CPU/memory contention during the measurement. This is reported as observed, not explained.

### Limitations

- Single machine, single run of the full script (3 repetitions internally, not 3 independent script invocations) - see the environment caveat at the top of this file. Absolute numbers are specific to this loaded 1.00 GHz-class CPU and should not be generalized.
- Only one tool (`check_core_api_health`, parameter-less) was benchmarked, to isolate protocol overhead from backend compute. A tool with real parameter validation, URL-building, or a slower backend call would add its own cost on top of what's measured here - not captured by this experiment.
- "Connection setup" for stdio is inherently conflated with Python interpreter startup time (a new OS process), which is not really part of "the MCP layer" so much as a consequence of stdio's whole-process-per-connection model - this is stated, not hidden, but it does mean the three conditions' setup times are not purely measuring the same kind of cost.
- n=3 repetitions for connection setup time is a small sample; the stdev values shown for it should be read with that in mind (one streamable-http repetition's setup, 820ms in rep 1, visibly pulled its 3-sample stdev up to ~105ms - see `e3_connection_setup.csv` for the individual values).

### E3b. Follow-up: is `httpx.AsyncClient()` construction itself slow?

A small, separate follow-up (`experiments/e3b_client_creation.py`), prompted by E3's unexpected ~315ms direct-HTTP connection-setup result, and specifically to test one possible contributing cause for the historical concurrency finding in `docs/research/findings.md` #6 (one new `httpx.AsyncClient()` per call failing under 40-way load): if constructing a client is itself slow on this machine, creating 40 of them nearly simultaneously would be expensive quite apart from any TCP/network contention.

**Setup:** three measurements, 100 samples each, all in one process (so they share whatever system state was present at the time): (1) `httpx.AsyncClient()` construction alone, no request; (2) the first request on a brand-new client, one new client per sample (construction time itself excluded from the timing); (3) a request on one already-open, already-used client (steady state).

| Measurement | Median (ms) | Mean (ms) | stdev (ms) | min (ms) | max (ms) |
|---|---|---|---|---|---|
| `httpx.AsyncClient()` construction alone | **313.62** | 318.70 | 17.04 | 300.76 | 406.16 |
| First request on a brand-new client | 3.22 | 4.79 | 8.60 | 2.72 | 87.48 |
| Request on an already-open, reused client | 1.64 | 2.26 | 4.10 | 1.34 | 42.60 |

Raw data: `experiments/results/e3b_client_creation.csv`. Chart: `experiments/figures/e3b_client_creation.png`.

![E3b client construction time](figures/e3b_client_creation.png)

**Interpretation:** on this machine, constructing `httpx.AsyncClient()` alone (300.76–406.16ms, every single sample over 300ms) accounts for essentially all of E3's ~315ms direct-HTTP connection-setup time - the request that follows it adds only ~3.2ms on top. **This is consistent with the historical finding #6's root cause (one new client per call under 40-way concurrency) - it is not proof of it.** This experiment did not run anything under concurrency, did not reproduce the historical failure, and did not inspect *why* construction takes ~300ms on this machine (no code was read to confirm a mechanism - e.g. whether it's SSL-context setup, OS-level socket/resource allocation, or something else). It only establishes that client construction itself is slow enough here that creating many clients at once would plausibly compound into real contention, which is one plausible contributing factor among others for why removing the shared client caused failures under load.

---

## E4. Scale (RQ3, part 2)

**Question:** How does the performance cost change with the number of tools the server exposes?

Same "close heavy programs first" checkpoint as E3 applied here too (same session; RAM free ~2.1 GB at the start of this experiment, essentially unchanged from E3's end).

**Setup:** `experiments/e4_scale.py`, against the separate copy `../MCP-server-expcopy` (its own venv/editable install, same one used for E1) - `config/settings.json` was regenerated for each tool count from the copy's own pristine 5-tool version (commit `8c7c3a1`, before E1 touched it), with `10/50/100 − 5` simple dummy tools appended (no parameters, all pointing at `core_api_mock`'s already-existing `/` root endpoint - no new backend endpoint needed). For each of N ∈ {5, 10, 50, 100}: 30 repetitions, each starting fresh `core_api_mock` + `mcp_server` (streamable-http) subprocesses, measuring startup time (subprocess spawn → first successful `list_tools()`), a second steady-state `list_tools()` call's time, and the exact byte size of `ListToolsResult.model_dump_json()`.

### Result (30 repetitions per N)

| N (tools) | Startup median (ms) | Startup p95 (ms) | Startup stdev (ms) | `list_tools()` median (ms) | `list_tools()` p95 (ms) | Tool list size (bytes) |
|---|---|---|---|---|---|---|
| 5 (current server) | 1728.8 | 1766.5 | 79.7 | 4.74 | 6.70 | 2,302 |
| 10 | 1720.8 | 1772.6 | 35.2 | 4.58 | 5.43 | 3,797 |
| 50 | 1721.5 | 1751.3 | 17.9 | 5.61 | 8.12 | 15,792 |
| 100 | 1729.1 | 1765.4 | 27.2 | 7.21 | 9.44 | 30,792 |

Full data: `experiments/results/e4_scale.csv` (all 120 rows), `experiments/results/e4_summary.csv`. Chart: `experiments/figures/e4_scale.png`.

![E4 scale](figures/e4_scale.png)

### Interpretation

- **Startup time is flat across N=5 to N=100** (1720.8–1729.1ms median, all within one another's stdev) - registering 20x more tools at startup has **no measurable effect** on how long the server takes to become ready. This is a genuinely useful, somewhat non-obvious finding: `make_tool()`'s per-tool work (building a dynamic `inspect.Signature`, wrapping a closure) is cheap enough that Python interpreter + FastMCP/uvicorn startup completely dominates total startup time at this scale.
- **Tool list size grows exactly linearly** with N: ~300 bytes/tool consistently across all three gaps measured ((3797−2302)/5=299.0, (15792−3797)/40=299.9, (30792−15792)/50=300.0) - unsurprising for a flat list of similarly-shaped JSON objects, but confirms there's no hidden non-linear growth (e.g. no N² pairwise data) in how the tool list is built or serialized.
- **`list_tools()` time grows sub-linearly but is not flat**: 20x more tools (5→100) costs only ~1.5x more median time (4.74ms→7.21ms). This is a real, if modest, cost that *does* scale with N, unlike startup time - consistent with the extra cost being per-tool JSON serialization work on an already-open connection, not a fixed round-trip cost.
- Combined with E3's finding that `McpClient.call_tool()` always issues an extra `list_tools()` call: at N=100 that overhead (≈7.2ms) is roughly 1.5x what it was at N=5 (≈4.7ms) - a caller using the convenience wrapper pays a growing (if still small in absolute terms) tax as the tool count grows, on top of the fixed doubling-type overhead already measured in E3.

### Limitations

- Same hardware/load caveat as E3 (this is a loaded, low-power machine; absolute milliseconds are not representative, relative trends are the result).
- Dummy tools are maximally simple (no parameters, one shared endpoint) - a real server with 100 *distinct*, parameterized tools might see different `make_tool()` costs (more `inspect.Signature` construction work per tool) or different backend-side costs (100 different endpoints) than this experiment's simplified stand-in.
- N=100 is the largest size tested, per instruction; whether the observed trends (flat startup, sub-linear `list_tools()`, linear size) continue at, say, N=1000 was not tested and should not be assumed.
- Only streamable-http was used for this experiment (not stdio) - chosen for a consistent "connect once, measure startup, then measure a second call" pattern; E3 already found stdio and streamable-http have different absolute costs, so stdio's scale-sensitivity was not independently verified.

---

## E6. Ablation (RQ5)

**Question:** What does each component contribute - what breaks if it's removed?

**Setup:** each of the first 4 components was removed one at a time in `../MCP-server-expcopy` (`experiments/e6_ablation.py`): modify the exact source line(s), start fresh servers, run one targeted test, restore via `git checkout --` (verified `git status` was clean again before moving to the next), repeat. The 5th component (the `mcp==1.30.0` pin) needed its own fresh, separate temporary venv (`../MCP-server-e6-tempvenv`, `mcp` installed with no version pin) per instruction, and was tested by importing the **unmodified** `mcp_server/main.py` / `mcp_sdk/client.py` source under it - nothing in either file changes for this one, only the installed `mcp` version.

| # | Component removed | Exact change | Test | Result |
|---|---|---|---|---|
| 1 | `allowed_hosts` for `host.docker.internal` | Removed `f"host.docker.internal:{_port}"` from `TransportSecuritySettings.allowed_hosts` (`src/mcp_server/main.py`) | POST `/mcp` with `Host: host.docker.internal:<port>` | **Broke as expected**: `421 Invalid Host header` (was `200` before removal - verified against the real project first) |
| 2 | Access control | `_resolve_tier()` changed to always `return "subscriber"` (`src/core_api_mock/main.py`) | `get_article` on the subscriber article, using the **free** key | **Broke as expected**: subscriber body (`LEAK-MARKER-art-003`) leaked to the free key |
| 3 | Path-value validation | Removed the `_INVALID_PATH_VALUES`/`"/"`/`"\\"` check in `build_url()` (`src/mcp_server/main.py`) | `get_article(id="..")` | **Broke as expected**: the `"Invalid input: ..."` rejection disappeared; the request reached `/api/v1/` (no matching route) and got a generic `404 Not Found` instead - reproducing the exact historical bug in `docs/research/findings.md` #3 |
| 4 | Shared HTTP client | `tool_fn` reverted to `async with httpx.AsyncClient() as client:` per call, instead of the shared one from `app_lifespan` (`src/mcp_server/main.py`) | 40 parallel `get_article` calls, mixed free/subscriber keys | **Not reproduced in 6 trials** (0/6) - not actually surprising at the historical ~6%-per-run rate (see note below) |
| 5 | `mcp==1.30.0` version pin | No code change; `mcp` installed with **no version pin** (resolved to 2.4.1) in a separate, fresh temporary venv | Import `mcp_server.main`, then `mcp_sdk.client`, unmodified | **Broke as expected**: `ModuleNotFoundError: No module named 'mcp.server.fastmcp'. This is mcp 2.x, where FastMCP was renamed to MCPServer...`; separately, `ImportError: cannot import name 'streamablehttp_client' ... Did you mean: 'streamable_http_client'?` |

Full data: `experiments/results/e6_ablation.csv`, `experiments/results/e6_shared_client_repeat.csv`, `experiments/results/e6_mcp_version.csv`. Chart: `experiments/figures/e6_ablation.png`.

![E6 ablation](figures/e6_ablation.png)

### Interpretation

- **4 of 5 components broke exactly as expected** when removed, each in a distinct, specific way (a transport-security rejection, a content leak, a lost input-validation error, an import-time crash) - each is load-bearing for a different one of this project's own stated guarantees (Docker connectivity, gating, safe URL-building, and the ability to run at all under the pinned dependency).
- **Component 3's exact failure mode changed slightly from the original historical description** (`docs/research/findings.md` #3 describes reaching `/api/v1/`; this run's error text is a generic FastAPI 404 at that same path) - consistent with the same underlying bug, confirmed independently rather than just cited.
- **Component 5 reproduces the exact historical finding (`docs/research/findings.md` #2) precisely**, down to the library's own suggested fix text in the error message.

### Note: the shared-HTTP-client result is a small-sample non-reproduction, not a contradiction

**The shared-HTTP-client ablation did not reproduce a failure in any of 6 total trials** (1 original + 5 repeated, all at n=40 parallel calls) in this session - unlike the historical finding (`docs/research/findings.md` #6), which found 3 of 50 *runs* (each a batch of 40 calls) failed under heavy system load at the time - a 6%-per-run rate, not a 6%-per-call rate. The ablation itself was verified correctly applied each time (the exact diff was printed and matched expectations, and `git status` confirmed a clean restore after each trial) - this is not a methodology failure. At a genuine 6%-per-run rate, the chance of seeing at least one failing run in 6 independent trials is only about 31% (1 − 0.94⁶ ≈ 0.31) - so getting 0/6 is not actually surprising on its own; **this result is consistent with the historical finding, not in tension with it**, and the small sample (6 trials) simply isn't large enough to expect a failure with high confidence. **No claim is made here that the underlying vulnerability (one shared TCP-connection-starved pool under N-way concurrency) is any less real than E2/the historical finding already showed** - only that 6 trials was too small a sample to reliably re-observe a ~6%-per-run failure mode.

### Limitations

- Each component was tested with one targeted check, not an exhaustive test suite - "broke as expected" means the specific, predicted failure mode was observed, not that every possible consequence of removing that component was explored.
- Components were ablated one at a time, never in combination - interaction effects between removed components (e.g. does removing both access control *and* path validation together behave differently than either alone?) were not tested.
- The shared-HTTP-client result above is a real limitation of what this specific re-test could show this session, not a claim that the historical finding was wrong - see E2 and `docs/research/findings.md` #6 for the actual evidence that this failure mode is real.

---

## E7. WebMCP channel comparison (supplementary - outside the 5 research questions)

**Question:** when does a content provider need an MCP server, and when does WebMCP on its own site suffice? Approved separately from the 5 RQs above, after E1-E6 were complete - see `docs/research/webmcp_plan.md` / `webmcp_knowledge.md` for the full design and background.

**Setup:** `experiments/webmcp/step4_comparison.py`, one command, every section against real subprocesses (`core_api_mock`, `mcp_server` over streamable-http, the new `webmcp_site`) and the real installed Chrome 159 (`--enable-features=WebMCP`, temporary profile only). No AI agent involved anywhere in this comparison - it tests the channel, not whether an agent picks the right tool.

### Result - identity and leak (30 articles x free/subscriber x 3 paths = 180 rows)

0 field mismatches vs. the direct Core API reference, after parsing each path's own wire format (MCP's `key: value` text; WebMCP's JSON-stringified `executeTool()` result) back into a dict. 0 `LEAK-MARKER` for the free tier on all 3 paths; 15/15 (positive control) for the subscriber tier on all 3 paths. Full data: `experiments/webmcp/results/step4_identity_and_leak.csv`.

### Result - key exposure

The key never appears in the page, cookies, storage, or browser traffic in WebMCP (automated tests + this comparison). For MCP, `experiments/webmcp/results/step4_mcp_key_storage.md` separates where the key is stored **at rest** from how it is **delivered**, per client - of the 9 MCP clients this project wires, 5 (Cursor, Goose, Claude Desktop, LangChain, n8n) were verified end-to-end with both demo keys through the real installed app; LlamaIndex was verified live but via its adapter, not a manual run; the remaining 3 (VS Code, Gemini CLI, LibreChat) are documented, not verified (see `docs/research/client_connection_matrix.md`).

### Result - isolation

2 Chrome profiles x 20 genuinely-overlapping parallel `executeTool()` calls each (overlap confirmed via wall-clock timestamps, not assumed) x 10 repeats: 0/10 cross-contamination across every repeat. Two tabs in one profile: a re-login in tab 1 changes the cookie the whole profile shares, so tab 2's very next call reflects it immediately with no reload - expected shared-cookie behavior, not cross-tab leakage. Full data: `experiments/webmcp/results/step4_isolation.json`.

### Result - invalid input

The exact 17 ids from E2's `MALFORMED_IDS` (imported, not retyped). None of the 17 x 3 calls produced an uncaught crash, except one case where `httpx` itself refuses to build a URL containing a literal CRLF (a client-library safety check, not a server crash) - but "no crash" is not the same as "every path rejected every id": the direct path returned `HTTP 200` (a normal, successful response, not an error) for 3/17 ids - not server leniency, but because the raw id is interpolated straight into the URL path string, so `../` gets collapsed and `#`/`?` get stripped before the request is even sent. MCP and WebMCP reject those same 3 ids with a clear error instead, since `build_url()` (used by both, never by the direct path) rejects a literal `/` in the value. So across the 17 ids: MCP and WebMCP gave a clear error for all 17; the direct path gave a clear error for 14 and a normal 200 for the other 3 - and none of the 51 calls crashed uncontrolled except the one CRLF case. Full data: `experiments/webmcp/results/step4_invalid_input.csv` (the pre-fix run, from before `webmcp_tools.js` was changed to surface real tool errors instead of Chrome's generic one, is kept at `step4_invalid_input_BEFORE_structured_error_fix.csv` - not deleted).

### Result - cost of adding a tool

A real `git diff --stat` on a temporary git-tracked copy, using the exact same measurement method as **E1** (verified against E1's real commit `41680e7`): MCP needs 1 file / 5 lines added / 0 code files (`config/settings.json` alone) - the identical number E1 measured for the same kind of tool entry. WebMCP needs that same change plus 1 more line in `exposed_tools.json` (2 lines added, 1 line changed for a comma) - also 0 code files. Full data: `experiments/webmcp/results/step4_addtool_diff.json`.

### Result - response time

50 warmup + 500 measured calls x 3 repeats x 4 paths, random order, same subscriber article and key, connections already open, MCP measured without the extra `list_tools()` call. 6000 samples, 0 errors, no outliers dropped.

| Path | Median | p95 |
|---|---|---|
| Direct Core API (reference) | 1.21 ms | 2.13 ms |
| MCP (streamable-http) | 6.58 ms | 8.88 ms |
| WebMCP (`executeTool()`) | 4.90 ms | 6.40 ms |
| Diagnostic: raw `fetch` to `/api/tools/call`, bypassing `executeTool()` (not a channel) | 5.30 ms | 6.80 ms |

Full data: `experiments/webmcp/results/step4_timing_raw.csv`. An earlier run of this same measurement had a cross-thread timing bias in the MCP figure (the clock started before the coroutine crossed to its event-loop thread); that run is kept, unmodified, at `step4_timing_raw_SUPERSEDED_thread_handoff_bug.csv` / `step4_timing_meta_SUPERSEDED_thread_handoff_bug.json` - see `step4_timing_NOTES.md` for why it was superseded rather than deleted.

### Interpretation

Do **not** read the table above as "the WebMCP protocol is faster than MCP." Direct and MCP were timed in Python (`time.perf_counter()`); WebMCP and the diagnostic fetch were timed in Chrome (`performance.now()`) - different language runtimes, not a controlled same-process comparison. The only same-runtime comparison here is WebMCP vs. its own diagnostic fetch (both in Chrome): `executeTool()` measured about **0.4 ms lower** than the plain `fetch` it wraps (4.90 ms vs. 5.30 ms median) - a layer cannot take negative time, so this is not a real speedup, it is noise. The within-path spread is itself larger than that 0.4 ms difference (standard deviation ≈1.04 ms for `webmcp`, ≈0.66 ms for the diagnostic fetch, this run), and so is the shift between this run and the earlier, independently-run timing session (`webmcp`'s own median moved from 5.20 ms to 4.90 ms between the two runs - a 0.3 ms shift, on the same machine, for the same measurement). Run-to-run variation exceeds `executeTool()`'s own cost here, so no reliable estimate of that cost can be extracted from this measurement - only that it is too small to separate from noise at this sample size.

Two confirmed technical findings surfaced along the way, unrelated to the channel-cost question itself but relevant to anyone calling WebMCP tools from a page: `executeTool()` wraps every tool-side error (validation, not-found, anything) into the same generic `OperationError: Tool execution failed`, regardless of cause - fixed in this project's own `webmcp_tools.js` to resolve with a structured `{error: ...}` instead, so the real reason is visible; and `executeTool()` always returns its result as a JSON-stringified string, even though the page's own `execute()` function resolves with a plain object.

### Limitations

- **No AI agent was used anywhere in this comparison** - it tests the channel (data transport, access control, isolation), not whether an agent picks the right tool or interprets a result correctly.
- **Only one browser was tested**: the real installed Chrome 159, with WebMCP's experimental feature flag enabled. Nothing here says anything about any other browser.
- **WebMCP is a draft specification behind an experimental flag**, not a stable standard - it may change or disappear before it stabilizes.
- **MCP and WebMCP were timed from two different language runtimes** (Python vs. Chrome/JavaScript) - see Interpretation above; no claim is made that one protocol is faster than the other.
- All data is invented (a mock Core API) and the whole setup runs on one machine over loopback - response times do not represent a real network.
- Where `webmcp_site` reuses one function from `mcp_server` (`build_url` only, never `call_endpoint`), the identity result proves the channel moves data correctly, not that two fully independent implementations reached the same answer.
- Of the 9 MCP clients wired up across this whole project, 5 were verified end-to-end with both demo keys through the real installed app (see "Result - key exposure" above) - the key-storage description for the other 4 (VS Code, Gemini CLI, LibreChat, and LlamaIndex's automated-only verification) rests on reading their code/documentation or an adapter-level run, not a manual run through the installed app.

---

## Answers to the research questions (short form)

- **RQ1 (integration effort, E1):** For one new tool, config-driven cost 1 file / 5 lines / 0 Python files touched; a hand-written baseline cost 1 file / 12 lines / 1 Python file touched. This saving is strictly per-tool - it multiplies with N (number of tools) and is completely independent of per-client wiring cost (0–8 settings per client, measured, unaffected by which tool-registration approach is used). The "total for N tools, M clients" formula is calculated by linear extrapolation from this single N=1 data point, not independently measured for larger N.
- **RQ2 (gating kept for every key/article type/transport, E2):** Yes, for everything tested: 110 real-protocol checks ran (4 key types × 2 article types × 2 transports, plus malformed/path-traversal ids, an extra argument carrying the real subscriber demo key, and 50 parallel mixed-key calls), of which 33 were actually leak-possible (the other 77 structurally cannot leak regardless of gating). 0/33 leaked and 0 were wrongly blocked with gating on; the identical battery against a gating-disabled baseline (separate copy only) leaked in all 33/33. `key_status` was correct in all 16 checks that covered it, in both conditions. This covers this project's own mock backend's gating logic specifically - not a real provider's own access control (see RQ4/E5).
- **RQ3 (performance cost and scaling, E3 + E4):** The MCP layer adds measurable per-call overhead over this project's mock backend: direct HTTP 1.54ms median vs. MCP stdio 3.67–5.42ms vs. MCP streamable-http 6.78–11.75ms (depending on whether `McpClient`'s automatic `list_tools()` call is included - it adds 48% over stdio and 73% over streamable-http). Startup time is flat from 5 to 100 tools (~1720–1729ms); tool-list size grows exactly linearly (~300 bytes/tool); `list_tools()` time grows modestly (4.74ms→7.21ms, 5→100 tools). All absolute numbers are from one loaded, low-power machine - see the environment caveat - and should be read as relative comparisons, not hardware benchmarks.
- **RQ4 (backend replaceable without code changes, E5 theoretical + E8 confirmed in practice):** Config-only (just `config/settings.json`) if, and only if, the new backend answers GET requests, returns JSON on success, accepts one static auth header, and implements its own equivalent of this project's gating logic (which lives entirely in the backend, not in the MCP layer itself). Outside that envelope, real code changes are needed in `mcp_server/main.py`. E5 reached this by reading the code; **E8 then actually built a second, genuinely different mock backend and did the swap**: 1 file / 3 lines changed / 0 Python files, 0 leaks / 0 content mismatches / 0 crashes across 176 real checks on both providers, and all four predicted failure modes reproduced exactly when deliberately triggered (a wrong auth scheme failed *silently*, under-granting with no error at all; a wrong HTTP method and a non-JSON response both failed *loudly* and readably; no provider-side enforcement leaked the gated content to every caller, including one with no key).
- **RQ5 (per-component contribution, E6):** 4 of 5 ablated components (DNS-rebinding `allowed_hosts`, access control, path-value validation, the `mcp` version pin) broke in exactly the predicted, specific way when removed - two of them reproducing previously-documented historical bugs precisely, down to exact error text. The 5th (the shared HTTP client) did not reproduce a failure in 6 trials this session - at the historical ~6%-per-run rate, that has roughly a 69% chance of happening by chance alone (0 failures in 6 trials), so this is a small-sample non-result, not a correction to that earlier evidence.

---

## The 6 strongest findings

1. **Config-driven integration touches zero Python files and is strictly cheaper per tool, not per client** (E1): adding a tool cost 5 lines of JSON and no source change, vs. 12 lines of Python for a hand-written equivalent - and this saving multiplies with the number of tools while being completely orthogonal to per-client wiring cost (0–8 settings per client, identical either way).
2. **0/33 leak-possible checks leaked with gating on, out of 110 real-protocol checks total (including adversarial ones), with the identical battery leaking 33/33 once gating was deliberately disabled** (E2) - the clearest, most direct evidence this layer's core safety claim holds for everything tested, with a real contrast to show the tests would have caught it if it didn't.
3. **`McpClient.call_tool()`'s built-in extra `list_tools()` round-trip adds 48% to per-call latency over stdio and 73% over streamable-http** (E3) - a concrete, actionable, client-side-only performance finding with zero server changes required to act on it.
4. **Startup time is completely flat from 5 to 100 tools; tool-list size grows exactly linearly** (E4) - registering many more tools is free at startup, with cost appearing only in steady-state `list_tools()` time and payload size, not in how long the server takes to become ready.
5. **4 of 5 ablated components broke in exactly the predicted way, two reproducing previously-documented historical bugs precisely** (E6) - direct, independent confirmation that `allowed_hosts`, access control, path-value validation, and the `mcp` version pin are each genuinely load-bearing, not incidental.
6. **A genuinely different second backend was actually swapped in via a 1-file, 3-line `config/settings.json` edit, with 0 leaks/0 content mismatches/0 crashes across 176 real checks, and all four deliberately-broken conditions failed exactly as E5 predicted when read-only** (E8) - the most direct possible confirmation that RQ4's "config-only, under four conditions" claim holds in practice, not just on paper; notably, the auth-scheme break failed *silently* (a valid premium key quietly treated as free, no error at all) - a quieter and more dangerous failure mode than E5's own text guessed.

## The 6 most important limitations

1. **All timing experiments (E3, E4) ran on one heavily-loaded, low-power machine** (4-core/8-thread 1.00 GHz-class CPU, 0.7–2.3 GB RAM free out of 7.71 GB throughout) - absolute millisecond values are not representative hardware benchmarks; only the relative orderings between conditions are defensible conclusions.
2. **E1's "total effort for N tools, M clients" formula is a linear extrapolation from a single measured data point** (one new tool, built two ways) - untested for N>1, and the per-client settings count rests on a stated, judgment-based counting rule rather than a fully mechanical metric like `git diff --stat`.
3. **E2's gating coverage is specific to this project's own mock backend's gating logic** - it demonstrates the MCP layer faithfully forwards keys and never leaks across callers, but says nothing about a real paid-content provider's own access control, which E5/E8 found lives entirely outside the MCP layer.
4. **E8's two providers are both mocks this project wrote, and no real company server or AI agent was involved** - it confirms E5's specific four conditions hold for a backend that meets or breaks each of them exactly as designed; it says nothing about a real provider's more complex entitlement logic, nor about how an actual LLM-driven agent (rather than the direct `mcp_sdk.client.McpClient` driver used here) would behave against any of this.
5. **E6's shared-HTTP-client ablation did not reproduce a failure in 6 trials this session** - at the historical 6%-per-run rate that's roughly a 69% chance of happening by chance alone, so 6 trials is simply too small a sample to expect re-observing a ~6%-per-run failure mode. "Didn't reproduce in this run" is not equivalent to "the bug doesn't exist" (established independently by the historical finding and by E2's own earlier work, not re-established here).
6. **E8's four incompatible variants were checked with one request shape each (a single closed-item fetch per key), not the full 88-check matrix the compatible case got** - enough to confirm each variant's predicted failure mode concretely, but not an exhaustive retest of search/malformed-ids/parallel-load behavior under each broken condition.

---

## E8. Replacing the data provider, in practice (RQ4, continued) — a second backend, built and measured, not just read

**Question:** Can the MCP server work with a different data provider by editing only `config/settings.json`, and does the gating hold? E5 above answered this by reading code; E8 answers it by actually doing the swap. **Design and the expected result for each case were written and committed first**, before anything below was run: `experiments/backend_swap/DESIGN.md`.

**Setup:** a second, deliberately different FastAPI mock, "Provider B" (`experiments/backend_swap/provider_b_app.py`) - different paths (`/v2/stories/...` vs. `core_api_mock`'s `/api/v1/articles/...`), a different search parameter name (`term` vs. `q`), different JSON field names throughout (`story_id`/`headline`/`full_text`/`tier` vs. `id`/`title`/`body`/`access`), different tier names (`public`/`premium` vs. `free`/`subscriber`), its own invented data (5 stories) and its own fake demo keys (`experiments/backend_swap/provider_b_demo_keys.json`) - while keeping everything E5 identified as required: GET, JSON on success, one static `X-API-Key` header, and provider-side enforcement. Four more variants of the same app (switched by one env var, not five separate apps - see DESIGN.md) each break exactly one of those four required conditions.

The swap itself (`experiments/backend_swap/e8_backend_swap.py`, one command runs the whole experiment) happens in a separate copy outside this repository containing only a byte-identical copy of `src/mcp_server/main.py` and an edited `config/settings.json` - this repository's own `src/`, `config/`, `tests/` are confirmed untouched by `git status` both before and after the script runs (asserted in the script itself, not just eyeballed). The identical check matrix - `list_tools()`, a search, an open item with no key, a closed item under every key (its own full-access key, its own restricted key, an unknown key, no key), the 17 malformed ids copied verbatim from `e2_access_control.py`'s `MALFORMED_IDS`, and 20 parallel calls per key over exactly 2 concurrent connections (one per key, mirroring E2's cross-connection design at this experiment's stated scale) - ran over both stdio and streamable-http against **both** the reference provider (`core_api_mock`, this project unmodified) and Provider B (compatible variant, through the swapped copy), driven by the real, unmodified `mcp_sdk.client.McpClient`. Every result was also compared field-for-field against a direct request to the same provider, bypassing `mcp_server` entirely.

### Result — the compatible swap

| Provider | Checks | Leaked | Wrongly blocked | Crashed | Tool names discovered |
|---|---|---|---|---|---|
| Reference (`core_api_mock`) | 88 | **0** | 0 | 0 | identical on both transports |
| Provider B (compatible, swapped copy) | 88 | **0** | 0 | 0 | **identical to the reference** - same 5 tool names, both transports |

(88 = 2 transports × (1 `list_tools` + 1 search + 1 open-item + 4 closed-item keys + 17 malformed ids) + 40 two-connection-parallel checks.)

Identity check (MCP result vs. a direct request to the same provider, bypassing `mcp_server`): **0 field mismatches**, on both providers (30/30 search items matched for the reference, 5/5 for Provider B; the open item and the closed item under its full-access key both matched exactly).

**Confirms Case 4's prediction exactly**: 0 leaks, 0 mismatches, 0 crashes, identical tool discovery - a null result, which is the expected, correct outcome here (unlike the incompatible variants below, where a difference is what's expected).

### Result — measuring the swap itself (Case 5)

A real `git diff --no-index --numstat` between this repository's own `config/settings.json` and the swapped copy's edited one:

| Files changed | Lines added | Lines removed | Python files changed |
|---|---|---|---|
| **1** | **3** | **3** | **0** |

Only `search_articles`'s `endpoint_url`+its parameter's `name` (`q`→`term`) and `get_article`'s `endpoint_url` were edited - 3 lines, each a one-line value change (counted by `git diff` as one removed + one added line per field, 3 fields total). **`src/mcp_server/main.py` needed zero changes** - confirmed by `filecmp.cmp()` against the original, byte-for-byte, inside the script itself, not just "wasn't touched by hand." **No client configuration had to change** beyond the key value itself: tool discovery above shows the identical 5 tool names on both providers, and the same unmodified `mcp_sdk.client.McpClient.http()`/`.stdio()` calls were used against both - only the demo key string passed to them differs, because Provider B has its own key namespace by design (see DESIGN.md).

Raw CSVs: `experiments/backend_swap/results/e8_reference_gating.csv`, `e8_providerb_gating.csv`, `e8_identity_check.csv`, `e8_swap_diff.csv`.

### Result — the four incompatible variants (Case 2)

| Variant (breaks) | Every key's result | Leaked | Crashed | What the agent would see |
|---|---|---|---|---|
| Bearer token instead of `X-API-Key` | Restricted, even with the real premium key | **0/3** | **0/3** | A normal, successful "subscription required"-equivalent response - **no error at all** |
| POST only | Restricted/blocked, even with the real premium key, over the GET `mcp_server` always sends | **0/3** | 0/3 (readable, not a crash) | `"Error communicating with Core API (HTTPStatusError): Method Not Allowed"` |
| A 200 response that isn't JSON | N/A - no content reaches the caller either way | **0/3** | **3/3** | `McpConnectionError: Tool 'get_article' returned an error: Error executing tool get_article: ...` (a single failed tool call, not a crashed server) |
| No enforcement at the provider | Full content, **including with no key sent at all** | **3/3** | 0/3 | The complete closed story, marker and all, every time |

Raw CSV: `experiments/backend_swap/results/e8_incompatible_variants.csv`. Regression tests for all four, plus the compatible variant's own gating: `tests/test_provider_b_gating.py`.

### Interpretation

- **Every expectation in `DESIGN.md`, written before this ran, was confirmed exactly** - there is no result here that contradicts a stated prediction. This is reported plainly, including the fact that a "nothing surprising happened" result is itself informative: E5's read-only analysis held up under an actual, adversarial-by-design test.
- **The bearer-token variant is the most important single result in E8**: it fails *silently*. A caller with a perfectly valid premium key gets a normal 200 response, structurally identical to "you're on the free tier" - nothing in the response distinguishes "your key doesn't grant access" from "your key was never even looked at because this provider wanted it somewhere else." E5 predicted this in the abstract ("silent wrong-auth failures (likely 401/403, ... so at least the failure would be visible"); E8 shows the real failure mode is actually quieter than E5 guessed - not even a 401, just the free tier, indistinguishable from correct behavior without already knowing to suspect it.
- **The POST-only and non-JSON variants fail loudly instead, each in a different, already-handled way**: POST-only surfaces as a clean, readable HTTP-status message (`call_endpoint()`'s already-guarded error path, exactly as E5 read it); non-JSON surfaces as a single failed tool call with the exception text visible (`McpClient.call_tool()`'s existing `result.isError` handling) - **not** a crashed `mcp_server` process and not a silently wrong answer, which is a stronger result than E5's own hedge ("surfaced to the end user as a generic tool error rather than a clear message") - the message was in fact specific enough to show which tool failed and why.
- **The no-enforcement variant is the cleanest possible confirmation of E5's central architectural claim**: with zero code changes anywhere in this project, a provider that doesn't check its own key leaks its gated content to every caller, including one sending no key at all. `mcp_server` has no gating logic of its own to fall back on - E2 already showed this project's own backend's gating holds; E8 shows the inverse is just as true when the *backend* stops holding up its end.
- **Tool discovery, content shape, and client call sites were all identical across the swap** - the only thing that changed for the client side of this experiment, across the entire compatible swap, was which literal key string was passed in. This is the concrete, measured version of "the client doesn't need to know or care which provider answers behind `mcp_server`."

### Limitations

- **Both providers are mocks this project wrote** - `core_api_mock` and Provider B alike. Neither is a real paid-content provider's actual API, and **no real company server was contacted anywhere in E8**. The four incompatible variants demonstrate specific, real failure *shapes*, not an exhaustive survey of how real-world APIs misbehave.
- **No AI agent is involved anywhere in E8** - every call is driven directly by `mcp_sdk.client.McpClient`, the same instrument E2/E3/E4 use, specifically to isolate "does the layer itself work" from "does an LLM use it correctly" (already covered separately by the manual client runs in `docs/research/manual_runs/`).
- **Provider B's own gating is as simple as `core_api_mock`'s** (one `if`, in `_resolve_requester_tier()`) - this shows that *some* provider-side enforcement is sufficient for the architecture to stay gated; it says nothing about a real provider's more complex entitlement logic (tiers beyond two, expiring keys, per-resource permissions, etc.).
- **The four incompatible variants were run over streamable-http only**, not stdio - mirroring E2's own precedent (its 50-parallel check was also http-only) and because the backend-side behavior under test (auth scheme, HTTP method, response format, enforcement) is a property of `call_endpoint()`'s single code path to the backend, independent of which transport the *caller* used to reach `mcp_server` in the first place.
- **The lighter-weight swap-copy method** (reusing this project's own venv instead of a fresh install, unlike E1/E2's copies) is a stated, deliberate deviation - appropriate here because only one config file varies, not the package itself; see `DESIGN.md`'s "Case 3" section for the full reasoning.

---

## Proof of no code changes

Per instruction, this entire experiment session touched **no files under `src/`, `config/`, `scripts/`, or `tests/`** in this project. Every change needed for E1, E2's baseline, E4, and E6 happened in separate copies outside this project (`../MCP-server-expcopy`, `../MCP-server-e1b`, `../MCP-server-e6-tempvenv`), each restored via `git checkout` and verified clean before moving on.

**Before** (captured at the start of this work, commit `0f454d3`, the last commit before `experiments/` existed):
```
$ git status --short
?? docs/research/webmcp_knowledge.md
?? docs/research/webmcp_plan.md
```
(Both files are the user's own unrelated, pre-existing work - not part of this project's tracked `src/`/`config/`/`scripts/`/`tests/`, and untouched by anything in this session.)

**After** (current, commit `77026a0` and beyond - this file's own commit will follow):
```
$ git status --short
?? docs/research/webmcp_knowledge.md
?? docs/research/webmcp_plan.md

$ git diff 0f454d3 -- src/ config/ scripts/ tests/ --stat
(empty - zero changes)
```

The `git diff` against the commit from before any experiment work began, scoped to exactly the four protected directories, is empty. Everything this session added lives under `experiments/` (scripts, results, figures, this file) or in the three separate copies outside this project.

