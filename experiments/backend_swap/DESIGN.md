# E8 design: replacing the data provider (RQ4, in practice)

Written and committed before anything in this experiment is run, per instruction.
E5 (`experiments/RESULTS.md`) answered this question by **reading the code**.
E8 answers it by **actually doing the swap** against a second, genuinely
different backend, and recording what really happens - including the four
ways E5 predicted it could fail.

**Question:** Can the MCP server work with a different data provider by
editing only `config/settings.json`, and does the gating hold? Across
**stdio and streamable-http**, for **tool discovery, search, an open
article, a closed article under every key (its own premium key, its own
public key, an unknown key, no key), the 17 malformed ids from E2, and 20
parallel calls per key over two connections**.

---

## What "Provider B" is, and why it must genuinely differ

A second backend that merely re-served `core_api_mock`'s own data under the
same shape would not test anything - the question is whether `mcp_server`
*assumes* anything about the specific backend behind `config/settings.json`,
and the only way to find an unstated assumption is to violate the ones that
don't matter and keep the ones E5 identified as required (GET, JSON, one
static header, provider-side enforcement). So Provider B deliberately differs
from `core_api_mock` in everything **not** on that required list:

| | `core_api_mock` (existing) | Provider B (new, `experiments/backend_swap/provider_b_app.py`) |
|---|---|---|
| Paths | `/api/v1/articles/search`, `/api/v1/articles/{id}` | `/v2/stories/search`, `/v2/stories/{story_id}` |
| Search parameter name | `q` | `term` |
| Resource field names | `id`, `title`, `section`, `date`, `summary`, `body`, `access` | `story_id`, `headline`, `category`, `published_on`, `blurb`, `full_text`, `tier` |
| Tier names | `free` / `subscriber` | `public` / `premium` |
| Status field names | `caller_tier`, `key_status` | `requester_tier`, `credential_status` |
| Demo keys | `demo-free-key-001` / `demo-subscriber-key-001` (`config/demo_keys.json`) | `providerb-public-7f3a` / `providerb-premium-9c1d` (`experiments/backend_swap/provider_b_demo_keys.json`) - fake, public, invented for this experiment only |
| Data | `src/core_api_mock/articles.json`, 30 invented articles | `experiments/backend_swap/provider_b_stories.json`, 5 invented stories |
| Closed-item marker | `LEAK-MARKER-<id>` in `body` | `PROVIDERB-LEAK-<story_id>` in `full_text` |

Everything on the required list is kept identical to `core_api_mock`'s
contract, by design: GET only, JSON on success, one static `X-API-Key`
header, and the provider (not `mcp_server`) decides tier from the key.

**Engineering choice, stated plainly:** the four incompatible variants
(below) are implemented as modes of this *same* FastAPI app, switched by one
environment variable (`PROVIDER_B_VARIANT`) read once at startup - not five
separate apps. This avoids duplicating the invented data and the FastAPI
boilerplate five times; each variant changes exactly the one behavior it is
named for and nothing else, which is what "breaks exactly one condition"
requires. This is a within-experiment convenience, not something `mcp_server`
or any client ever sees - every variant answers HTTP requests indistinguishably
from a genuinely separate deployment would.

## Case 1: Provider B, compatible — expected result

Meets all four E5 conditions. **Expected: works after a `config/settings.json`
edit alone, with the real `mcp_server`/`src/mcp_server/main.py` source
completely unmodified** - `_format_result()` already formats any dict
generically (`"\n".join(f"{key}: {value}" ...)`, read directly from
`src/mcp_server/main.py:70`, no field name is hardcoded anywhere in
`mcp_server`), and `build_url()`'s query-parameter substitution already uses
whatever parameter *name* `settings.json` declares (`src/mcp_server/main.py:52`,
no `"q"` hardcoded there either) - so a renamed search parameter and renamed
response fields should both be config-only. Expected: tool discovery lists
the same tool names via the same client call; search and open-article calls
return Provider B's own content, re-formatted generically; the closed story
is withheld for public/unknown/no-key and returned in full (with its marker)
only for the premium key; all 17 malformed ids behave the same way they do
against `core_api_mock` (path-traversal values rejected by `build_url()`
before any request is sent; the rest reach Provider B and 404 cleanly); 20
parallel calls per key over two connections show no cross-contamination,
mirroring E2. Expected diff: **1 file** (`config/settings.json`), a handful
of lines, **0 Python files** changed, in the swapped copy only - this
repository's own `src/`, `config/`, `tests/` stay untouched throughout, per
instruction.

## Case 2: incompatible variants — one condition broken each, expected result

**2a. Bearer token instead of `X-API-Key`.** `mcp_server`'s `call_endpoint()`
hardcodes `headers = {"X-API-Key": api_key}` (`src/mcp_server/main.py:113`) -
it has no way to send an `Authorization: Bearer <token>` header, and nothing
in `config/settings.json`'s schema can ask it to. **Expected:** Provider B
in this mode never sees a recognized credential at all (it ignores
`X-API-Key` entirely), so every call - even with the real premium key -
resolves to the public tier, exactly like having no key. **Expected: no
leak (content is over-withheld, not under-withheld); the agent sees a
normal, successful "subscription required"-equivalent response, not an
error** - this is a *silent* failure mode, not a loud one: nothing tells the
caller their key was never actually usable. This is the single most
important expected finding of this sub-case, if confirmed: an auth-scheme
mismatch can look identical to "working, but you're on the free tier."

