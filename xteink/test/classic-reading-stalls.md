# Classic refresh beside reading: blocking persistence

PR 315 head `01aef4ccff17c6087a57eec9adc1009418cb024e`, run 48019019584,
job 147315712469 failed `full_refresh_while_reading` with loop maxima 150 and
189 ms. Both maxima were entirely inside activity dispatch. The latter included
194 ms of reading-statistics storage; page drawing itself met the 100 ms limit.

Two unnecessary durability operations explain the stalls. At the pinned
CrossInk commit `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`, reader entry calls
`CrossPointState::saveToFile`. Loading a valid state file invalidated the saved
CRC without priming it from the newly loaded document, so reopening the same
book synced identical JSON. A numeric-only local filesystem trace confirmed
that entry's old and new state bytes were identical. Separately,
`ReadingSessionJournal::Session::accept` called `BookSyncFile::documentId` while
processing a deferred page interval under the render lock. That lookup also
published `sync_ids.bin` and the book's sync cache, despite the interval not yet
needing a statistics checkpoint. Slow storage therefore blocks activity
entry and page-interval bookkeeping, rather than only the refresh worker.

Patch 0128 remembers the parsed disk document's CRC after a successful load.
Changed or normalized state, missing files, failed reloads and failed writes
still require persistence. It also adds a non-publishing identity lookup for
reader intervals: filename/binary matching is unchanged, but no position index
or sync-cache writes occur. Other callers retain publication by default.

The unchanged scenario passed on local fast storage on all four requested
heads. Its implementation is identical on those heads, and `01aef4cc` has the
same Xteink tree as `74bedc7b8`. To reproduce the slow-storage condition without
waiting for host-disk timing, a diagnostic filesystem interposer delayed the
state/index sync boundaries by 150 ms. Inputs, network delay, scenario duration,
completion requirements and the 100 ms assertion were unchanged:

| firmware head | controlled-storage loop maxima (ms) | refresh |
|---|---|---|
| `01aef4cc` | 155, 161 | Done |
| `9ca18ff5` | 164 | Done |
| `182e5b82f` | 167 | Done |
| `74bedc7b8` | 168 | Done |

This is a latent blocking path, not evidence that earlier green heads were
immune. The actual CI run did not record individual filesystem syscalls; the
controlled reproduction and counted production-function tests isolate the
unnecessary writes in the two observed activity windows.

The owned simulator-package adapter now provides the same opt-in durability
latency at those two boundaries. The existing reading scenario enables 150 ms
latency, retaining its original 100 ms limits and real refresh completion. The
fixture also runs on Pro; X3 keeps its existing RAM-driven refresh pause policy.
A simulator-only per-dispatch reader monitor prevents an earlier boot maximum from hiding smaller later stalls. The scenario requires that monitor and checks every reported reader dispatch; the 100 ms bound is unchanged. No device access or simulator/upstream repository changes are required.

Regression commands after applying the complete overlay:

```sh
python3 xteink/test/reader_refresh_storage_test.py /path/to/checkout
xteink/test/run-host-tests.sh /path/to/checkout
pio run -d /path/to/checkout -e x4-classic-simulator
python3 xteink/test/e2e/run.py --checkout /path/to/checkout --profile x4-classic --scenario full_refresh_while_reading
```

The state and identity host tests both compile on the old sources and fail on
write-count assertions. They pass on the fixed sources and retain tests for
required state writes, publication by normal sync, both matching methods and
identity failure. The fixture tests check guarded/idempotent package edits and
execute both delayed sync boundaries. Failed diagnostic/setup attempts and
numeric-only evidence are retained under `emu-runs/classic-reading-stalls`.
