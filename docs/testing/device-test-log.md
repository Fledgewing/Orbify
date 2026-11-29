# Device test log

Append one row per area result. Never rewrite or delete a result: append a correction or
new result for the same platform, device and area instead. Dates are Pacific Time (PT);
versions are immutable Git tags (fetch tags before planning). Use `pass`, `fail`, or
`pass with notes`; every failure needs its issue or PR. Use a stable device label without
serial numbers, account details or other identifying data. Do not put a literal pipe in
cells (use `&#124;`). The extra Platform column avoids guessing hardware from device names.

Run `tools/retest-plan <tag-or-ref>` before requesting tests; `--only-retest` prints the
requestable tests. Source globs and plain-English steps live in [areas.json](areas.json).
A latest pass or pass with notes carries only if the endpoint diff from its tag touches
no matching source path, including across divergent release/feature branches. Notes are printed on carried results. Any latest failure for a
recorded device blocks that platform/area until a new passing result for that device is
appended. Unknown tags/history require a retest; fetch full history to recover evidence.
New/unrecorded areas require testing. Platform evidence is never copied to another platform;
carry-forward covers only the named tested devices, not every Android reader/vendor.

Use `--flag <area-id>` (repeatable) to require a retest despite an unchanged diff, for
example after a server or hardware change. Record a discovered regression as a failure,
so it remains blocked on subsequent runs. `pass with notes` means approved with the noted
limitation, not a pending failure. Pending improvements in notes do not block carry-forward.
Only committed endpoint differences count: a change reverted before the target is unchanged.
The tool does not approve releases, replace device acceptance or operate any device.

Glob paths are repository-relative and case-sensitive: `*`, `?` and `[abc]` match within
one path component; `**` matches zero or more directories. Shared dependencies and upstream
pins intentionally invalidate several areas. Extend these mappings when adding/moving code;
keep all four platforms covered where supported. Areas for planned functionality can exist
before implementation (notably reminders on 0.11); an untested entry is no shipment claim.
Version stamps alone do not invalidate unrelated functional areas. For a newly introduced
physical device, run its applicable tests even if another device on that platform has passes.

## Evidence audit

Seed source: the maintainer's [2026-11-28 RC 2 device report](https://claude.ai/code/session_01BLYjLJzEkmBRpMx6vsJ4xw).
The refresh failure links the related transaction/recovery fix PR; it is still a failure
in this report, regardless of that PR's status.

Searched `docs/` (including dogfood/acceptance names and Git history) and ROADMAP physical
acceptance notes on main and `feature/0.12.1`. No additional dated, versioned physical-device
**passes** were found. [companion-worker](../design/companion-worker.md#why) records an M8C
`0.11.3-0.test.39` run on 11-23, but describes an ANR, not approval.
[lock-screen](../design/lock-screen.md) records 11-23/11-24 M8C observations without a tested
version; its permission and cover observations cannot seed a versioned pass.
[local-first acceptance](../design/local-first/DESIGN.md#tests-planned-not-written) lists tests to perform,
not completed results. The feature branch's `docs/design/booksync-home/F12-EMULATOR-REVIEW.md`
is explicitly emulator evidence, and its ROADMAP still says physical acceptance pending.
No inferred approvals have been added from those sources.

## Results (append only)

| Date (PT) | Version (tag) | Platform | Device | Area id | Result | Notes | Issue or PR |
|---|---|---|---|---|---|---|---|
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | setup | pass with notes | works but jumps around a lot; streamlining in progress | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | open-book | pass | KOReader opens into last book | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | reading-status-bar | pass | Reading status bar approved | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | refresh | fail | Refresh loops: nested-transaction SQLiteException, stuck 85%, bad estimate; fix in progress | [Related transaction/recovery fix #134](https://github.com/Fledgewing/BookSync/pull/134) |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | storage-limits | pass | Storage limits approved | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | library-pickers | pass | Library pickers approved | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | update-channel | pass | Update channel approved | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | booksync-naming | pass | BookSync naming approved | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | about-credit | pass with notes | BookOrbit credit should be boxed; in progress | — |
| 2026-11-28 | v0.11.4-rc.2 | Android | M8C | sleep-wake | pass | Sleep/wake approved | — |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | x4-full-refresh | fail | No visible running/done state; reopening starts a new run; stuck at 0%; the bulk request fires before the tailnet is up and under heap pressure; fix in progress, worker fx-X4REF | [Fix #294](https://github.com/Fledgewing/BookSync/pull/294) |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | x4-lists-offline | fail | Lists/menus are very slow, and every second screen reloads without a Loading indicator; same fix in progress, worker fx-X4REF | [Fix #294](https://github.com/Fledgewing/BookSync/pull/294) |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | x4-normal-refresh | pass | Normal refresh approved; does not approve Full refresh | — |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | sleep-wake | pass | X4 sleep/wake approved | — |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | x4-position-sync | pass | X4 position sync approved | — |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | reading-status-bar | pass | X4 status strip approved | — |
| 2026-11-28 | xteink-v2.0.0.801+bookorbit.1 | X4 Pro | X4 Pro | x4-update-channel | pass | X4 update channel approved | — |