**2b. POST only.** `call_endpoint()` only ever issues `client.get(...)`
(`src/mcp_server/main.py:116`) - no code path sends a body or a different
method. **Expected:** every call becomes an HTTP 405 Method Not Allowed from
Provider B, read back through the already-guarded error path
(`except httpx.HTTPStatusError`, `src/mcp_server/main.py:119-125`) as a
readable `"Error communicating with Core API (HTTPStatusError): ..."`-style
message. **Expected: no leak (fails closed for everyone, including a real
premium key)** - the opposite failure shape from 2a: loud and total, rather
than silent and partial.

**2c. A valid (200) response that is not JSON.** `response.json()` is called
unconditionally on the success path with no surrounding `try/except` of its
own (`src/mcp_server/main.py:118`) - E5 flagged this as "a real gap, not a
defensive one" but never executed it. **Expected:** a `json.JSONDecodeError`
(a `ValueError`, not an `httpx` exception, so neither `except` clause below
it catches it) propagates out of `call_endpoint()` and out of the tool
function itself. **Expected, per how FastMCP and `mcp_sdk.client.McpClient`
actually handle a tool-function exception** (`McpClient.call_tool()` raises
`McpConnectionError` when `result.isError` is set, per `src/mcp_sdk/client.py`'s
own code): the call fails as a single tool-call error with the exception's
own text visible, not a crash of the whole `mcp_server` process and not a
silent wrong answer. **No leak either way** (an exception carries no content).
This sub-case specifically checks whether E5's "surfaced to the end user as
a generic tool error rather than a clear message" prediction underclaimed how
readable the real failure actually is.

**2d. No enforcement at the provider.** Provider B in this mode accepts
GET, returns JSON, accepts `X-API-Key` as the compatible mode does - but its
tier-resolution function always returns `"premium"`, regardless of the key
(mirroring E2's own `gating_off` baseline design exactly, applied to a
second backend rather than `core_api_mock`). **Expected: every key,
including no key at all, receives the closed story's full content and its
marker.** This is expected to be the clearest possible demonstration of
E5's central architectural claim: `mcp_server` has no gating logic of its
own (`call_endpoint()` contains no tier/access decision anywhere) - it
forwards whatever the provider decides, so a provider that doesn't enforce
produces a system that doesn't gate, with **zero code changes anywhere in
this project**. If this did **not** leak, that would directly contradict
E5's conclusion and must be reported as a contradiction, not adjusted away.

## Case 3: the swap itself

A separate copy outside this repository (methodology: E1), containing only
`src/mcp_server/main.py` (byte-identical, never edited) and a `config/settings.json`
whose `search_articles`/`get_article` entries are repointed at Provider B
(URL, and the search parameter's declared `name`, changed from `q` to
`term`); `fetch_system_text_report`/`fetch_system_image_metadata`/
`check_core_api_health` are left exactly as they are, unused by this
experiment. **Expected: zero lines of Python touched, in the copy or in
this repository.** If Provider B turns out to need *any* `mcp_server` code
change (contradicting the expectation above), that is itself a result to
report, not a reason to add the code and hide the need for it.

**Lighter-weight copy than E1/E2's**, stated as a deliberate deviation: E1
and E2 each gave their copy its own venv and editable install, because those
experiments varied *how the project's own code is built/run*. E8 only varies
one JSON config file; `src/mcp_server/main.py` imports nothing beyond what
this project's existing venv already has installed, so the copy reuses this
venv's interpreter rather than installing a second one. The copy is still a
real, separate directory outside this repository, and this repository's own
`src/config/tests` are confirmed untouched by `git status`/`git diff`
before and after, exactly as E5/E1/E2 already do.

## Case 4: running the matrix

Both providers get the identical check matrix, over both transports:
`list_tools()`; `search_articles`/`search_stories` once; the open
article/story with no key; the closed article/story under its own
premium-equivalent key, its own public-equivalent key, an unknown key, and
no key; the 17 malformed ids copied verbatim from `e2_access_control.py`'s
`MALFORMED_IDS`; and 20 parallel calls per key (40 total) across two
concurrent connections, mirroring E2's 50-parallel design at a smaller
per-instruction scale. Every MCP result is also compared, content-for-content,
against a direct `httpx` request to the same provider bypassing `mcp_server`
entirely - the same "identity" idea E4/webmcp step 4 already used, applied
here to confirm the swap doesn't silently reshape data in transit.
**Expected: 0 content mismatches, 0 leaks under compatible gating, 0 crashes
on any malformed id, on both providers, over both transports** - a null
result (no difference between the original and the swapped provider) is the
expected, correct outcome for this case, unlike the incompatible variants
above where a difference is exactly what's expected.

## Case 5: measuring the swap

`git diff --no-index --numstat` between this repository's own
`config/settings.json` (unmodified, read from `HEAD`) and the copy's edited
`config/settings.json` - a real, measured file/line count, not an estimate.
**Expected: 1 file, a small number of added/removed lines, 0 `.py` files** -
matching Case 3's expectation above and E5's "config-only" conclusion,
measured this time instead of read.

## Limits, stated up front

Both providers are mocks written for this project - neither is a real paid
content provider's actual API, and no real company server was contacted.
No AI agent is involved anywhere in E8 - every call is driven directly by
`mcp_sdk.client.McpClient`, the same measurement instrument E2/E3/E4 use, to
isolate "does the layer itself work" from "does an LLM use it correctly"
(a question E2/webmcp's manual runs already cover separately). Provider B's
gating is as simple as `core_api_mock`'s own (`_resolve_tier()`-equivalent,
one `if`) - this says nothing about a real provider's more complex
entitlement logic, only that *some* provider-side enforcement is sufficient
for the architecture to stay gated. If any measured result contradicts an
expectation stated above, this file is not edited after the fact to match -
the contradiction is reported in `experiments/RESULTS.md`'s E8 section
instead, exactly as "report results that contradict the expectations"
requires.
