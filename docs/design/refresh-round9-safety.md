# Round 9: bounded publication and journal recovery

The independent review reproduced a null allocator result reaching STL in
`08884cbd`: two distinct authors per book, 10,020 books, 7 MiB tracked allocation
cap. The regression reproduces the ASan write failure in `PageJournal::compact`.
The old quarantine regression also fails: removing physical active/stage files
leaves the journal's logical pointers readable.

## Allocation and publication

Nullable JSON allocators no longer back STL vectors or strings. `IndexVector`
and `IndexKey` admit/check raw storage before construction or mutation. Failed
growth preserves the previous allocation and records failure. Short journal keys stay inline to avoid thousands of tiny allocations. Map insertion
preallocates a key and a bounded node permit before calling STL; no nullable
result enters its allocator. Node transfer at head publication needs no allocation.
The node bound covers the pinned libstdc++/libc++ implementations and is checked
against the actual rebound request. Missing permits are programming errors,
not an out-of-memory recovery mechanism. No exceptions or nonlocal jumps are used.
MCU failure/permit state belongs to the existing refresh context, with a foreground
fallback for serialized journal reads; this adds no late heap-allocated TLS state.

Derivation flushes after 100 books or 100 facets. Publication batches also cap
encoded membership payloads at 128 KiB. A negative pass header, outside the
positive book-ID domain, makes chunk merging idempotent across a resumed pass;
legacy headerless membership arrays remain readable. Old pass contents cannot
be combined accidentally with the start of a new pass.

Journal batches retain at most 512 KiB. Compaction packs the existing buffer in
place, preserving record order. Collection admits bounded replacement offsets
and one 512 KiB buffer instead of copying the whole key tree. It checks revision
before reusing iterators after releasing the lock for readers. Allocation denial
leaves the published head unchanged and propagates the existing memory pause.
The stage remains durable until collection and final stage retirement succeed,
so a collection failure can resume without downloading the manifest again.

## Quarantine and repair

`page-journal/quarantine` is physical recovery metadata: `1` masks stage metadata;
`2` bypasses all catalog reads. Boot writes it through a small synced/renamed
marker path without decoding or allocating the suspect index. An unreadable marker
or an interrupted marker backup/temp fails closed to the all-catalog bypass. Repeated quarantine
is idempotent. The all-catalog bypass also allows readers to return immediately
while the storage owner repairs the cache.

Only an explicit fresh repair can retire quarantine. A stage repair commits
logical tombstones for its metadata and suspect unpublished generation, keeping
the published generation. An all-catalog repair removes the suspect head before
its epochs, then commits a new `bulk/` tombstone to mask legacy physical pointers.
The bypass remains durable until this succeeds. Interrupted repair remains
bypassed on reopening. Cached catalog data can be rebuilt; downloaded books,
credentials and reading state are outside this operation.

`fresh=true` bypasses a quarantined stage. With no quarantine, Start over still
resumes a valid same-owner stage, including the existing 7,600-row regression.
Normal refresh can repair a crash warning through the same storage owner.

## Validation

The distinct-author fixture now completes within the reviewer's 7 MiB envelope
(host peak approximately 6.34 MiB). A tighter 5 MiB cap forces a clean memory
pause; restoring the allocator then resumes without additional manifest requests
and verifies author membership. Host pointer sizes differ from ESP32, so these
caps are injected test envelopes, not device thresholds. Separate denial tests
cover key, node, replacement-offset and collection-buffer allocation, preservation
of the old head, and retry. Quarantine tests cover zero index reads on bypass,
interrupted repair, published-data retention, fresh repair and normal page resume.
The shared-author 10,020-book benchmark completes in 266 seconds under the host
SD-latency model (20 ms sync, 2 ms open/rename and 512 bytes/ms); the two-distinct-
authors variant takes 311 seconds. These include full journal collection and
reopen verification. Final simulator timing and CI evidence accompany the task report.
