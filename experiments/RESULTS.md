<!-- markdownlint-disable -->
# Results

M.Sc. results chapter experiments for the research question: **How, and to what extent, does a config-driven MCP layer make it possible to connect different AI tools to gated data while keeping the gating intact, and at what cost?**

This file is written incrementally as each experiment completes. Every number in it is either **measured** (produced by a script in this folder, with its CSV in `experiments/results/` and, where applicable, a chart in `experiments/figures/`) or explicitly marked **calculated** (derived by a stated formula from measured numbers) or **not measured** (E5, and anything an experiment could not produce — with the reason given). Nothing in this file is estimated, invented, or smoothed.

Two related questions are explicitly **out of scope for this file**, per instruction: what each AI platform requires, and a comparison with WebMCP.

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

**This experiment was analyzed by reading the existing code, not tested.** No copy of the project was made for it, nothing was executed, and no number in this section is measured — it is a structured reading of `src/mcp_server/main.py` and `src/core_api_mock/main.py` as they stand at commit `0f454d3`.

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

## Answers to the research questions (short form)

*(Filled in as each experiment completes — see each RQ's linked experiment(s) for the full data and reasoning.)*

- **RQ1** (integration effort, E1): *pending*
- **RQ2** (gating kept for every key/article type/transport, E2): *pending*
- **RQ3** (performance cost and scaling, E3 + E4): *pending*
- **RQ4** (backend replaceable without code changes, E5): *pending — theoretical analysis only, not tested*
- **RQ5** (per-component contribution, E6): *pending*

---
