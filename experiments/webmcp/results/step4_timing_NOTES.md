# Step 4 timing - history of this results directory

## The two step4_timing launches at 19:08:39 and 19:09:03 (2026-12-30)

`chrome_launch_log.txt` shows two `step4_timing` launches close together.
The first (19:08:39) was a deliberate smoke test of the harness itself,
run with `--timing-warmup 2 --timing-measured 3 --timing-repeats 1` to
confirm all four paths worked before committing to the real ~6,600-call
run. Its tiny (12-row) output was written to the same filenames
(`step4_timing_raw.csv`, `step4_timing_meta.json`) as the real run, and
was silently overwritten by the second launch (19:09:03, the real
50-warmup/500-measured/3-repeat run) a few seconds later - the smoke
test's own result was disposable and nothing from a real/final run was
lost. Going forward, `run_timing()`'s Chrome launch label includes
`n_measured` (e.g. `step4_timing_n3` vs. `step4_timing_n500`), so the
log itself makes a smoke test visually distinct from a real run.

## step4_timing_raw_SUPERSEDED_thread_handoff_bug.csv / step4_timing_meta_SUPERSEDED_thread_handoff_bug.json

The first real (50/500/3) timing run's `mcp` column was biased: its
helper took the start timestamp in the Python thread calling
`async_runner.run(...)`, before the coroutine was handed to
`AsyncRunner`'s background event-loop thread via
`run_coroutine_threadsafe(...).result()` - so the measured interval
included that cross-thread scheduling/wake-up overhead, not just MCP's
own `call_tool()` time. This was fixed by moving both timestamps inside
the coroutine itself, measured entirely on the event-loop thread. The
original (biased) run is kept under the `_SUPERSEDED_thread_handoff_bug`
name rather than deleted - see its own `SUPERSEDED` field for the same
explanation. `step4_timing_raw.csv` / `step4_timing_meta.json` (no
suffix) are the corrected re-run.
