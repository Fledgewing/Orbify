# Full refresh recovery review

Target: `origin/feature/0.12.1` at `37c580a1`.

The reported transaction exception is already fixed by commit `a5e4ef46` (PR #134).
A mirror page owns the write transaction; its yield can reenter storage retirement
or patch work on the same thread. `CacheSql` joins those nested scopes, serializes
other threads/handles with the initialization/close monitor, and poisons the outer
transaction if a nested scope fails. All `CacheStore.transaction` callers use this owner.

The strengthened storage/patch regressions seed legacy lists, memberships and jobs.
As a negative control, temporarily delegating a nested CacheSql scope directly to
SQLite makes `storageRetirementJoinsARunningMirrorTransaction` fail with:

```text
org.sqlite.SQLiteException: [SQLITE_ERROR] SQL error or missing database
(cannot start a transaction within a transaction)
```

The temporary bypass and diagnostic print are removed. The same regression passes
with the target branch's existing owner. No production transaction-owner change is needed.

The supplied device log records 63.6 seconds for ordering and 168.7 seconds for
secondary series in the successful resumed run (268.1 seconds overall). Milestone
percentages did not measure those costs. The old ETA divided synthetic percentage
points by elapsed time, including restored progress. The fix reports actual local
stage counts, interpolates only within the existing milestone ranges and computes
stage ETA from measured units per active second. Reading/yield time is excluded.
Unknown stages have no ETA. Estimates still require acceptance on a reader.

Reconnect recovery now persists exponential cooldowns and caps consecutive failures
at five. Manual refresh bypasses the cooldown and resets the budget. Success clears
it. The old timer-driven 60-second Lua retry loop and start message are absent from
this target. Screen navigation does not own worker lifetime; regressions cover
changed foreground screens, repeated requests and a healthy run longer than 120 seconds.

## Native presentation captures

These PNGs render the production badge module with explicit synthetic status rows
on a disposable Android emulator. They demonstrate presentation, not device speed
or a live server refresh. No physical reader was accessed. The underlying worker
counts, ETA and retry policy are checked independently by JVM/Lua tests.

- [Indexing and measured stage ETA](indexing.png)
- [Secondary-series progress](secondary-series.png)
- [Paused reason and retry policy](paused.png)
- [Completion](done.png)

Reproduce with `tools/e2e/android/refresh_progress.py --serial emulator-N --out PATH`
on an emulator with the existing BookSync test driver. It rejects physical serials.
