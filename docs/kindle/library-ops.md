# Kindle: shipping 0.12 Library operation contract

Audited source: Orbify `c8c514c5` (`origin/feature/0.12.1` at audit time), 2026-12-04. This is the existing plugin contract, not a new Kindle UI or a claim that the daemon implements it. Android Kotlin remains the reference producer. Paths and line numbers below refer to this immutable commit.

Inventory units: 178 rows; **65 BASIC**, **90 LATER**, **23 N/A-on-Kindle**. Read operations, command operations, nested catalog actions, provider envelopes, service actions and JNI entry points are counted separately; the same operation name in two layers is intentionally two rows. Internal catalog status checkpoints are included explicitly.

BASIC means required to make sign-in, Home basics, bounded Library/search, detail, download/open and reading progress usable. LATER must return `{error="unsupported"}` and capability false; it must never impersonate successful work. N/A-on-Kindle identifies an Android mechanism, replaced only when its neutral outcome is needed. A missing projection is not an indefinitely pending supported feature.

## Catch-up audit (2026-12-14)

Rechecked the merged plugin at `5d4ae62c` against current 0.12.1. The original
source excerpts below retain their historical audit commit; they are evidence
for shapes, not a claim that old line numbers describe current files.
The operation names remain covered by the inventory, with reasons now attached
to every deferred row. `tools/kindle/audit_ops.py` rejects unclassified literal
reads/commands and checks the runtime BASIC/LATER policy.

Search still sends `window` with source `search` and a neutral query (`q`,
`sort=match`), plus `counts`/`sources` where needed; it is BASIC. The current
sign-in form uses the same account/login commands. BASIC is the explicit
`login.save` / `login.remove` sync slot. Full `account.signIn` / `account.signOut`
are LATER: they must not treat a sync credential as an account session. The
neutral state flag `accountSignIn=false` directs the existing form to Sync login,
and the state remains `signedIn=false` while `sync.available` can be true.
Account statistics (`account.badges`, server contributions to `reading.stats`)
and local statistics (`reading.local`, `reading.stats`, `reading.metrics`,
`reading.local.*`) remain LATER until their worker-owned ingestion and projection
exist. Capabilities/widgets stay false and reads are final unavailable records.
No “stats from this reader” data or full account success is invented.

`tools/kindle-emu basic` exercises the real packaged SDL reader, shipping plugin,
Library, BSIP socket and native daemon against generated fixtures, with no
external network. See [the runner prerequisites](emulator.md). This gate proves
basic host behavior, not Kindle ABI, display, kernel, pairing or power acceptance.

## Wire and common record shapes

- `Library:read` adds `op`, `limit` and `bytes` before encoding. Maximum 24 display rows, 16 KiB decoded per snapshot; nested book/name rows count. Caller remaining allowance is often smaller. `LibraryAdapter.read` returns `(table, decodedBytes)` from a local publication; `request([encodedRequest...])` schedules one batched worker materialization after paint. Never perform remote work on paint. See [ko/library.lua:274](../../android/koreader/orbit.koplugin/ko/library.lua#L274) and [LibraryReadModel.kt:45](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L45).
- Android transport strings encode Lua literal tables through `Cache.encode` / `LuaValue.transportText`, not JSON. Status alone uses JSON. `Cache.decode` validates a literal-only grammar before sandboxed decoding; never evaluate unvalidated IPC. Empty items are arrays/tables, never an omitted supported result.
- Read common fields: `items`, `row_count` (defaults to item count or one), `freshness={saved,generation?,origin?,at?,stale?}`, `pending?`, `error?`. Empty saved results carry `items={}`, `total=0`, `empty="No books"`. Unavailable data has `freshness.saved=false`.
- `Book`: opaque `key`; `title`, `authors`, `series`, `series_key`, `series_position`, `progress` (0–100), `status`, `status_raw`, `last_read`, `added`, `rank`, `formats`, `available`, `local_path?`, `status_note?`; enrichment may add `cover_path`, `series_label`, `pace`. Exact fields and nullable values are defined in [BookOrbitLibrary.kt:89](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitLibrary.kt#L89). Never expose server IDs or protocol JSON to UI.
- `Account`: neutral `signedIn`, `owner?`, `catalog`, `opds`, `sync`, login-origin and availability objects; see [LibraryAccount.kt](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryAccount.kt) and the source excerpts below. Keep sign-in secrets transient; only the derived sync credential belongs in the private vault.
- Capabilities: `catalog`, `detail`, `download`, `collections`, `lists={read,save}`, `progress={read,write,syncCurrent}`, `status={read,write}`, `ratings={read,write}`, `stats={days,streak,hours,sessions,goal,finished,yearReview,activityDetails,celebrations}`, `account`, `series={read,downloadNext}`, `jobs={refresh?}`, `limits={rows,bytes,batch}`, `battery`, `readingStats`, `wantToRead`, `customFields`, `onDevice`, `removeDownload`, `retainedFinishedYears`, `retainedSeriesNext`. Unsupported nested booleans must be explicit false, because some existing UI checks use `~=false`.
- Commands: encoded request at most 8 KiB; Android start returns `{ok="1",id}`, then polling returns `{ok="1",body}` containing `{pending=true}`, final result, or `{error=code}`. Final results ≤16 KiB. Tickets expire after 120 s; cancelled UI/changed owner discards presentation, never durable intent. Account commands reload current state after completion; historical command state never publishes identity.
- `Capture`: `automatic,path,document,position?,percentage?,page?,summary={status?,rating?,modified?},finished,released,turn_at?,stats_id?,captured_at,moment,online,current?`. `Geometry` adds `remote_page?,percent_only?,marker_page?,tolerance,same_chapter,token`; document is partial MD5, position is native locator, percentage 0–1. Snapshot: `document,owner,path?,marker?,remote?,token?,pending?`. Native capture is bounded; durable lifecycle policy belongs to the daemon.
- `DownloadChoice`: selected `file_reference`, `variant`, `destination`, display label and size fields. `Transfer`: `id`, `key`, `state`, `progress_text`, `local_path?`, `error?`; exact transfer normalization is [CatalogTransfers.kt](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogTransfers.kt). The request must retain selected identity through completion; only a complete checked file may be opened.

## Operation inventory

### read

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `account.state` | BASIC | — | Account (below) | [server/bookorbit/BookOrbitServerAdapter.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitServerAdapter.kt#L1) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `capabilities` | BASIC | — | Capability object (below) | [server/bookorbit/BookOrbitProjection.kt:169](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L169) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `window` | BASIC | source, query, offset | items: Book[], total, offset, next?, freshness, local_coverage, empty? | [server/bookorbit/BookOrbitProjection.kt:126](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L126) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `book` | BASIC | key | items: [Book + description?, files?, stats?], detail_at?, freshness | [server/bookorbit/BookOrbitProjection.kt:51](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L51) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `library.summary` | BASIC | — | total, in_progress, on_device?, browse:{complete,libraries?,authors?,series?,collections?,lists?}, coverage, freshness | [server/bookorbit/BookOrbitProjection.kt:273](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L273) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `counts` | BASIC | source, query | total, statuses:{status:count}, freshness | [server/bookorbit/BookOrbitProjection.kt:192](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L192) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sources` | BASIC | category, offset, allow_lists, allow_collections, allow_wtr, allow_device | items:[{src,title,count?,default_sort?}], total?, next?, freshness | [server/bookorbit/BookOrbitProjection.kt:197](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L197) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `reader` | BASIC | path, native_progress?, native_md5?, projection=3 | items:[Book], freshness | [server/bookorbit/BookOrbitProjection.kt:142](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L142) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `progress` | BASIC | key | key, progress?, last_read?, freshness | [server/bookorbit/BookOrbitProjection.kt:151](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L151) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `status` | BASIC | key | key, status, status_raw?, freshness | [server/bookorbit/BookOrbitProjection.kt:25](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L25) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `catalog.state` | BASIC | — | catalog status (see CatalogPlan.status) | [server/bookorbit/CatalogPlan.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogPlan.kt#L1) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `connector.root` | BASIC | — | items:[{kind,title,count}], freshness | [server/bookorbit/BookOrbitProjection.kt:138](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L138) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `connector.home` | BASIC | shelves:[{slot,selection}], names:[category] | shelves:{slot:Book[]}, names:{category:string[]}, stats, row_count, freshness | [server/bookorbit/BookOrbitProjection.kt:139](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L139) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `connector.catalog` | BASIC | view=books / book / index, selection?, reference?, category?, offset | items:Book[] or index rows, total, offset, limit, more, freshness | [server/bookorbit/BookOrbitProjection.kt:140](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L140) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `cover` | LATER | key | local_path?, stale, freshness | [server/bookorbit/BookOrbitProjection.kt:161](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L161) | Worker cover fetch, conversion, retained references and bounded delivery are not ported. |
| `cover.reference` | LATER | reference | local_path?, stale, freshness | [server/bookorbit/BookOrbitProjection.kt:153](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L153) | Worker cover fetch, conversion, retained references and bounded delivery are not ported. |
| `facets` | LATER | source, query, field, offset, exclude_current? | items:[facet], option_total?, next?, total, freshness | [server/bookorbit/BookOrbitProjection.kt:192](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L192) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `lists` | LATER | offset | items:[{key,title,count}], freshness | [server/bookorbit/BookOrbitProjection.kt:58](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L58) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `collections` | LATER | offset | items:[{key,title,count}], next?, freshness | [server/bookorbit/BookOrbitProjection.kt:58](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L58) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series` | LATER | key, offset | series presentation rows, dots, dot_caption, next?, row_count, membership_incomplete, freshness | [server/bookorbit/BookOrbitProjection.kt:41](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L41) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `groups` | LATER | source, query, offset, exclude_current?, preview?, group_limit? | group presentation rows (nested previews count), next?, row_count, membership_incomplete, freshness | [server/bookorbit/BookOrbitProjection.kt:192](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L192) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.preview` | LATER | key, count, open_path?, start_key? | items:[{key,title,number,bytes?}], token, earlier_key?, earlier_title?, row_count, freshness | [server/bookorbit/BookOrbitProjection.kt:273](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L273) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `job` | LATER | key | key, pending, done, failed, freshness | [server/bookorbit/BookOrbitProjection.kt:188](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L188) | Advanced catalog jobs are unavailable; basic transfers use download.status. |
| `copies.state` | LATER | — | pending, row_count=1 | [server/bookorbit/BookOrbitProjection.kt:133](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L133) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `reader.finish` | LATER | path, document, rating? | finish snapshot with suggestion cards | [server/bookorbit/FinishLogic.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/FinishLogic.kt#L1) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `account.badges` | LATER | — | achievement summary | [server/bookorbit/AchievementSummary.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AchievementSummary.kt#L1) | Full account-token authentication, account vault and connector adoption are not ported; sync login stays separate. |
| `storage.summary` | LATER | exclude_path?, current_folder? | capacity and removal summary | [LibraryReadModel.kt:92](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L92) | Capacity/removal previews and protected-book storage policy are not ported. |
| `reader.controls` | LATER | native (bounded already-loaded controls) | projected controls, markers, labels | [LibraryReadModel.kt:93](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L93) | Bounded native marker/control projection is not ported. |
| `personal.reading` | LATER | kind=recommended / discover / highlight / yearago, pick? | one selected personal display record | [LibraryReadModel.kt:95](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L95) | Worker-owned local provider, selection and bounded publication are not ported. |
| `reading.local` | LATER | — | local completion totals and goal | [LibraryReadModel.kt:96](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L96) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reading.stats` | LATER | — | materialized reading statistics and provenance | [LibraryReadModel.kt:97](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L97) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reading.metrics` | LATER | — | retained time/page/goal calendar display fields | [LibraryReadModel.kt:98](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L98) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `local.moon` | LATER | — | phase and illumination display record | [LibraryReadModel.kt:99](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L99) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.glyph` | LATER | — | daily codepoint/font display record | [LibraryReadModel.kt:99](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L99) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.nextstop` | LATER | native | current/next chapter and measured time record | [LibraryReadModel.kt:100](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L100) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.controls` | LATER | native | sync/Wi-Fi/night/rotate display record | [LibraryReadModel.kt:101](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L101) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.word` | LATER | — | daily vocabulary record | [LibraryReadModel.kt:102](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L102) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.buddy` | LATER | — | local reading message | [LibraryReadModel.kt:103](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L103) | Worker-owned local provider, selection and bounded publication are not ported. |
| `local.light` | BASIC | native:{supported,level?} | light display record (native KOReader power layer) | [LibraryReadModel.kt:104](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L104) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `local.dust` | LATER | day?, pick?, exclude_path? | one unopened local book | [LibraryReadModel.kt:80](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L80) | Worker-owned local provider, selection and bounded publication are not ported. |
| `device.clock` | BASIC | twelve_hour | clock display record | [LibraryReadModel.kt:105](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L105) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `battery` | BASIC | projection=2 | battery display record; estimates may be unavailable | [LibraryReadModel.kt:86](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L86) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `mode-estimates` | LATER | — | items:[mode estimate], max 3 | [LibraryReadModel.kt:106](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L106) | Kindle measured battery history and predictions need device calibration. |
| `sleep.choices` | LATER | category, offset | items:[{name,count,...}], next?, max 6 | [LibraryReadModel.kt:108](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L108) | Sleep picture pools and their native delivery are not ported. |
| `settings.recommendations` | LATER | — | items:[recommendation], report?, conflicts?, seen_line?, line? | [LibraryAccount.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryAccount.kt#L1) | Settings recommendation/merge publication is not ported. |

### command

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `account.signIn` | LATER | server, username, password (transient) | state:Account | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Full account-token authentication, account vault and connector adoption are not ported; sync login stays separate. |
| `account.signOut` | LATER | — | state:Account | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Full account-token authentication, account vault and connector adoption are not ported; sync login stays separate. |
| `login.save` | BASIC | kind=sync, server, username, password | state:Account | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Sync slot only. Other kinds return unsupported. Account.signedIn stays false; owner and sync.available reflect the separate login. |
| `login.remove` | BASIC | kind=sync | state:Account | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Sync slot only. Other kinds return unsupported. Account.signedIn stays false; owner and sync.available reflect the separate login. |
| `login.replace` | LATER | kind | state:Account | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Full account-token authentication, account vault and connector adoption are not ported; sync login stays separate. |
| `sync.read` | BASIC | document | percentage?, position?, timestamp?, reset?, web?, label? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.write` | BASIC | document, percentage, position? | remaining, ...drain result | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.activate` | BASIC | quiesced=true, epoch, path? | ok, imported | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.capture` | BASIC | Capture | queued=true, document, snapshot? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.override` | BASIC | Capture | queued=true, document, snapshot? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.pull` | BASIC | Capture | document, snapshot | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.decide` | BASIC | Geometry | decision (applied/remote/token/document/prompt/remaining; see SyncOwner.decide) | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.answer` | BASIC | document, token, yes | stale=true OR move, remote, token | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.drain` | BASIC | closed_path?, online? | remaining, phase/error counters | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.verify.next` | BASIC | document, path | row?:{key,start,end,...} | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sync.verify.result` | BASIC | document, path, key, valid, page? | ok | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `catalog.window` | BASIC | page, limit<=24 | catalog page result | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `catalog.control` | BASIC | owner, action, manual | catalog state/result | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `catalog.action` | BASIC | owner, action, ...action fields (separate table) | action result (separate table) | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `downloads.start` | BASIC | key, destination | local_path | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `covers.acquire` | LATER | owner, key OR reference, refresh? | local_path? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Worker cover fetch, conversion, retained references and bounded delivery are not ported. |
| `settings.recommendations` | LATER | review and choice fields | recommendation snapshot | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Settings recommendation/merge publication is not ported. |
| `device.sleep` | BASIC | ms | device:DeviceSettings (configure delay; this does not suspend immediately) | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `reader.companion` | N/A-on-Kindle | action=set, helper=wifi / sleep / screen, on | reader helper snapshot | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `storage.free` | LATER | owner, exclude_path? | storage/removal summary | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Capacity/removal previews and protected-book storage policy are not ported. |
| `storage.folder` | LATER | owner, path/folder fields, exclude_path? | download_path, capacity summary | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Capacity/removal previews and protected-book storage policy are not ported. |
| `storage.refresh` | LATER | owner, exclude_path? | storage summary | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Capacity/removal previews and protected-book storage policy are not ported. |
| `storage.remove.preview` | LATER | owner, exclude_path?, selection | bounded removal preview | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Capacity/removal previews and protected-book storage policy are not ported. |
| `storage.remove` | LATER | owner, exclude_path?, token/selection | removal result | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Capacity/removal previews and protected-book storage policy are not ported. |
| `reading.local.read` | LATER | — | local reading state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reading.local.goal` | LATER | target | local reading state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reading.local.event` | LATER | document, revision, token, complete, at | revision, local reading state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reading.local.prepare` | LATER | document, summary:{status,modified} | revision, local reading state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Native history/statistics ingestion, aggregation and goal publication are not ported; no fabricated local totals. |
| `reminders.draft` | LATER | kind, id?, revision?, enabled?, minuteOfDay?, days?, message?, intervalMinutes?, inputTime? | normalized draft and validation | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.list` | LATER | — | revision, rows and delivery state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.retry` | LATER | — | revision, rows and delivery state | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.runtime` | LATER | at, owner, visible, sleeping, presenting, page, modal, input, age, previous? | due?, grantValid? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.add` | LATER | mutation, draft fields | revision and rows | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.edit` | LATER | id, revision, mutation, changed draft fields | revision and rows | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.setEnabled` | LATER | id, revision, mutation, enabled | revision and rows | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.delete` | LATER | id, revision, mutation | revision and rows | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.claimDue` | LATER | event, owner | one-use grant, owner, kind, message, source, expiry, sleepAvailable | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.respond` | LATER | grant, owner, action | accepted?, sleep?, stale? | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |
| `reminders.sleep` | LATER | grant, owner | accepted or stale; authorized one-use sleep | [ServerCommands.kt:14](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L14) | Occurrence ownership, claims and reader-lifetime reminder delivery are not ported. |

### catalog.action

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `initialize` | BASIC | — | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:327](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L327) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `local.observe` | BASIC | path, document, reference, file_reference? | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:317](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L317) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `download.prepare` | BASIC | key, root | items:[DownloadChoice], key, title?, existing? | [server/bookorbit/CatalogWorkflow.kt:288](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L288) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `download.start` | BASIC | key, file_reference, variant, destination | Transfer (direct fields, not wrapped in job) | [server/bookorbit/AdapterWorker.kt:245](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L245) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `download.resume` | BASIC | id | Transfer (direct fields, not wrapped in job) | [server/bookorbit/AdapterWorker.kt:245](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L245) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `download.cancel` | BASIC | id | Transfer (direct fields, not wrapped in job) | [server/bookorbit/AdapterWorker.kt:225](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L225) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `finish.download` | BASIC | key OR reference, destination?, file_reference?, variant?, root?, later? | local_path OR ok/status_pending for deferred | [server/bookorbit/CatalogWorkflow.kt:303](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L303) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `finish.prepare` | LATER | key/reference/path, document, local_only? | key?, reference?, document, path, owner, row_count=1 | [server/bookorbit/CatalogWorkflow.kt:322](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L322) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.mark` | LATER | path, document, key/reference?, complete, percentage?, status? | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:259](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L259) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.rate` | LATER | document, rating? | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:274](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L274) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.leave` | LATER | document | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L275) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.validate` | LATER | document, token | apply | [server/bookorbit/CatalogWorkflow.kt:276](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L276) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.ack` | LATER | document, token | ok, retained? OR status_pending | [server/bookorbit/CatalogWorkflow.kt:277](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L277) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `finish.drain` | LATER | manual, open_path? | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:287](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L287) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `copies.check` | LATER | enabled, open_path? | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:255](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L255) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `copies.ack` | LATER | token | ok, status_pending | [server/bookorbit/CatalogWorkflow.kt:256](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L256) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.mark` | LATER | key/reference/path, status, before_status?, before_native?, native_capture?, open_path? | ok, token, document, path, native_summary, native_token | [server/bookorbit/CatalogWorkflow.kt:241](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L241) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.undo` | LATER | key/reference/path, token, native_token?, open_path? | ok, token, document, path, native_summary, native_token | [server/bookorbit/CatalogWorkflow.kt:242](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L242) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.leave` | LATER | token, open_path? | ok, native_token, path | [server/bookorbit/CatalogWorkflow.kt:243](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L243) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.capture` | LATER | open_path? | has_status, token?, capture? (worker-internal) | [server/bookorbit/CatalogWorkflow.kt:249](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L249) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.positioned` | LATER | token | ok, status_pending (worker-internal) | [server/bookorbit/CatalogWorkflow.kt:250](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L250) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `status.captured` | LATER | token | ok, status_pending (worker-internal) | [server/bookorbit/CatalogWorkflow.kt:254](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L254) | Durable copy/finish/status workflows and their native acknowledgements are not ported. |
| `series.choices` | LATER | items[1..10], choices?, root | items:[choice + key,title,root OR failure] | [server/bookorbit/CatalogWorkflow.kt:289](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L289) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.preview` | LATER | key, count, open_path?, start_key? | series preview | [server/bookorbit/AdapterWorker.kt:253](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L253) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.start` | LATER | items, choices, root, token | batch transfer state | [server/bookorbit/AdapterWorker.kt:254](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L254) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.resume` | LATER | id | batch transfer state | [server/bookorbit/AdapterWorker.kt:254](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L254) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.cancel` | LATER | id | batch transfer state | [server/bookorbit/AdapterWorker.kt:225](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L225) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `download.status` | BASIC | id | Transfer (direct snapshot, not wrapped in job) | [server/bookorbit/AdapterWorker.kt:225](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L225) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `series.status` | LATER | id | batch transfer snapshot | [server/bookorbit/AdapterWorker.kt:225](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L225) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |
| `series.find` | LATER | key | batch transfer snapshot OR row_count=1 | [server/bookorbit/AdapterWorker.kt:225](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L225) | Grouped/facet/list projections or batch download policy are outside the basic catalog window. |

### provider

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `LIBRARY_BOOTSTRAP` | BASIC | patch_version | ok, body:encoded {plugins,modules,home_key?,retired_home_keys?,actions?} | [CommandProvider.kt:36](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L36) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `SERVER_STATE` | BASIC | reload=0 / 1 | ok, pending=0 / 1, owner?, body:encoded Account | [CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `SERVER_COMMAND` | BASIC | op, args:encoded table | ok, id OR why | [CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `SERVER_RESULT` | BASIC | id | ok, body:encoded result/pending/error | [CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `SYNC_PREVIEW` | BASIC | args:encoded Geometry | ok, body:encoded read-only decision | [CommandProvider.kt:76](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L76) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `DEVICE_SETTINGS` | BASIC | — | ok, body:encoded device snapshot | [CommandProvider.kt:37](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L37) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `ACCOUNT_OPEN` | N/A-on-Kindle | server? | ok; opens Android account activity | [CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `READER_COMPANION` | N/A-on-Kindle | patch_version | ok, body:encoded helpers[3], status and availability | [CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `TAKE_COMMAND` | N/A-on-Kindle | command | ok (one-use launcher command proof) | [CommandProvider.kt:32](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L32) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `CLICKS` | N/A-on-Kindle | — | ok, key, proof (never log) | [CommandProvider.kt:35](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L35) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `STATUS` | BASIC | patch_version, book=0 / 1 | ok, status:JSON bounded companion status | [CommandProvider.kt:29](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L29) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |

### catalog.control

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `full` | BASIC | owner, manual | catalog status row | [server/bookorbit/AdapterWorker.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L275) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `refresh` | BASIC | owner, manual | catalog status row | [server/bookorbit/AdapterWorker.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L275) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `resume` | BASIC | owner, manual | catalog status row | [server/bookorbit/AdapterWorker.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L275) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `stop` | BASIC | owner, manual | catalog status row | [server/bookorbit/AdapterWorker.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L275) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `covers` | LATER | owner, manual | catalog status row | [server/bookorbit/AdapterWorker.kt:275](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L275) | Worker cover fetch, conversion, retained references and bounded delivery are not ported. |

### local facade

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `views.install` | BASIC | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `cache.resume` | BASIC | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `storage.recount` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Capacity/removal previews and protected-book storage policy are not ported. |
| `covers.refresh` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Worker cover fetch, conversion, retained references and bounded delivery are not ported. |
| `preferences.report` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Settings recommendation/merge publication is not ported. |
| `preferences.apply` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Settings recommendation/merge publication is not ported. |
| `capabilities.lost` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Advanced capability transition hooks are not needed with the fixed basic capability set. |
| `capabilities.gained` | LATER | positional lifecycle arguments (no wire payload) | views.install: no-op; cache.resume: catalog.control resume; others forward to owned services | [ko/library.lua:1079](../../android/koreader/orbit.koplugin/ko/library.lua#L1079) | Advanced capability transition hooks are not needed with the fixed basic capability set. |

### action

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `STORAGE` | LATER | reason, limit, mirror_covers; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:55](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L55) | Capacity/removal previews and protected-book storage policy are not ported. |
| `SLEEP_REFRESH` | LATER | reason, from, rules, open_id, every, storage_limit_mb, scopes_only; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:55](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L55) | Sleep picture pools and their native delivery are not ported. |
| `SQLITE_STRESS` | LATER | seconds; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:55](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L55) | Optional Android service has no Kindle worker implementation in this basic-flow scope. |
| `PATCH` | BASIC | reason, drain_events, events_ack; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:55](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L55) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `UPDATE` | LATER | reason; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:57](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L57) | Optional Android service has no Kindle worker implementation in this basic-flow scope. |
| `NET_UP` | BASIC | reason, request_id, wifi, tailscale, wake_lock_s, owner, mode; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:143](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L143) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `NET_DONE` | BASIC | reason, ok, seconds, detail, restore; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:339](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L339) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `WIFI_OFF` | BASIC | reason, auto, mode; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:345](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L345) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `SLEEP_NOW` | BASIC | reason; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:84](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L84) | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `READER_ACTION` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SHOW_STATUS` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SHOW_APPS` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SHOW_LAUNCHER` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `STATS` | LATER | pages, full, partial, content, open, reading, wifi_mode, reading_schedule, reason; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:75](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L75) | Optional Android service has no Kindle worker implementation in this basic-flow scope. |
| `RELAUNCH` | N/A-on-Kindle | reason; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:325](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L325) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SHOW_SETUP` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SETUP_LATER` | N/A-on-Kindle | —; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:72](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L72) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SHOW_PIN` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `REPORT` | N/A-on-Kindle | signed_in, recommended, conflicts, reason; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:47](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L47) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `RELAUNCH_UI` | N/A-on-Kindle | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `SLEEP_POOL` | LATER | reason, wake; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Sleep picture pools and their native delivery are not ported. |
| `SLEEP_PREVIEW` | LATER | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Sleep picture pools and their native delivery are not ported. |
| `SHOW_SLEEP` | LATER | activity specification: action, package, flags?, extras?; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L1) | Sleep picture pools and their native delivery are not ported. |
| `SETTINGS` | N/A-on-Kindle | values, settings_at, reading_schedule, reading_schedule_applied_at; proto, sender, patch_version on commands | provider ok=1 / 0, why?; asynchronous status/events | [OrbitService.kt:74](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/OrbitService.kt#L74) | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |

### JNI

| Operation | Kindle phase | Request fields (in addition to envelope) | Response fields | Android serving source | Kindle implementation / deferral reason |
|---|---|---|---|---|---|
| `isResumed` | BASIC | — | boolean? | [ko/jni.lua:17](../../android/koreader/orbit.koplugin/ko/jni.lua#L17); Android framework, no Kotlin handler | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `sendBroadcast` | N/A-on-Kindle | spec:{action,package?,class?,extras?} | boolean | [ko/jni.lua:130](../../android/koreader/orbit.koplugin/ko/jni.lua#L130); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `call` | BASIC | authority, method, extras:{string:string} | string-key bundle? | [ko/jni.lua:174](../../android/koreader/orbit.koplugin/ko/jni.lua#L174); Android framework, no Kotlin handler | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `packageSigners` | N/A-on-Kindle | package | SHA256 fingerprint[]? | [ko/jni.lua:228](../../android/koreader/orbit.koplugin/ko/jni.lua#L228); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `startActivity` | N/A-on-Kindle | spec:{action,package?,class?,data?,extras?} | boolean | [ko/jni.lua:273](../../android/koreader/orbit.koplugin/ko/jni.lua#L273); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `isInteractive` | BASIC | — | boolean? | [ko/jni.lua:291](../../android/koreader/orbit.koplugin/ko/jni.lua#L291); Android framework, no Kotlin handler | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `wifiEnabled` | BASIC | — | boolean? | [ko/jni.lua:308](../../android/koreader/orbit.koplugin/ko/jni.lua#L308); Android framework, no Kotlin handler | Implemented by Library command 32, or native KOReader behind Library; existing limits apply. |
| `appEnabledSetting` | N/A-on-Kindle | package | integer / false / nil | [ko/jni.lua:328](../../android/koreader/orbit.koplugin/ko/jni.lua#L328); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `vpnActive` | N/A-on-Kindle | — | boolean? | [ko/jni.lua:342](../../android/koreader/orbit.koplugin/ko/jni.lua#L342); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `appLabel` | N/A-on-Kindle | package | string? | [ko/jni.lua:373](../../android/koreader/orbit.koplugin/ko/jni.lua#L373); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |
| `takeIntentExtra` | N/A-on-Kindle | key | string? (consumed) | [ko/jni.lua:395](../../android/koreader/orbit.koplugin/ko/jni.lua#L395); Android framework, no Kotlin handler | Android mechanism; no fake JNI/activity success. Neutral outcome uses Library/native KOReader where supported. |

## Exact call-site evidence

The following source statements are the authoritative request constructors, including dynamic operation names, Android JNI calls and native-device accesses. Continuations are included through their surrounding source files at the cited lines. Android native activity/package/looper calls have no companion Kotlin handler; they are served by the launcher or Android framework. All such mechanisms are N/A-on-Kindle; native availability, Wi-Fi, battery, frontlight and suspend outcomes are BASIC and must use KOReader Device/NetworkMgr/power instead.

### clicks_channel.lua

| Source | Request / operation constructor |
|---|---|
| [ko/clicks_channel.lua:15](../../android/koreader/orbit.koplugin/ko/clicks_channel.lua#L15) | `if not has_android or type(android) ~= "table" or not android.app or not android.lib then return nil end` |
| [ko/clicks_channel.lua:20](../../android/koreader/orbit.koplugin/ko/clicks_channel.lua#L20) | `return android.app.looper` |
| [ko/clicks_channel.lua:26](../../android/koreader/orbit.koplugin/ko/clicks_channel.lua#L26) | `if lp and Channel.fd then pcall(function() android.lib.ALooper_removeFd(lp, Channel.fd) end) end` |
| [ko/clicks_channel.lua:120](../../android/koreader/orbit.koplugin/ko/clicks_channel.lua#L120) | `local keys = Jni.call(Companion.AUTHORITY, Companion.CLICKS, {})` |
| [ko/clicks_channel.lua:134](../../android/koreader/orbit.koplugin/ko/clicks_channel.lua#L134) | `local okA, rc = pcall(function() return android.lib.ALooper_addFd(lp, fd, Channel.IDENT, Channel.EVENT_INPUT, nil, nil) end)` |

### companion.lua

| Source | Request / operation constructor |
|---|---|
| [ko/companion.lua:74](../../android/koreader/orbit.koplugin/ko/companion.lua#L74) | `action = "com.tailscale.ipn.CONNECT_VPN",` |
| [ko/companion.lua:96](../../android/koreader/orbit.koplugin/ko/companion.lua#L96) | `local label = Jni.appLabel(v.launcher)` |
| [ko/companion.lua:134](../../android/koreader/orbit.koplugin/ko/companion.lua#L134) | `local ok, v = pcall(android.isPackageEnabled, Companion.PACKAGE)` |
| [ko/companion.lua:137](../../android/koreader/orbit.koplugin/ko/companion.lua#L137) | `st = Companion.signedByUs(Jni.packageSigners(Companion.PACKAGE)) and "ok" or "untrusted"` |
| [ko/companion.lua:139](../../android/koreader/orbit.koplugin/ko/companion.lua#L139) | `local setting = Jni.appEnabledSetting(Companion.PACKAGE)` |
| [ko/companion.lua:255](../../android/koreader/orbit.koplugin/ko/companion.lua#L255) | `function Companion.send(action, extras)` |
| [ko/companion.lua:265](../../android/koreader/orbit.koplugin/ko/companion.lua#L265) | `local r = Jni.call(Companion.AUTHORITY, action, extras)` |
| [ko/companion.lua:275](../../android/koreader/orbit.koplugin/ko/companion.lua#L275) | `return Companion.send(Companion.ACTION.NET_UP, {` |
| [ko/companion.lua:289](../../android/koreader/orbit.koplugin/ko/companion.lua#L289) | `Companion.send(Companion.ACTION.NET_DONE, {` |
| [ko/companion.lua:301](../../android/koreader/orbit.koplugin/ko/companion.lua#L301) | `return Companion.send(Companion.ACTION.WIFI_OFF, { reason = reason, auto = auto and "1" or "0", mode = S.wifi_mode or "" })` |
| [ko/companion.lua:315](../../android/koreader/orbit.koplugin/ko/companion.lua#L315) | `local r = Jni.call(Companion.AUTHORITY, Companion.TAKE_COMMAND, { command = cmd })` |
| [ko/companion.lua:325](../../android/koreader/orbit.koplugin/ko/companion.lua#L325) | `local r = Jni.call(Companion.AUTHORITY, Companion.STATUS, { patch_version = PATCH_VERSION, book = Companion.bookOpen() and "1" or "0" })` |

### custom_reading.lua

| Source | Request / operation constructor |
|---|---|
| [ko/custom_reading.lua:10](../../android/koreader/orbit.koplugin/ko/custom_reading.lua#L10) | `self.focus_action="+"` |
| [ko/custom_reading.lua:13](../../android/koreader/orbit.koplugin/ko/custom_reading.lua#L13) | `function Editor:onStepMore() self.focus_action="+"; return self:onSelect() end` |
| [ko/custom_reading.lua:14](../../android/koreader/orbit.koplugin/ko/custom_reading.lua#L14) | `function Editor:onStepLess() self.focus_action="−"; return self:onSelect() end` |

### endsheet.lua

| Source | Request / operation constructor |
|---|---|
| [ko/endsheet.lua:83](../../android/koreader/orbit.koplugin/ko/endsheet.lua#L83) | `if m.undo then status.label, status.action = "Undo", function() Library.endAction("undo",ui, b) end` |
| [ko/endsheet.lua:84](../../android/koreader/orbit.koplugin/ko/endsheet.lua#L84) | `elseif m.can_mark then status.label, status.action = "Mark as finished", function() Library.endAction("mark",ui, b) end end` |

### home_lifecycle.lua

| Source | Request / operation constructor |
|---|---|
| [ko/home_lifecycle.lua:61](../../android/koreader/orbit.koplugin/ko/home_lifecycle.lua#L61) | `Companion.send(Companion.ACTION.RELAUNCH, { reason = "restart" })` |

### home_widgets.lua

| Source | Request / operation constructor |
|---|---|
| [ko/home_widgets.lua:410](../../android/koreader/orbit.koplugin/ko/home_widgets.lua#L410) | `end,function() return {op="library.summary",limit=1} end)` |
| [ko/home_widgets.lua:416](../../android/koreader/orbit.koplugin/ko/home_widgets.lua#L416) | `end,function() return {op="battery",limit=1} end)` |
| [ko/home_widgets.lua:433](../../android/koreader/orbit.koplugin/ko/home_widgets.lua#L433) | `end,function() return {op="window",source="reading",query={sort="last",dir="desc"},offset=0,limit=1} end)` |

### jni.lua

| Source | Request / operation constructor |
|---|---|
| [ko/jni.lua:17](../../android/koreader/orbit.koplugin/ko/jni.lua#L17) | `function Jni.isResumed()` |
| [ko/jni.lua:18](../../android/koreader/orbit.koplugin/ko/jni.lua#L18) | `if has_android and type(android.isResumed)=="function" then return android.isResumed() end` |
| [ko/jni.lua:74](../../android/koreader/orbit.koplugin/ko/jni.lua#L74) | `if not has_android or not android.app then return nil, "no android bridge" end` |
| [ko/jni.lua:78](../../android/koreader/orbit.koplugin/ko/jni.lua#L78) | `local ok, ctx_err = pcall(android.jni.context, android.jni, android.app.activity.vm, function(jni)` |
| [ko/jni.lua:80](../../android/koreader/orbit.koplugin/ko/jni.lua#L80) | `local ok_inner, a, b = pcall(fn, env, android.app.activity.clazz, jni)` |
| [ko/jni.lua:130](../../android/koreader/orbit.koplugin/ko/jni.lua#L130) | `function Jni.sendBroadcast(spec)` |
| [ko/jni.lua:174](../../android/koreader/orbit.koplugin/ko/jni.lua#L174) | `function Jni.call(authority, method, extras)` |
| [ko/jni.lua:228](../../android/koreader/orbit.koplugin/ko/jni.lua#L228) | `function Jni.packageSigners(pkg)` |
| [ko/jni.lua:273](../../android/koreader/orbit.koplugin/ko/jni.lua#L273) | `function Jni.startActivity(spec)` |
| [ko/jni.lua:291](../../android/koreader/orbit.koplugin/ko/jni.lua#L291) | `function Jni.isInteractive()` |
| [ko/jni.lua:308](../../android/koreader/orbit.koplugin/ko/jni.lua#L308) | `function Jni.wifiEnabled()` |
| [ko/jni.lua:328](../../android/koreader/orbit.koplugin/ko/jni.lua#L328) | `function Jni.appEnabledSetting(pkg)` |
| [ko/jni.lua:342](../../android/koreader/orbit.koplugin/ko/jni.lua#L342) | `function Jni.vpnActive()` |
| [ko/jni.lua:373](../../android/koreader/orbit.koplugin/ko/jni.lua#L373) | `function Jni.appLabel(pkg)` |
| [ko/jni.lua:395](../../android/koreader/orbit.koplugin/ko/jni.lua#L395) | `function Jni.takeIntentExtra(key)` |

### library.lua

| Source | Request / operation constructor |
|---|---|
| [ko/library.lua:76](../../android/koreader/orbit.koplugin/ko/library.lua#L76) | `Companion.send(Companion.ACTION.PATCH, {library_batch=batch, owner=owner})` |
| [ko/library.lua:128](../../android/koreader/orbit.koplugin/ko/library.lua#L128) | `local result=Jni.call(Companion.AUTHORITY,Companion.PACKAGE..".call.ACCOUNT_OPEN",{})` |
| [ko/library.lua:145](../../android/koreader/orbit.koplugin/ko/library.lua#L145) | `result=Jni.call(Companion.AUTHORITY,Companion.PACKAGE .. ".call.SERVER_STATE",{reload=attempt==nil and "1" or "0"})` |
| [ko/library.lua:176](../../android/koreader/orbit.koplugin/ko/library.lua#L176) | `function LibraryAdapter.command(op,args,callback,policy)` |
| [ko/library.lua:204](../../android/koreader/orbit.koplugin/ko/library.lua#L204) | `local sent=Jni.call(Companion.AUTHORITY,Companion.PACKAGE .. ".call.SERVER_COMMAND",{op=op,args=encoded})` |
| [ko/library.lua:209](../../android/koreader/orbit.koplugin/ko/library.lua#L209) | `local result=Jni.call(Companion.AUTHORITY,Companion.PACKAGE .. ".call.SERVER_RESULT",{id=id})` |
| [ko/library.lua:249](../../android/koreader/orbit.koplugin/ko/library.lua#L249) | `local accepted=LibraryAdapter.command(op,args,function(result)` |
| [ko/library.lua:366](../../android/koreader/orbit.koplugin/ko/library.lua#L366) | `function Library:accountState() return self:read("account.state", {limit=1}) end` |
| [ko/library.lua:367](../../android/koreader/orbit.koplugin/ko/library.lua#L367) | `function Library:summary() return self:read("library.summary", {limit=1}) end` |
| [ko/library.lua:368](../../android/koreader/orbit.koplugin/ko/library.lua#L368) | `function Library:modeEstimates() return self:read("mode-estimates", {limit=3}) end` |
| [ko/library.lua:369](../../android/koreader/orbit.koplugin/ko/library.lua#L369) | `function Library:battery() return self:read("battery", {limit=1}) end` |
| [ko/library.lua:370](../../android/koreader/orbit.koplugin/ko/library.lua#L370) | `function Library:readingStats() return self:read("reading.stats", {limit=1}) end` |
| [ko/library.lua:371](../../android/koreader/orbit.koplugin/ko/library.lua#L371) | `function Library:clock(twelve) return self:read("device.clock", {limit=1,twelve_hour=twelve==true}) end` |
| [ko/library.lua:372](../../android/koreader/orbit.koplugin/ko/library.lua#L372) | `function Library:capabilities() return self:read("capabilities") end` |
| [ko/library.lua:374](../../android/koreader/orbit.koplugin/ko/library.lua#L374) | `return self:read("window", {source=source or "library/all", query=query or {}, offset=offset or 0, limit=limit})` |
| [ko/library.lua:376](../../android/koreader/orbit.koplugin/ko/library.lua#L376) | `function Library:book(key) return self:read("book", {key=key, limit=1}) end` |
| [ko/library.lua:377](../../android/koreader/orbit.koplugin/ko/library.lua#L377) | `function Library:cover(key) return self:read("cover", {key=key, limit=1}) end` |
| [ko/library.lua:378](../../android/koreader/orbit.koplugin/ko/library.lua#L378) | `function Library:counts(source, query) return self:read("counts", {source=source or "library/all", query=query or {}}) end` |
| [ko/library.lua:382](../../android/koreader/orbit.koplugin/ko/library.lua#L382) | `return self:read("reader", {path=path, native_progress=position,` |
| [ko/library.lua:393](../../android/koreader/orbit.koplugin/ko/library.lua#L393) | `return self:read("facets", {source=source or "library/all", query=query or {}, field=field, offset=offset or 0, limit=limit, exclude_current=exclude_current})` |
| [ko/library.lua:395](../../android/koreader/orbit.koplugin/ko/library.lua#L395) | `function Library:progress(key) return self:read("progress", {key=key, limit=1}) end` |
| [ko/library.lua:396](../../android/koreader/orbit.koplugin/ko/library.lua#L396) | `function Library:status(key) return self:read("status", {key=key, limit=1}) end` |
| [ko/library.lua:397](../../android/koreader/orbit.koplugin/ko/library.lua#L397) | `function Library:job(key) return self:read("job", {key=key, limit=1}) end` |
| [ko/library.lua:409](../../android/koreader/orbit.koplugin/ko/library.lua#L409) | `function Library:lists(limit) return self:read("lists", {limit=limit}) end` |
| [ko/library.lua:459](../../android/koreader/orbit.koplugin/ko/library.lua#L459) | `return LibraryAdapter.command(update and "sync.write" or "sync.read",args,callback)` |
| [ko/library.lua:462](../../android/koreader/orbit.koplugin/ko/library.lua#L462) | `return LibraryAdapter.command("catalog.window",{page=page,limit=math.min(limit or 24,Budgets.MAX_ROWS)},callback)` |
| [ko/library.lua:465](../../android/koreader/orbit.koplugin/ko/library.lua#L465) | `return LibraryAdapter.command("downloads.start",{key=key,destination=destination},callback)` |
| [ko/library.lua:470](../../android/koreader/orbit.koplugin/ko/library.lua#L470) | `return command(op,function() return LibraryAdapter.command(op,args,done,{kind="account"}) end)` |
| [ko/library.lua:475](../../android/koreader/orbit.koplugin/ko/library.lua#L475) | `return self:read("sources", {category=category,offset=offset or 0,limit=limit or 6,` |
| [ko/library.lua:495](../../android/koreader/orbit.koplugin/ko/library.lua#L495) | `return command(op,function() return LibraryAdapter.command(op,args,done or function() end,{kind="device"}) end)` |
| [ko/library.lua:509](../../android/koreader/orbit.koplugin/ko/library.lua#L509) | `local result=Jni.call(Companion.AUTHORITY,Companion.PACKAGE .. ".call.SYNC_PREVIEW",{args=encoded})` |
| [ko/library.lua:535](../../android/koreader/orbit.koplugin/ko/library.lua#L535) | `local result=self:read("storage.summary",{limit=1,exclude_path=storagePath(),current_folder=Library.downloadRoot()})` |
| [ko/library.lua:540](../../android/koreader/orbit.koplugin/ko/library.lua#L540) | `function Library:collections(offset,limit) return self:read("collections",{offset=offset or 0,limit=limit or 6}) end` |
| [ko/library.lua:553](../../android/koreader/orbit.koplugin/ko/library.lua#L553) | `return self:read("series", {key=key,offset=offset or 0,limit=limit or 12})` |
| [ko/library.lua:557](../../android/koreader/orbit.koplugin/ko/library.lua#L557) | `local result=self:read("groups",args)` |
| [ko/library.lua:576](../../android/koreader/orbit.koplugin/ko/library.lua#L576) | `local result=Jni.call(Companion.AUTHORITY,Companion.PACKAGE..".call.DEVICE_SETTINGS",{})` |
| [ko/library.lua:595](../../android/koreader/orbit.koplugin/ko/library.lua#L595) | `return self:read("sleep.choices", {category=category,offset=offset or 0,limit=6})` |
| [ko/library.lua:609](../../android/koreader/orbit.koplugin/ko/library.lua#L609) | `return LibraryAdapter.command("covers.acquire",{key=key,owner=LibraryAdapter.owner()},function(result)` |
| [ko/library.lua:840](../../android/koreader/orbit.koplugin/ko/library.lua#L840) | `return LibraryAdapter.command("covers.acquire",{reference=reference,refresh=refresh==true,owner=owner},function(result)` |
| [ko/library.lua:872](../../android/koreader/orbit.koplugin/ko/library.lua#L872) | `Companion.send(Companion.ACTION.PATCH,{reason="events",drain_events="1",events_ack=batch.id})` |
| [ko/library.lua:887](../../android/koreader/orbit.koplugin/ko/library.lua#L887) | `function Library:catalogState() return self:read("catalog.state",{limit=1}) end` |
| [ko/library.lua:965](../../android/koreader/orbit.koplugin/ko/library.lua#L965) | `return LibraryAdapter.command("catalog.control",{owner=owner,action=action,manual=manual==true},accept)` |
| [ko/library.lua:986](../../android/koreader/orbit.koplugin/ko/library.lua#L986) | `return command(action,function() return LibraryAdapter.command("catalog.action",args,done or function() end) end)` |
| [ko/library.lua:989](../../android/koreader/orbit.koplugin/ko/library.lua#L989) | `return command("recommendations",function() return LibraryAdapter.command("settings.recommendations",args,function(result)` |
| [ko/library.lua:1061](../../android/koreader/orbit.koplugin/ko/library.lua#L1061) | `Companion.send(Companion.ACTION.SLEEP_REFRESH,extras);Library.watchEvents()` |
| [ko/library.lua:1068](../../android/koreader/orbit.koplugin/ko/library.lua#L1068) | `Companion.send(Companion.ACTION.STORAGE,{reason=tostring(why),limit=tostring((tonumber(S.storage_limit_mb) or 512)*1048576),mirror_covers=S.mirror_covers and "1" or "0"})` |
| [ko/library.lua:1149](../../android/koreader/orbit.koplugin/ko/library.lua#L1149) | `function Library:localReading() return self:read("reading.local",{limit=1}) end` |
| [ko/library.lua:1164](../../android/koreader/orbit.koplugin/ko/library.lua#L1164) | `return LibraryAdapter.command("reader.companion",args,function(result)` |

### library_bootstrap.lua

| Source | Request / operation constructor |
|---|---|
| [ko/library_bootstrap.lua:7](../../android/koreader/orbit.koplugin/ko/library_bootstrap.lua#L7) | `local result=Jni.call(Companion.AUTHORITY,Companion.LIBRARY_BOOTSTRAP,{patch_version=PATCH_VERSION})` |

### library_local_widgets.lua

| Source | Request / operation constructor |
|---|---|
| [ko/library_local_widgets.lua:4](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L4) | `if id=="achievements" then return {op="account.badges",limit=1} end` |
| [ko/library_local_widgets.lua:6](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L6) | `local ui=liveUI();return {op="local.nextstop",limit=1,native=ui and ui.document and Library.readerInput(ui,true) or {}}` |
| [ko/library_local_widgets.lua:8](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L8) | `if id=="sync-controls" or id=="reader-toggles" then return {op="local.controls",limit=1,native=Library.controlInput()} end` |
| [ko/library_local_widgets.lua:9](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L9) | `if id=="dust" then local ui=liveUI();local pick=S.home_dust_pick or {};return {op="local.dust",limit=1,day=pick.day,pick=pick.skip,exclude_path=ui and ui.document and ui.document.file} end` |
| [ko/library_local_widgets.lua:11](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L11) | `return {op="personal.reading",kind=id,limit=1,pick=id=="discover" and (S.home_discover_pick or 0) or nil}` |
| [ko/library_local_widgets.lua:13](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L13) | `if id=="highlight" or id=="yearago" then return {op="personal.reading",kind=id,limit=1} end` |
| [ko/library_local_widgets.lua:14](../../android/koreader/orbit.koplugin/ko/library_local_widgets.lua#L14) | `local need={op="local."..id,limit=1}` |

### library_reminders.lua

| Source | Request / operation constructor |
|---|---|
| [ko/library_reminders.lua:22](../../android/koreader/orbit.koplugin/ko/library_reminders.lua#L22) | `local visible=Library.isForeground() and Jni.isInteractive()~=false and not R.asleep` |

### library_services.lua

| Source | Request / operation constructor |
|---|---|
| [ko/library_services.lua:6](../../android/koreader/orbit.koplugin/ko/library_services.lua#L6) | `return Companion.send(Companion.ACTION.STATS,{reason=reason,` |
| [ko/library_services.lua:58](../../android/koreader/orbit.koplugin/ko/library_services.lua#L58) | `function Library.companion.setupLater() return Companion.send(Companion.ACTION.SETUP_LATER,{}) end` |
| [ko/library_services.lua:61](../../android/koreader/orbit.koplugin/ko/library_services.lua#L61) | `local cmd = Jni.takeIntentExtra(Companion.EXTRA_COMMAND)` |
| [ko/library_services.lua:63](../../android/koreader/orbit.koplugin/ko/library_services.lua#L63) | `local from = Jni.takeIntentExtra(Companion.EXTRA_FROM)` |
| [ko/library_services.lua:64](../../android/koreader/orbit.koplugin/ko/library_services.lua#L64) | `local held = Jni.takeIntentExtra(Companion.EXTRA_ROTATION)` |
| [ko/library_services.lua:129](../../android/koreader/orbit.koplugin/ko/library_services.lua#L129) | `Companion.send(Companion.ACTION.REPORT,{reason=why,signed_in=Library.cachedAccountState().signedIn and "1" or "0",recommended=snapshot.report or "none",conflicts=tostring(snapshot.conflicts or 0),setup_session=Shared.setup_session or ""})` |
| [ko/library_services.lua:181](../../android/koreader/orbit.koplugin/ko/library_services.lua#L181) | `local resumed=Jni.isResumed and Jni.isResumed()` |

### net.lua

| Source | Request / operation constructor |
|---|---|
| [ko/net.lua:52](../../android/koreader/orbit.koplugin/ko/net.lua#L52) | `if Jni.wifiEnabled() == false and not (res.wifi_switch and S.wifi_via_companion) then` |
| [ko/net.lua:89](../../android/koreader/orbit.koplugin/ko/net.lua#L89) | `if not res.vpn_s and Jni.vpnActive() then` |

### position_sync.lua

| Source | Request / operation constructor |
|---|---|
| [ko/position_sync.lua:166](../../android/koreader/orbit.koplugin/ko/position_sync.lua#L166) | `if moment=="suspend" and Jni.isInteractive()==true and signature==ReadingSync.last_snapshot then return end` |

### reader_companion.lua

| Source | Request / operation constructor |
|---|---|
| [ko/reader_companion.lua:54](../../android/koreader/orbit.koplugin/ko/reader_companion.lua#L54) | `local _,retire=Library.companion.command({action="set",helper=helper.id,on=not helper.on},function(result)` |

### reader_companion_service.lua

| Source | Request / operation constructor |
|---|---|
| [ko/reader_companion_service.lua:7](../../android/koreader/orbit.koplugin/ko/reader_companion_service.lua#L7) | `local reply=Jni.call(Companion.AUTHORITY,Companion.PACKAGE..".call.READER_COMPANION",{patch_version=PATCH_VERSION})` |
| [ko/reader_companion_service.lua:40](../../android/koreader/orbit.koplugin/ko/reader_companion_service.lua#L40) | `return Library.companion.current(context) and Library.isForeground() and Jni.isInteractive()~=false` |

### reading_style.lua

| Source | Request / operation constructor |
|---|---|
| [ko/reading_style.lua:249](../../android/koreader/orbit.koplugin/ko/reading_style.lua#L249) | `local result=self:read("reader.controls",{limit=1,native=input})` |

### runtime.lua

| Source | Request / operation constructor |
|---|---|
| [ko/runtime.lua:39](../../android/koreader/orbit.koplugin/ko/runtime.lua#L39) | `if extras then Companion.send(Companion.ACTION.STATS, extras) end` |

### shared.lua

| Source | Request / operation constructor |
|---|---|
| [ko/shared.lua:221](../../android/koreader/orbit.koplugin/ko/shared.lua#L221) | `Companion.send(Companion.ACTION.SETTINGS, extras)` |

### sleep.lua

| Source | Request / operation constructor |
|---|---|
| [ko/sleep.lua:19](../../android/koreader/orbit.koplugin/ko/sleep.lua#L19) | `if Jni.isInteractive() == false then state.slept = true end` |
| [ko/sleep.lua:20](../../android/koreader/orbit.koplugin/ko/sleep.lua#L20) | `UIManager:scheduleIn(1, function() if Jni.isInteractive() == false then state.slept = true end end)` |
| [ko/sleep.lua:24](../../android/koreader/orbit.koplugin/ko/sleep.lua#L24) | `if Jni.isInteractive() ~= false then return end` |
| [ko/sleep.lua:36](../../android/koreader/orbit.koplugin/ko/sleep.lua#L36) | `if Wifi.state().foreground == false and Jni.isInteractive() == true then` |
| [ko/sleep.lua:46](../../android/koreader/orbit.koplugin/ko/sleep.lua#L46) | `local screen_on = Jni.isInteractive()` |
| [ko/sleep.lua:50](../../android/koreader/orbit.koplugin/ko/sleep.lua#L50) | `if Jni.isInteractive() == true then` |
| [ko/sleep.lua:95](../../android/koreader/orbit.koplugin/ko/sleep.lua#L95) | `Companion.send(Companion.ACTION.SLEEP_NOW, { reason = reason })` |

### sleep_backend.lua

| Source | Request / operation constructor |
|---|---|
| [ko/sleep_backend.lua:88](../../android/koreader/orbit.koplugin/ko/sleep_backend.lua#L88) | `Companion.send(Companion.ACTION.SLEEP_POOL, { reason = why })` |
| [ko/sleep_backend.lua:96](../../android/koreader/orbit.koplugin/ko/sleep_backend.lua#L96) | `Companion.send(Companion.ACTION.SLEEP_POOL, { reason = "wake", wake = "1" })` |

### sqlite_stress.lua

| Source | Request / operation constructor |
|---|---|
| [ko/sqlite_stress.lua:131](../../android/koreader/orbit.koplugin/ko/sqlite_stress.lua#L131) | `Companion.send(Companion.ACTION.SQLITE_STRESS, { reason = "stress test", seconds = tostring(seconds) })` |

### status_layout.lua

| Source | Request / operation constructor |
|---|---|
| [ko/status_layout.lua:165](../../android/koreader/orbit.koplugin/ko/status_layout.lua#L165) | `log("status layout: loaded margins top=" .. tostring(margins[2]) .. " bottom=" .. tostring(margins[4])` |

### store.lua

| Source | Request / operation constructor |
|---|---|
| [ko/store.lua:179](../../android/koreader/orbit.koplugin/ko/store.lua#L179) | `if count then args.op="window";args.offset=0;args.projection=nil end` |

### updater.lua

| Source | Request / operation constructor |
|---|---|
| [ko/updater.lua:30](../../android/koreader/orbit.koplugin/ko/updater.lua#L30) | `Companion.send(Companion.ACTION.UPDATE, { reason = why })` |

### wifi.lua

| Source | Request / operation constructor |
|---|---|
| [ko/wifi.lua:37](../../android/koreader/orbit.koplugin/ko/wifi.lua#L37) | `local on = Jni.wifiEnabled()` |
| [ko/wifi.lua:105](../../android/koreader/orbit.koplugin/ko/wifi.lua#L105) | `local screen_off = Jni.isInteractive() == false` |

### wifi_backend.lua

| Source | Request / operation constructor |
|---|---|
| [ko/wifi_backend.lua:52](../../android/koreader/orbit.koplugin/ko/wifi_backend.lua#L52) | `local on = Jni.wifiEnabled()` |

## Exact Kotlin shape evidence

These extracts preserve the serving record constructors and validation, including less common optional fields. This is source evidence at the audited commit, not illustrative JSON. The linked functions are the authority when a table above abbreviates a display record. No runtime account or network values are included.

### server/bookorbit/BookOrbitServerAdapter.kt

[server/bookorbit/BookOrbitServerAdapter.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitServerAdapter.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import java.io.File
import java.security.MessageDigest

/** BookOrbit authentication is private to this adapter; sync and OPDS also work on their own. */
internal class BookOrbitServerAdapter(private val credentials: ServerCredentials, private val account: BookOrbitAccount,
    private val transport: ConnectorTransport,
    private val coverReferenceJob: (CacheWorker.Creds?, String, String, Boolean, (Map<String, Any?>?, String?) -> Unit) -> Unit =
        { _, _, _, _, done -> done(null,"unsupported") },
    private val legacyAccount: () -> LegacyCoverSource.Account? = { null },
    private val actionJob: (CacheWorker.Creds, String, String, Map<*,*>, (Map<String,Any?>?,String?) -> Unit) -> Unit = { _,_,_,_,done -> done(null,"unsupported") },
    private val catalogJob: (CacheWorker.Creds, String, String, Boolean, (Map<String,Any?>?,String?) -> Unit) -> Unit = { _,_,_,_,done -> done(null,"unsupported") },
    private val coverJob: (CacheWorker.Creds, String, Long, (Map<String, Any?>?, String?) -> Unit) -> Unit =
        { _, _, _, done -> done(null,"unsupported") }) : ServerAdapter {
    override fun recommendedSettings()=RecommendedSettings.items
    override val id = "bookorbit"
    internal interface ConnectorTransport {
        fun request(server: String, path: String, method: String, body: Map<String, Any?>?, headers: Map<String, String>): BookOrbitAccount.Reply
        fun transfer(server:String,path:String,headers:Map<String,String>,destination:File,
            progress:(Long,Long?)->Unit,canceled:()->Boolean):Boolean {
            if(canceled()) throw ServerFailure("canceled")
            val ok=download(server,path,headers,destination)
            progress(destination.length(),destination.length().takeIf { ok })
            if(canceled()) throw ServerFailure("canceled")
            return ok
        }
        fun download(server: String, path: String, headers: Map<String, String>, destination: File): Boolean
    }
    private var dashboardUnavailableOwner: String? = null
    private var dashboard: Pair<String,RemoteReadingStats>? = null
    private val artifacts = linkedMapOf<String, String>()
    private var sync: BookOrbitSync? = null
    override fun importLifecycle(queue: LifecycleQueue, settings: File, quiesced: Boolean): Int {
        check(quiesced)
        sync = BookOrbitSync(settings, { path, body ->
            val c=login("sync")
            fun native(value: Any?): Any? = when(value) {
                is String -> LuaValue.utf8(value)
                is Map<*, *> -> value.entries.associate { it.key.toString() to native(it.value) }
                is List<*> -> value.map { native(it) }
                else -> value
            }
            @Suppress("UNCHECKED_CAST")
            val reply=transport.request(c.server,path,"POST",native(body) as Map<String,Any?>,headers(c,"sync"))
            check(reply); reply.value as? Map<*, *> ?: throw ServerFailure("invalid-response")
        },queue.sql)
        var legacyOwner: String? = null
        val stateFiles=settings.listFiles().orEmpty().filter { it.name.matches(Regex("bookorbit_sync_state(?:_[a-f0-9]{32})?\\.lua")) }
        require(stateFiles.size<=128 && stateFiles.sumOf { it.length() }<=LifecycleQueue.MAX_BYTES)
        val states=stateFiles.mapNotNull { f -> LegacyLifecycleImport.literal(f)?.let { f to it } }
        fun namespace(identity: String): String? {
            val server=identity.substringBeforeLast('|',""); val user=identity.substringAfterLast('|',"")
            if(server.isBlank() || user.isBlank()) return null
            val normalized=runCatching { BookOrbitAccount.normalizeServer(LuaValue.utf8(server)) }.getOrNull() ?: return null
            val current=credentials.login("sync")
            return if(current?.server==normalized && current.user==LuaValue.utf8(user)) current.owner()
                else ServerCredentials.Login(normalized,LuaValue.utf8(user),"","user").owner()
        }
        val count=LegacyLifecycleImport(queue,settings,{ old ->
            val server=(old["server_url"] as? String)?.let { runCatching { BookOrbitAccount.normalizeServer(LuaValue.utf8(it)) }.getOrNull() }
            val user=(old["username"] as? String)?.let(LuaValue::utf8)
            if(server==null || user.isNullOrBlank()) null else {
                val current=credentials.login("sync")
                if(current==null) {
                    val key=(old["userkey"] as? String)?.takeIf { it.matches(Regex("[a-fA-F0-9]{32}")) }
                    if(key!=null) {
                        // Preserve the proven native catalog namespace when adopting its login.
                        // Existing managed logins are untouched; their queue provenance stays intact.
                        val native=legacyAccount()?.takeIf { it.credentials.server.trimEnd('/').equals(server.trimEnd('/'),true) && it.credentials.user==user }
                        credentials.set("sync",ServerCredentials.Login(server,user,key,"user",native?.owner))
                    }
                }
                val selected=credentials.login("sync")
                val fallback=if(selected?.server==server && selected.user==user) selected.owner()
                    else ServerCredentials.Login(server,user,"","user").owner()
                val snapshot=old["_snapshot"] as? Map<*, *>
                if(snapshot==null) { legacyOwner=fallback; fallback }
                else {
                    val identity=(old["server_url"] as String).trimEnd('/')+"|"+(old["username"] as String)
                    val namedHash=MessageDigest.getInstance("MD5").digest(identity.toByteArray(Charsets.ISO_8859_1)).joinToString("") { "%02x".format(it) }
                    val matches=states.filter { (_,state) ->
                        val book=(state["books"] as? Map<*, *>)?.get(snapshot["digest"]) as? Map<*, *>
                        book!=null && (book["file"]==null || book["file"]==snapshot["file"])
                    }
                    val proven=matches.map { (file,state) -> (state["account_identity"] as? String)
                        ?: identity.takeIf { file.name=="bookorbit_sync_state_$namedHash.lua" } }.distinct()
                    when {
                        matches.size==1 && proven.singleOrNull()!=null -> namespace(proven.single()!!)
                        matches.isEmpty() && (states.isEmpty() || states.size==1 && states.single().second["account_identity"]==identity) -> fallback
                        else -> null // Multiple editions/accounts in the legacy store: never guess current credentials.
                    }
                }
            }
        }).run(true)
        // This local decision state never contains credentials. Import once; later companion state wins.
        val root=LegacyLifecycleImport.literal(File(settings.parentFile,"settings.reader.lua"))
        val old=(root?.get("orbit_android") as? Map<*, *>)?.get("orbismart") as? Map<*, *>
        val bound=legacyOwner
        if(bound!=null) queue.sql.transaction {
            val configured=(root?.get("bookorbit") as? Map<*, *>).orEmpty()
            val identity=(configured["server_url"] as? String)?.trimEnd('/')+"|"+configured["username"]
            val namedHash=MessageDigest.getInstance("MD5").digest(identity.toByteArray(Charsets.ISO_8859_1)).joinToString("") { "%02x".format(it) }
            val selected=states.firstOrNull { it.second["account_identity"]==identity || it.first.name=="bookorbit_sync_state_$namedHash.lua" }?.second
            val books=(selected?.get("books") as? Map<*, *>).orEmpty()
            // Queued snapshots can belong to an older account. Preserve its known state too:
            // null rating/review captures mean explicit clears only with that account's history.
            for((file,state) in states) {
                val proven=(state["account_identity"] as? String)
                    ?: identity.takeIf { file.name=="bookorbit_sync_state_$namedHash.lua" }
                val stateOwner=proven?.let(::namespace) ?: continue
                for((doc,book) in (state["books"] as? Map<*, *>).orEmpty()) if(doc is String && book is Map<*, *>) {
                    queue.sql.exec("INSERT OR IGNORE INTO adapter_sync_books VALUES (?,?,?)",stateOwner,doc,LuaValue.encode(book))
                }
            }
            for((document,value) in old.orEmpty()) {
                if(document !is String || value !is Map<*, *> || queue.record(id,bound,document).isNotEmpty()) continue
                if(states.isNotEmpty() && document !in books) continue
                fun remote(raw: Any?): Map<String,Any?> {
                    val r=raw as? Map<*, *> ?: return emptyMap()
                    return mapOf("at" to r["at"],"percentage" to r["pct"],"position" to r["progress"],
                        "reset" to (r["device_id"]=="bookorbit-web" && (r["pct"] as? Number)?.toDouble()==0.0),"web" to (r["device"]=="web"),"label" to (r["device_name"] ?: r["device"]))
                }
                queue.record(id,bound,document,mapOf("marker" to remote(value["m"]),"remote" to remote(value["server"]),
                    "override" to remote(value["override"]),"declinedAt" to value["declined_at"],"declinedReset" to value["declined_reset"],
                    "path" to ((books[document] as? Map<*, *>)?.get("file")),"pending" to value["pending"],"rereadAt" to value["reread_at"],"token" to java.util.UUID.randomUUID().toString()))
            }
        }
        return count
    }
    override fun positionDirections() = sync?.directions() ?: PositionDirections()
    override fun captureLifecycle(capture: Map<*, *>) = (sync ?: throw ServerFailure("writer-active")).capture(capture+mapOf("catalog_owner" to positionOwner()))
    override fun positionIntent(document: String, update: Map<String,Any?>) = LuaValue.encode(mapOf(
        "digest" to document,"percentage" to update["percentage"],"progress" to update["position"],"ts" to update["capturedAt"]))
    override fun lifecyclePosition(payload: ByteArray): CapturedPosition {
        val raw=LuaValue.parse(payload) as? Map<*, *> ?: throw ServerFailure("invalid")
        return CapturedPosition((raw["percentage"] as? Number)?.toDouble(),raw["progress"] as? String,
            (raw["ts"] as? Number)?.toLong() ?: 0L,raw["status"]=="complete")
    }
    override fun lifecyclePhase(entry: LifecycleQueue.Entry, phase: String, checkpoint: ByteArray, openPath: String?): SyncPhaseResult {
        val result=(sync ?: throw ServerFailure("writer-active")).phase(entry,phase,checkpoint,openPath)
        // Match owns identity; catalog observes its completed result without another writer.
        if(phase=="match" && result.complete && entry.owner==owner()) {
            val match=(LuaValue.parse(result.checkpoint) as? Map<*,*>)?.get("match") as? Map<*,*>
            val snapshot=LuaValue.parse(entry.payload) as? Map<*,*>
            val c=credentials.login("sync")
            if(c!=null && match?.get("bookId")!=null && snapshot?.get("file") is String) {
                actionJob(CacheWorker.Creds(c.server,c.user,c.secret),entry.owner,"local.observe",mapOf(
                    "reference" to match["bookId"],"file_reference" to match["bookFileId"],"document" to entry.document,"path" to snapshot["file"])) { _,_ -> }
            }
        }
        return result
    }
    override fun lifecycleComplete(checkpoint: ByteArray): Boolean =
        ((LuaValue.parse(checkpoint) as? Map<*, *>)?.get("remote_pending") as? Map<*, *>).isNullOrEmpty()
    override fun nextSyncVerification(owner: String, document: String) =
        (sync ?: throw ServerFailure("writer-active")).nextVerification(owner,document)
    override fun syncVerification(owner: String, document: String, key: String, valid: Boolean, page: Int?) =
        (sync ?: throw ServerFailure("writer-active")).verification(owner,document,key,valid,page)
    private fun login(kind: String): ServerCredentials.Login {
        val c = credentials.login(kind) ?: throw BookOrbitAccount.Failure("unauthorized")
        if (c.origin == "account" && account.state()["signedIn"] != true) throw BookOrbitAccount.Failure("unauthorized")
        return c
    }
    override fun state(): Map<String,Any?> {
        val accountState = account.state()
        val sourceOwner=owner()
        val legacy=legacyAccount()?.takeIf { it.owner==sourceOwner }
        fun status(kind: String): Map<String,Any?> {
            val c = credentials.login(kind)
            return credentials.status(kind) + mapOf("server" to c?.server, "username" to c?.user?.let(LuaValue::str),
                "outcome" to if (kind == "sync") accountState["connectorOutcome"] else "created") + ("available" to (c != null && (c.origin == "user" || accountState["signedIn"] == true)))
        }
        return mapOf("signedIn" to accountState["signedIn"], "expiresAt" to accountState["expiresAt"],
            // A legacy sync key cannot authenticate /auth/login. Publish only public
            // draft fields; account tokens and connector keys never leave the adapter.
            "username" to (accountState["username"] ?: credentials.login("sync")?.takeIf { it.adopted }?.user?.let(LuaValue::str)),
            "server" to (accountState["server"] ?: credentials.login("sync")?.takeIf { it.adopted }?.server),
            "account" to mapOf("set" to (accountState["signedIn"] == true), "origin" to "user".takeIf { accountState["signedIn"] == true }),
            "sync" to status("sync"), "opds" to status("opds"), "owner" to sourceOwner,
            "catalog" to mapOf("canWriteStatus" to (sourceOwner!=null && sourceOwner==positionOwner()),"cachedDetail" to (legacy!=null || credentials.login("sync")?.let { it.adopted && it.owner()==sourceOwner }==true),"canRefresh" to (legacy!=null || credentials.login("sync")?.owner()==sourceOwner)))
    }
    override fun signIn(server: String, username: String, password: CharArray) {
        try {
            account.signIn(server, username, password)
            fill("sync", false); fill("opds", false)
        } finally { password.fill('\u0000') }
    }
    override fun signOut() {
        val previous = credentials.login("opds")?.owner()
        account.signOut()
        if (previous != credentials.login("opds")?.owner()) artifacts.clear()
    }
    override fun setLogin(kind: String, server: String, username: String, secret: CharArray, derivedKey: Boolean) {
        try {
            require(kind in ServerCredentials.KINDS && username.isNotBlank() && username.length <= 100 && secret.size in 1..1024)
            val value = if (kind == "sync") {
                if (derivedKey) String(secret).also { require(it.matches(Regex("[a-fA-F0-9]{32}"))) }.lowercase()
                else MessageDigest.getInstance("MD5").digest(String(secret).toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
            } else String(secret)
            val candidate = ServerCredentials.Login(BookOrbitAccount.normalizeServer(server), username, value, "user")
            check(transport.request(candidate.server, if (kind == "sync") "/koreader/users/auth" else "/opds", "GET", null, headers(candidate,kind)))
            credentials.set(kind, candidate)
            if (kind == "sync") { dashboardUnavailableOwner = null; account.forgetConnectorCandidate() }
            if (kind == "opds") artifacts.clear()
        } finally { secret.fill('\u0000') }
    }
    override fun removeLogin(kind: String) { credentials.remove(kind); if (kind == "sync") account.forgetConnectorCandidate(); if (kind == "opds") artifacts.clear() }
    override fun useAccountLogin(kind: String) { require(kind in ServerCredentials.KINDS); if (!fill(kind, true)) throw BookOrbitAccount.Failure("unavailable") }
    private fun fill(kind: String, replace: Boolean): Boolean {
        if (!replace && credentials.login(kind) != null) return true
        val candidate = if (kind == "sync") {
            account.setupConnector(credentials.login("sync")?.let { CacheWorker.Creds(it.server, it.user, it.secret) })
            account.connector()?.let { ServerCredentials.Login(it.server, it.user, it.key, "account", account.identity()) }
        } else account.setupOpds()?.let { ServerCredentials.Login(it.first, it.second.first, it.second.second, "account", account.identity()) }
        if (candidate != null) { credentials.set(kind, candidate, onlyIfUnset = !replace); if (kind == "sync") account.forgetConnectorCandidate(); if (kind == "opds") artifacts.clear() }
        return candidate != null
    }
    override fun fallbackReadingStats(): RemoteReadingStats? {
        val c = credentials.login("sync") ?: return null
        if (c.origin == "account" && account.state()["signedIn"] != true) return null
        return dashboard?.takeIf { it.first == c.owner() }?.second
    }
    override fun refreshStats() {
        try { account.refreshStats() } finally {
            val c = credentials.login("sync")
            if (c != null && dashboardUnavailableOwner != c.owner() && (c.origin == "user" || account.state()["signedIn"] == true)) {
                val reply = transport.request(c.server,"/koreader/plugin/catalog/dashboard","GET",null,headers(c,"sync"))
                if (reply.code in 200..299 && reply.value is Map<*, *>)
                    dashboard = c.owner() to BookOrbitLibrary.dashboardStats(reply.value)
                else if (reply.code in setOf(401,403,404)) { dashboard = null; dashboardUnavailableOwner = c.owner() }
            }
        }
    }
    override fun owner(): String? = (credentials.login("opds") ?: credentials.login("sync"))?.owner() ?: account.identity() ?: legacyAccount()?.owner
    override fun positionOwner(): String? = credentials.login("sync")?.takeIf {
        it.origin == "user" || account.state()["signedIn"] == true
    }?.owner()
    override fun stats(owner: String): Map<*, *>? = if (owner == owner()) account.normalizedStats() else null
    private fun headers(login: ServerCredentials.Login, kind: String): Map<String, String> = if (kind == "sync")
        mapOf("Accept" to "application/json", "x-auth-user" to login.user, "x-auth-key" to login.secret)
        else mapOf("Accept" to "application/atom+xml", "Authorization" to "Basic " + java.util.Base64.getEncoder().encodeToString((login.user + ":" + login.secret).toByteArray(Charsets.UTF_8)))
    override fun position(document: String, update: Map<String, Any?>?): Map<String, Any?> {
        require(document.matches(Regex("[a-fA-F0-9]{32}")))
        val c = login("sync")
        val path = if (update == null) "/koreader/syncs/progress/$document" else "/koreader/syncs/progress"
        val body = update?.let {
            val percentage = (it["percentage"] as? Number)?.toDouble() ?: throw IllegalArgumentException("percentage")
            require(percentage.isFinite() && percentage in 0.0..1.0)
            val position = it["position"] as? String
            require(position == null || position.length <= 4096)
            val capturedAt = (it["capturedAt"] as? Number)?.toLong()
            require(capturedAt == null || capturedAt > 0)
            mapOf("document" to document, "percentage" to percentage, "progress" to position?.let(LuaValue::utf8), "device" to "BookSync", "device_id" to sync?.deviceId()) +
                (if (capturedAt != null) mapOf("timestamp" to capturedAt) else emptyMap())
        }
        val reply = transport.request(c.server, path, if (body == null) "GET" else "PUT", body, headers(c,"sync"))
        if(update==null && reply.code==404) return emptyMap()
        check(reply)
        val raw = reply.value as? Map<*, *> ?: emptyMap<Any,Any>()
        val position = raw["progress"] as? String
        require(position == null || position.length <= 4096)
        return mapOf("position" to position, "percentage" to (raw["percentage"] as? Number), "timestamp" to (raw["timestamp"] as? Number),
            "reset" to (raw["device_id"]=="bookorbit-web" && (raw["percentage"] as? Number)?.toDouble()==0.0),
            "web" to (raw["device"]=="web"),"label" to ((raw["device_name"] ?: raw["device"]) as? String)?.let { LuaValue.boundedText(LuaValue.utf8(it),100) })
    }
    override fun catalog(page: Int, limit: Int): Map<String, Any?> {
        require(page in 1..10000 && limit in 1..24)
        val c = login("opds")
        val reply = transport.request(c.server, "/opds/catalog?page=$page&size=$limit", "GET", null, headers(c,"opds"))
        check(reply)
        val parsed = OpdsCatalog.parse(reply.value as? String ?: throw BookOrbitAccount.Failure("invalid-response"), c.server, limit)
        val rows = parsed.items.map { book ->
            val id = java.net.URI(book.href).path.split('/')[2].toLong().also { require(it > 0) }
            val key = BookOrbitLibrary.key(c.owner(),"book",id)
            artifacts[key] = book.href
            while (artifacts.size > 200) artifacts.remove(artifacts.keys.first())
            mapOf("key" to key, "title" to LuaValue.str(book.title), "authors" to book.authors.map(LuaValue::str), "formats" to listOf(book.format), "downloadable" to true)
        }
        val result = mapOf("items" to rows, "next" to (page + 1).takeIf { parsed.hasNext }, "freshness" to mapOf("saved" to true, "origin" to "cached-remote"))
        require(LuaValue.encode(result).size <= 16384)
        return result
    }
    override fun statusCapture(owner: String, openPath: String?, done: (Map<String,Any?>?,String?)->Unit) = catalogAction(owner,"status.capture",mapOf("open_path" to openPath),done)
    override fun statusPositioned(owner:String,token:String,done:(Map<String,Any?>?,String?)->Unit) = catalogAction(owner,"status.positioned",mapOf("token" to token),done)
    override fun statusCaptured(owner: String, token: String, done: (Map<String,Any?>?,String?)->Unit) = catalogAction(owner,"status.captured",mapOf("token" to token),done)
    override fun catalogAction(owner: String, action: String, args: Map<*,*>, done: (Map<String,Any?>?,String?) -> Unit) {
        require(owner == owner())
        val c=credentials.login("sync")?.takeIf { it.owner()==owner }?.let { login("sync") }
        val legacy=legacyAccount()?.takeIf { it.owner==owner }
        val creds=c?.let { CacheWorker.Creds(it.server,it.user,it.secret) } ?: legacy?.credentials ?: throw ServerFailure("unauthorized")
        actionJob(creds,owner,action,args,done)
    }
    override fun catalogControl(owner: String, action: String, manual: Boolean, done: (Map<String,Any?>?,String?) -> Unit) {
        require(owner.length in 1..4096)
        require(action in setOf("full","resume","refresh","incremental","covers","stop"))
        val saved=credentials.login("sync")?.takeIf { it.owner()==owner }?.let { login("sync") }
        val c=saved?.let { CacheWorker.Creds(it.server,it.user,it.secret) }
            ?: legacyAccount()?.takeIf { it.owner==owner }?.credentials ?: throw ServerFailure("canceled")
        catalogJob(c,owner,action,manual,done)
    }
    override fun acquireCoverReference(reference: String, refresh: Boolean, owner: String, done: (Map<String, Any?>?, String?) -> Unit) {
        require(reference.length in 1..4096)
        require(owner.length in 1..4096)
        val c=credentials.login("sync")?.takeIf { it.owner()==owner }?.let { login("sync") }
        coverReferenceJob(c?.let { CacheWorker.Creds(it.server,it.user,it.secret) },owner,reference,refresh,done)
    }
    override fun acquireCover(key: String, done: (Map<String, Any?>?, String?) -> Unit) {
        val c = login("sync")
        val owner = c.owner()
        val id = BookOrbitLibrary.id(owner,"book",key) ?: throw BookOrbitAccount.Failure("missing")
        coverJob(CacheWorker.Creds(c.server,c.user,c.secret),owner,id,done)
    }
    override fun download(key: String, destination: File): Boolean {
        val c = login("opds")
        require(BookOrbitLibrary.id(c.owner(),"book",key) != null)
        val path = artifacts[key] ?: throw BookOrbitAccount.Failure("missing")
        require(!destination.exists())
        return transport.download(c.server, path, headers(c,"opds") + ("Accept" to "application/octet-stream"), destination)
    }
    private fun check(reply: BookOrbitAccount.Reply) {
        if (reply.code !in 200..299) throw BookOrbitAccount.Failure(when(reply.code) { 401 -> "unauthorized"; 403 -> "forbidden"; else -> "unavailable" })
    }
}
```

### server/bookorbit/AdapterWorker.kt

[server/bookorbit/AdapterWorker.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/AdapterWorker.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import android.content.Context
import android.content.Intent
import android.os.Environment
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Sole cache writer. Neutral catalog commands resolve credentials in the server adapter and
 * queue private plans here; display snapshots/events reuse the existing database and mailbox.
 * Remaining copy/sleep compatibility commands share this writer until their separate cutover.
 * No catalog login or protocol plan arrives from the plugin.
 */
object AdapterWorker : ServerRuntime {
    const val ACTION_STORAGE = "${Contract.PACKAGE}.action.STORAGE"
    const val ACTION_SLEEP_REFRESH = "${Contract.PACKAGE}.action.SLEEP_REFRESH"
    /** The shared-storage stress test's writer (docs/design/sqlite-cache.md "Stress test"); no login. */
    const val ACTION_SQLITE_STRESS = "${Contract.PACKAGE}.action.SQLITE_STRESS"
    /** A write the plugin made, to patch into the saved replies (or a wipe); no login. */
    const val ACTION_PATCH = "${Contract.PACKAGE}.action.PATCH"

    /** The cap the plugin needs before it hands work over (ModeLogic.BASE). */
    const val CAP = "cache_worker"

    fun root(): File = File(Environment.getExternalStorageDirectory(), "koreader/settings/orbit-cache")

    private val lock = Object()
    private val patches = ArrayDeque<() -> Unit>()
    private var pending: Pair<CacheWorker.Plan, CacheWorker.Creds>? = null
    private var storage: CacheWorker.StorageAsk? = null
    private var sleep: Pair<String, SleepPoolBuilder.Ask>? = null
    private var pickers: Pair<String, CacheWorker.Creds>? = null
    @Volatile private var app: Context? = null
    private var running = false
    private var activeCatalogOwner: String? = null
    private var deferredAccountChange = false

    @Volatile
    override var mirrorRunning = false
        private set

    /** Work in hand: an automatic Wi-Fi off waits for it. */
    override fun busy(): Boolean = mirrorRunning || catalogActionRunning || synchronized(lock) { patches.isNotEmpty() || pending != null || storage != null || sleep != null || pickers != null }

    private var worker: CacheWorker? = null

    /** A Full refresh's % while it runs (the status page shows it), else null. */
    @Volatile
    var progress: Long? = null
        private set

    /** "Full refresh · 37%" while a Full refresh runs, else null. */
    @Volatile private var manualRefresh = false

    @Volatile private var refreshLine:String?=null
    private val retryClock=java.util.concurrent.Executors.newSingleThreadScheduledExecutor { task ->
        Thread(task,"booksync-refresh-retry").apply { isDaemon=true }
    }
    private var retryWake:java.util.concurrent.ScheduledFuture<*>?=null
    private var retryKey:String?=null
    private fun cancelRetry() = synchronized(lock) { retryWake?.cancel(false); retryWake=null;retryKey=null }
    private fun retryLater(c:CacheWorker.Creds,owner:String) {
        val ctx=app ?: return
        val state=CatalogPlan.status(worker().store)
        val at=(state["retry_at"] as? Number)?.toLong() ?: return cancelRetry()
        val key="$owner|$at"
        synchronized(lock) {
            if(retryKey==key && retryWake?.isDone==false) return
            cancelRetry();retryKey=key
            retryWake=retryClock.schedule({
                synchronized(lock) { if(retryKey!=key) return@schedule;retryKey=null;retryWake=null }
                catalogControl(ctx,c,owner,"resume",false) { _,_-> }
            },maxOf(0L,at*1000-System.currentTimeMillis()),java.util.concurrent.TimeUnit.MILLISECONDS)
        }
    }
    override fun progressLine(): String? {
        if (!manualRefresh) return null
        if(mirrorRunning && BulkWork.paused) return "Refresh paused while you're reading."
        return refreshLine ?: if(mirrorRunning) MirrorLogic.progressLine(progress ?: 0) else null
    }

    private fun worker(): CacheWorker = worker ?: CacheWorker(root(), UrlHttp, cpuMs = { android.os.SystemClock.currentThreadTimeMillis() }, checkpoint = { BulkWork.checkpoint() }, threadFactory = { name, task -> BulkWork.thread(name, task) }, onProgress = { progress = it }, onStatus = { refreshLine=it["notice_label"] as? String }, places = Places.roots(), bookRoots = listOf(Environment.getExternalStorageDirectory()), batterySnapshot = { StatsStore.get(requireNotNull(app)).batterySnapshot(System.currentTimeMillis(), java.time.ZoneId.systemDefault()) }, resizeThumbnail = { f, w, h ->
        val dm = app?.resources?.displayMetrics
        BulkWork.phase("cover") { ThumbnailCache.shrink(f, if (w > 0) w else (dm?.widthPixels ?: 1080) / 3,
            if (h > 0) h else (dm?.heightPixels ?: 1440) / 3) }
    }).also { worker = it }

    override fun nativeFooterRepair(before: String, after: String, token: String) {
        worker().event(mapOf("kind" to "native_footer_repair", "before" to before, "after" to after, "token" to token))
    }

    /** Invalidate normalized views after a private account command, using the existing writer queue. */
    override fun localCommand(ctx: Context, op: String, args: Map<*, *>, done: (Map<String, Any?>?, String?) -> Unit) {
        app = ctx.applicationContext
        synchronized(lock) { patches.addLast {
            try {
                val store = worker().store
                val owner = if(op in setOf("storage.remove.preview","storage.remove","storage.refresh")) {
                    val requested=args["owner"] as? String ?: throw ServerFailure("unauthorized")
                    if(requested!=(LibraryAccount.owner() ?: DeviceLibrary.OWNER)) throw ServerFailure("canceled")
                    requested
                } else store.meta("owner") ?: DeviceLibrary.OWNER
                val result = worker().libraryReadModel().storageCommand(owner,op,args)
                done(result,null)
            } catch (_: Exception) { done(null,"unavailable") }
        }; lock.notifyAll() }
        start()
    }

    /** Ownership changes wait until the active catalog writer has stopped. Lifecycle/position
     * queues are untouched; the same sole writer applies the cache transition afterward. */
    private fun applyAccountChange() {
        val owner=LibraryAccount.owner()
        synchronized(lock) { if(pending?.first?.owner!=owner) pending=null }
        owner?.let { worker().store.own(it) }
        worker().store.db().exec("DELETE FROM library_views")
        worker().event(mapOf("kind" to "account"))
    }
    override fun accountChanged(ctx: Context) {
        cancelRetry();refreshLine=null;manualRefresh=false
        app=ctx.applicationContext
        synchronized(lock) { patches.addLast {
            if(mirrorRunning && LibraryAccount.owner()!=activeCatalogOwner) {
                File(root(),"mirror/stop").writeText("stop")
                deferredAccountChange=true
            } else applyAccountChange()
        }; lock.notifyAll() }
        start()
    }

    /** Uses the existing sole cache writer; credentials never cross the plugin boundary. */
    fun acquireCover(ctx: Context, credentials: CacheWorker.Creds, owner: String, id: Long,
        done: (Map<String, Any?>?, String?) -> Unit) {
        app = ctx.applicationContext
        BulkWork.attach(ctx)
        synchronized(lock) {
            patches.addLast {
                val result = runCatching {
                    val directory = java.io.File(ConnectorPlugin.coverCacheDir(Environment.getExternalStorageDirectory()),BookOrbitLibrary.namespace(owner))
                    worker().acquireCover(owner,id,credentials,directory)
                }
                result.fold({ done(it,null) }, { done(null,(it as? ServerFailure)?.kind ?: "unavailable") })
            }
            lock.notifyAll()
        }
        start()
    }

    fun acquireCoverReference(ctx: Context, credentials: CacheWorker.Creds?, owner: String, reference: String,
        refresh: Boolean, done: (Map<String, Any?>?, String?) -> Unit) {
        app=ctx.applicationContext
        BulkWork.attach(ctx)
        synchronized(lock) {
            patches.addLast {
                val start=System.nanoTime()
                val result=runCatching {
                    BulkWork.checkpoint()
                    val external=Environment.getExternalStorageDirectory()
                    val current=worker().store.meta("owner")
                    // Managed credentials are immutable captures from the originating account.
                    // A legacy lookup must match that same namespace before any transport.
                    val legacy=if (credentials==null) LegacyCoverSource.read(File(external,"koreader/settings.reader.lua"),owner) else null
                    val account=owner
                    val login=credentials ?: legacy?.credentials ?: throw ServerFailure("canceled")
                    if (current!=null && current!=account) throw ServerFailure("retryable")
                    val directory=ConnectorPlugin.coverCacheDir(external)
                    var growth=0L
                    val value=worker().acquireCoverReference(account,reference,login,directory,refresh) { growth=it }
                    if (growth>0) {
                        val limit=SettingsStore.get(ctx,"storage_limit_mb").toLongOrNull()?.takeIf { it>0 }?.times(1048576)
                        worker().storage(CacheWorker.StorageAsk("cover acquisition",limit,directory.path,SettingsStore.get(ctx,"mirror_covers")=="1"))
                        val local=value["local_path"] as? String ?: throw ServerFailure("missing")
                        if (!File(LuaValue.utf8(local)).isFile) throw ServerFailure("space")
                    }
                    // Publish the bounded local reference on the same sole writer.
                    val request=mapOf("op" to "cover.reference","reference" to LuaValue.str(reference),"limit" to 1L,"bytes" to 16384L)
                    worker().publishLibrary(account,listOf(String(LuaValue.encode(request),Charsets.ISO_8859_1)))
                    value
                }
                OLog.i("library.cover.reference ms=${(System.nanoTime()-start)/1_000_000}")
                result.fold({ done(it,null) },{ done(null,(it as? ServerFailure)?.kind ?: "unavailable") })
            }
            lock.notifyAll()
        }
        start()
    }

    @Volatile private var catalogActionRunning=false
    /** Auto Wi-Fi off must include an executing command after it leaves the pending queue. */
    internal fun <T> catalogActionWork(work: () -> T): T {
        catalogActionRunning=true
        return try { work() } finally { catalogActionRunning=false }
    }

    private var transferJobs:CatalogTransfers?=null
    @Synchronized private fun transferJobs():CatalogTransfers = transferJobs ?: CatalogTransfers(root()).also { transferJobs=it }
    private var seriesJobs:SeriesTransfers?=null
    @Synchronized private fun seriesJobs():SeriesTransfers = seriesJobs ?: SeriesTransfers(root(),transferJobs()).also { seriesJobs=it }
    private fun performTransfer(ctx:Context,credentials:CacheWorker.Creds,owner:String,saved:Map<String,Any?>):Map<String,Any?> {
        val control=transferJobs();val id=saved["id"] as String
        val observed=object:BookOrbitServerAdapter.ConnectorTransport {
            override fun request(server:String,path:String,method:String,body:Map<String,Any?>?,headers:Map<String,String>)=ConnectorHttp.request(server,path,method,body,headers)
            override fun download(server:String,path:String,headers:Map<String,String>,destination:File):Boolean = ConnectorHttp.transfer(server,path,headers,destination,
                { bytes,total -> control.progress(owner,id,bytes,total) },{ control.canceled(owner,id) || owner!=LibraryAccount.owner() })
        }
        return CatalogWorkflow(worker(),credentials,owner,observed,reading={Reading.now(ctx)},
            current={owner==LibraryAccount.owner() && !control.canceled(owner,id)},checkpoint=BulkWork::checkpoint,
            retainPartial={owner==LibraryAccount.owner() && !control.canceled(owner,id)},staging=saved["staging"] as? String)
            .command("finish.download",saved)
    }
    private fun scheduleSeries(ctx:Context,credentials:CacheWorker.Creds,owner:String,id:String) {
        synchronized(lock) { patches.addLast { catalogActionWork {
            val again=seriesJobs().step(owner,id) { performTransfer(ctx,credentials,owner,it) }
            if(again) scheduleSeries(ctx,credentials,owner,id)
        } };lock.notifyAll() }
    }
    fun catalogAction(ctx: Context, credentials: CacheWorker.Creds, owner: String, action: String, args: Map<*,*>,
        done: (Map<String,Any?>?,String?) -> Unit) {
        app=ctx.applicationContext
        BulkWork.attach(ctx)
        if(action in setOf("download.status","download.cancel","series.status","series.cancel","series.find")) {
            val result=runCatching {
                if(owner!=LibraryAccount.owner()) throw ServerFailure("canceled")
                if(action=="series.find") seriesJobs().find(owner,args["key"] as? String ?: throw ServerFailure("invalid")) ?: mapOf("row_count" to 1)
                else {
                    val id=args["id"] as? String ?: throw ServerFailure("invalid")
                    when(action) {
                        "series.cancel" -> seriesJobs().cancel(owner,id)
                        "series.status" -> seriesJobs().read(owner,id)
                        "download.cancel" -> transferJobs().cancel(owner,id)
                        else -> transferJobs().read(owner,id)
                    }
                }
            }
            result.fold({done(it,null)},{done(null,(it as? ServerFailure)?.kind ?: "unavailable")});return
        }
        synchronized(lock) { patches.addLast { catalogActionWork {
            val start=System.nanoTime()
            val result=runCatching {
                if(owner!=LibraryAccount.owner() || worker().store.meta("owner")!=owner) throw ServerFailure("canceled")
                if(action in setOf("download.start","download.resume")) {
                    val control=transferJobs()
                    val started=if(action=="download.start") control.start(owner,args) else control.resume(owner,args["id"] as? String ?: throw ServerFailure("invalid"))
                    val id=started["id"] as String
                    done(started,null)
                    control.run(owner,id) { saved -> performTransfer(ctx,credentials,owner,saved) }
                    return@catalogActionWork
                }
                if(action=="series.preview") return@runCatching BookOrbitProjection(worker().store).project(owner,args+mapOf("op" to "series.preview"))
                if(action in setOf("series.start","series.resume")) {
                    val started=if(action=="series.resume") seriesJobs().resume(owner,args["id"] as? String ?: throw ServerFailure("invalid")) else {
                        val preview=BookOrbitProjection(worker().store).project(owner,args+mapOf("op" to "series.preview"))
                        if(preview["error"]!=null || preview["token"]!=args["token"]) throw ServerFailure("changed")
                        val choices=CatalogWorkflow(worker(),credentials,owner,ConnectorHttp,current={owner==LibraryAccount.owner()})
                            .command("series.choices",args+mapOf("items" to preview["items"]))["items"] as List<*>
                        @Suppress("UNCHECKED_CAST")
                        seriesJobs().start(owner,args["key"] as? String ?: throw ServerFailure("invalid"),choices as List<Map<String,Any?>>)
                    }
                    done(started,null);scheduleSeries(ctx,credentials,owner,started["id"] as String);return@catalogActionWork
                }
                CatalogWorkflow(worker(),credentials,owner,ConnectorHttp,reading={ Reading.now(ctx) },
                    current={ owner==LibraryAccount.owner() },checkpoint=BulkWork::checkpoint).command(action,args)
            }
            OLog.i("library.catalog.action ms=${(System.nanoTime()-start)/1_000_000}")
            result.fold({ done(it,null) },{ done(null,(it as? ServerFailure)?.kind ?: "unavailable") })
        } }; lock.notifyAll() }
        start()
    }

    /** One sole-writer command. The plugin sends an action and opaque owner, never a plan/login. */
    fun catalogControl(ctx: Context, credentials: CacheWorker.Creds, owner: String, action: String, manual: Boolean,
        done: (Map<String,Any?>?,String?) -> Unit) {
        app=ctx.applicationContext
        BulkWork.attach(ctx)
        if(manual || action=="stop") cancelRetry()
        synchronized(lock) { patches.addLast {
            val started=System.nanoTime()
            val result=runCatching {
                BulkWork.checkpoint()
                val current=LibraryAccount.owner()
                if(current!=owner) throw ServerFailure("canceled")
                val w=worker()
                val state=if(w.store.meta("owner")==owner) CatalogPlan.status(w.store) else emptyMap()
                var accepted: Map<String,Any?>?=null
                if(action=="stop") {
                    CatalogPlan.recordOutcome(w.store,"stopped",System.currentTimeMillis()/1000)
                    synchronized(lock) { pending=null }
                    refreshLine=CatalogPlan.display(CatalogPlan.status(w.store))
                    File(root(),"mirror/stop").apply { parentFile?.mkdirs(); writeText("stop") }
                } else if((!mirrorRunning && synchronized(lock) { pending==null }) ||
                    (manual && action in setOf("full","refresh") &&
                        (activeCatalogOwner!=owner || state["op"]!="full") && synchronized(lock) { pending?.first?.let { it.owner!=owner || it.op!="full" } != false })) {
                    val limit=SettingsStore.get(ctx,"storage_limit_mb").toLongOrNull()?.takeIf { it>0 }?.times(1048576)
                    val now=System.currentTimeMillis()/1000
                    val last=w.store.meta("catalog_probe_at")?.toLongOrNull() ?: 0L
                    val op=CatalogPlan.operation(action,state,limit,manual,now,last)
                    if(op!=null) {
                        if(mirrorRunning) File(root(),"mirror/stop").writeText("stop")
                        val ids=BookOrbitLibrary.localEntries(w.store,owner).orEmpty().mapNotNull { (it["book_id"] as? Number)?.toLong() }
                        val external=Environment.getExternalStorageDirectory()
                        val directory=File(ConnectorPlugin.coverCacheDir(external),BookOrbitLibrary.namespace(owner))
                        val plan=CatalogPlan.create(owner,op,ids,SettingsStore.get(ctx,"mirror_covers")=="1",directory.path,limit,manual,server=credentials.server)

                        val file=File(root(),"mirror/plan.lua"); file.parentFile?.mkdirs()
                        val tmp=File(file.path+".tmp"); tmp.writeBytes(LuaValue.encode(plan.m)); check(tmp.renameTo(file))
                        accepted=mapOf("resumed" to (op=="resume"),"run" to plan.run,"op" to if(op=="resume") "full" else op,"running" to true,"beat" to now,
                            "done" to if(op=="resume") state["done"] else 0L,"total" to if(op=="resume") state["total"] else 100L,
                            "left" to if(op=="resume") state["left"] else 100L,"pct" to if(op=="resume") state["pct"] else 0L,"row_count" to 1L)
                        if(!mirrorRunning) {
                            w.store.own(owner)
                            File(root(),"mirror/status.lua").writeBytes(LuaValue.encode(accepted+mapOf("owner" to owner,"engine" to "bulk")))
                        }
                        synchronized(lock) { pending=plan to credentials; lock.notifyAll() }
                    }
                }
                w.publishCatalogState()
                if(accepted==null && action!="stop" && !mirrorRunning) retryLater(credentials,owner)
                accepted ?: CatalogPlan.status(w.store)
            }
            OLog.i("library.catalog.control ms=${(System.nanoTime()-started)/1_000_000}")
            result.fold({ done(it,null) },{ done(null,(it as? ServerFailure)?.kind ?: "unavailable") })
        }; lock.notifyAll() }
        start()
    }

    private fun creds(i: Intent): CacheWorker.Creds? {
        val ctx=app ?: return null
        val credentials=ServerCredentials(EncryptedAccountVault.android(ctx))
        val login=credentials.login("sync")
        if(login!=null) return CacheWorker.Creds(login.server,login.user,login.secret)
        if(credentials.legacyImported()) return null
        return LegacyCoverSource.read(File(Environment.getExternalStorageDirectory(),"koreader/settings.reader.lua"))?.credentials
    }

    override fun onIntent(ctx: Context, i: Intent) {
        app = ctx.applicationContext
        BulkWork.attach(ctx)
        LibraryAccount.initialize(ctx)
        if (i.action == ACTION_SQLITE_STRESS) {
            val secs = i.getStringExtra("seconds")?.toIntOrNull()?.coerceIn(5, 600) ?: SqliteStress.SECONDS
            return SqliteStress.start(root(), secs)
        }
        if (i.action == ACTION_STORAGE) {
            val shown = i.getStringExtra("shown")?.lines()?.filter { it.isNotEmpty() }
            if (shown != null) {
                synchronized(lock) { patches.addLast { worker().coversShown(shown) }; lock.notifyAll() }
                return start()
            }
            // No login: files only. A newer ask replaces a waiting one.
            val a = CacheWorker.StorageAsk(i.getStringExtra("reason") ?: "plugin", i.getStringExtra("limit")?.toLongOrNull()?.takeIf { it > 0 },
                ConnectorPlugin.coverCacheDir(Environment.getExternalStorageDirectory()).path, i.getStringExtra("mirror_covers") == "1")
            synchronized(lock) { storage = a; lock.notifyAll() }
            return start()
        }
        if (i.action == ACTION_PATCH && i.hasExtra("library_batch")) {
            val encoded = i.getStringExtra("library_batch")?.takeIf { it.length <= 131072 } ?: return
            val owner = i.getStringExtra("owner") ?: return
            synchronized(lock) { patches.addLast {
                val requests = LuaValue.parse(LuaValue.str(encoded).toByteArray(Charsets.ISO_8859_1)) as? List<*> ?: return@addLast
                if (requests.size <= LibraryReadModel.MAX_BATCH)
                    worker().libraryReadModel().publish(LuaValue.str(owner), requests)
            }; lock.notifyAll() }
            return start()
        }
        if (i.action == ACTION_PATCH && i.hasExtra("board_year")) {
            val encoded = i.getStringExtra("board_year") ?: return
            val key = i.getStringExtra("board_key") ?: return
            val at = i.getStringExtra("board_now")?.toLongOrNull() ?: return
            synchronized(lock) {
                patches.addLast {
                    BulkWork.checkpoint()
                    val year = LuaValue.parse(LuaValue.str(encoded).toByteArray(Charsets.ISO_8859_1)) as? Map<*, *>
                    val stats = File(root().parentFile, "statistics.sqlite3")
                    val daily = if (stats.isFile) runCatching {
                        AndroidSql(stats, readOnly = true).use { db ->
                            db.query("SELECT date(start_time, 'unixepoch', 'localtime'), SUM(MIN(duration, 86400)) FROM page_stat_data WHERE start_time >= ? GROUP BY 1", at - 371 * 86400) {
                                (it.text(0) ?: "") to (it.long(1) ?: 0L)
                            }.toMap()
                        }
                    }.getOrDefault(emptyMap()) else emptyMap()
                    worker().event(sortedMapOf("kind" to "board_year", "key" to key, "data" to BoardYear.build(at, year, daily)))
                }
                lock.notifyAll()
            }
            return start()
        }
        if (i.action == ACTION_PATCH && i.getStringExtra("drain_events") == "1") {
            val ack = i.getStringExtra("events_ack")
            synchronized(lock) { patches.addLast { worker().drainEvents(ack) }; lock.notifyAll() }
            return start()
        }
        if (i.action == ACTION_PATCH) return

        app = ctx.applicationContext
        val creds = creds(i)
        if (creds == null) {
            OLog.w("worker: ${Contract.shortName(i.action)} without a BookOrbit login; ignored")
            return
        }
        when (i.action) {
            ACTION_SLEEP_REFRESH -> if (i.getStringExtra("scopes_only") == "1") {
                // The pickers' lists only (Pick from, Leave out and its tags); never a pool build.
                synchronized(lock) { pickers = (i.getStringExtra("reason") ?: "picker") to creds; lock.notifyAll() }
            } else {
                val a = SleepPoolBuilder.Ask(i.getStringExtra("from") ?: "", SleepPoolLogic.rules(i.getStringExtra("rules")),
                    i.getStringExtra("open_id")?.toLongOrNull(), i.getStringExtra("every") == "1", i.getStringExtra("storage_limit_mb")?.toLongOrNull(), creds)
                synchronized(lock) { sleep = (i.getStringExtra("reason") ?: "plugin") to a; lock.notifyAll() }
            }
            else -> return
        }
        start()
    }

    private fun start(): Unit = synchronized(lock) {
        if (running) return@synchronized
        running = true
        BulkWork.executor.execute {
            var completed = false
            try { NoMedia.roots(Places.roots()); loop(); completed = true }
            catch (e: Exception) { OLog.w("worker: bulk job deferred", e) }
            finally { synchronized(lock) { running = false; if (completed && busy()) start() } }
        }
    }

    private fun drainChecks() {
        val a = synchronized(lock) { storage.also { storage = null } }
        if (a != null) try { BulkWork.phase("storage") { worker().storage(a) } } catch (e: Exception) { OLog.w("worker: storage count failed", e) }
        val sp = synchronized(lock) { sleep.also { sleep = null } }
        if (sp != null) sleepPool(sp.first, sp.second)
        val pk = synchronized(lock) { pickers.also { pickers = null } }
        if (pk != null) pickers(pk.first, pk.second)
        while (true) {
            val pt = synchronized(lock) { patches.removeFirstOrNull() } ?: break
            try { pt() } catch (e: Exception) { OLog.w("worker: patch failed", e) }
        }

    }

    /** The sleep screen's pool, then its picture redrawn; the plugin hears a sleep_pool event. */
    private fun sleepPool(why: String, a: SleepPoolBuilder.Ask) {
        BulkWork.checkpoint()
        val ev = sortedMapOf<String, Any?>("kind" to "sleep_pool", "why" to why)
        try {
            val b = SleepPoolBuilder(SleepScreen.dir(), UrlHttp, checkpoint = { BulkWork.checkpoint() })
            ev.putAll(BulkWork.phase("sleep pool") { b.build(a) })
            ev["tags"] = b.tags(worker().detailTags(SleepPoolBuilder.TAG_DETAILS_MAX)).toLong()
            OLog.i("worker: sleep screen pool: ${ev["items"]} cover(s), ${ev["kept"]} new, ${ev["probed"]} checked ($why)")
            app?.let { SleepScreen.onPool(it, "pool") }
        } catch (e: Exception) {
            OLog.w("worker: sleep screen pool failed", e)
            ev["err"] = e.javaClass.simpleName
        }
        worker().event(ev)
    }

    /** The pickers' lists: scopes.json from the server, tags.json from the saved details. */
    private fun pickers(why: String, c: CacheWorker.Creds) {
        BulkWork.checkpoint()
        val ev = sortedMapOf<String, Any?>("kind" to "sleep_pool", "why" to why, "scopes_only" to true)
        try {
            val b = SleepPoolBuilder(SleepScreen.dir(), UrlHttp, checkpoint = { BulkWork.checkpoint() })
            ev["tags"] = b.tags(worker().detailTags(SleepPoolBuilder.TAG_DETAILS_MAX)).toLong()
            if (b.scopes(c)) ev["scopes"] = true else ev["err"] = "not listed"
        } catch (e: Exception) {
            OLog.w("worker: sleep screen pickers failed", e)
            ev["err"] = e.javaClass.simpleName
        }
        worker().event(ev)
    }

    private fun loop() {
        while (true) {
            drainChecks()
            val p = synchronized(lock) {
                if (patches.isEmpty() && pending == null && storage == null && sleep == null && pickers == null) { return }
                pending.also { pending = null }
            } ?: continue
            File(root(), "mirror/stop").delete()
            progress = 0
            manualRefresh = p.first.m["manual"] == true || (p.first.op=="resume" && manualRefresh)
            mirrorRunning = true
            activeCatalogOwner=p.first.owner
            try {
                val why = BulkWork.phase("mirror") { worker().run(p.first, p.second) { drainChecks() } }
                if(why!="finished" && why!="stopped") retryLater(p.second,p.first.owner) else cancelRetry()
                OLog.i("worker: mirror run ${p.first.run} ended: $why")
            } catch (e: Exception) {
                runCatching { retryLater(p.second,p.first.owner) }
                OLog.w("worker: mirror run failed", e)
            } finally {
                mirrorRunning = false
                activeCatalogOwner=null
                progress = null
                if(deferredAccountChange) { deferredAccountChange=false;applyAccountChange() }
            }
        }
    }

    /**
     * HttpURLConnection over kept-alive connections (a reply read to its end returns its connection
     * to the pool; nothing calls disconnect), 30 s timeouts. Redirects as the plugin's requests
     * take them (bookorbit_api.lua requestBlocking, safeRequestRedirect): a GET follows up to 5,
     * only to the same scheme, host and port, so the BookOrbit key never goes to another host.
     */
    object UrlHttp : CacheWorker.Http {
        private const val REDIRECTS = 5
        private val buffers = ThreadLocal.withInitial { ByteArray(16 * 1024) }

        override fun get(url: String, headers: Map<String, String>, sink: File?, maxBytes: Long): CacheWorker.Reply {
            var at = URL(url)
            repeat(REDIRECTS + 1) {
                val c = try { at.openConnection() as HttpURLConnection } catch (e: Exception) { return CacheWorker.Reply(0, err = e.javaClass.simpleName) }
                try {
                    c.instanceFollowRedirects = false
                    c.connectTimeout = 30_000
                    c.readTimeout = 30_000
                    for ((k, v) in headers) c.setRequestProperty(k, v)
                    val code = c.responseCode
                    if (code in listOf(301, 302, 303, 307, 308)) {
                        val loc = c.getHeaderField("Location")
                        drain(c)
                        val next = loc?.let { runCatching { URL(at, it) }.getOrNull() }
                        if (next == null || next.protocol != at.protocol || next.host != at.host || next.port != at.port) {
                            return CacheWorker.Reply(0, err = "unsafe_redirect")
                        }
                        at = next
                        return@repeat
                    }
                    val etag = c.getHeaderField("ETag")
                    val type = c.contentType
                    if (code != 200) { drain(c); return CacheWorker.Reply(code, etag = etag, contentType = type) }
                    c.inputStream.use { input ->
                        if (sink != null) {
                            sink.parentFile?.let(NoMedia::directory)
                            var n = 0L
                            sink.outputStream().use { out ->
                                val buf = buffers.get()!!
                                while (true) {
                                    val r = input.read(buf)
                                    if (r < 0) break
                                    n += r
                                    if (n > maxBytes) { c.disconnect(); sink.delete(); return CacheWorker.Reply(0, err = "response_too_large") }
                                    out.write(buf, 0, r)
                                }
                            }
                            return CacheWorker.Reply(code, etag = etag, contentType = type)
                        }
                        val out = java.io.ByteArrayOutputStream(16 * 1024)
                        val buf = buffers.get()!!
                        var n = 0L
                        while (true) {
                            val r = input.read(buf)
                            if (r < 0) break
                            n += r
                            if (n > maxBytes) { c.disconnect(); return CacheWorker.Reply(0, err = "response_too_large") }
                            out.write(buf, 0, r)
                        }
                        return CacheWorker.Reply(code, out.toByteArray(), etag, type)
                    }
                } catch (e: Exception) {
                    c.disconnect()
                    return CacheWorker.Reply(0, err = e.javaClass.simpleName)
                }
            }
            return CacheWorker.Reply(0, err = "too_many_redirects")
        }

        /** Reads an answer we don't keep to its end, so its connection is reused. */
        private fun drain(c: HttpURLConnection) {
            try {
                (c.errorStream ?: c.inputStream)?.use { input ->
                    val buf = buffers.get()!!
                    var n = 0L
                    while (true) {
                        val r = input.read(buf)
                        if (r < 0) break
                        n += r
                        if (n > CacheWorker.MAX_BODY) { c.disconnect(); break }
                    }
                }
            } catch (e: Exception) { c.disconnect() }
        }
    }
}
```

### server/bookorbit/CatalogWorkflow.kt

[server/bookorbit/CatalogWorkflow.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogWorkflow.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.io.File
import java.security.MessageDigest

internal data class CatalogStatusOverride(val status:String,val pending:Boolean)

/** Catalog actions share CacheWorker's sole writer. Queue files are account scoped and survive
 * cache resets. No lifecycle/position queue is drained or rewritten here. */
internal class CatalogWorkflow(private val worker: CacheWorker, private val creds: CacheWorker.Creds,
    private val owner: String, private val transport: BookOrbitServerAdapter.ConnectorTransport,
    private val reading: () -> Boolean = { false }, private val current: () -> Boolean = { true },
    private val checkpoint: () -> Unit = {}, private val now: () -> Long = { System.currentTimeMillis()/1000 },
    private val retainPartial:()->Boolean = { false }, private val staging:String?=null,
    private val localIntent: (String,String,Boolean,String?,Long)->Unit = { document,token,complete,undo,order -> LibraryLocalReading.catalogIntent(worker.root.parentFile!!,document,token,complete,undo,order) }) {
    private val store get()=worker.store
    private val file=File(worker.root,"workflows/${BookOrbitLibrary.namespace(owner)}.lua")
    private val state=load(file).toMutableMap()
    private val jobs=(state["finishes"] as? Map<*,*>).orEmpty().entries.associate { it.key.toString() to (it.value as Map<*,*>).toMutableMap() }.toMutableMap()
    private val copies=(state["copies"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }.toMutableList()
    private val downloads=(state["downloads"] as? Map<*,*>).orEmpty().toMutableMap()
    private val statusUndo=(state["status_undo"] as? Map<*,*>).orEmpty().toMutableMap()
    private fun check() { if(!current() || store.meta("owner")!=owner) throw ServerFailure("canceled") }
    private fun save() {
        check(); state["finishes"]=jobs;state["copies"]=copies;state["downloads"]=downloads;state["status_undo"]=statusUndo
        file.parentFile?.mkdirs(); val tmp=File(file.path+".new")
        tmp.outputStream().use { it.write(LuaValue.encode(state)); it.fd.sync() }
        check(); check(tmp.renameTo(file))
    }
    private fun yearPending(book:Long?,date:String?) {
        if(book==null) return
        val pending=(state["year_pending"] as? Map<*,*>).orEmpty().toMutableMap()
        pending.remove(book.toString())
        if(date!=null && runCatching { java.time.LocalDate.parse(date) }.isSuccess) pending[book.toString()]=mapOf("book_id" to book,"date" to date,"at" to now())
        while(pending.size>32) pending.remove(pending.entries.minByOrNull { number((it.value as? Map<*,*>)?.get("at")) ?: 0L }!!.key)
        state["year_pending"]=pending
    }
    private fun request(path:String,method:String="GET",body:Map<String,Any?>?=null):Map<*,*> {
        checkpoint();check()
        val r=transport.request(creds.server,path,method,body,mapOf("Accept" to "application/json","x-auth-user" to creds.user,"x-auth-key" to creds.key))
        if(r.code !in 200..299) throw HttpFailure(r.code)
        return r.value as? Map<*,*> ?: emptyMap<Any,Any>()
    }
    private class HttpFailure(val code:Int):Exception()
    private fun number(v:Any?)=(v as? Number)?.toLong() ?: (v as? String)?.toLongOrNull()
    private fun id(args:Map<*,*>):Long? = BookOrbitLibrary.id(owner,"book",args["key"])
        ?: number(args["reference"])?.takeIf { it>0 }
        ?: (args["path"] as? String)?.let { p -> ledger().firstOrNull { it["path"]==p }?.get("book_id") }?.let(::number)
    private fun settings():Map<*,*> {
        val f=File(worker.root.parentFile?.parentFile,"settings.reader.lua")
        if(!f.isFile || f.length()>4194304) return emptyMap<Any,Any>()
        return StatusMarginRepair.literalTable(f.readText(Charsets.ISO_8859_1),"bookorbit")?.let {
            LuaValue.parse(it.toByteArray(Charsets.ISO_8859_1)) as? Map<*,*>
        }.orEmpty()
    }
    private fun delivery():Map<String,String> {
        val preferences=settings()
        val key=LuaValue.str(creds.server)+"|"+LuaValue.str(creds.user)
        val remote=(preferences["catalog_delivery_server_profiles"] as? Map<*,*>)?.get(key) as? String
        val legacy=(preferences["catalog_delivery_profiles"] as? Map<*,*>)?.get(key)
        val variant=remote?.takeIf { it in setOf("original","audioless_epub") } ?: if(legacy=="original") "original" else "audioless_epub"
        val device=globalSetting("device_id") as? String
        return mapOf("variant" to variant)+(device?.let { mapOf("deviceId" to it) } ?: emptyMap())
    }
    private fun globalSetting(key:String):Any? {
        val f=File(worker.root.parentFile?.parentFile,"settings.reader.lua")
        if(!f.isFile || f.length()>4194304) return null
        // Settings contains executable headers in some KOReader versions. Parse literals only.
        val text=f.readText(Charsets.ISO_8859_1)
        val field=Regex("\\[\\s*[\"']"+Regex.escape(key)+"[\"']\\s*]\\s*=\\s*(\"(?:\\\\.|[^\"\\\\])*\"|'(?:\\\\.|[^'\\\\])*')").find(text)?.groupValues?.get(1) ?: return null
        return LuaValue.parse(("return {value="+field+"}").toByteArray(Charsets.ISO_8859_1)).let { (it as? Map<*,*>)?.get("value") }
    }

    private fun detail(id:Long,variant:String?=null):Map<*,*> {
        val raw=request("/koreader/plugin/catalog/books/$id?"+MirrorLogic.encQuery(delivery()+(variant?.let { mapOf("variant" to it) } ?: emptyMap())))
        require(number(raw["id"])==id);store.putDetail(id,raw,now());return raw
    }
    /** Reads the account's persisted native state on the worker; never asks Lua to scan it. */
    private fun ledger():List<Map<*,*>> {
        val nativeOwner=LuaValue.str(creds.server.trimEnd('/'))+"|"+LuaValue.str(creds.user)
        val dir=worker.root.parentFile
        val legacy=File(dir,"bookorbit_sync_state.lua")
        val primary=load(legacy)
        val native=if(primary["account_identity"]==nativeOwner) primary else {
            val hash=MessageDigest.getInstance("MD5").digest(nativeOwner.toByteArray(Charsets.ISO_8859_1)).joinToString("") { "%02x".format(it) }
            load(File(dir,"bookorbit_sync_state_$hash.lua" ))
        }
        val loaded=(native["books"] as? Map<*,*>)?.mapNotNull { (hash,value) ->
            val b=value as? Map<*,*> ?: return@mapNotNull null
            val path=b["file"] as? String ?: return@mapNotNull null
            if(b["bookId"]==null) return@mapNotNull null
            mapOf("md5" to hash,"path" to path,"book_id" to b["bookId"],"file_id" to b["fileId"],"incompatible" to b["positionIncompatible"])
        }
        val ask=load(File(worker.root,"copies/ask.lua"))
        val previous=if(ask["owner"]==owner) (ask["books"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> } else emptyList()
        val books=(loaded ?: previous).toMutableList()
        for(row in previous) {
            if(row["awaiting_native"]!=true && row["owned_sync"]!=true) continue
            val path=row["path"] as? String ?: continue
            if(row["owned_sync"]!=true && books.any { it["path"]==path && it["md5"]==row["md5"] && it["book_id"]==row["book_id"] && it["awaiting_native"]!=true }) continue
            if(!File(LuaValue.utf8(path)).isFile) continue
            books.removeAll { it["path"]==path };books.add(row)
            if(row["awaiting_native"]==true) worker.event(mapOf("kind" to "download.saved","owner" to owner,"path" to path,"document" to row["md5"],"reference" to row["book_id"],"file_reference" to row["file_id"]))
        }
        val dest=File(worker.root,"copies/ask.lua");dest.parentFile?.mkdirs()
        val tmp=File(dest.path+".new");tmp.writeBytes(LuaValue.encode(mapOf("owner" to owner,"books" to books)));check(tmp.renameTo(dest))
        return books
    }
    /** Checkpoint complete legacy queues before marking their sources imported. Sources remain
     * intact for recovery; the durable marker prevents retry resurrection after acknowledgement. */
    private fun migrate() {
        if(state["migrated"]==true) return
        val ask=load(File(worker.root,"copies/ask.lua"))
        val claim=File(worker.root,"workflows/legacy-owner.lua")
        val priorOwner=load(claim)["owner"]
        val sourceOwner=priorOwner ?: ask["owner"]
        if(sourceOwner!=null && sourceOwner!=owner) {
            // Preserve the source's owner even if this account refreshes the local file ledger.
            if(!claim.exists()) {
                claim.parentFile?.mkdirs();val tmp=File(claim.path+".new")
                tmp.outputStream().use { it.write(LuaValue.encode(mapOf("owner" to sourceOwner)));it.fd.sync() }
                check();check(tmp.renameTo(claim))
            }
            state["migrated"]=true;save();return
        }
        val legacy=load(File(worker.root,"plugin-state.lua"))
        for(raw in ((legacy["copies"] as? Map<*,*>)?.get("queue") as? List<*>).orEmpty()) {
            val job=raw as? Map<*,*> ?: continue
            if(copies.none { it["path"]==job["path"] }) copies.add(job)
        }
        val finish=load(File(worker.root.parentFile,"orbit-finish-queue.lua"))
        for((hash,raw) in (finish["jobs"] as? Map<*,*>).orEmpty()) {
            val j=raw as? Map<*,*> ?: continue
            jobs.putIfAbsent(hash.toString(),(j+mapOf("token" to (j["token"] ?: java.util.UUID.randomUUID().toString()))).toMutableMap())
        }
        downloads.putAll((finish["downloads"] as? Map<*,*>).orEmpty())
        // Claim the source for this account before publishing the migration marker. A crash
        // leaves the untouched source retryable by the same owner, never by another account.
        if(!claim.exists()) {
            claim.parentFile?.mkdirs();val tmp=File(claim.path+".new")
            tmp.outputStream().use { it.write(LuaValue.encode(mapOf("owner" to owner)));it.fd.sync() }
            check();check(tmp.renameTo(claim))
        }
        val details=load(File(worker.root.parentFile,"orbit-detail-cache.lua"))["books"] as? Map<*,*>
        for((key,value) in details.orEmpty()) {
            val id=number(key) ?: continue;val d=value as? Map<*,*> ?: continue
            val at=number(d["saved_at"]) ?: 0L
            if(CopiesLogic.newer(store.detail(id)?.let { CopiesLogic.Detail(null,it.second) },at)) store.putDetail(id,d,at)
        }
        state["migrated"]=true; save()
    }
    private val sidecars by lazy { ReaderSidecar(worker.root.parentFile!!,{ partial(it) },{ Places.inside(it,listOf(worker.root.parentFile!!.parentFile!!.parentFile!!))!=null }) }
    private fun statusMark(args:Map<*,*>,undo:Boolean):Map<String,Any?> {
        val book=id(args) ?: throw ServerFailure("missing")
        val before=(store.detail(book)?.first ?: store.bookItem(book)) as? Map<*,*> ?: throw ServerFailure("missing")
        val prior=statusUndo[book.toString()] as? Map<*,*>
        if(undo && (prior==null || prior["token"]!=args["token"])) throw ServerFailure("stale")
        if(undo && jobs.values.none { it["token"]==args["token"] && it["ready"]==false }) throw ServerFailure("stale")
        val target=if(undo) prior!!["before_status"] as? String else when(args["status"]) { "finished"->"read";"unread"->"unread";else->null }
        require(target in setOf("unread","want_to_read","reading","on_hold","read","abandoned"))
        val previous=when(args["before_status"]) { "finished"->"read";"on-hold"->"on_hold";"rereading"->"reading";"unread","reading","abandoned"->args["before_status"] as String;else->before["readStatus"] as? String ?: "unread" }
        val local=ledger().firstOrNull { number(it["book_id"])==book && (it["path"] as? String)?.let { p -> File(LuaValue.utf8(p)).isFile }==true }
        val path=local?.get("path") as? String
        val file=path?.let(::bookFile)
        val hash=file?.let(::partial)
        val native=file?.let { sidecars.read(it) }
        val isOpen=path!=null && (args["open_path"] as? String)?.let { File(LuaValue.utf8(it)).canonicalFile==file?.canonicalFile }==true
        val oldSummary=(args["before_native"] as? Map<*,*>)?.takeIf { isOpen } ?: native?.get("summary") as? Map<*,*>
        if(undo && file!=null && native?.get("booksync_status_token")!=prior!!["token"] &&
            !(isOpen && args["native_token"]==prior["token"])) throw ServerFailure("stale")
        if(undo && file!=null && prior?.get("document")!=hash) throw ServerFailure("changed")
        val token=java.util.UUID.randomUUID().toString()
        val document=hash ?: "catalog:$book"
        val activeCapture=(args["native_capture"] as? Map<*,*>)?.takeIf { isOpen }
        val nativeSummary=if(undo) prior!!["before_native"] as? Map<*,*> else mapOf("status" to if(target=="read") "complete" else "new",
            "modified" to java.time.Instant.ofEpochSecond(now()).atZone(java.time.ZoneId.systemDefault()).toLocalDate().toString())
        val existing=jobs.values.firstOrNull { number(it["book_id"])==book }
        // An explicit newer mark replaces only this book's finish intent, retaining its rating.
        jobs.entries.removeAll { number(it.value["book_id"])==book }
        val localOrder=maxOf(System.currentTimeMillis()*1000,(number(state["local_completion_order"]) ?: 0L)+1)
        state["local_completion_order"]=localOrder
        val job=mutableMapOf<Any?,Any?>("book_id" to book,"file" to path,"hash" to hash,"token" to token,"created_at" to now(),
            "ready" to undo,"manual_status" to target,"before_native" to oldSummary?.filterKeys { it in setOf("status","modified") },"native_token" to token,"captured" to (file==null),"position_done" to (file==null),"native_pending" to (file!=null),
            "native_summary" to nativeSummary,"rating" to existing?.get("rating"),
            "local_completion_revision" to localOrder,"local_completion_pending" to (hash!=null),"local_completion_undo" to if(undo) args["token"] else null)
        if(file!=null) job["native_capture"]=activeCapture ?: mapOf("path" to path,"document" to hash,
            "percentage" to native?.get("percent_finished"),"position" to (native?.get("last_xpointer") ?: native?.get("last_page")),"summary" to oldSummary)
        jobs[document]=job
        state["status_sequence"]=(number(state["status_sequence"]) ?: 0L)+1
        statusUndo[book.toString()]=mapOf("sequence" to state["status_sequence"],"token" to token,"document" to hash,"before_status" to previous,"before_native" to oldSummary?.filterKeys { it in setOf("status","modified") },"after_status" to target)
        while(statusUndo.size>32) statusUndo.remove(statusUndo.entries.minByOrNull { number((it.value as? Map<*,*>)?.get("sequence")) ?: 0L }!!.key)
        yearPending(book,(nativeSummary?.get("modified") as? String).takeIf { target=="read" })
        save()
        applyStatusNative(job,args["open_path"] as? String)
        worker.patch(book,mapOf("readStatus" to target),true,false)
        worker.libraryReadModel().refreshLocalFiles(owner)
        return mapOf("ok" to true,"token" to token,"document" to document,"path" to path,"native_summary" to nativeSummary,"native_token" to token)
    }
    private fun applyStatusNative(job:MutableMap<Any?,Any?>,open:String?):Boolean {
        if(job["local_completion_pending"]==true) {
            localIntent(job["hash"] as String,job["token"] as String,job["manual_status"]=="read",job["local_completion_undo"] as? String,(job["local_completion_revision"] as Number).toLong())
            job["local_completion_pending"]=false
            save()
        }
        if(job["native_pending"]!=true) return true
        val path=job["file"] as? String ?: return true
        val file=bookFile(path)
        if(open!=null && file.canonicalFile==File(LuaValue.utf8(open)).canonicalFile) return false
        if(!file.isFile) { job["native_pending"]=false;save();return true }
        if(!partial(file).equals(job["hash"] as? String,true)) throw ServerFailure("changed")
        val data=sidecars.read(file)
        val summary=(data["summary"] as? Map<*,*>).orEmpty().filterKeys { it !in setOf("status","modified") }+(job["native_summary"] as? Map<*,*>).orEmpty()
        sidecars.write(file,data+mapOf("summary" to summary,"booksync_status_token" to (job["native_token"] ?: job["token"])))
        job["native_pending"]=false;save();return true
    }
    private fun statusCapture(open:String?):Map<String,Any?> {
        val manual=jobs.values.filter { it["manual_status"]!=null && it["ready"]==true && it["phase"]!="writeback" }
        for(job in manual) {
            if(job["captured"]==true) continue
            val path=job["file"] as? String ?: continue
            val native=job["native_capture"] as? Map<*,*>
            val applied=applyStatusNative(job,open)
            if(!applied && native==null) continue
            val data=sidecars.read(bookFile(path))
            val capture=(native?.entries?.associate { it.key.toString() to it.value } ?: mapOf("path" to path,"document" to job["hash"],
                "percentage" to data["percent_finished"],"position" to (data["last_xpointer"] ?: data["last_page"]),
                "summary" to ((data["summary"] as? Map<*,*>).orEmpty().filterKeys { it !in setOf("status","modified") }+(job["native_summary"] as? Map<*,*>).orEmpty())))+mapOf("summary" to ((data["summary"] as? Map<*,*>).orEmpty().filterKeys { it !in setOf("status","modified") }+(job["native_summary"] as? Map<*,*>).orEmpty()),"native_status_token" to (job["native_token"] ?: job["token"]),"current" to false,"online" to false,"captured_at" to now())
            return mapOf("has_status" to true,"token" to job["token"],"capture" to capture)
        }
        return mapOf("has_status" to manual.isNotEmpty())
    }
    fun command(action:String,args:Map<*,*>):Map<String,Any?> = try { execute(action,args) }
    catch(e:HttpFailure) { throw ServerFailure(when(e.code) {401,403->"unauthorized";404->"missing";0->"offline";else->"retryable"}) }
    private fun execute(action:String,args:Map<*,*>):Map<String,Any?> {
        check(); migrate()
        val path=args["path"] as? String
        val hash=args["document"] as? String
        when(action) {
            "status.mark" -> return statusMark(args,false)
            "status.undo" -> return statusMark(args,true)
            "status.leave" -> {
                val j=jobs.values.firstOrNull { it["manual_status"]!=null && it["token"]==args["token"] } ?: return mapOf("error" to "stale")
                if(j["ready"]!=true) { j["ready"]=true;j["native_token"]=java.util.UUID.randomUUID().toString();j["native_pending"]=j["file"]!=null;j["native_notified"]=false;save() }
                applyStatusNative(j,args["open_path"] as? String)
                return mapOf("ok" to true,"native_token" to j["native_token"],"path" to j["file"])
            }
            "status.capture" -> return statusCapture(args["open_path"] as? String)
            "status.positioned" -> {
                val j=jobs.values.firstOrNull { it["token"]==args["token"] } ?: return mapOf("missing" to true)
                j["position_done"]=true;save();return mapOf("ok" to true)
            }
            "status.captured" -> { jobs.values.filter { it["token"]==args["token"] }.forEach { it["captured"]=true };save() }
            "copies.check" -> if(args["enabled"]!=false && !reading()) checkCopies(args["open_path"] as? String)
            "copies.ack" -> {
                copies.removeAll { it["token"]==args["token"] && it["phase"]=="identity" };save()
            }
            "finish.mark" -> {
                val previousBook=number(jobs[hash]?.get("book_id"))
                require(hash!=null && Regex("[a-fA-F0-9]{32}").matches(hash))
                if(args["complete"]==true) {
                    val book=id(args)
                    val status=(book?.let { store.detail(it)?.first } as? Map<*,*>)?.get("readStatus")
                    jobs[hash]=mutableMapOf("hash" to hash,"book_id" to book,"file" to path,"ready" to false,
                        "token" to java.util.UUID.randomUUID().toString(),"created_at" to now(),"finished_on" to java.time.Instant.ofEpochSecond(now()).atZone(java.time.ZoneId.systemDefault()).toLocalDate().toString(),
                        "final_pos" to mapOf("percentage" to args["percentage"]),"status_seen" to status,"rating" to jobs[hash]?.get("rating"))
                } else jobs.remove(hash)
                yearPending(id(args) ?: previousBook,if(args["complete"]==true) jobs[hash]?.get("finished_on") as? String else null)
                save()
                id(args)?.let { book -> worker.patch(book,mapOf("readStatus" to if(args["complete"]==true) "read" else "reading",
                    "progressPercentage" to ((args["percentage"] as? Number)?.toDouble()?.times(100))),true,false) }
            }
            "finish.rate" -> { jobs[hash]?.set("rating", args["rating"] ?: "clear"); save() }
            "finish.leave" -> { if(jobs[hash]?.get("manual_status")==null) jobs[hash]?.set("ready",true); save() }
            "finish.validate" -> return mapOf("apply" to (jobs[hash]?.get("phase")=="writeback" && jobs[hash]?.get("token")==args["token"]))
            "finish.ack" -> {
                val j=jobs[hash]
                if(j?.get("phase")=="writeback" && j["token"]==args["token"]) {
                    if(j["manual_status"]!=null && !applyStatusNative(j,args["open_path"] as? String)) {
                        j["native_notified"]=true;save();return mapOf("ok" to true,"retained" to true)
                    }
                    jobs.remove(hash)
                }
                save()
            }
            "finish.drain" -> if(!reading()) { drain(args["manual"]==true,args["open_path"] as? String); pendingDownloads() }
            "download.prepare" -> return downloadOptions(args)
            "series.choices" -> {
                val books=(args["items"] as? List<*>) ?: throw ServerFailure("invalid")
                require(books.size in 1..10)
                val selected=(args["choices"] as? Map<*,*>).orEmpty()
                return mapOf("items" to books.map { raw ->
                    val b=raw as Map<*,*>;val key=b["key"] as? String ?: throw ServerFailure("invalid")
                    val options=downloadOptions(mapOf("key" to key,"root" to args["root"]),cachedOnly=true)["items"] as List<*>
                    val wanted=selected[key] as? Map<*,*>
                    val option=if(wanted==null) options.singleOrNull() as? Map<*,*> else options.map { it as Map<*,*> }.firstOrNull { number(it["file_reference"])==number(wanted["file_reference"]) && it["variant"]==wanted["variant"] }
                    if(option==null && options.isNotEmpty()) throw ServerFailure("changed")
                    if(option==null) mapOf("key" to key,"title" to b["title"],"failure" to "unsupported")
                    else option.entries.associate { it.key.toString() to it.value }+mapOf("key" to key,"title" to b["title"],"root" to args["root"])
                })
            }
            "finish.download" -> {
                val book=id(args) ?: throw ServerFailure("missing")
                if(args["later"]==true) { downloads[book.toString()]=mapOf("book_id" to book);save() }
                else {
                    val target=args["destination"] as? String
                    var selected=if(args["file_reference"]!=null) { val wanted=args["file_reference"];CopiesLogic.pick((detail(book,args["variant"] as? String)["files"] as? List<*>).orEmpty(),wanted)?.takeIf { number(it["id"])==number(wanted) } ?: throw ServerFailure("missing") } else null
                    if(args["variant"]!=null) {
                        val variant=args["variant"] as? String
                        require(variant in setOf("original","audioless_epub"))
                        selected=selected?.plus(mapOf("downloadVariant" to variant))
                    }
                    return mapOf("local_path" to download(book,target,selected,catalog=true,root=args["root"] as? String))
                }
            }
            "local.observe" -> {
                val book=number(args["reference"]) ?: throw ServerFailure("missing")
                require(path!=null && hash!=null && Regex("[a-fA-F0-9]{32}").matches(hash))
                if(bookFile(path).isFile) recordLocal(book,args["file_reference"],path,hash,ownedSync=true)
            }
            "finish.prepare" -> {
                val book=id(args)
                if(args["local_only"]!=true && !reading()) book?.let { detail(it) }
                return mapOf("key" to book?.let { BookOrbitLibrary.key(owner,"book",it) },"reference" to book,"document" to hash,"path" to path,"owner" to owner,"row_count" to 1)
            }
            "initialize" -> {
                ledger()
                // A restarted reader no longer has the user-opened Undo control.
                for(j in jobs.values) if(j["manual_status"]!=null && j["ready"]==false) {
                    j["ready"]=true;j["native_token"]=java.util.UUID.randomUUID().toString();j["native_pending"]=j["file"]!=null;j["native_notified"]=false
                }
                save()
            }
            else -> throw ServerFailure("unsupported")
        }
        worker.libraryReadModel().refreshReadingIntents(owner)
        return mapOf("ok" to true,"status_pending" to jobs.values.any { it["manual_status"]!=null && it["ready"]==true && it["parked"]!=true })
    }
    private fun checkCopies(open:String?) {
        val books=ledger()
        for(job in worker.changedCopies(books).found) if(copies.none { it["path"]==job["path"] }) copies.add(job)
        save()
        for(job in copies.toList()) {
            checkpoint();check(); if(reading()) break
            if(job["phase"]=="identity") { copyEvent(job);continue }
            if(job["phase"]=="transfer") {
                val path=job["path"] as? String ?: continue
                if(path==open) continue
                if(runCatching { partial(bookFile(path))==job["new"] }.getOrDefault(false)) {
                    val landed=job+mapOf("phase" to "identity");copies[copies.indexOf(job)]=landed;save();copyEvent(landed);continue
                }
            }
            val path=job["path"] as? String ?: continue
            if(path==open) continue
            try {
                val before=(job["old"] as? String) ?: partial(bookFile(path))
                val book=number(job["book_id"]) ?: continue
                val d=detail(book)
                val f=CopiesLogic.pick((d["files"] as? List<*>).orEmpty(),job["file_id"]) ?: continue
                if(CopiesLogic.decide(before,f)!="replace") { copies.remove(job);save();continue }
                // Save replacement identity before changing bytes. A crash after rename can
                // finish identity repair from this checkpoint without downloading again.
                val token=java.util.UUID.randomUUID().toString()
                val prepared=job+mapOf("token" to token,"old" to before,"new" to f["fileHash"],"file_id" to f["id"],"phase" to "transfer")
                copies[copies.indexOf(job)]=prepared;save()
                download(book,path,f)
                val landed=prepared+mapOf("phase" to "identity")
                copies[copies.indexOf(prepared)]=landed;save()
                copyEvent(landed)
            } catch(_:Exception) { /* durable retry; the old file remains until verified rename */ }
        }
    }
    private fun repair(job:Map<*,*>) {
        val old=job["old"] as? String ?: return;val new=job["new"] as? String ?: return
        HashSidecar.carry(File(worker.root.parentFile?.parentFile,"hashdocsettings"),old,new,checkpoint)
        worker.carryCopySettings(job["path"] as String,old,new)
    }
    private fun copyEvent(job:Map<*,*>) {
        repair(job)
        val book=number(job["book_id"]) ?: throw ServerFailure("missing")
        val path=job["path"] as String;val hash=job["new"] as String
        recordLocal(book,job["file_id"],path,hash)
        worker.event(mapOf("kind" to "copy.identity","owner" to owner,"path" to path,"before" to job["old"],"after" to hash,
            "reference" to book,"file_reference" to job["file_id"],"token" to job["token"]))
    }
    private fun downloadDirectory(requested:String?=null):File {
        val external=worker.root.parentFile?.parentFile?.parentFile ?: throw ServerFailure("forbidden")
        val path=requested ?: (globalSetting("download_dir") ?: globalSetting("home_dir") ?: globalSetting("lastdir")) as? String
        val directory=path?.let { File(LuaValue.utf8(it)) } ?: File(external,"books")
        require(Places.inside(directory,listOf(external))!=null)
        return directory
    }
    private fun destination(book:Long,f:Map<*,*>,d:Map<*,*>,requested:String?=null):File {
        val external=worker.root.parentFile?.parentFile?.parentFile ?: throw ServerFailure("forbidden")
        val directory=downloadDirectory(requested)
        val relative=(f["devicePath"] as? String)?.let(LuaValue::utf8)
        require(relative==null || !relative.startsWith("/") && !relative.startsWith("\\") && !Regex("^[A-Za-z]:").containsMatchIn(relative))
        val devicePath=relative?.split('/','\\')?.filter { it.isNotEmpty() }
        require(devicePath==null || devicePath.all { it!="." && it!=".." && it.length<=255 })
        val title=(d["title"] as? String)?.let(LuaValue::utf8) ?: "book-$book"
        val authors=(d["authors"] as? List<*>)?.firstOrNull()?.toString()?.let(LuaValue::utf8)
        val filename=(title+(if(authors!=null) " - $authors" else "")).replace(Regex("[/:*?\"<>|\\\\]+")," ")
            .replace(Regex("\\s+")," ").trim().ifBlank { "book-$book" }+"."+(f["format"] as? String ?: "epub").lowercase()
        var destination=File(directory,devicePath?.joinToString("/") ?: filename)
        require(Places.inside(destination,listOf(external))!=null)
        val expected=f["fileHash"] as? String
        if(destination.isFile && !partial(destination).equals(expected,true)) {
            destination=File(destination.parentFile,destination.nameWithoutExtension+"-$book-"+(expected ?: "unknown").take(8)+"."+destination.extension)
            require(Places.inside(destination,listOf(external))!=null)
            if(destination.isFile && !partial(destination).equals(expected,true)) throw ServerFailure("exists")
        }
        return destination
    }
    private fun downloadOptions(args:Map<*,*>,cachedOnly:Boolean=false):Map<String,Any?> {
        val book=id(args) ?: throw ServerFailure("missing")
        val d=(store.detail(book)?.first as? Map<*,*>) ?: if(cachedOnly) throw ServerFailure("changed") else detail(book)
        val files=(d["files"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }.filter {
            CopiesLogic.pick(listOf(it),it["id"])!=null && (it["fileHash"] as? String)?.matches(Regex("[a-fA-F0-9]{32}"))==true
        }
        require(files.size<=8)
        val root=args["root"] as? String
        val rows=files.mapIndexed { index,f ->
            val target=destination(book,f,d,root)
            val format=(f["format"] as? String) ?: "File"
            val duplicate=files.count { it["format"]==f["format"] }>1
            mapOf("file_reference" to f["id"],"variant" to (f["downloadVariant"] ?: delivery()["variant"]),
                "label" to (format+if(duplicate) " · file ${index+1}" else ""),"bytes" to f["size"],
                "destination" to LuaValue.str(target.path),"destination_label" to LuaValue.boundedText(downloadDirectory(root).path,160))
        }
        return mapOf("items" to rows,"root" to LuaValue.str(downloadDirectory(root).path),"row_count" to rows.size)
    }
    private fun download(book:Long,target:String?,selected:Map<*,*>?=null,deferred:Boolean=false,catalog:Boolean=false,root:String?=null):String {
        val local=BookOrbitLibrary.localPaths(store,owner)?.get(book)
        if(target==null && local!=null) return local
        val d=if(selected==null) detail(book) else null
        val f=selected ?: CopiesLogic.pick((d?.get("files") as? List<*>).orEmpty(),null) ?: throw ServerFailure("missing")
        val expected=f["fileHash"] as? String ?: throw ServerFailure("invalid")
        require(Regex("[a-fA-F0-9]{32}").matches(expected))
        val destination=if(target!=null) bookFile(target) else destination(book,f,d.orEmpty(),root)
        if((target==null || catalog) && destination.isFile) {
            if(!partial(destination).equals(expected,true)) throw ServerFailure("exists")
            recordDownload(book,f,destination,expected,deferred,d?.get("title"))
            return LuaValue.str(destination.path)
        }
        require(staging==null || staging.matches(Regex("[a-f0-9-]{36}")))
        val part=File(destination.path+".booksync-part"+(staging?.let { ".$it" } ?: ""));destination.parentFile?.mkdirs()
        require(!java.nio.file.Files.isSymbolicLink(part.toPath()))
        val params=mapOf("variant" to (f["downloadVariant"] as? String ?: delivery()["variant"].orEmpty()),"selection" to (f["selection"] as? String ?: ""))
        try {
            checkpoint();check()
            val ok=transport.download(creds.server,"/koreader/plugin/catalog/files/${f["id"]}/download?"+MirrorLogic.encQuery(params),
                mapOf("x-auth-user" to creds.user,"x-auth-key" to creds.key,"Accept" to "application/octet-stream"),part)
            if(!ok || !part.isFile) throw ServerFailure("retryable")
            if(!partial(part).equals(expected,true)) {
                part.delete();File(part.path+".http-resume").delete();throw ServerFailure("invalid")
            }
            check(); if(reading() && target!=null) throw ServerFailure("reading")
            check(part.renameTo(destination))
            if(target==null || catalog) recordDownload(book,f,destination,expected,deferred,d?.get("title"))
            return LuaValue.str(destination.path)
        } finally { if(!retainPartial() || !part.isFile) { part.delete();File(part.path+".http-resume").delete() } }
    }
    private fun bookFile(path:String):File {
        val file=File(LuaValue.utf8(path))
        require(Places.inside(file,listOf(worker.root.parentFile!!.parentFile!!.parentFile!!))!=null)
        return file
    }
    private fun recordLocal(book:Long,fileReference:Any?,path:String,hash:String,ownedSync:Boolean=true) {
        check()
        val ask=load(File(worker.root,"copies/ask.lua"))
        val rows=if(ask["owner"]==owner) (ask["books"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> } else emptyList()
        val kept=rows.filter { it["path"]!=path }+mapOf("md5" to hash,"path" to path,"book_id" to book,"file_id" to fileReference,"awaiting_native" to !ownedSync,"owned_sync" to ownedSync)
        val dest=File(worker.root,"copies/ask.lua");dest.parentFile?.mkdirs();val tmp=File(dest.path+".new")
        tmp.outputStream().use { it.write(LuaValue.encode(mapOf("owner" to owner,"books" to kept)));it.fd.sync() }
        check();check(tmp.renameTo(dest))
    }
    private fun recordDownload(book:Long,f:Map<*,*>,destination:File,hash:String,deferred:Boolean,title:Any?) {
        val path=LuaValue.str(destination.path)
        recordLocal(book,f["id"],path,hash)
        worker.libraryReadModel().refreshLocalFiles(owner)
        worker.libraryReadModel().refreshLocalFiles(DeviceLibrary.OWNER)
        worker.event(mapOf("kind" to "library_source","owner" to owner))
        worker.event(mapOf("kind" to "download.saved","owner" to owner,"path" to path,"document" to hash,"reference" to book,"file_reference" to f["id"],"deferred" to deferred,"title" to title))
    }
    private fun drain(manual:Boolean,open:String?) {
        for((hash,job) in jobs.entries.sortedBy { number(it.value["created_at"]) ?: 0L }) {
            check(); if(reading()) return
            if(job["manual_status"]!=null && (job["captured"]!=true || job["position_done"]!=true)) continue
            if(job["phase"]=="writeback") {
                if(job["manual_status"]!=null) applyStatusNative(job,open)
                if(job["native_pending"]!=true || job["native_notified"]!=true) finishEvent(hash,job)
                continue
            }
            if(job["ready"]!=true || !manual && (job["parked"]==true || (number(job["next_try_at"]) ?: 0L)>now())) continue
            try {
                val id=number(job["book_id"])
                if(id==null) { jobs.remove(hash);save();continue }
                val remote=detail(id)
                val target=job["manual_status"] as? String ?: "read"
                val write=job["manual_status"]!=null || FinishLogic.sendStatus(job["status_seen"],remote["readStatus"])
                if(write) request("/koreader/plugin/catalog/books/$id/read-status","PUT",mapOf("status" to target))
                if(job["rating"]!=null && (job["manual_status"]==null || job["manual_status"]=="read")) request("/koreader/plugin/catalog/books/$id/rating","PUT",mapOf("rating" to job["rating"].takeIf { it!="clear" }))
                job["phase"]="writeback";job["status_written"]=write
                if(job["manual_status"]!=null) {
                    val undo=statusUndo[id.toString()] as? Map<*,*>
                    if(undo?.get("token")==job["token"]) statusUndo[id.toString()]=undo!!+mapOf("blocked_generations" to listOfNotNull(store.meta("bulk_active"),store.meta("bulk_stage_g")).distinct())
                }
                save();finishEvent(hash,job)
            } catch(e:HttpFailure) {
                when(e.code) {
                    401 -> { if(job["manual_status"]!=null) { job["parked"]=true;save() };return }
                    400,403,404 -> { if(job["manual_status"]!=null) job["parked"]=true else jobs.remove(hash);save() }
                    else -> retry(job)
                }
            } catch(_:Exception) { retry(job) }
        }
    }
    private fun retry(job:MutableMap<Any?,Any?>) {
        val attempts=(number(job["attempts"]) ?: 0L)+1;job["attempts"]=attempts
        job["next_try_at"]=now()+minOf(3600,60L shl (attempts-1).coerceAtMost(6).toInt());job["parked"]=attempts>=5;save()
    }
    private fun finishEvent(hash:String,j:Map<*,*>) = worker.event(mapOf("kind" to "finish.applied","owner" to owner,"document" to hash,
        "token" to j["token"],"path" to j["file"],"native_summary" to j["native_summary"],"native_token" to j["native_token"],"complete" to j["status_written"],"date" to j["finished_on"],"rated" to (j["rating"]!=null),"rating" to j["rating"].takeIf { it!="clear" }))
    private fun pendingDownloads() {
        for((key,value) in downloads.toMap()) {
            if(reading()) return
            val id=number((value as? Map<*,*>)?.get("book_id")) ?: continue
            try { download(id,null,deferred=true);downloads.remove(key);save() } catch(_:Exception) { }
        }
    }
    companion object {
        internal fun statusOverrides(store:CacheStore,owner:String):Map<Long,CatalogStatusOverride> {
            val state=load(File(store.root,"workflows/${BookOrbitLibrary.namespace(owner)}.lua"))
            val generation=store.meta("bulk_active")
            val out=mutableMapOf<Long,CatalogStatusOverride>()
            for((id,raw) in (state["status_undo"] as? Map<*,*>).orEmpty()) {
                val row=raw as? Map<*,*> ?: continue
                val blocked=(row["blocked_generations"] as? List<*>).orEmpty()
                val target=row["after_status"] as? String ?: continue
                if(row.containsKey("blocked_generations") && (generation==null || generation in blocked)) id.toString().toLongOrNull()?.let { out[it]=CatalogStatusOverride(target,false) }
            }
            for(raw in (state["finishes"] as? Map<*,*>).orEmpty().values) {
                val row=raw as? Map<*,*> ?: continue
                val id=(row["book_id"] as? Number)?.toLong() ?: continue
                (row["manual_status"] as? String)?.let { out[id]=CatalogStatusOverride(it,row["phase"]!="writeback") }
            }
            return out
        }
        internal fun load(file:File):Map<*,*> {
            if(!file.isFile) return emptyMap<Any,Any>()
            require(file.length()<=16777216) { "workflow source exceeds import limit" }
            val parsed=LuaValue.parse(file.readBytes())
            require(parsed is Map<*,*> || parsed is List<*> && parsed.isEmpty()) { "invalid workflow source" }
            return (parsed as? Map<*,*>).orEmpty()
        }
        internal fun partial(file:File):String {
            val digest=MessageDigest.getInstance("MD5")
            java.io.RandomAccessFile(file,"r").use { input ->
                val bytes=ByteArray(1024)
                for(offset in listOf(0L)+(0..10).map { 1024L shl (2*it) }) {
                    input.seek(offset);val n=input.read(bytes);if(n<0) break;digest.update(bytes,0,n)
                }
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }
    }
}
```

### ServerCommands.kt

[ServerCommands.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import android.content.Context
import android.os.SystemClock
import java.io.File

/** Trusted-provider commands: inputs/results are neutral and bounded; typed secrets are transient inputs, never results or retained jobs. */
object ServerCommands {
    const val START = "${Contract.PACKAGE}.call.SERVER_COMMAND"
    const val RESULT = "${Contract.PACKAGE}.call.SERVER_RESULT"
    private class Pending(val at: Long, var body: Map<String,Any?>? = null)
    private val jobs = linkedMapOf<String,Pending>()
    @Synchronized fun start(ctx: Context, op: String, args: Map<*, *>): String {
        require(op in setOf("reader.companion","reminders.draft","reminders.list","reminders.retry","reminders.runtime","reminders.add","reminders.edit","reminders.setEnabled","reminders.delete","reminders.claimDue","reminders.respond","reminders.sleep","reading.local.read","reading.local.goal","reading.local.event","reading.local.prepare","device.sleep","storage.free","storage.folder","storage.refresh","storage.remove.preview","storage.remove","sync.verify.next","sync.verify.result","sync.activate","sync.capture","sync.pull","sync.decide","sync.answer","sync.override","sync.drain","sync.read","sync.write","catalog.window","catalog.control","catalog.action","settings.recommendations","covers.acquire","downloads.start","account.signIn","account.signOut","login.save","login.remove","login.replace"))
        val now = SystemClock.elapsedRealtime()
        jobs.entries.removeAll { now - it.value.at > 120000 }
        require(jobs.size < 32)
        val id = java.util.UUID.randomUUID().toString()
        jobs[id] = Pending(now)
        fun finish(result: Map<String,Any?>?, error: String?) = synchronized(this) {
            val body = if (error != null) mapOf("error" to error) else result ?: mapOf("ok" to true)
            jobs[id]?.body = if (LuaValue.encode(body).size <= 16384) body else mapOf("error" to "budget")
        }
        fun accountDone(error: String?) = finish(mapOf("state" to LibraryAccount.state()),error)
        fun text(key: String) = LuaValue.utf8(args[key] as? String ?: throw IllegalArgumentException("missing"))
        try { when (op) {
            "reminders.draft","reminders.list","reminders.retry","reminders.runtime","reminders.add","reminders.edit","reminders.setEnabled","reminders.delete","reminders.claimDue","reminders.respond","reminders.sleep" -> LibraryReminders.command(ctx,op,args,::finish)
            "reading.local.read","reading.local.goal","reading.local.event","reading.local.prepare" -> LibraryLocalReading.command(op,args,::finish)
            "sync.verify.next","sync.verify.result","sync.activate","sync.capture","sync.pull","sync.decide","sync.answer","sync.override","sync.drain" -> LibraryAccount.sync(ctx,op,args,::finish)
            "storage.free", "storage.folder", "storage.refresh", "storage.remove.preview", "storage.remove" -> Worker.localCommand(ctx,op,args,::finish)
            "reader.companion" -> ReaderCompanion.command(ctx,args,::finish)
            "device.sleep" -> DeviceSettings.sleep(ctx,(args["ms"] as? Number)?.toInt() ?: 600000) { finish(mapOf("device" to DeviceSettings.snapshot()),it) }

            "account.signIn" -> LibraryAccount.signIn(ctx,text("server"),text("username"),text("password").toCharArray(),::accountDone)
            "account.signOut" -> LibraryAccount.signOut(ctx,::accountDone)
            "login.save" -> LibraryAccount.setLogin(ctx,text("kind"),text("server"),text("username"),text("password").toCharArray(),false,::accountDone)
            "login.remove" -> LibraryAccount.removeLogin(ctx,text("kind"),::accountDone)
            "login.replace" -> LibraryAccount.useAccountLogin(ctx,text("kind"),::accountDone)
            "sync.read", "sync.write" -> {
                val document = args["document"] as? String ?: throw IllegalArgumentException("document")
                val update = if (op == "sync.write") mapOf("percentage" to args["percentage"], "position" to args["position"]) else null
                LibraryAccount.position(ctx,document,update,::finish)
            }
            "catalog.window" -> LibraryAccount.catalog(ctx,(args["page"] as? Number)?.toInt() ?: 1,(args["limit"] as? Number)?.toInt()?.coerceIn(1,24) ?: 24,::finish)
            "settings.recommendations" -> LibraryAccount.recommendedSettings(ctx,args,::finish)
            "catalog.action" -> LibraryAccount.catalogAction(ctx,args["owner"] as? String ?: throw IllegalArgumentException("owner"),text("action"),args,::finish)
            "catalog.control" -> LibraryAccount.catalogControl(ctx,args["owner"] as? String ?: throw IllegalArgumentException("owner"),text("action"),args["manual"]==true,::finish)
            "covers.acquire" -> if (args["reference"] != null)
                LibraryAccount.acquireCoverReference(ctx,text("reference"),args["refresh"]==true,args["owner"] as? String ?: throw IllegalArgumentException("owner"),::finish)
                else if (text("key").startsWith("device:book:")) Worker.localCommand(ctx,op,args,::finish)
                else LibraryAccount.acquireCover(ctx,text("key"),::finish)
            "downloads.start" -> {
                val key = args["key"] as? String ?: throw IllegalArgumentException("key")
                val destination = File(LuaValue.utf8(args["destination"] as? String ?: throw IllegalArgumentException("destination")))
                LibraryAccount.download(ctx,key,destination) { finish(mapOf("local_path" to LuaValue.str(destination.path)),it) }
            }
        } } catch (e: Exception) { jobs.remove(id); throw e }
        return id
    }
    @Synchronized fun result(id: String): Map<String,Any?> {
        val job = jobs[id] ?: return mapOf("error" to "missing")
        val body = job.body ?: return mapOf("pending" to true)
        jobs.remove(id)
        return body
    }
}
```

### CommandProvider.kt

[CommandProvider.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CommandProvider.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import android.content.ContentProvider
import android.content.ContentValues
import android.content.Intent
import android.database.Cursor
import android.net.Uri
import android.os.Binder
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.os.SystemClock

/**
 * KOReader's way in (android/docs/INTERFACE.md, docs/design/security.md): the plugin calls
 * `ContentResolver.call(content://net.fledgewing.orbitcompanion.commands, <action>, null, extras)`
 * through KOReader's JNI bridge. Each call is checked first: the calling UID must be the pinned
 * KOReader ([KoreaderTrust]). A command is then run on the main thread as the old broadcast was
 * ([Commands.dispatch]) and the call returns at once; the status call answers with the status JSON.
 * A provider, not a receiver, because the binder tells it who called; a stopped companion is
 * still started for it.
 */
class CommandProvider : ContentProvider() {
    companion object {
        const val AUTHORITY = "${Contract.PACKAGE}.commands"

        /** The status call's method (what `GET /status` was). */
        const val STATUS = "${Contract.PACKAGE}.call.STATUS"

        /** The plugin asks whether the companion sent the command on KOReader's start (extra `command`). */
        const val TAKE_COMMAND = "${Contract.PACKAGE}.call.TAKE_COMMAND"

        /** The plugin's key and the companion's proof for one `GET /clicks` (ClickChannel). */
        const val CLICKS = "${Contract.PACKAGE}.call.CLICKS"
        const val LIBRARY_BOOTSTRAP = "${Contract.PACKAGE}.call.LIBRARY_BOOTSTRAP"
        const val DEVICE_SETTINGS = "${Contract.PACKAGE}.call.DEVICE_SETTINGS"

        /** USB only: the shell (adb, tools/sideload-android.sh) asks for KOReader's restart. */
        const val RESTART_KOREADER = "${Contract.PACKAGE}.call.RESTART_KOREADER"

        /** Every command KOReader may send; anything else is refused. */
        val COMMANDS = setOf(
            Contract.NET_UP, Contract.NET_DONE, Contract.WIFI_OFF, Contract.SLEEP_NOW, Contract.SETTINGS, Contract.STATS,
            Contract.RELAUNCH, Contract.SETUP_LATER, Contract.REPORT, SleepScreen.ACTION_POOL,
            Worker.ACTION_STORAGE, Worker.ACTION_SLEEP_REFRESH,
            Worker.ACTION_SQLITE_STRESS, Worker.ACTION_PATCH, Updater.ACTION_UPDATE,
        )

        fun answer(ok: Boolean, why: String? = null) = Bundle().apply {
            putString("ok", if (ok) "1" else "0")
            why?.let { putString("why", it) }
        }
    }

    private val main by lazy { Handler(Looper.getMainLooper()) }

    override fun onCreate(): Boolean {
        context?.let(DeviceSettings::initialize)
        context?.let(LibraryReminders::initialize)
        return true
    }

    override fun call(method: String, arg: String?, extras: Bundle?): Bundle? {
        val ctx = context ?: return null
        val uid = Binder.getCallingUid()
        val token = Binder.clearCallingIdentity()
        try {
            // The shell already controls the device over USB; it gets this one method and no other.
            if (method == RESTART_KOREADER) {
                if (uid != Process.SHELL_UID) return answer(false, "caller")
                main.post { Koreader.restart(ctx, "adb: restart KOReader") }
                return answer(true)
            }
            if (!KoreaderTrust.check(ctx, uid)) return answer(false, "caller")
            if (method == "${Contract.PACKAGE}.call.SYNC_PREVIEW") {
                val encoded=extras?.getString("args")?.takeIf { it.length<=8192 } ?: return answer(false,"budget")
                val args=LuaValue.parseTransport(encoded) as? Map<*, *> ?: return answer(false,"invalid")
                val start=System.nanoTime()
                val body=LuaValue.encode(LibraryAccount.positionPreview(args))
                OLog.i("sync.preview ms=${(System.nanoTime()-start)/1_000_000}")
                if(body.size>16384) return answer(false,"budget")
                return answer(true).apply { putString("body",String(body,Charsets.UTF_8)) }
            }
            if (method == LIBRARY_BOOTSTRAP) {
                if(extras?.getString("patch_version")!=BuildConfig.VERSION_NAME) return answer(false,"version")
                val start=System.nanoTime()
                val body=LuaValue.transportText(ServerAdapters.connector.retirementPlan())
                OLog.i("library.bootstrap ms=${(System.nanoTime()-start)/1_000_000}")
                if(body.toByteArray().size>16384) return answer(false,"budget")
                return answer(true).apply { putString("body",body) }
            }
            if (method == ReaderCompanion.SNAPSHOT) {
                if (extras?.getString("patch_version") != BuildConfig.VERSION_NAME) return answer(false, "version")
                return answer(true).apply { putString("body", LuaValue.transportText(ReaderCompanion.snapshot(ctx))) }
            }
            if (method == DEVICE_SETTINGS) {
                DeviceSettings.refreshAsync()
                return answer(true).apply { putString("body",LuaValue.transportText(DeviceSettings.snapshot())) }
            }
            if (method == ServerCommands.START) {
                val encoded = extras?.getString("args")?.takeIf { it.length <= 8192 } ?: return answer(false,"budget")
                val op = extras.getString("op") ?: return answer(false,"missing")
                return try {
                    val parsed=LuaValue.parseTransport(encoded)
                    val args=when(parsed) { is Map<*, *> -> parsed; emptyList<Any>() -> emptyMap<Any,Any>(); else -> return answer(false,"invalid") }
                    answer(true).apply { putString("id",ServerCommands.start(ctx,op,args)) }
                } catch (_: Exception) { answer(false,"invalid") }
            }
            if (method == ServerCommands.RESULT) {
                val id = extras?.getString("id")?.takeIf { it.length <= 64 } ?: return answer(false,"invalid")
                return answer(true).apply { putString("body",LuaValue.transportText(ServerCommands.result(id))) }
            }
            if (method == LibraryAccount.STATE) {
                if(extras?.getString("reload")=="1") LibraryAccount.refreshIdentity(ctx) else LibraryAccount.initialize(ctx)
                return answer(true).apply {
                    putString("pending", if (LibraryAccount.ready()) "0" else "1")
                    putString("owner", LibraryAccount.owner()?.let(LuaValue::utf8))
                    putString("body",LuaValue.transportText(LibraryAccount.state()))
                }
            }
            if (method == LibraryAccount.OPEN) {
                val server = extras?.getString("server").orEmpty()
                main.post { ctx.startActivity(Intent(ctx, AccountActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra("server", server)) }
                return answer(true)
            }
            if (method == TAKE_COMMAND) {
                val c = extras?.getString("command")
                val ok = SentCommands.shared.take(c, SystemClock.elapsedRealtime())
                if (!ok) OLog.w("command ${c ?: "-"} on KOReader's start was not sent by the companion")
                return answer(ok)
            }
            if (method == CLICKS) {
                val (key, proof) = ClickChannel.newKey()
                return answer(true).apply { putString("key", key); putString("proof", proof) }
            }
            if (method == STATUS) {
                val svc = OrbitService.current ?: return answer(false, "no service")
                return answer(true).apply { putString("status", svc.answerStatus(extras?.getString("patch_version"), extras?.getString("book"))) }
            }
            if (method !in COMMANDS) {
                OLog.w("command ${Contract.shortName(method)} refused: not a command")
                return answer(false, "unknown")
            }
            val intent = Intent(method).setPackage(ctx.packageName)
            extras?.let { intent.putExtras(it) }
            main.post { Commands.dispatch(ctx, intent) }
            return answer(true)
        } finally {
            Binder.restoreCallingIdentity(token)
        }
    }

    override fun query(uri: Uri, projection: Array<out String>?, selection: String?, selectionArgs: Array<out String>?, sortOrder: String?): Cursor? = null
    override fun getType(uri: Uri): String? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?): Int = 0
}
```

### LibraryAccount.kt

[LibraryAccount.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryAccount.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.io.File
import java.util.concurrent.Executors

/** BookSync's neutral server interface. One private worker owns all three logins and transport. */
object LibraryAccount {
    const val OPEN = "${Contract.PACKAGE}.call.ACCOUNT_OPEN"
    const val STATE = "${Contract.PACKAGE}.call.SERVER_STATE"
    private val queue = Executors.newSingleThreadExecutor { r -> Thread(r, "booksync-server").apply { isDaemon = true } }
    // Cached publication context is readable on the writer without constructing UI dispatch.
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private var adapter: ServerAdapter? = null
    @Volatile private var syncOwner: SyncOwner? = null
    private var syncRetryScheduled=false
    private fun syncOwner(ctx: Context): SyncOwner = syncOwner ?: SyncOwner(
        LifecycleQueue(AndroidSql(File(ctx.filesDir,"sync-journal.db"))),
        File(android.os.Environment.getExternalStorageDirectory(),"koreader/settings")).also { syncOwner=it }
    private fun retrySync(ctx: Context) {
        val owner=syncOwner ?: return
        val a=adapter ?: return
        if(syncRetryScheduled || !owner.needsRetry(a)) return
        syncRetryScheduled=true
        main.postDelayed({ queue.execute {
            syncRetryScheduled=false
            runCatching { if(owner.needsRetry(a)) owner.drain(a) }
            retrySync(ctx)
        } },60000)
    }
    fun positionPreview(args: Map<*, *>): Map<String,Any?> {
        val a=adapter ?: return mapOf("pending" to true)
        return syncOwner?.preview(a.id,published.positionOwner,args) ?: mapOf("pending" to true)
    }
    private class Published(val state: Map<String, Any?> = emptyMap(), val owner: String? = null, val stats: Map<*, *>? = null, val fallback: RemoteReadingStats? = null, val positionOwner: String? = null)
    @Volatile private var published = Published()
    @Volatile private var loaded = false
    private var nextRefreshAt = 0L
    private fun adapter(ctx: Context): ServerAdapter = adapter ?: run {
        ServerAdapters.session(ctx).also { adapter = it }
    }
    fun state(): Map<String, Any?> = published.state
    fun owner(): String? = published.owner
    fun stats(owner: String): Map<*, *>? = published.let { if (owner == it.owner) it.stats else null }
    fun fallbackReadingStats(owner: String): RemoteReadingStats? = published.let { if (owner == it.owner) it.fallback else null }
    fun ready() = loaded
    fun initialize(ctx: Context, done: () -> Unit = {}) {
        if (loaded) { main.post(done); return }
        val app = ctx.applicationContext
        queue.execute {
            try { if (!loaded) { publish(adapter(app)); syncOwner(app).restorePreviews(adapter(app)); loaded = true } }
            catch (_: Exception) { published = Published() }
            finally { main.post(done) }
        }
    }
    fun refreshIdentity(ctx: Context) {
        val app=ctx.applicationContext
        loaded=false
        queue.execute {
            try { publish(adapter(app)); loaded=true }
            catch(_: Exception) { published=Published(); loaded=true }
        }
    }
    private fun publish(a: ServerAdapter) {
        val state = a.state(); val owner = a.owner()
        require(LuaValue.encode(state).size <= 16384)
        published = Published(state, owner, owner?.let(a::stats),a.fallbackReadingStats(),a.positionOwner())
    }
    private fun command(ctx: Context, work: (ServerAdapter) -> Unit, done: (String?) -> Unit, cleanup: () -> Unit = {}, invalidate: Boolean = true) {
        val app = ctx.applicationContext
        queue.execute {
            val start = System.nanoTime()
            var error: String? = null
            try { work(adapter(app)) } catch (e: ServerFailure) { error = e.kind }
            catch (_: Exception) { error = "unavailable" }
            finally { cleanup(); runCatching { retrySync(app) } }
            runCatching { adapter?.let(::publish) }.onFailure { published = Published(); error = "unavailable" }
            if (invalidate) Worker.accountChanged(app)
            OLog.i("server.command ms=${(System.nanoTime()-start)/1_000_000}")
            main.post { done(error) }
        }
    }
    fun signIn(ctx: Context, server: String, username: String, password: CharArray, done: (String?) -> Unit) =
        command(ctx, { it.signIn(server,username,password) }, done, { password.fill('\u0000') })
    fun signOut(ctx: Context, done: (String?) -> Unit) = command(ctx, { it.signOut() }, done)
    fun setLogin(ctx: Context, kind: String, server: String, username: String, secret: CharArray, derivedKey: Boolean, done: (String?) -> Unit) =
        command(ctx, { it.setLogin(kind,server,username,secret,derivedKey) }, done, { secret.fill('\u0000') })
    fun removeLogin(ctx: Context, kind: String, done: (String?) -> Unit) = command(ctx, { it.removeLogin(kind) }, done)
    fun useAccountLogin(ctx: Context, kind: String, done: (String?) -> Unit) = command(ctx, { it.useAccountLogin(kind) }, done)
    fun position(ctx: Context, document: String, update: Map<String,Any?>? = null, done: (Map<String,Any?>?,String?) -> Unit) {
        var result: Map<String,Any?>? = null
        // Writes go through the same owner/policy journal as lifecycle captures.
        command(ctx, { result = if(update==null) it.position(document,null) else syncOwner(ctx.applicationContext).write(it,document,update) }, { done(result,it) }, invalidate = false)
    }
    fun sync(ctx: Context, op: String, args: Map<*, *>, done: (Map<String,Any?>?,String?)->Unit) {
        var result: Map<String,Any?>?=null
        command(ctx,{ result=syncOwner(ctx.applicationContext).command(it,op,args) },{ done(result,it) },invalidate=false)
    }
    fun catalog(ctx: Context, page: Int = 1, limit: Int = 24, done: (Map<String,Any?>?,String?) -> Unit) {
        var result: Map<String,Any?>? = null
        command(ctx, { result = it.catalog(page,limit) }, { done(result,it) }, invalidate = false)
    }
    fun recommendedSettings(ctx:Context,args:Map<*,*>,done:(Map<String,Any?>?,String?)->Unit) {
        val app=ctx.applicationContext
        queue.execute {
            val start=System.nanoTime()
            val result=runCatching {
                val definitions=adapter(app).recommendedSettings()
                if(args["definitions"]==true) mapOf("items" to RecommendationPlan.preparedDefinitions(definitions)) else {
                    val result=RecommendationPlan.evaluate(definitions,args)
                    val destination=java.io.File(android.os.Environment.getExternalStorageDirectory(),"koreader/settings/orbit-recommended.json")
                    destination.parentFile?.mkdirs()
                    val tmp=java.io.File(destination.path+".new")
                    val rows=(result["items"] as? List<*>).orEmpty().map { raw ->
                        val row=raw as Map<*,*>;row.filterKeys { it in setOf("id","label","state","yours","orbit","was","reason") }
                    }
                    tmp.writeText(org.json.JSONObject(mapOf("v" to 1,"at" to System.currentTimeMillis(),"items" to rows)).toString())
                    check(tmp.renameTo(destination));result
                }
            }
            OLog.i("library.recommendations ms=${(System.nanoTime()-start)/1_000_000}")
            main.post { result.fold({done(it,null)},{done(null,"unavailable")}) }
        }
    }
    @Volatile private var statusRetryOwner:String?=null
    @Synchronized private fun retryStatus(ctx:Context,owner:String,delay:Long) {
        if(statusRetryOwner!=null || published.owner!=owner) return
        statusRetryOwner=owner
        main.postDelayed({
            synchronized(this) { statusRetryOwner=null }
            if(published.owner==owner) catalogAction(ctx,owner,"finish.drain",mapOf("manual" to false)) { _,_-> }
        },delay)
    }
    fun catalogAction(ctx: Context, owner: String, action: String, args: Map<*,*>, done: (Map<String,Any?>?,String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            val a=adapter(app)
            fun fail(error:String) {
                if(action=="finish.drain" && error !in setOf("canceled","unauthorized","unsupported") && a.positionOwner()==owner) retryStatus(app,owner,60000)
                main.post { done(null,error) }
            }
            fun deliver() = a.catalogAction(owner,action,if(action=="finish.drain") args+mapOf("open_path" to syncOwner?.currentPath()) else args) { value,error ->
                if(action=="finish.ack" && error==null && value?.get("retained")!=true && a.positionOwner()==owner) queue.execute {
                    (args["token"] as? String)?.let { syncOwner(app).acknowledgeCapture(a,it) }
                }
                if(action=="finish.drain" && value?.get("status_pending")==true) retryStatus(app,owner,60000)
                main.post { done(value,error) }
            }
            fun publishPositions(tokens:List<String>,index:Int=0) {
                if(index>=tokens.size) { deliver();return }
                val token=tokens[index]
                a.statusPositioned(owner,token) { value,error -> queue.execute {
                    try {
                        if(error!=null) throw ServerFailure(error)
                        if(value?.get("missing")==true) syncOwner(app).acknowledgeCapture(a,token) else syncOwner(app).notifyCapture(a,token)
                        publishPositions(tokens,index+1)
                    } catch(e:ServerFailure) { fail(e.kind) }
                    catch(_:Exception) { fail("unavailable") }
                } }
            }
            fun drainAndDeliver(hasStatus:Boolean) {
                if(hasStatus && !Reading.now(app)) {
                    val drained=syncOwner(app).drain(a)
                    (drained["error"] as? String)?.let { throw ServerFailure(it) }
                }
                if(hasStatus) publishPositions(syncOwner(app).completedCaptures(a)) else deliver()
            }
            fun captureNext(remaining:Int,hadStatus:Boolean) {
                if(remaining==0) { drainAndDeliver(hadStatus);return }
                a.statusCapture(owner,syncOwner?.currentPath()) { capture,error -> queue.execute {
                    try {
                        if(error!=null) throw ServerFailure(error)
                        val hasStatus=hadStatus || capture?.get("has_status")==true
                        if(hasStatus && (a.owner()!=owner || a.positionOwner()!=owner)) throw ServerFailure("canceled")
                        val row=capture?.get("capture") as? Map<*,*>
                        if(row==null) drainAndDeliver(hasStatus) else {
                            val token=capture["token"] as? String ?: throw ServerFailure("invalid")
                            syncOwner(app).captureOnce(a,row,token)
                            a.statusCaptured(owner,token) { _,ackError -> queue.execute {
                                try {
                                    if(ackError!=null) throw ServerFailure(ackError)
                                    captureNext(remaining-1,true)
                                } catch(e:ServerFailure) { fail(e.kind) }
                                catch(_:Exception) { fail("unavailable") }
                            } }
                        }
                    } catch(e:ServerFailure) { fail(e.kind) }
                    catch(_:Exception) { fail("unavailable") }
                } }
            }
            try {
                // Account-scoped tokens link bounded catalog intents to the sole lifecycle writer.
                if(action=="finish.drain") captureNext(24,false) else deliver()
            } catch(e:ServerFailure) { fail(e.kind) }
            catch(_:Exception) { fail("unavailable") }
        }
    }
    fun catalogControl(ctx: Context, owner: String, action: String, manual: Boolean, done: (Map<String,Any?>?,String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            try { adapter(app).catalogControl(owner,action,manual) { value,error -> main.post { done(value,error) } } }
            catch(e: ServerFailure) { main.post { done(null,e.kind) } }
            catch(_: Exception) { main.post { done(null,"unavailable") } }
        }
    }
    fun acquireCover(ctx: Context, key: String, done: (Map<String, Any?>?, String?) -> Unit) {
        val app = ctx.applicationContext
        queue.execute {
            val start = System.nanoTime()
            fun complete(result: Map<String, Any?>?, error: String?) {
                OLog.i("library.cover.acquire ms=${(System.nanoTime()-start)/1_000_000}")
                main.post { done(result,error) }
            }
            try { adapter(app).acquireCover(key,::complete) }
            catch (e: ServerFailure) { complete(null,e.kind) }
            catch (_: Exception) { complete(null,"unavailable") }
        }
    }
    fun acquireCoverReference(ctx: Context, reference: String, refresh: Boolean, owner: String, done: (Map<String, Any?>?, String?) -> Unit) {
        val app=ctx.applicationContext
        queue.execute {
            try { adapter(app).acquireCoverReference(reference,refresh,owner) { result,error -> main.post { done(result,error) } } }
            catch (e: ServerFailure) { main.post { done(null,e.kind) } }
            catch (_: Exception) { main.post { done(null,"unavailable") } }
        }
    }
    fun download(ctx: Context, key: String, destination: File, done: (String?) -> Unit) = command(ctx, {
        require(Places.inside(destination.path,Places.roots()+DeviceStorage.downloadRoot(Worker.root())) != null)
        if (!it.download(key,destination)) throw ServerFailure("unavailable")
    }, done)
    @Synchronized fun refresh(ctx: Context) {
        val now = System.currentTimeMillis()
        if (now < nextRefreshAt) return
        nextRefreshAt = now + 300000
        command(ctx, { it.refreshStats() }, {})
    }
}
```

### LibraryReadModel.kt

[LibraryReadModel.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReadModel.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

/** Worker-owned projections in the existing cache DB. Plugin reads one small blob per operation.
 * Additive table: no schema reset, no second catalog, sync writer, credentials or network client. */
class LibraryReadModel(
    private val store: ProjectionStore,
    private val clock: () -> Long = { System.currentTimeMillis() / 1000 },
    private val log: (String) -> Unit = { OLog.i(it) },
    private val readingStats: (() -> Map<String, Any?>)? = null,
    private val battery: () -> Map<String, Any?> = { BatteryEstimate.snapshot(emptyMap(), emptyList(), null, emptyList(), clock()*1000, java.time.ZoneOffset.UTC) },
    private val fallbackReadingStats: ((String) -> RemoteReadingStats?)? = null,
    private val accountState: () -> Map<String, Any?> = LibraryAccount::state,
    private val accountStats: (String) -> Map<*, *>? = LibraryAccount::stats,
    private val vocabulary: () -> java.io.File = { java.io.File(SleepScreen.dir().parentFile, "vocabulary_builder.sqlite3") },
    private val adapter: ServerAdapter? = null,
    private val personalDevice: (() -> PersonalReadingSource)? = null,
    private val sleepChoices: () -> SleepChoices? = { SleepChoices.read(SleepScreen.dir()) },
    // Device publication schedules draining on the existing runtime writer queue.
    private val drainEvents: () -> Unit = { EventMailbox(store.root).publish(null) },
    private val changedEvent: (Map<String, Any?>) -> Unit = { event ->
        val file = java.io.File(store.root, "events/library-${java.util.UUID.randomUUID()}.lua")
        file.parentFile?.mkdirs()
        val temp = java.io.File(file.parentFile, file.name + ".part")
        try { temp.writeBytes(LuaValue.encode(event)); check(temp.renameTo(file)) }
        finally { temp.delete() }
        drainEvents()
    },
) {
    companion object {
        const val MAX_BYTES = 16384
        const val MAX_ROWS = 24
        const val MAX_BATCH = 16
        fun initialize(db: Sql) = db.exec("CREATE TABLE IF NOT EXISTS library_views (owner TEXT, request TEXT, body BLOB, at INTEGER, PRIMARY KEY(owner,request)) WITHOUT ROWID")
    }
    /** Each request is its exact Lua literal: no hash collision or backend URL in the UI key. */
    fun publish(owner: String, requests: List<*>): Boolean = publishBatch(owner, requests).also {
        if (it) notifyChanged(owner)
    }

    private fun notifyChanged(owner: String) {
        if (owner != DeviceLibrary.OWNER && store.meta("owner") != owner) return
        changedEvent(mapOf("kind" to "library", "owner" to owner))
    }

    private fun publishBatch(owner: String, requests: List<*>): Boolean {
        var changed = false
        require(requests.size <= MAX_BATCH)
        // Never take ownership from a read command, nor expose a prior account's data.
        if (owner != DeviceLibrary.OWNER && store.meta("owner") != owner) return false
        val local = owner == DeviceLibrary.OWNER
        val projection = if (local) DeviceLibrary(roots(),store.root,clock) else adapter ?: ServerAdapters.forStore(store, clock = clock,
            fallbackReadingStats = fallbackReadingStats, accountState = accountState, accountStats = accountStats)
        val personal by lazy {
            val roots = roots()
            PersonalReading(listOf(personalDevice?.invoke() ?: DevicePersonalReading(roots, java.io.File(store.root.parentFile,"statistics.sqlite3"))) +
                if (local) emptyList() else listOf(CatalogPersonalReading { projection.personalCatalog(owner) }) + projection.personalReadingSources(owner))
        }
        val account by lazy { if (local) null else accountStats(owner) }
        val localStats by lazy { readingStats?.invoke() ?: ReadingStats.read(
            java.io.File(store.root.parentFile, "statistics.sqlite3"), clock(),
            if (local) java.time.ZoneId.systemDefault() else AccountStats.zone(account)) }
        val unopened by lazy { UnopenedLibrary(roots(),store.root.parentFile?.parentFile ?: store.root,clock()) }
        val localCompletion by lazy { LibraryLocalReading.snapshot(store.root.parentFile!!) }
        val storage by lazy { DeviceStorage(store, projection) }
        val power by lazy { battery() }
        val batteryDetails by lazy {
            val zone=java.time.ZoneId.systemDefault()
            BatteryEstimate.withDailyPages(power,ReadingStats.dailyPages(
                java.io.File(store.root.parentFile,"statistics.sqlite3"),clock(),zone),zone,clock()*1000)
        }
        val stats by lazy { ReadingStats.display(AccountStats.combine(ReadingStats.withLocalCompletion(localStats, localCompletion), if (local) null else projection.cachedReadingStats(owner), account, clock()), clock(), AccountStats.zone(account)) }
        for (encoded in requests) {
            val start = System.nanoTime()
            val request = encoded as? String ?: continue
            if (request.length > 8192) continue
            val args = LuaValue.parse(request.toByteArray(Charsets.ISO_8859_1)) as? Map<*, *> ?: continue
            // Native folder/history work may pause for reading. Never hold a cache
            // transaction while that checkpoint waits for the foreground book.
            val localUnopened=try { if(local || store.meta("owner")==owner) when {
                args["op"]=="local.dust" -> unopened.dust(args)
                args["op"] in setOf("window","counts","facets","groups") && args["source"]=="unopened" -> unopened.window(args)
                else -> null
            } else null } catch (_:IllegalArgumentException) { mapOf("error" to "unsupported","items" to emptyList<Any>()) }
            // The borrowed statistics query may yield at its work checkpoint.
            // Resolve it before taking the projection cache write transaction.
            val localBattery=if(args["op"]=="battery") batteryDetails else null
            store.transaction {
                if (!local && store.meta("owner") != owner) return@transaction
                val projected = try { when {
                    localUnopened!=null -> localUnopened
                    else -> when (args["op"]) {
                    "storage.summary" -> storage.summary(owner,(args["exclude_path"] as? String)?.let(LuaValue::utf8),(args["current_folder"] as? String)?.let(LuaValue::utf8))
                    "reader.controls" -> ReaderControls.read(args["native"] as? Map<*, *> ?: emptyMap<Any, Any>(),java.io.File(store.root.parentFile,"statistics.sqlite3"),clock())

                    "personal.reading" -> personal.window(args["kind"] as? String ?: "", clock(), (args["pick"] as? Number)?.toLong() ?: 0)
                    "reading.local" -> localCompletion
                    "reading.stats" -> stats
                    "reading.metrics" -> RetainedMetrics.snapshot(stats,clock(),AccountStats.zone(account))
                    "local.moon","local.glyph" -> LocalDecor.snapshot(args["op"].toString().removePrefix("local."),clock())
                    "local.nextstop" -> NextStop.read(args["native"] as? Map<*,*> ?: emptyMap<Any,Any>(),java.io.File(store.root.parentFile,"statistics.sqlite3"),clock())
                    "local.controls" -> LocalWidgets.controls(args["native"] as? Map<*,*> ?: emptyMap<Any,Any>(),clock())
                    "local.word" -> LocalWidgets.word(vocabulary(), clock())
                    "local.buddy" -> LocalWidgets.buddy(localStats)
                    "local.light" -> LocalWidgets.light(args["native"] as? Map<*, *> ?: emptyMap<Any, Any>())
                    "device.clock" -> ClockWidget.snapshot(clock(), power, twelve = args["twelve_hour"] == true)
                    "mode-estimates" -> BatteryEstimate.modeRows(power, (args["limit"] as? Number)?.toInt() ?: 3)
                    "battery" -> requireNotNull(localBattery)
                    "sleep.choices" -> SleepChoiceWindow.project(sleepChoices(), args)
                    "capabilities" -> projection.capabilities(owner) + mapOf("battery" to true,"removeDownload" to true)
                    else -> projection.project(owner, args)
                } } } catch (_: IllegalArgumentException) { mapOf("error" to "unsupported", "items" to emptyList<Any>()) }
                // Enrich only the bounded display window, never the full catalog. Saved covers
                // and personal pace share its row/byte budget and its single Home batch.
                fun coverPath(row: Map<String, Any?>): Any? {
                    val key = row["key"] as? String
                    return (if (key == null) null else projection.project(owner, mapOf("op" to "cover", "key" to key))["local_path"]) ?: row["cover_path"]
                }
                val result = if(args["op"]=="reader") {
                    ReaderBookStats.forReader(store.root,args["native_md5"],projected,clock())
                } else if (args["op"] == "window" && args["source"]!="unopened") {
                    val seconds = ((localStats["year"] as? Map<*, *>)?.get("seconds") as? List<*>).orEmpty()
                    val daily = seconds.takeLast(14).sumOf { (it as? Number)?.toLong() ?: 0 } / 14
                    projected + mapOf("items" to (projected["items"] as? List<*>).orEmpty().map { raw ->
                        @Suppress("UNCHECKED_CAST") val row = raw as Map<String, Any?>
                        val cover = coverPath(row)
                        val enriched = personal.card(row, clock(), daily)
                        val series = (row["series"] as? List<*>)?.firstOrNull() as? String
                        enriched + mapOf("cover_path" to cover,
                            "available" to ((row["available"] as? Map<*, *>).orEmpty() + mapOf("cover" to (cover != null))),
                            "series_line" to series?.let { name -> LuaValue.str(LuaValue.utf8(name) + (row["series_position"]?.let { " · Book $it" } ?: "")) },
                            "time_left" to (enriched["time_left"] ?: "Not enough reading yet"),
                            "finish_forecast" to (enriched["finish_forecast"] ?: "Finish date unavailable"))
                    })
                } else if (args["op"] == "groups") {
                    // The same adapter/cache lookup used by grid cards, only for the
                    // already bounded nested display rows (never the whole catalog).
                    projected + mapOf("items" to (projected["items"] as? List<*>).orEmpty().map { raw ->
                        @Suppress("UNCHECKED_CAST") val group = raw as Map<String, Any?>
                        group + mapOf("books" to (group["books"] as? List<*>).orEmpty().map { book ->
                            @Suppress("UNCHECKED_CAST") val row = book as Map<String, Any?>
                            row + mapOf("cover_path" to coverPath(row))
                        })
                    })
                } else projected
                val items = result["items"] as? List<*>
                val measuredRows = (items?.size ?: 1) + items.orEmpty().sumOf {
                    ((it as? Map<*, *>)?.get("books") as? List<*>)?.size ?: 0
                } + ((result["next_books"] as? List<*>)?.size ?: 0) +
                    (if (args["op"] == "series" && result.containsKey("subtitle")) 1 else 0)
                val rows = maxOf(measuredRows, (result["row_count"] as? Number)?.toInt() ?: 0)
                val boundedResult = if (result.containsKey("row_count")) result + mapOf("row_count" to rows) else result
                var body = LuaValue.encode(boundedResult)
                val budget = ((args["bytes"] as? Number)?.toInt() ?: MAX_BYTES).coerceIn(256, MAX_BYTES)
                val rowBudget = ((args["limit"] as? Number)?.toInt() ?: MAX_ROWS).coerceIn(1, MAX_ROWS)
                if (body.size > budget || rows > rowBudget) body = LuaValue.encode(mapOf(
                    "error" to "budget", "items" to emptyList<Any>(), "freshness" to mapOf("saved" to false)))
                val previous = store.db().query("SELECT body FROM library_views WHERE owner=? AND request=?", LuaValue.utf8(owner), LuaValue.utf8(request)) { it.bytes(0) }.firstOrNull()
                if (previous == null || !previous.contentEquals(body)) changed = true
                store.db().exec("INSERT OR REPLACE INTO library_views VALUES (?,?,?,?)", LuaValue.utf8(owner), LuaValue.utf8(request), body, clock())
                // Bounded projection cache; catalog and reading intents are untouched.
                store.db().exec("DELETE FROM library_views WHERE (owner,request) IN (SELECT owner,request FROM library_views ORDER BY at DESC,request LIMIT -1 OFFSET 64)")
                log("library ${args["op"]} ms=${(System.nanoTime()-start)/1_000_000} rows=$rows bytes=${body.size}")
            }
        }
        return changed
    }
    /** Rebuild only retained windows affected by this lifecycle, then signal once after writes. */
    private fun refresh(owner: String, operations: Set<String>): Boolean {
        if (owner != DeviceLibrary.OWNER && store.meta("owner") != owner) return false
        val requests = store.db().query("SELECT request FROM library_views WHERE owner=? LIMIT 64", LuaValue.utf8(owner)) { LuaValue.str(it.text(0)!!) }
            .filter { raw -> (LuaValue.parse(raw.toByteArray(Charsets.ISO_8859_1)) as? Map<*, *>)?.get("op") in operations }
        var changed = false
        requests.chunked(MAX_BATCH).forEach { if (publishBatch(owner, it)) changed = true }
        // Commands can change state outside retained windows; preserve their invalidation event.
        notifyChanged(owner)
        return changed
    }

    fun refreshReadingIntents(owner: String): Boolean = refresh(owner, setOf("reader.finish", "copies.state"))

    /** Removal changes file joins for both catalog and device windows; battery stays retained. */
    fun refreshLocalFiles(owner: String): Boolean = refresh(owner, setOf(
        "storage.summary", "library.summary", "window", "book", "reader", "reader.finish", "cover", "cover.reference",
        "groups", "series", "counts", "facets", "sources", "personal.reading"))

    fun storageCommand(owner: String, op: String, args: Map<*, *>): Map<String, Any?> {
        val projection = if (owner == DeviceLibrary.OWNER) DeviceLibrary(roots(),store.root,clock) else adapter ?: ServerAdapters.forStore(
            store, clock = clock, fallbackReadingStats = fallbackReadingStats, accountState = accountState, accountStats = accountStats)
        if(op=="covers.acquire") return projection.project(owner,mapOf("op" to "cover","key" to args["key"]))
        val result = if(op=="storage.refresh") mapOf("ok" to true) else DeviceStorage(store, projection).command(owner, op, args)
        if(op=="storage.remove.preview") return result
        if(op=="storage.folder") {
            // Only the destination changes. Retain catalog/count/page snapshots and
            // replace every saved storage summary in one transaction before notifying.
            store.transaction {
                val rows=store.db().query("SELECT owner,request,body FROM library_views LIMIT 64") { Triple(it.text(0)!!,it.text(1)!!,it.bytes(2)!!) }
                for((savedOwner,request,body) in rows) {
                    val savedArgs=LuaValue.parse(request.toByteArray(Charsets.ISO_8859_1)) as? Map<*,*> ?: continue
                    if(savedArgs["op"]=="storage.summary") {
                        val previous=LuaValue.parse(body) as? Map<*,*> ?: continue
                        val updated=previous.toMutableMap()
                        for(key in listOf("folder","download_path","folder_label","folders")) updated[key]=result[key]
                        store.db().exec("UPDATE library_views SET body=?,at=? WHERE owner=? AND request=?",
                            LuaValue.encode(updated),clock(),savedOwner,request)
                    }
                }
            }
            notifyChanged(owner)
            return result
        }
        // Local files are shared, but each owner is projected independently with fresh batch context.
        refreshLocalFiles(owner)
        val other = if (owner == DeviceLibrary.OWNER) store.meta("owner") else DeviceLibrary.OWNER
        if (other != null && other != owner) refreshLocalFiles(other)
        return result
    }

    private fun roots() = DeviceStorage.folders.map {
        java.io.File(store.root.parentFile?.parentFile?.parentFile ?: store.root, it)
    } + DeviceStorage.downloadRoot(store.root)
}
```

### DeviceLibrary.kt

[DeviceLibrary.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/DeviceLibrary.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import java.io.File
import java.security.MessageDigest

/** Device files have an identity even before a server is configured. Only the companion
 * scans and parses native sidecars; LibraryReadModel still bounds every published window. */
class DeviceLibrary(
    private val roots: List<File>,
    private val cache: File? = null,
    private val clock: () -> Long = { System.currentTimeMillis()/1000 },
    private val bookStats: (Map<*, *>) -> Map<String, Any?> = { entry ->
        cache?.let { ReaderBookStats.read(it, entry, now=clock()) } ?: mapOf("available" to false)
    },
) : ServerAdapter {
    override val id = "device"
    companion object {
        const val OWNER = "device-local"
        fun metadata(file: File, roots: List<File>): Map<*, *>? {
            val metadata=File(file.parentFile,"${file.nameWithoutExtension}.sdr/metadata.${file.extension}.lua")
            return if(metadata.isFile && metadata.length()<=1048576 && Places.inside(metadata,roots)!=null) runCatching {
                val text=metadata.readText(Charsets.ISO_8859_1).replaceFirst(Regex("\\A(?:--[^\\n]*\\n)?\\s*return\\s+"),"")
                LuaValue.parse(text.toByteArray(Charsets.ISO_8859_1)) as? Map<*,*>
            }.getOrNull() else null
        }
        fun files(roots: List<File>): Sequence<File> = roots.distinctBy { it.canonicalPath }.asSequence().flatMap { root ->
            if (!root.isDirectory) emptySequence() else root.walkTopDown().onEnter {
                BulkWork.checkpoint()
                Places.inside(it,listOf(root)) != null && !java.nio.file.Files.isSymbolicLink(it.toPath()) && !it.name.endsWith(".sdr")
            }.filter { it.isFile && it.extension.lowercase() in setOf("epub","pdf","mobi","azw","azw3","fb2","djvu","cbz","cbr","txt") && Places.inside(it,listOf(root)) != null }
        }.distinctBy { it.canonicalPath }
    }
    private val firstSeen by lazy { DeviceLibraryIndex(cache?.let { File(it,"device-library.properties") },clock) }
    private val covers by lazy { cache?.let { LocalBookCovers(File(it,"local-covers")) } }
    private val books by lazy { files(roots).map { book(it) }.toList().also { firstSeen.rememberSeries(it);firstSeen.flush() } }
    private fun sidecar(file: File) = File(file.parentFile,"${file.nameWithoutExtension}.sdr")
    private fun sourceCover(file: File) = sidecar(file).listFiles()?.filter { it.isFile && it.nameWithoutExtension=="cover" && Places.inside(it,roots)!=null }?.sortedBy { it.name }?.firstOrNull()
    private fun book(file: File, background: Boolean = true): Map<String,Any?> {
        if(background) BulkWork.checkpoint()
        val metadata=File(sidecar(file),"metadata.${file.extension}.lua")
        val data=metadata(file, roots)
        val props=data?.get("doc_props") as? Map<*,*>
        val summary=data?.get("summary") as? Map<*,*>
        val fraction=(data?.get("percent_finished") as? Number)?.toDouble()?.takeIf { it.isFinite() && it in 0.0..1.0 }
        val status=when(summary?.get("status")) { "complete" -> "finished"; "reading" -> "reading"; "abandoned" -> "abandoned"; else -> if(fraction!=null && fraction>0) "reading" else "unread" }
        val hash=MessageDigest.getInstance("SHA-256").digest(file.canonicalPath.toByteArray()).joinToString("") { "%02x".format(it) }
        val cover=sourceCover(file)
        val publishedCover=covers?.cached(file,cover) ?: cover
        return mapOf("key" to "device:book:$hash","title" to LuaValue.boundedText((props?.get("title") as? String)?.let(LuaValue::utf8) ?: file.nameWithoutExtension,256),
            "series_key" to (props?.get("series") as? String), "series_position" to props?.get("series_index"),
            "authors" to listOfNotNull((props?.get("authors") as? String)?.let { LuaValue.boundedText(LuaValue.utf8(it),256) }),
            "added" to firstSeen.added(file),"md5" to data?.get("partial_md5_checksum"),"local_path" to LuaValue.str(file.canonicalPath),"on_device" to true,"status" to status,"progress" to fraction?.times(100),
            "last_read" to (metadata.lastModified()/1000).takeIf { metadata.isFile },"cover_path" to publishedCover?.path?.let(LuaValue::str),
            "series" to listOfNotNull(props?.get("series")),"series_position" to props?.get("series_index"),
            "formats" to listOf(file.extension.lowercase()),"available" to mapOf("cover" to (publishedCover!=null)),"downloadable" to false)
    }
    override fun personalCatalog(owner: String): Map<String, Any?> =
        if (owner == OWNER) mapOf("items" to books, "freshness" to mapOf("saved" to true)) else unsupported()
    override fun localFiles(owner: String): List<LocalBook>? = if(owner==OWNER) books.map {
        LocalBook(File(LuaValue.utf8(it["local_path"] as String)),it["status"]=="finished",null)
    } else null
    override fun project(owner: String, request: Map<*,*>): Map<String,Any?> {
        if(owner!=OWNER) return mapOf("error" to "unauthorized")
        val fresh=mapOf("saved" to true,"origin" to "local-device")
        fun rows(items: List<*>) = mapOf("items" to items,"freshness" to fresh)
        val op=request["op"]
        if(op=="account.badges") return mapOf("state" to "unavailable","reason" to "Connect an account to save its achievements","row_count" to 1)
        if((request["source"] as? Map<*,*>)?.get("kind")=="finished-year") return unsupported()
        if(request["source"]=="series-next") return unsupported()
        if(op=="capabilities") return mapOf("onDevice" to true,"retainedFinishedYears" to false,"retainedSeriesNext" to false,"readingStats" to true,"catalog" to true,"detail" to true,"download" to false,"libraries" to false,"collections" to false,
            "lists" to mapOf("read" to false,"save" to false),"wantToRead" to false,"progress" to mapOf("read" to true,"write" to false),
            "status" to mapOf("read" to true,"write" to false))
        if(op in setOf("lists","collections")) return rows(emptyList<Any>())
        if(op=="sources") {
            val definitions=listOf(Triple("device","On this device",books.size),Triple("recent","Recently added",books.size),Triple("reading","Reading now",books.count { it["status"]=="reading" }),Triple("finished","All finished",books.count { it["status"]=="finished" }),Triple("pickup","Pick back up",(books.count { it["status"] in setOf("reading","rereading") }-1).coerceAtLeast(0)))
            val offset=((request["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val limit=((request["limit"] as? Number)?.toInt() ?: 6).coerceIn(1,6)
            val category=request["category"] as? String ?: "builtin"
            val available=when(category) {
                "builtin" -> definitions.map { (src,title,count) -> mapOf("src" to src,"title" to title,"count" to count,"default_sort" to 0.takeIf { src=="pickup" }) }+listOf(mapOf("src" to "unopened","title" to "Unopened on this reader","count" to null,"default_sort" to 0))
                "authors","series" -> {
                    val kind=if(category=="authors") "author" else "series"
                    val counts=books.flatMap { book -> (book[if(category=="authors") "authors" else "series"] as? List<*>)?.filterIsInstance<String>().orEmpty().distinct() }.groupingBy { it }.eachCount()
                    counts.keys.sortedWith(String.CASE_INSENSITIVE_ORDER).map { name -> mapOf("src" to "$kind:$name","title" to LuaValue.boundedText(LuaValue.utf8(name),80),"count" to counts[name]) }
                }
                else -> emptyList()
            }
            return rows(available.drop(offset).take(limit))+mapOf("total" to available.size,"next" to (offset+limit).takeIf { it<available.size })
        }
        if(op=="catalog.state") return mapOf("state" to "idle","freshness" to fresh)
        if(op=="library.summary") return mapOf("total" to books.size,"on_device" to books.size,"in_progress" to books.count { it["status"] in setOf("reading","rereading") },
            "browse" to mapOf("complete" to true,"authors" to books.flatMap { (it["authors"] as? List<*>).orEmpty() }.distinct().size,"series" to books.mapNotNull { it["series_key"] }.distinct().size),
            "coverage" to "This reader's files","freshness" to fresh)
        if(op=="series") {
            val key=request["key"] as? String ?: return mapOf("error" to "missing")
            val members=books.filter { it["series_key"]==key }
            if(members.isEmpty()) return mapOf("error" to "missing")
            val offset=((request["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val limit=((request["limit"] as? Number)?.toInt() ?: 12).coerceIn(5,24)
            return SeriesPresentation.series(members,key,offset,limit)+mapOf("freshness" to fresh)
        }
        if(op=="reader.finish") {
            val row=books.firstOrNull { it["local_path"]==request["path"] } ?: return mapOf("error" to "missing")
            val key=row["series_key"]
            val position=(row["series_position"] as? Number)?.toDouble() ?: (row["series_position"] as? String)?.toDoubleOrNull()
            val next=if(key==null || position==null) null else books.filter { it["series_key"]==key && it["key"]!=row["key"] }
                .mapNotNull { candidate ->
                    val number=(candidate["series_position"] as? Number)?.toDouble() ?: (candidate["series_position"] as? String)?.toDoubleOrNull()
                    number?.takeIf { it>position }?.let { it to candidate }
                }.minByOrNull { it.first }?.second
            val finished=row["status"]=="finished"
            return mapOf("key" to row["key"],"title" to row["title"],"author" to (row["authors"] as? List<*>)?.firstOrNull(),
                "series_key" to key,"stars" to request["rating"],"undo" to finished,"can_mark" to !finished,
                "status" to LuaValue.str(if(finished) "✓ Marked as finished" else "Not marked as finished"),
                "next" to next?.let { mapOf("line" to LuaValue.str("Next in series · Book ${it["series_position"]}"),"title" to it["title"],
                    "book_id" to it["key"],"local_path" to it["local_path"],"action" to "open") },
                "row_count" to if(next==null) 1 else 2,"freshness" to fresh)
        }
        if(op in setOf("book","reader","progress","status","cover")) {
            // An explicit in-book panel needs one file, not a library scan waiting for
            // reading to end. All parsing/SQL still stays on the companion worker.
            val row=if(op=="reader") {
                val file=(request["path"] as? String)?.let(LuaValue::utf8)?.let { Places.inside(it,roots) }
                    ?.takeIf { it.isFile } ?: return rows(emptyList<Any>())
                book(file,background=false).also { firstSeen.flush() }
            } else books.firstOrNull { it["key"]==request["key"] } ?: return rows(emptyList<Any>())
            return when(op) {
                "cover" -> {
                    val file=File(LuaValue.utf8(row["local_path"] as String))
                    mapOf("local_path" to (covers?.cover(file,sourceCover(file))?.path?.let(LuaValue::str) ?: row["cover_path"]),"freshness" to fresh)
                }
                "progress","status" -> row + mapOf("freshness" to fresh)
                "reader" -> {
                    val current=(request["native_progress"] as? Number)?.toDouble()?.takeIf { it.isFinite() && it in 0.0..1.0 }
                    val enriched=row+mapOf("series_total" to firstSeen.seriesCount(row["series_key"] as? String),"stats" to bookStats(mapOf("md5" to row["md5"],"path" to row["local_path"])))
                    rows(listOf(if(current==null) enriched else enriched+mapOf("progress" to current*100,"progress_origin" to "local-reader")))
                }
                else -> rows(listOf(row+mapOf("stats" to bookStats(mapOf("md5" to row["md5"],"path" to row["local_path"])))))
            }
        }
        if(op !in setOf("window","counts","facets","groups")) return rows(emptyList<Any>())
        val filter=(request["query"] as? Map<*,*>).orEmpty().entries.associate { it.key.toString() to it.value }
        LibraryFilter.validate(filter)
        val source=request["source"]
        val context=source as? Map<*,*>
        val sourceFilter=if(context?.get("kind")=="author") mapOf("author" to listOf(context["key"])) else if(context?.get("kind")=="series") mapOf("series" to listOf(context["key"])) else when(source) { "reading","pick-back-up" -> mapOf("show" to "reading"); "finished" -> mapOf("show" to "finished"); "want-to-read" -> mapOf("wtr" to true); else -> emptyMap() }
        var selected=if(source !in setOf("all","library/all","on-device","reading","pick-back-up","finished","search","recently-added") && context?.get("kind") !in setOf("author","series")) emptyList() else books.filter { LibraryFilter.matches(it,sourceFilter) && LibraryFilter.matches(it,filter) }
        val sort=if(filter["sort"]==null && source in setOf("reading","pick-back-up")) filter+mapOf("sort" to "last","dir" to if(source=="pick-back-up") "asc" else "desc") else if(filter["sort"]==null && source=="recently-added") filter+mapOf("sort" to "added","dir" to "desc") else filter
        selected=selected.sortedWith(LibraryFilter.comparator(sort))
        if((request["exclude_current"]==true || source=="pick-back-up") && source in setOf("reading","pick-back-up")) {
            val current=books.filter { LibraryFilter.matches(it,mapOf("show" to "reading")) }.minWithOrNull(LibraryFilter.comparator(mapOf("sort" to "last","dir" to "desc")))?.get("key")
            selected=selected.filter { it["key"]!=current }
        }
        val offset=((request["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
        val limit=((request["limit"] as? Number)?.toInt() ?: 24).coerceIn(1,24)
        if(op=="groups") return SeriesPresentation.groups(selected,filter,offset,limit.coerceAtLeast(5),
            ((request["preview"] as? Number)?.toInt() ?: 3).coerceIn(1,9),
            ((request["group_limit"] as? Number)?.toInt() ?: 2).coerceIn(1,12))+mapOf("freshness" to fresh)
        if(op=="counts") return mapOf("total" to selected.size,"freshness" to fresh)
        if(op=="facets") return LibraryFacets(request["field"].toString(),filter,System.currentTimeMillis()/1000).let { facet ->
            selected.forEach { facet.include(it) }; facet.page(offset,limit)+mapOf("freshness" to fresh) }
        return rows(selected.drop(offset).take(limit)) + mapOf("total" to selected.size,"next" to (offset+limit).takeIf { it<selected.size },"local_coverage" to "device-files")
    }
}
```

### DeviceSettings.kt

[DeviceSettings.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/DeviceSettings.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import java.util.concurrent.Executors

/** Device-local settings, shared by the owned reader and the worker projection. */
object DeviceSettings {
    private var app: Context? = null
    internal var work: java.util.concurrent.Executor = Executors.newSingleThreadExecutor()
    internal var canWrite: (Context) -> Boolean = Settings.System::canWrite
    @Volatile private var state: Map<String, Any?> = mapOf("reader" to "Loading…", "sleep_label" to "Loading…", "pending" to true, "unavailable" to true, "writable" to false)
    fun initialize(ctx: Context) {
        app = ctx.applicationContext
        work.execute { refresh() }
    }
    private fun refresh() {
        val ctx = app ?: return
        val start=System.nanoTime()
        val ms = Settings.System.getInt(ctx.contentResolver, Settings.System.SCREEN_OFF_TIMEOUT, 600000)
        state = mapOf("reader" to Build.MODEL.take(80), "sleep_ms" to ms,
            "sleep_label" to if (ms == Int.MAX_VALUE) "Never" else "${ms / 60000} min idle",
            "writable" to canWrite(ctx))
        OLog.i("library settings-device ms=${(System.nanoTime()-start)/1_000_000} rows=1 bytes=${LuaValue.encode(state).size}")
    }
    fun snapshot(): Map<String, Any?> = state
    fun refreshAsync() { work.execute { refresh() } }
    fun sleep(ctx: Context, ms: Int, done: (String?) -> Unit) {
        require(ms in listOf(300000,600000,900000,1800000,Int.MAX_VALUE))
        app = ctx.applicationContext
        if (!canWrite(ctx)) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, Uri.parse("package:${ctx.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            done("permission"); return
        }
        work.execute {
            val error = runCatching {
                check(Settings.System.putInt(ctx.contentResolver, Settings.System.SCREEN_OFF_TIMEOUT, ms))
                refresh()
            }.exceptionOrNull()?.let { "unavailable" }
            done(error)
        }
    }
}
```

### ReaderCompanion.kt

[ReaderCompanion.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ReaderCompanion.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import android.content.Context
import android.content.Intent
import android.app.admin.DevicePolicyManager
import android.os.Handler
import android.os.Looper

/** Local reader interface. No catalog, credential, network or checklist scan on a sheet read. */
object ReaderCompanion {
    const val SNAPSHOT = "${Contract.PACKAGE}.call.READER_COMPANION"
    private val main by lazy { Handler(Looper.getMainLooper()) }

    fun snapshot(ctx: Context): Map<String, Any?> {
        val start = System.nanoTime()
        val p = Prefs(ctx)
        val addon = Mode.isAddon(ctx)
        val admin = Net.adminActive(ctx)
        val observed=System.currentTimeMillis()
        fun freshness(at: Long) = when {
            at<=0L || at>observed -> "freshness unknown"
            observed-at>86_400_000L -> "stale"
            else -> "saved result"
        }
        val helpers = listOf(
            mapOf("id" to "wifi", "label" to "Wi-Fi switching", "on" to (!addon || p.helperWifi),
                "mutable" to addon, "detail" to "BookSync can connect when asked"),
            mapOf("id" to "sleep", "label" to "Sleep sync", "on" to (!addon || p.helperSleepSync),
                "mutable" to addon, "detail" to "Save and send before sleep"),
            mapOf("id" to "screen", "label" to "Screen off after sync", "on" to (!addon || p.helperScreenOff),
                "mutable" to (addon && p.helperSleepSync), "permission" to admin,
                "detail" to if (addon && !p.helperSleepSync) "Sleep sync is off; ${if (admin) "permission available" else "permission needed"}"
                    else if (admin) "Permission available" else "Android permission needed to turn the screen off"),
        )
        val result = mapOf("mode" to if (addon) "add-on" else "full", "protected" to Pin.locked(ctx),
            "helpers" to helpers, "sync" to LuaValue.str(if (p.lastSleepSyncAt == 0L) "Last sleep sync: unknown · your place stays saved on this reader" else "Last sleep sync: ${if (p.lastSleepSyncOk) "sent" else "delivery pending"} · ${freshness(p.lastSleepSyncAt)} at ${Ui.clock(ctx,p.lastSleepSyncAt)}"),
            "setup" to LuaValue.str(if (p.setupPromptKey.isEmpty()) "Setup: unknown" else "Setup: ${p.setupNeeded} ${if (p.setupNeeded == 1) "thing needs" else "things need"} you · saved checklist, freshness unknown"),
            "updates" to LuaValue.boundedText(if (p.updateStatusAt > 0L) "Updates: ${freshness(p.updateStatusAt)} · ${p.updateStatus.ifBlank { "unknown" }}"
                else "Updates: unknown",256),
            "observed" to observed)
        check(LuaValue.encode(result).size <= 16384)
        OLog.i("library reader-companion ms=${(System.nanoTime()-start)/1_000_000} rows=4")
        return result
    }

    /** Recheck protection and permission at execution time. A permission action never sets a helper. */
    fun command(ctx: Context, args: Map<*, *>, done: (Map<String, Any?>?, String?) -> Unit) {
        val action = args["action"] as? String
        val helper = args["helper"] as? String
        val on = args["on"] as? Boolean
        main.post {
            val error = runCatching {
                when (action) {
                    "set" -> {
                        if (Pin.locked(ctx)) { done(null, "protected"); return@post }
                        if (!Mode.isAddon(ctx)) { done(null, "mode"); return@post }
                        require(on != null)
                        val p = Prefs(ctx)
                        if (helper == "screen" && on && !p.helperSleepSync) { done(null, "dependency"); return@post }
                        if (helper == "screen" && on && !Net.adminActive(ctx)) { done(null, "permission"); return@post }
                        when (helper) {
                            "wifi" -> p.helperWifi = on
                            "sleep" -> p.helperSleepSync = on
                            "screen" -> p.helperScreenOff = on
                            else -> throw IllegalArgumentException("helper")
                        }
                        Mode.helpersChanged(ctx, "reader helper")
                    }
                    else -> throw IllegalArgumentException("action")
                }
            }.exceptionOrNull()
            done(if (error == null) mapOf("ok" to true) else null, if (error != null) "unavailable" else null)
        }
    }
    /** Only a foreground activity may request Android's device-admin consent. No NEW_TASK on its child. */
    fun systemIntent(ctx: Context, action: String?): Intent? = when (action) {
        "permission" -> if (Pin.locked(ctx)) SettingsPage.section(ctx,"sync") else
            Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN)
                .putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN,AdminReceiver.component(ctx))
                .putExtra(DevicePolicyManager.EXTRA_ADD_EXPLANATION,"Lets Sync and sleep turn the screen off after syncing.")
        "protected" -> SettingsPage.section(ctx,"sync")
        "recovery" -> Intent(ctx,StatusActivity::class.java)
        "setup" -> Intent(ctx,SetupActivity::class.java)
        else -> null
    }

}
```

### LibraryReminders.kt

[LibraryReminders.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryReminders.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.BroadcastReceiver
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.content.Context
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.format.DateFormat
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors

/** Only local registers in 0.12.1. No server/account or catalog dependency. Every command
 * uses one worker, bounded values and device lifetime, never an Activity or notification. */
object LibraryReminders {
    private val queue=Executors.newSingleThreadExecutor()
    private val main by lazy {Handler(Looper.getMainLooper())}
    private var initialized=false
    @Synchronized fun initialize(ctx:Context) {
        if(initialized) return
        initialized=true
        val receiver=object:BroadcastReceiver() {
            override fun onReceive(context:Context,intent:Intent) {
                // Dynamic OS clock/zone/format values are read by the policy. Never
                // initiate time sync, wake a reader or paint from this callback.
                queue.execute {service?.candidates()}
            }
        }
        val filter=IntentFilter().apply {addAction(Intent.ACTION_TIME_CHANGED);addAction(Intent.ACTION_TIMEZONE_CHANGED)}
        if(Build.VERSION.SDK_INT>=33) ctx.applicationContext.registerReceiver(receiver,filter,Context.RECEIVER_NOT_EXPORTED)
        else ctx.applicationContext.registerReceiver(receiver,filter)
    }
    private var service: Reminders?=null
    private var store: RemindersStore?=null
    private var grant: Reminders.Grant?=null
    private var sleepToken: String?=null
    private var sleepAttempt: String?=null
    private var inputSerial: String?=null
    private var lastInput=0L
    private var runtime: Reminders.Runtime?=null
    private var lastSampled=0L
    private fun service(): Reminders = service ?: run {
        val file=File(Environment.getExternalStorageDirectory(),"koreader/settings/booksync-reminders.sqlite3")
        if(file.exists()) {
            check(file.length()>0) {"Reminders could not be loaded"}
            AndroidSql(file,readOnly=true).use { probe ->
                check(probe.query("SELECT name FROM sqlite_master WHERE type='table' AND name='reminders_state' LIMIT 1") {it.text(0)}.size==1)
            }
        }
        val sql=AndroidSql(file)
        try {
            val storage=RemindersStore(sql)
            Reminders(storage,System::currentTimeMillis,SystemClock::elapsedRealtime,ZoneId::systemDefault).also {service=it;store=storage}
        } catch(e:Exception) {sql.close();throw e}
    }
    private fun available(ctx:Context)=Net.adminActive(ctx) && OrbitService.current!=null && Mode.caps(ctx).contains("screen_off")
    private fun snapshot(ctx:Context,s:Reminders): Map<String,Any?> {
        val result=s.snapshot(!DateFormat.is24HourFormat(ctx))
        return result+mapOf(
        "state" to if(store?.recovered==true) "recovered" else "ready",
        "notice" to if(store?.recovered==true) "Previous reminders recovered" else null,
        "capabilities" to mapOf("reminders" to mapOf("kinds" to listOf("time","interval"),"timeLimit" to 8,
            "intervalLimit" to 1,"clockStatus" to result["clockStatus"],
            "operations" to mapOf("time" to listOf("add","edit","setEnabled","delete","claimDue","respond"),"interval" to listOf("edit","setEnabled","claimDue","respond")),"messageCharacters" to 60,"messageBytes" to 240,"localOnly" to true,"sleepAvailable" to available(ctx))))
    }
    private fun payload(ctx:Context,s:Reminders,d:Reminders.Due):Map<String,Any?> {
        val r=s.records().first {it.id==d.id}
        val formatter=DateTimeFormatter.ofPattern(if(DateFormat.is24HourFormat(ctx)) "HH:mm" else "h:mm a")
        return mapOf("event" to d.event,"id" to d.id,"revision" to d.revision,"source" to "local","kind" to d.kind,
            "message" to LuaValue.str(if(d.kind=="interval") Reminders.EYE_TEXT else r.message?.takeIf {it.isNotEmpty()} ?: Reminders.DEFAULT_TEXT),
            "dueLabel" to if(d.kind=="time" && d.missed) LuaValue.str("Due at "+Instant.ofEpochMilli(d.due).atZone(ZoneId.systemDefault()).format(formatter)) else null,
            "sleepAvailable" to available(ctx),"editable" to true,
            "expiresElapsed" to if(d.kind=="time") d.elapsedExpiry ?: (SystemClock.elapsedRealtime()+(d.expiry-System.currentTimeMillis()).coerceAtLeast(0)) else null)
    }
    fun command(ctx:Context,op:String,args:Map<*,*>,done:(Map<String,Any?>?,String?)->Unit) {
        val app=ctx.applicationContext
        queue.execute {
            val start=System.nanoTime()
            val result=runCatching {
                if(op=="reminders.retry" || service?.storageReady()==false && op in setOf("reminders.list","reminders.add","reminders.edit","reminders.setEnabled","reminders.delete")) {
                    runCatching {store?.close()}
                    service=null;store=null;grant=null;sleepToken=null;sleepAttempt=null
                    inputSerial=null;lastInput=0;lastSampled=0;runtime=null
                }
                val s=service()
                fun text(k:String)=(args[k] as? String)?.let(LuaValue::utf8) ?: throw IllegalArgumentException(k)
                fun number(k:String):Long {val n=args[k] as? Number ?: throw IllegalArgumentException(k);require(n.toDouble().isFinite() && n.toLong().toDouble()==n.toDouble());return n.toLong()}
                fun boolean(k:String)=args[k] as? Boolean ?: throw IllegalArgumentException(k)
                fun fields():Reminders.Record {
                    require(args.keys.all {it in setOf("kind","id","revision","enabled","minuteOfDay","days","message","intervalMinutes","mutation")})
                    require(args["message"]==null || args["message"] is String)
                    return Reminders.Record("draft",text("kind"),enabled=boolean("enabled"),minuteOfDay=args["minuteOfDay"]?.let {number("minuteOfDay").also {require(it in 0..1439)}.toInt()},
                        days=args["days"]?.let {number("days").also {require(it in 1..127)}.toInt()},message=(args["message"] as? String)?.let(LuaValue::utf8),
                        intervalMinutes=args["intervalMinutes"]?.let {number("intervalMinutes").also {require(it in 20..60)}.toInt()})
                }
                when(op) {
                    "reminders.list","reminders.retry" -> snapshot(app,s)
                    "reminders.runtime" -> {
                        fun apply(values: Map<*,*>) {
                            val now=SystemClock.elapsedRealtime()
                            val sampledAt=(values["at"] as? Number)?.toLong() ?: now
                            require(sampledAt>=0 && sampledAt<=now+50)
                            if(sampledAt<lastSampled) return
                            lastSampled=sampledAt
                            val owner=values["owner"] as? String ?: throw IllegalArgumentException("owner")
                            val serial=values["input"] as? String ?: throw IllegalArgumentException("input")
                            require(owner.length in 1..80 && serial.length in 1..80)
                            val age=(values["age"] as? Number)?.toLong()?.coerceIn(0,Reminders.BREAK) ?: throw IllegalArgumentException("age")
                            if(serial!=inputSerial) {inputSerial=serial;lastInput=(sampledAt-age).coerceAtLeast(0)}
                            fun flag(k:String)=values[k] as? Boolean ?: throw IllegalArgumentException(k)
                            val rt=Reminders.Runtime(owner,flag("visible"),flag("sleeping"),flag("page"),flag("modal"),lastInput,
                                presenting=flag("presenting"),at=sampledAt)
                            if(rt.owner!=runtime?.owner || !rt.visible || rt.sleeping || rt.modal || !rt.presenting) {sleepToken=null;sleepAttempt=null}
                            runtime=rt;s.activity(rt)
                        }
                        // Preserve the first transition in a coalesced UI turn (e.g. page
                        // to menu to page), with capture time rather than worker arrival time.
                        (args["previous"] as? Map<*,*>)?.let(::apply)
                        apply(args)
                        if(grant?.let {s.valid(it)}==false) grant=null
                        val due=s.candidates().take(8).map {payload(app,s,it)}
                        mapOf("due" to due,"grantValid" to (grant!=null))
                    }
                    "reminders.draft" -> {
                        val input=(args["inputTime"] as? String)?.let(LuaValue::utf8)
                        var fields=args.filterKeys {it!="inputTime"}
                        if(input!=null) {
                            fields=fields+mapOf("minuteOfDay" to Reminders.parseTime(input,!DateFormat.is24HourFormat(app)))
                        }
                        require(fields.keys.all {it in setOf("id","revision","kind","enabled","minuteOfDay","days","message","intervalMinutes")})
                        val r=Reminders.Record(if(fields["kind"]=="interval") Reminders.INTERVAL else "local:00000000-0000-0000-0000-000000000000",
                            fields["kind"] as String,enabled=fields["enabled"] as Boolean,
                            minuteOfDay=(fields["minuteOfDay"] as? Number)?.toInt(),days=(fields["days"] as? Number)?.toInt(),
                            message=(fields["message"] as? String)?.let(LuaValue::utf8),intervalMinutes=(fields["intervalMinutes"] as? Number)?.toInt())
                        for(k in listOf("minuteOfDay","days","intervalMinutes")) fields[k]?.let {
                            val range=when(k) {"minuteOfDay"->0L..1439L;"days"->1L..127L;else->20L..60L}
                            require(it is Number && it.toDouble().isFinite() && it.toDouble()==it.toLong().toDouble() && it.toLong() in range)
                        }
                        Reminders.validate(r)
                        s.presentation(r,!DateFormat.is24HourFormat(app)).filterKeys {it !in setOf("id","revision")}
                    }
                    "reminders.add" -> {
                        require(args["id"]==null && args["revision"]==null)
                        val r=fields();val saved=s.add(r.kind,r.enabled,r.minuteOfDay,r.days,r.message,r.intervalMinutes,text("mutation"));snapshot(app,s)+mapOf("saved" to mapOf("id" to saved.id,"revision" to saved.revision))
                    }
                    "reminders.edit" -> {
                        val r=fields();val saved=s.edit(text("id"),number("revision"),r.kind,r.enabled,r.minuteOfDay,r.days,r.message,r.intervalMinutes,text("mutation"));snapshot(app,s)+mapOf("saved" to mapOf("id" to saved.id,"revision" to saved.revision))
                    }
                    "reminders.setEnabled" -> {require(args.keys.all {it in setOf("id","revision","enabled","mutation")});s.setEnabled(text("id"),number("revision"),boolean("enabled"),text("mutation"));snapshot(app,s)}
                    "reminders.delete" -> {require(args.keys.all {it in setOf("id","revision","mutation")});s.delete(text("id"),number("revision"),text("mutation"));snapshot(app,s)}
                    "reminders.claimDue" -> {
                        require(args.keys.all {it in setOf("event","owner")})
                        val claimed=s.claim(text("event"),text("owner"))
                        val g=claimed?.takeIf {s.drawable(it)}
                        if(claimed!=null && g==null) s.retire(claimed)
                        if(g!=null) grant=g
                        if(g==null) mapOf("stale" to true) else payload(app,s,g.due)+mapOf("grant" to g.token,"owner" to g.owner,"grantExpiresElapsed" to g.issuedAt+120000)
                    }
                    "reminders.respond" -> {
                        require(args.keys.all {it in setOf("grant","owner","action")})
                        val g=grant?.takeIf {it.token==text("grant") && it.owner==text("owner")}
                        if(g==null) mapOf("stale" to true) else {
                            val action=text("action")
                            val response=s.respond(g,action,available(app))
                            if(response.accepted && !response.sleep) {grant=null;sleepToken=null;sleepAttempt=null}
                            if(response.sleep) {sleepToken=g.token;sleepAttempt=g.token}
                            if(!response.accepted && action=="sleep" && s.valid(g)) mapOf("error" to "unavailable")
                            else mapOf("accepted" to response.accepted,"stale" to !response.accepted,"sleep" to response.sleep)
                        }
                    }
                    "reminders.sleep" -> {
                        require(args.keys.all {it in setOf("grant","owner")})
                        // Intent is issued only by an explicit response, consumed once. Sleep
                        // still requires the current visible owner and existing service path.
                        val token=text("grant");val rt=runtime
                        if(sleepToken!=token || rt?.owner!=text("owner") || !rt.visible || rt.sleeping || rt.modal || !rt.presenting || !available(app)) mapOf("error" to "unavailable")
                        else {sleepToken=null;mapOf("sleepIntent" to token)}
                    }
                    else -> throw IllegalArgumentException("unsupported")
                }.also {check(LuaValue.encode(it).size<=8192)}
            }
            OLog.i("library.reminders ms=${(System.nanoTime()-start)/1_000_000}")
            main.post {
                result.fold({value ->
                    if(value["sleepIntent"]!=null) {
                        val error=OrbitService.current?.reminderSleepNow() ?: "unavailable"
                        if(error=="ok") queue.execute {
                            val token=value["sleepIntent"] as String
                            grant?.takeIf {it.token==token}?.let {service?.retire(it);grant=null}
                            if(sleepAttempt==token) {sleepToken=null;sleepAttempt=null}
                            main.post {done(mapOf("ok" to true),null)}
                        }
                        else queue.execute {
                            // A failed native attempt may be tried again only by fresh input
                            // in the same still-visible sheet. No autonomous retry is queued.
                            val token=value["sleepIntent"] as String
                            val rt=runtime
                            if(sleepAttempt==token && rt!=null && rt.owner==args["owner"] && rt.visible && rt.presenting && !rt.modal && !rt.sleeping) sleepToken=token
                            done(null,error)
                        }
                    } else done(value,null)
                },{done(null,if(it is IllegalArgumentException) it.message?.takeIf {m -> m in setOf("limit","conflict")} ?: "invalid" else "storage")})
            }
        }
    }
}
```

### LibraryLocalReading.kt

[LibraryLocalReading.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/LibraryLocalReading.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.os.Environment
import java.io.File
import java.util.concurrent.Executors

/** Library's device-local reading service, shared by companion Settings and reader commands.
 * A separate durable file survives account cache wipes; all IO runs off either UI thread. */
object LibraryLocalReading {
    private val queue = Executors.newSingleThreadExecutor()
    private val lock = Any()
    private fun file(settings: File) = File(settings,"booksync-local-reading.sqlite3")
    private fun settings() = File(Environment.getExternalStorageDirectory(),"koreader/settings")
    private fun legacy(settings: File): Map<*, *>? {
        val source=File(settings,"orbit-finish-queue.lua")
        if(!source.isFile || source.length()>1048576) return null
        return runCatching {
            val text=source.readText(Charsets.ISO_8859_1).replaceFirst(Regex("\\A(?:--[^\\n]*\\n)?\\s*return\\s+"),"")
            LuaValue.parse(text.toByteArray(Charsets.ISO_8859_1)) as? Map<*,*>
        }.getOrNull()
    }
    private var importedSource: String? = null
    private fun importLegacy(settings: File, ledger: LocalCompletion) {
        val source=File(settings,"orbit-finish-queue.lua")
        val stamp="${source.absolutePath}:${source.length()}:${source.lastModified()}"
        if(importedSource==stamp) return
        // Reader metadata may live anywhere on the external volume, as in the
        // existing native sync adapter; cache-write roots are deliberately narrower.
        val roots=listOf(settings.parentFile!!.parentFile!!)
        for((document,raw) in (legacy(settings)?.get("jobs") as? Map<*,*>).orEmpty()) {
            // Never wait for reading to end under the ledger lock: native intent
            // uses this owner too. This bounded, cached local import has no transfer.
            if(Thread.currentThread().isInterrupted) throw InterruptedException()
            val job=raw as? Map<*,*> ?: continue
            val path=(job["file"] as? String)?.let(LuaValue::utf8) ?: continue
            val data=DeviceLibrary.metadata(File(path),roots) ?: continue
            val digest=data["partial_md5_checksum"] as? String ?: continue
            if(document!=digest || job["hash"]!=digest || !digest.matches(Regex("[a-fA-F0-9]{32}"))) continue
            val summary=data["summary"] as? Map<*,*> ?: continue
            ledger.import011(digest,summary,job)
        }
        importedSource=stamp
    }
    fun snapshot(settings: File): Map<String,Any?> = synchronized(lock) {
        runCatching { AndroidSql(file(settings)).use {
            val ledger=LocalCompletion(it,{ System.currentTimeMillis()/1000 })
            importLegacy(settings,ledger)
            ledger.snapshot()
        } }.getOrElse { if(it is InterruptedException) throw it; mapOf("error" to "unavailable", "completion_available" to false) }
    }
    fun catalogIntent(settings: File, document: String, token: String, complete: Boolean, undo: String? = null, order: Long = System.currentTimeMillis()*1000) = synchronized(lock) {
        AndroidSql(file(settings)).use { LocalCompletion(it,{System.currentTimeMillis()/1000}).catalogIntent(document,token,complete,undo,order) }
    }
    fun command(op: String, args: Map<*, *>, done: (Map<String,Any?>?,String?)->Unit) {
        queue.execute {
            val start=System.nanoTime()
            val result=runCatching { synchronized(lock) {
                val settings=settings()
                AndroidSql(file(settings)).use { sql ->
                    val ledger=LocalCompletion(sql,{ System.currentTimeMillis()/1000 })
                    when(op) {
                        "reading.local.goal" -> {
                            require(args["target"]==null || args["target"] is String)
                            ledger.setGoal(args["target"] as? String)
                        }
                        "reading.local.event" -> ledger.event(args["document"] as String,(args["revision"] as Number).toLong(),args["token"] as String,args["complete"] as Boolean,(args["at"] as Number).toLong())
                        "reading.local.prepare" -> {
                            val document=args["document"] as String
                            val raw=legacy(settings)
                            val job=(raw?.get("jobs") as? Map<*,*>)?.get(document) as? Map<*,*>
                            if(job!=null) ledger.import011(document,args["summary"] as? Map<*,*> ?: emptyMap<Any,Any>(),job)
                        }
                        "reading.local.read" -> importLegacy(settings,ledger)
                        else -> throw IllegalArgumentException("unsupported")
                    }
                    ledger.snapshot() + ((args["document"] as? String)?.let { mapOf("revision" to ledger.revision(it)) } ?: emptyMap())
                }
            } }
            OLog.i("library.local-reading ms=${(System.nanoTime()-start)/1_000_000} rows=1")
            result.fold({done(it,null)},{done(null,if(it is IllegalArgumentException) "invalid" else "unavailable")})
        }
    }
}
```

### SyncOwner.kt

[SyncOwner.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/SyncOwner.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion

import java.io.File
import java.security.MessageDigest

/** One serial owner for capture, policy state, consent, migration and every server write.
 * Native captures contain a locator and bounded geometry only; heavy sidecar/stat work stays here. */
class SyncOwner(private val journal: LifecycleQueue, private val settings: File,
    private val log: (String)->Unit = OLog::i, private val now: ()->Long = { System.currentTimeMillis()/1000 }) {
    private var active=false
    private var activatedOwner: String?=null
    private var readerEpoch: String?=null
    @Volatile private var openPath: String?=null
    fun currentPath(): String? = openPath
    @Volatile private var previews: Map<String,Map<String,Any?>> = emptyMap()
    private fun map(value: Any?) = (value as? Map<*, *>)?.entries?.associate { it.key.toString() to it.value }.orEmpty()
    private fun number(value: Any?) = (value as? Number)?.toDouble()
    private fun time(value: Any?) = (value as? Number)?.toLong() ?: 0L
    private fun scope(a: ServerAdapter) = a.positionOwner() ?: throw ServerFailure("unauthorized")
    private fun record(a: ServerAdapter, document: String) = map(journal.record(a.id,scope(a),document))
    private fun projection(document: String, owner: String, record: Map<String,Any?>): Map<String,Any?> =
        record.filterKeys { it in setOf("path","marker","remote","token","pending") }+mapOf("document" to document,"owner" to owner)
    private fun save(a: ServerAdapter, document: String, record: Map<String,Any?>) {
        journal.record(a.id,scope(a),document,record)
        val path=record["path"] as? String ?: return
        val snapshot=record+mapOf("document" to document,"owner" to scope(a))
        previews=(previews.filterValues { it["document"]!=document || it["owner"]!=scope(a) }+((a.id+"|"+scope(a)+"|"+path) to snapshot)).entries.toList().takeLast(300).associate { it.toPair() }
        val bytes=LuaValue.encode(projection(document,scope(a),record))
        if(bytes.size>16384) return // Keep the complete private record; oversized snapshots never reach Lua.
        val dir=File(settings,"orbit-cache/position").also { it.mkdirs() }
        val file=File(dir,MessageDigest.getInstance("MD5").digest(path.toByteArray(Charsets.ISO_8859_1)).joinToString("") { "%02x".format(it) }+".lua")
        val temp=File(dir,file.name+".tmp")
        temp.writeBytes(bytes); check(temp.renameTo(file))
    }
    fun restorePreviews(a: ServerAdapter, publish: Boolean=false) {
        val owner=a.positionOwner() ?: return
        for ((document,record) in journal.records(a.id,owner)) {
            val path=record["path"] as? String ?: continue
            previews=previews+((a.id+"|"+owner+"|"+path) to (record+mapOf("document" to document,"owner" to owner)))
            if(publish) save(a,document,record)
        }
    }
    fun activate(a: ServerAdapter, quiesced: Boolean, epoch: String="fixture"): Map<String,Any?> {
        check(quiesced)
        if(active && activatedOwner==a.positionOwner() && epoch==readerEpoch) return mapOf("ok" to true,"imported" to 0)
        if(readerEpoch!=epoch) openPath=null
        readerEpoch=epoch
        val count=a.importLifecycle(journal,settings,true)
        active=true
        activatedOwner=a.positionOwner()
        restorePreviews(a,true)
        return mapOf("ok" to true,"imported" to count)
    }
    private fun ensure() { if (!active) throw ServerFailure("writer-active") }
    fun needsRetry(a: ServerAdapter) = active && a.positionOwner()?.let { journal.pending(a.id,it)>0 }==true
    fun write(a: ServerAdapter, document: String, update: Map<String,Any?>): Map<String,Any?> {
        ensure()
        val fraction=number(update["percentage"]) ?: throw IllegalArgumentException("percentage")
        require(fraction.isFinite() && fraction in 0.0..1.0)
        val position=update["position"] as? String
        require(position==null || position.length<=4096)
        val intent=mapOf("percentage" to fraction,"position" to position,"capturedAt" to now())
        journal.enqueue(a.id,scope(a),document,a.positionIntent(document,intent),LifecycleQueue.PHASES.take(4).toSet())
        return drain(a)
    }
    /** A catalog intent checkpoints its native capture once before its status outbox can drain.
     * The token is account scoped by the caller and retained as source proof across restarts. */
    fun captureOnce(a: ServerAdapter, args: Map<*,*>, token: String) {
        ensure()
        require(token.length in 1..100)
        val owner=scope(a)
        if(journal.captureToken(a.id,owner,token)!=null) return
        val capture=a.captureLifecycle(args)
        journal.enqueue(a.id,owner,capture.first,capture.second,intentToken=token)
    }
    fun completedCaptures(a:ServerAdapter) = journal.completedCaptures(a.id,scope(a))
    fun notifyCapture(a:ServerAdapter,token:String) = journal.notifyCapture(a.id,scope(a),token)
    fun acknowledgeCapture(a: ServerAdapter, token: String) {
        journal.acknowledgeCapture(a.id,scope(a),token)
    }

    fun command(a: ServerAdapter, op: String, args: Map<*, *>): Map<String,Any?> {
        val started=System.nanoTime()
        try {
            if (op=="sync.activate") {
                val result=activate(a,args["quiesced"]==true,args["epoch"] as? String ?: "unknown")
                openPath=args["path"] as? String
                return result
            }
            ensure()
            val owner=scope(a)
            if (op=="sync.drain") {
                if(args["closed_path"]==openPath && openPath!=null) openPath=null
                if(args["online"]==false) return mapOf("remaining" to journal.pending(a.id,owner))
                return drain(a)
            }
            val path=args["path"] as? String
            if (path!=null && args["current"]!=false) openPath=path
            val capture=if (path!=null && op in setOf("sync.capture","sync.override","sync.pull")) a.captureLifecycle(args) else null
            val document=capture?.first ?: args["document"] as? String ?: throw IllegalArgumentException("document")
            var rec=record(a,document).toMutableMap()
            if (path!=null) rec["path"]=path
            if(capture!=null) {
                val directions=a.positionDirections()
                rec["automatic"]=args["automatic"] as? Boolean ?: directions.automatic
                rec["directions"]=mapOf("ahead" to directions.ahead,"behind" to directions.behind)
                if(args["moment"]=="open") rec["compared"]=false
            }
            val local=mapOf("percentage" to args["percentage"],"position" to args["position"],"at" to time(args["captured_at"]).takeIf { it>0 }.let { it ?: now() },"page" to args["page"],"turnAt" to args["turn_at"],"finished" to args["finished"],"released" to args["released"],"moment" to args["moment"])
            when (op) {
                "sync.verify.next" -> return a.nextSyncVerification(owner,document)
                "sync.verify.result" -> {
                    a.syncVerification(owner,document,args["key"] as? String ?: throw IllegalArgumentException("key"),args["valid"]==true,(args["page"] as? Number)?.toInt())
                    return mapOf("ok" to true)
                }
                "sync.capture", "sync.override" -> {
                    requireNotNull(capture)
                    rec["local"]=local
                    if (op=="sync.override") { rec["override"]=local; rec.remove("declinedAt"); rec.remove("declinedReset") }
                    // Durable before any transport, also while offline. Sidecar work is done by the adapter.
                    journal.enqueue(a.id,owner,document,capture.second)
                    save(a,document,rec)
                    if (args["online"]==false) return mapOf("queued" to true,"document" to document)
                    return pull(a,document,rec)+mapOf("queued" to true)
                }
                "sync.pull" -> { rec["local"]=local; save(a,document,rec); return pull(a,document,rec) }
                "sync.decide" -> return decide(a,document,rec,args)
                "sync.answer" -> {
                    val remote=map(rec["remote"])
                    if (args["token"]!=rec["token"]) return mapOf("stale" to true)
                    if (args["yes"]==true) {
                        rec["allowPush"]=false; rec["policyToken"]=rec["token"]
                        rec["marker"]=remote; rec.remove("pending")
                    } else {
                        rec["allowPush"]=false; rec["policyToken"]=rec["token"]
                        rec["declinedAt"]=remote["at"]; rec["declinedReset"]=remote["reset"]==true
                        rec.remove("pending")
                    }
                    save(a,document,rec)
                    return mapOf("move" to (args["yes"]==true),"remote" to remote,"token" to rec["token"])
                }
                else -> throw IllegalArgumentException("sync operation")
            }
        } finally { log("sync.owner.$op ms=${(System.nanoTime()-started)/1_000_000}") }
    }
    private fun pull(a: ServerAdapter, document: String, rec: MutableMap<String,Any?>): Map<String,Any?> {
        val reply=a.position(document)
        (reply["error"] as? String)?.let { throw ServerFailure(it) }
        val remote=mapOf("percentage" to reply["percentage"],"position" to reply["position"],"at" to reply["timestamp"],
            "reset" to (reply["reset"]==true),"web" to (reply["web"]==true),"label" to reply["label"]).filterValues { it!=null }
        if (remote["reset"]!=true) rec.remove("declinedReset")
        if (map(rec["remote"])!=remote) rec["token"]=java.util.UUID.randomUUID().toString()
        rec["remote"]=remote
        save(a,document,rec)
        return mapOf("document" to document,"snapshot" to projection(document,scope(a),rec))
    }
    /** Read-only preview runs on an immutable publication: no SQL, network, writes or worker wait.
     * It is the only synchronous bridge, allowing an already-known move before the first draw. */
    fun preview(adapter: String, owner: String?, args: Map<*, *>): Map<String,Any?> {
        val rec=previews[adapter+"|"+owner+"|"+args["path"]] ?: return mapOf("pending" to true)
        if (args["token"]!=rec["token"]) return mapOf("stale" to true)
        val out=decision(rec,args)
        return mapOf("decision" to out.decision,"applied" to presentation(rec,args,out,"prerender"),"remote" to rec["remote"],"token" to rec["token"],"document" to rec["document"])
    }
    private fun decision(rec: Map<String,Any?>, args: Map<*, *>): PositionPolicy.Decision {
        val remote=map(rec["remote"]); val marker=map(rec["marker"]); val local=map(rec["local"])
        val percentOnly=args["percent_only"]==true
        if((args["automatic"] ?: rec["automatic"])==false && map(rec["override"]).isEmpty()) {
            val here=number(args["page"]) ?: 0.0; val there=number(args["remote_page"])
            val tolerance=number(args["tolerance"]) ?: 1.0
            if(there==null) return PositionPolicy.Decision("push","custom-empty")
            if(kotlin.math.abs(here-there)<=tolerance) return PositionPolicy.Decision("same","custom-same")
            val turn=time(args["turn_at"] ?: local["turnAt"])
            val newer=if(turn>0) time(remote["at"])>turn || there>here && rec["compared"]!=true else there>here
            val strategy=map(rec["directions"])[if(newer) "ahead" else "behind"] ?: if(newer) "ask" else "keep"
            if(strategy=="keep") return PositionPolicy.Decision(if(newer) "hold" else "push","custom-keep")
            if(time(rec["declinedAt"])!=0L && rec["declinedAt"]==remote["at"]) return PositionPolicy.Decision(if(newer) "stay" else "push","custom-declined")
            return PositionPolicy.Decision(if(newer) "take" else "follow","custom-$strategy")
        }
        return PositionPolicy.decide(PositionPolicy.Input(number(args["page"]) ?: 0.0,number(args["remote_page"]),
            number(args["tolerance"]) ?: 1.0,time(remote["at"]),
            number(args["marker_page"])?.let { PositionPolicy.Marker(time(marker["at"]),it) },
            time(args["turn_at"] ?: local["turnAt"]),remote["reset"]==true,
            remote["web"]==true && args["same_chapter"]==true && (number(args["remote_page"]) ?: 0.0)-(number(args["marker_page"]) ?: 0.0)<=1,
            args["finished"]==true,args["released"]==true,
            if (remote["reset"]==true && rec["declinedReset"]==true) time(remote["at"]) else time(rec["declinedAt"]),
            map(rec["override"])["at"]?.let(::time),percentOnly))
    }
    private fun presentation(rec: Map<String,Any?>, args: Map<*, *>, out: PositionPolicy.Decision, moment: String): String {
        if((args["automatic"] ?: rec["automatic"])==false && out.rule.startsWith("custom-")) {
            // A prompt strategy never interrupts a scheduled reading pause. Cached silent
            // placement is safe before draw; after draw, use the approved one-draw consent.
            if(moment=="prerender" && out.rule!="custom-follow") return "no"
            if(moment=="pause" && out.rule=="custom-ask") return "no"
        }
        return PositionPolicy.apply(out.decision,moment)
    }
    private fun decide(a: ServerAdapter, document: String, rec: MutableMap<String,Any?>, args: Map<*, *>): Map<String,Any?> {
        if (args["token"]!=rec["token"]) return mapOf("stale" to true)
        val out=decision(rec,args); val moment=args["moment"] as? String ?: "reading"
        rec["compared"]=true
        if (out.dropped) rec.remove("override")
        if (out.rule=="rule7" && out.decision=="push") rec["rereadAt"]=map(rec["remote"])["at"]
        if (out.decision=="same") { rec["marker"]=rec["remote"]; rec.remove("pending") }
        val applied=presentation(rec,args,out,if(moment=="wake-local") "wake" else moment)
        if (applied=="wake") rec["pending"]=true
        rec["allowPush"]=out.decision in setOf("push","override")
        rec["policyToken"]=rec["token"]
        save(a,document,rec)
        val result=mapOf("decision" to out.decision,"applied" to applied,"remote" to rec["remote"],"token" to rec["token"],"document" to document)
        if(moment=="wake-local") return result
        val delivered=drain(a)
        return result+delivered+if(record(a,document)["token"]!=result["token"]) mapOf("stale" to true) else emptyMap()
    }
    fun drain(a: ServerAdapter): Map<String,Any?> {
        val started=System.nanoTime()
        try { return drainWindow(a,started) }
        finally { log("sync.owner.drain ms=${(System.nanoTime()-started)/1_000_000}") }
    }
    private fun drainWindow(a: ServerAdapter, started: Long): Map<String,Any?> {
        ensure(); val owner=scope(a)
        var error: String?=null
        val defaultAutomatic=a.positionDirections().automatic
        for (entry in journal.window(a.id,owner)) {
            if (entry.source!=null && !entry.retired) continue
            var checkpoint=entry.checkpoint
            try { pull(a,entry.document,record(a,entry.document).toMutableMap()) }
            catch(e: ServerFailure) { error=e.kind; break }
            for (phase in LifecycleQueue.PHASES) {
                if((System.nanoTime()-started)/1_000_000>20000) { error="retryable"; break }
                if (phase in entry.acknowledged) continue
                try {
                    check(a.positionOwner()==owner)
                    if (phase=="progress") {
                        val rec=record(a,entry.document)
                        val remote=map(rec["remote"])
                        val capture=a.lifecyclePosition(entry.payload)
                        val override=map(rec["override"])
                        val remoteFraction=number(remote["percentage"])
                        val staleOverride=override.isNotEmpty() && time(remote["at"])>time(override["at"]) && time(remote["at"])!=time(map(rec["marker"])["at"])
                        if (staleOverride) { val changed=rec.toMutableMap(); changed.remove("override"); save(a,entry.document,changed) }
                        val fraction=if(staleOverride) capture.percentage else number(override["percentage"]) ?: capture.percentage
                        val exempt=override.isNotEmpty() && !staleOverride || rec["rereadAt"]==remote["at"] && remote["at"]!=null
                        val fallback=PositionPolicy.decide(PositionPolicy.Input((fraction ?: 0.0)*100,remoteFraction?.times(100),1.0,
                            time(remote["at"]),number(map(rec["marker"])["percentage"])?.let { PositionPolicy.Marker(time(map(rec["marker"])["at"]),it*100) },
                            time(map(rec["local"])["turnAt"]),remote["reset"]==true,finished=capture.finished,released=exempt,
                            overrideAt=if(exempt) time(override["at"]) else null,percentOnly=true))
                        val custom=(rec["automatic"] ?: defaultAutomatic)==false
                        val lifecycle=map(rec["local"])["moment"] in setOf("close","sleep","suspend")
                        val allowed=if(custom && lifecycle) true else if(rec["policyToken"]==rec["token"] && number(map(rec["local"])["percentage"])==fraction) rec["allowPush"]==true
                            else custom || fallback.decision in setOf("push","override")
                        val olderThanOverride=capture.capturedAt<time(rec["lastOverrideAt"])
                        if (olderThanOverride || !allowed || !PositionPolicy.mayPush(fraction?.times(100),remoteFraction?.times(100),1.0,exempt || custom)) {
                            journal.acknowledge(entry.id,phase,checkpoint); continue
                        }
                        if (fraction!=null) {
                            val chosen=if(override.isNotEmpty() && exempt) override["position"] else capture.position
                            val sent=a.position(entry.document,mapOf("percentage" to fraction,"position" to chosen,"capturedAt" to (if (override.isNotEmpty() && exempt) override["at"] else capture.capturedAt)))
                            (sent["error"] as? String)?.let { throw ServerFailure(it) }
                            val changed=record(a,entry.document).toMutableMap()
                            if(override.isNotEmpty() && exempt) changed["lastOverrideAt"]=override["at"]
                            changed.remove("override"); changed.remove("rereadAt")
                            val committed=mapOf("at" to (sent["timestamp"] ?: now()),"percentage" to fraction,"position" to chosen)
                            changed["marker"]=committed
                            changed["remote"]=committed+mapOf("reset" to false,"web" to false,"label" to (sent["label"] ?: "this reader"))
                            changed["token"]=java.util.UUID.randomUUID().toString()
                            changed.remove("pending")
                            save(a,entry.document,changed)
                        }
                        journal.acknowledge(entry.id,phase,checkpoint)
                    } else {
                        val result=a.lifecyclePhase(entry,phase,checkpoint,openPath)
                        checkpoint=result.checkpoint
                        if (result.complete) journal.acknowledge(entry.id,phase,checkpoint) else journal.checkpoint(entry.id,checkpoint)
                    }
                } catch (e: ServerFailure) { error=e.kind; break }
                catch (_: Exception) { error="unavailable"; break }
            }
            if (error!=null) break
            val current=journal.window(a.id,owner).firstOrNull { it.id==entry.id }
            if (current!=null && current.acknowledged.size==LifecycleQueue.PHASES.size && a.lifecycleComplete(current.checkpoint)) journal.finish(entry.id)
        }
        return mapOf("remaining" to journal.pending(a.id,owner),"error" to error)
    }
}
```

### server/bookorbit/BookOrbitLibrary.kt

[server/bookorbit/BookOrbitLibrary.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitLibrary.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

import java.security.MessageDigest

/** Backend normalization and query plans for the companion's 0.12 projection worker. No network on reads. */
object BookOrbitLibrary {
    /** Cached connector response only. fetched/generated time is NOT an inclusion watermark. */
    fun readingStats(store: CacheStore): RemoteReadingStats? {
        val dashboardCachePath = "/koreader/plugin/catalog/dashboard"
        val raw = store.db().query("SELECT body FROM entries WHERE path=? ORDER BY fetched_at DESC LIMIT 1", dashboardCachePath) {
            it.bytes(0)?.let(LuaValue::parse) as? Map<*, *>
        }.firstOrNull() ?: return null
        return dashboardStats(raw)
    }
    fun dashboardStats(raw: Map<*, *>): RemoteReadingStats {
        fun count(value: Any?) = (value as? Number)?.toDouble()?.takeIf { it.isFinite() && it >= 0 && it <= Int.MAX_VALUE && it % 1.0 == 0.0 }?.toLong()
        val year = raw["readingYear"] as? Map<*, *>
        val start = (year?.get("startDate") as? String)?.let { runCatching { java.time.LocalDate.parse(it) }.getOrNull() }
        val minutes = year?.get("minutes") as? List<*>
        val days = if (start != null && minutes != null && minutes.size in 1..371 && minutes.all { count(it) != null })
            minutes.mapIndexed { i, m -> start.plusDays(i.toLong()) to count(m)!! * 60 }.toMap() else null
        val streak = raw["readingStreak"] as? Map<*, *>
        val current = count(streak?.get("currentStreak")); val best = count(streak?.get("longestStreak"))
        val goal = raw["readingGoal"] as? Map<*, *>
        val goalYear = count(goal?.get("year"))
        // finishedThisYear is a capped shelf, never a total (pinned connector service:332).
        return RemoteReadingStats(days = days, streak = current.takeIf { best != null }, bestStreak = best,
            target = count(goal?.get("goalBooks")), goalAvailable = goalYear != null && goal?.containsKey("goalBooks") == true &&
                (goal["goalBooks"] == null || count(goal["goalBooks"]) != null),
            finished = count(goal?.get("completedBooks")).takeIf { goalYear != null }, year = goalYear,
            at = (raw["generatedAt"] as? String)?.takeIf { runCatching { java.time.Instant.parse(it) }.isSuccess })
    }
    /** Reuse Copies' account-scoped file ledger. Existence checks stay on the worker. */
    fun localEntries(store: CacheStore, owner: String): List<Map<*, *>>? {
        val file = java.io.File(store.root, "copies/ask.lua")
        val ask = if (file.isFile) LuaValue.parse(file.readBytes()) as? Map<*, *> else null
        if (ask?.get("owner") != owner) return null
        return (ask["books"] as? List<*>).orEmpty().mapNotNull { it as? Map<*, *> }
    }
    fun localBooks(store: CacheStore, owner: String): Set<Long>? = localPaths(store, owner)?.keys
    fun localPaths(store: CacheStore, owner: String): Map<Long, String>? {
        val entries = localEntries(store, owner) ?: return null
        return entries.mapNotNull { b ->
            val path = b["path"] as? String ?: return@mapNotNull null
            (b["book_id"] as? Number)?.toLong()?.takeIf { java.io.File(LuaValue.utf8(path)).isFile }?.let { it to path }
        }.toMap()
    }
    fun namespace(owner: String): String = "bo:" + MessageDigest.getInstance("SHA-256").digest(owner.toByteArray()).take(12).joinToString("") { "%02x".format(it) }
    fun key(owner: String, kind: String, id: Any) = "${namespace(owner)}:$kind:$id"
    fun id(owner: String, kind: String, key: Any?): Long? {
        val prefix = "${namespace(owner)}:$kind:"
        return (key as? String)?.takeIf { it.startsWith(prefix) }?.removePrefix(prefix)?.toLongOrNull()?.takeIf { it > 0 }
    }

    /** Existing cached catalog vocabulary (BulkCatalog.selection). Residuals always run locally.
     * This is a plan, not a network request; unverified server fields are deliberately residual. */
    fun translate(f: Map<*, *>): Pair<Map<String, String>, Set<String>> {
        LibraryFilter.validate(f)
        val query = linkedMapOf<String, String>()
        val residual = f.keys.map { it.toString() }.toMutableSet()
        val status = when (f["show"]) { "unread" -> "unread"; "finished" -> "finished"; else -> null }
        // Bulk status buckets are broader than canonical statuses (e.g. abandoned).
        // Keep the local predicate even when pushing down a safe candidate bucket.
        if (status != null) query["readStatus"] = status
        for ((field, target) in listOf("author" to "author", "series" to "series")) {
            val values = f[field] as? List<*>
            if (values?.size == 1) { query[target] = values.single().toString(); residual.remove(field) }
        }
        val sort = mapOf("title" to "title", "author" to "author", "last" to "recently_read", "added" to "recently_added", "series" to "series")[f["sort"]]
        if (sort != null) { query["sort"] = sort; query["order"] = f["dir"]?.toString() ?: "asc"; residual.remove("sort"); residual.remove("dir") }
        return query to residual
    }
    /** Paged backend section identities normalized before the editor can see them. */
    fun sourceSections(store: CacheStore, owner: String, category: String, offset: Int, limit: Int): Map<String, Any?> {
        val g=store.meta("bulk_active")?.toLongOrNull()
        val saved=g != null && store.meta("bulk_complete")?.toLongOrNull()==g
        if (!saved) return mapOf("items" to emptyList<Any>(), "freshness" to mapOf("saved" to false))
        val section=when(category) { "lists" -> "smart-scopes";"collections" -> "collections";"libraries" -> "libraries";else -> "series" }
        val kind=when(category) { "lists" -> "list";"collections" -> "collection";"libraries" -> "library";else -> "series" }
        val total=store.db().query("SELECT count(*) FROM bulk_sections WHERE g=? AND section=?",g,section) { it.long(0)!! }.single()
        val rows=store.db().query("SELECT id,name,n FROM bulk_sections WHERE g=? AND section=? ORDER BY pos,id LIMIT ? OFFSET ?",g,section,limit,offset) {
            val id=it.text(0).orEmpty().removePrefix("series:")
            mapOf("src" to "$kind:${key(owner,kind,id)}", "title" to LuaValue.boundedText(it.text(1).orEmpty(),80), "count" to it.long(2))
        }
        return mapOf("items" to rows,"total" to total,"next" to (offset+rows.size).takeIf { it<total },"freshness" to mapOf("saved" to true))
    }
    fun summary(owner: String, raw: Map<*, *>, rank: Long, local: Boolean?): Map<String, Any?> {
        val id = (raw["id"] as? Number)?.toLong() ?: throw IllegalArgumentException("missing book identity")
        val status = raw["readStatus"]?.toString()
        val canonical = when (status) { null, "unread", "want_to_read" -> "unread"; "reading", "rereading", "abandoned" -> status; "read" -> "finished"; "on_hold" -> "on-hold"; else -> "unknown" }
        val series = listOfNotNull(raw["seriesName"] as? String)
        return linkedMapOf("key" to key(owner, "book", id), "title" to (raw["title"] as? String),
            "authors" to (raw["authors"] as? List<*>).orEmpty().filterIsInstance<String>(), "series" to series,
            "series_key" to (raw["seriesId"] as? Number)?.let { key(owner, "series", it.toLong()) }, "series_position" to raw["seriesIndex"]?.takeIf { it is String || it is Number },
            "status" to canonical, "status_raw" to status, "want_to_read" to (status == "want_to_read"),
            "progress" to (raw["progressPercentage"] as? Number), "last_read" to (raw["lastReadAt"] as? String), "added" to (raw["addedAt"] as? String),
            "rating" to (raw["rating"] as? Number), "pages" to (raw["pageCount"] as? Number), "tags" to (raw["tags"] as? List<*>)?.filterIsInstance<String>(), "on_device" to local,
            "rank" to rank, "formats" to (raw["formats"] as? List<*>)?.filterIsInstance<String>(), "available" to mapOf("detail" to false, "cover" to false,
                "pages" to (raw["pageCount"] is Number), "rating" to (raw["rating"] is Number), "tags" to (raw["tags"] is List<*>),
                "local" to (local != null)))
    }
}
```

### server/bookorbit/BookOrbitProjection.kt

[server/bookorbit/BookOrbitProjection.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/BookOrbitProjection.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import net.fledgewing.orbitcompanion.LibraryReadModel.Companion.MAX_ROWS
import net.fledgewing.orbitcompanion.LibraryReadModel.Companion.MAX_BYTES
import net.fledgewing.orbitcompanion.LibraryReadModel.Companion.MAX_BATCH

internal class BookOrbitProjection(private val store: CacheStore, private val clock: () -> Long = { System.currentTimeMillis()/1000 },
    private val fallbackReadingStats: (String) -> RemoteReadingStats? = { BookOrbitLibrary.readingStats(store) },
    private val accountState: () -> Map<String, Any?> = { mapOf("signedIn" to false) },
    private val accountStats: (String) -> Map<*, *>? = { null }) : ServerAdapter {
    override val id = "bookorbit"
    private var statusOverrides:Map<Long,CatalogStatusOverride> = emptyMap()
    private fun summary(owner:String,raw:Map<*,*>,rank:Long,local:Boolean?):Map<String,Any?> {
        val id=(raw["id"] as? Number)?.toLong()
        val override=id?.let(statusOverrides::get)
        return BookOrbitLibrary.summary(owner,if(override==null) raw else raw+mapOf("readStatus" to override.status),rank,local)+
            mapOf("status_note" to "Not synced".takeIf { override?.pending==true })
    }
    override fun localFiles(owner: String): List<LocalBook>? = BookOrbitLibrary.localEntries(store, owner)?.mapNotNull { entry ->
        val path = (entry["path"] as? String)?.let(LuaValue::utf8) ?: return@mapNotNull null
        val id = (entry["book_id"] as? Number)?.toLong() ?: return@mapNotNull null
        val raw = store.bookItem(id) as? Map<*, *> ?: emptyMap<Any, Any>()
        val book = summary(owner, raw, 0, true)
        LocalBook(java.io.File(path), book["status"] == "finished", entry["md5"] as? String)
    }

    override fun cachedReadingStats(owner: String): RemoteReadingStats? =
        if (store.meta("owner") == owner) fallbackReadingStats(owner) else null
    private fun freshness(saved: Boolean): Map<String, Any?> = mapOf("saved" to saved,
        "generation" to store.meta("bulk_active"), "origin" to "cached-remote", "at" to if (saved) store.meta("bulk_at")?.toLongOrNull() else null)
    private fun empty(saved: Boolean) = mapOf("items" to emptyList<Any>(), "total" to 0, "freshness" to freshness(saved), "empty" to if (saved) "No books" else "Not saved yet")
    /** Compatibility renderer input: neutral selectors in, bounded normalized display rows out.
     * CacheStore owns SQL/ranks/search and BulkCatalog owns generation materialization. */
    private fun connectorCatalog(owner: String, args: Map<*,*>): Map<String,Any?> {
        val view=args["view"] as? String ?: "books"
        val limit=((args["limit"] as? Number)?.toInt() ?: 24).coerceIn(1,24)
        val offset=((args["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
        val selection=args["selection"] as? Map<*,*> ?: emptyMap<Any,Any>()
        val names=mapOf("library" to "libraryId","collection" to "collectionId","list" to "smartScopeId",
            "series" to "seriesId","series_name" to "series","author" to "author","format" to "format",
            "status" to "readStatus","ids" to "ids","search" to "q","direction" to "order","section_filter" to "filter")
        require(selection.keys.all { it in names || it=="sort" })
        require(selection.values.all { it is String && it.length<=4096 })
        val q=selection.entries.associate { (key,value) -> (names[key] ?: "sort") to value.toString() }.toMutableMap()
        q["sort"]?.let { sort -> q["sort"]=mapOf("added" to "recently_added","updated" to "recently_updated","last" to "recently_read")[sort] ?: sort }
        q["offset"]=offset.toString();q["size"]=limit.toString()
        val reference=args["reference"]
        val endpoint=when(view) {
            "books" -> "/koreader/plugin/catalog/books"
            "book" -> {
                val id=(reference as? Number)?.toLong() ?: BookOrbitLibrary.id(owner,"book",reference)
                require(id!=null && id>0)
                "/koreader/plugin/catalog/books/$id"
            }
            "index" -> {
                val category=args["category"] as? String
                require(category in setOf("libraries","collections","lists","authors","series"))
                "/koreader/plugin/catalog/sections/"+(if(category=="lists") "smart-scopes" else category)
            }
            else -> throw IllegalArgumentException("view")
        }
        val path=if(view=="book") endpoint else endpoint+"?"+MirrorLogic.encQuery(q)
        val body=if(view=="books" && !q["q"].isNullOrBlank()) store.search(q["q"]!!,offset,limit) else
            store.read(MirrorLogic.key(owner,store.meta("catalog_server") ?: owner.substringAfter('|'),path),path,"/koreader/plugin/catalog/books/${MirrorLogic.SENTINEL}")?.body as? Map<*,*>
            ?: return empty(false)
        val raw=if(view=="book") listOf(body) else (body["items"] as? List<*>).orEmpty()
        val items=raw.take(limit).mapNotNull { it as? Map<*,*> }.map { row ->
            if(view=="index") mapOf("reference" to row["id"],"title" to (row["name"] ?: row["title"]),"count" to (row["count"] ?: row["bookCount"]),
                "series_reference" to row["seriesId"],"reading" to row["readingCount"],"finished" to row["finishedCount"])
            else summary(owner,row,0,null) + mapOf("reference" to row["id"],"cover_revision" to row["updatedAt"],
                "cover_available" to (row["hasCover"]==true),"series_reference" to row["seriesId"],
                "description" to (row["description"] as? String)?.take(2048),
                "files" to (row["files"] as? List<*>).orEmpty().take(8).mapNotNull { it as? Map<*,*> }.map { file ->
                    mapOf("reference" to file["id"],"format" to file["format"],"bytes" to (file["sizeBytes"] ?: file["size"]),"digest" to (file["fileHash"] ?: file["md5"]),"revision" to file["contentVersion"],
                        "role" to file["role"],"filename" to file["filename"],"delivery" to file["downloadVariant"],"requested_delivery" to file["requestedVariant"],"local_path" to file["devicePath"])
                })
        }
        return mapOf("items" to items,"total" to (body["total"] ?: items.size),"offset" to offset,"limit" to limit,
            "more" to (offset+items.size<((body["total"] as? Number)?.toInt() ?: items.size)),"freshness" to freshness(true))
    }
    private fun connectorHome(owner: String, args: Map<*,*>): Map<String,Any?> {
        val shelves=(args["shelves"] as? List<*>).orEmpty(); val names=(args["names"] as? List<*>).orEmpty()
        require(shelves.size<=6 && names.size<=2)
        var rows=1
        val displays=linkedMapOf<String,Any?>()
        for(raw in shelves) {
            val shelf=raw as? Map<*,*> ?: continue
            val slot=shelf["slot"] as? String ?: continue
            require(slot.length<=100)
            val limit=minOf(4,24-rows)
            if(limit<=0) break
            val result=connectorCatalog(owner,mapOf("view" to "books","selection" to shelf["selection"],"limit" to limit))
            val items=(result["items"] as? List<*>).orEmpty()
            rows+=items.size; displays[slot]=items
        }
        val labels=linkedMapOf<String,Any?>()
        for(category in names.filterIsInstance<String>()) {
            val limit=minOf(4,24-rows)
            if(limit<=0) break
            val result=connectorCatalog(owner,mapOf("view" to "index","category" to category,"limit" to limit))
            val items=(result["items"] as? List<*>).orEmpty()
            rows+=items.size;labels[category]=items.mapNotNull { (it as? Map<*,*>)?.get("title") }
        }
        val cachedDashboardEndpoint="/koreader/plugin/catalog/dashboard"
        val raw=store.read(MirrorLogic.key(owner,store.meta("catalog_server") ?: owner.substringAfter('|'),cachedDashboardEndpoint),cachedDashboardEndpoint,null)?.body as? Map<*,*>
        val goal=raw?.get("readingGoal") as? Map<*,*>
        val streak=raw?.get("readingStreak") as? Map<*,*>
        val year=raw?.get("readingYear") as? Map<*,*>
        return mapOf("shelves" to displays,"names" to labels,"row_count" to maxOf(1,rows),
            "greeting" to raw?.get("displayName"),"account_label" to raw?.get("username"),"total" to (raw?.get("totalBooks") ?: raw?.get("bookCount")),
            "goal" to mapOf("year" to goal?.get("year"),"target" to goal?.get("goalBooks"),"completed" to goal?.get("completedBooks")),
            "streak" to mapOf("current" to streak?.get("currentStreak"),"best" to streak?.get("longestStreak")),
            "activity" to mapOf("start_date" to year?.get("startDate"),"minutes" to (year?.get("minutes") as? List<*>)?.take(371)),
            "freshness" to freshness(raw!=null || store.meta("bulk_active")!=null))
    }
    private fun connectorRoot(owner:String):Map<String,Any?> {
        val catalogRootEndpoint="/koreader/plugin/catalog/root"
        val body=store.read(MirrorLogic.key(owner,store.meta("catalog_server") ?: owner.substringAfter('|'),catalogRootEndpoint),catalogRootEndpoint,null)?.body as? Map<*,*>
        val categories=(body?.get("sections") as? List<*>).orEmpty().take(24).mapNotNull { it as? Map<*,*> }.map { section ->
            val kind=section["section"] ?: section["id"]
            mapOf("kind" to if(kind=="smart-scopes") "lists" else kind,"title" to section["title"],"count" to section["count"])
        }
        return mapOf("items" to categories,"freshness" to freshness(body!=null))
    }
    override fun personalCatalog(owner: String) = projectSaved(owner, mapOf("op" to "window", "source" to "all"), true)
    override fun project(owner: String, a: Map<*, *>): Map<String, Any?> = projectSaved(owner, a, false)
    private fun projectSaved(owner: String, a: Map<*, *>, personal: Boolean): Map<String, Any?> {
        statusOverrides=CatalogWorkflow.statusOverrides(store,owner)
        if (store.meta("owner") != owner) return mapOf("error" to "unauthorized", "items" to emptyList<Any>())
        val op = a["op"]
        if(op=="account.badges") return AchievementSummary.read(store)
        if (op == "copies.state") {
            val state=CatalogWorkflow.load(java.io.File(store.root,"workflows/${BookOrbitLibrary.namespace(owner)}.lua"))
            return mapOf("pending" to (state["copies"] as? List<*>).orEmpty().size,"row_count" to 1)
        }
        if (op == "reader.finish") return FinishLogic.snapshot(store,owner,a)
        if (op == "connector.root") return connectorRoot(owner)
        if (op == "connector.home") return connectorHome(owner,a)
        if (op == "connector.catalog") return connectorCatalog(owner,a)
        if (op == "catalog.state") return CatalogPlan.status(store)
        if (op == "reader") {
            val path = a["path"] as? String ?: return empty(false)
            val entry = BookOrbitLibrary.localEntries(store, owner)?.firstOrNull { it["path"] == path }
                ?: return empty(false)
            val id = (entry["book_id"] as? Number)?.toLong() ?: return empty(false)
            val result = project(owner, a + mapOf("op" to "book", "key" to BookOrbitLibrary.key(owner, "book", id)))
            val current = (a["native_progress"] as? Number)?.toDouble()?.takeIf { it.isFinite() && it in 0.0..1.0 }
            val book = (result["items"] as? List<*>)?.singleOrNull() as? Map<*, *>
            return if (current != null && book != null) result + mapOf("items" to listOf(book +
                mapOf("progress" to current * 100, "progress_origin" to "local-reader"))) else result
        }
        if (op == "cover.reference") {
            val reference=a["reference"] as? String ?: return mapOf("error" to "missing")
            require(reference.length<=4096)
            val saved=store.meta("cover_ref_"+MirrorLogic.hash(reference))?.let { LuaValue.parse(it.toByteArray(Charsets.ISO_8859_1)) } as? Map<*,*>
            val path=if (saved?.get("reference")==reference) (saved["local_path"] as? String)?.let(LuaValue::utf8) else null
            return mapOf("local_path" to path?.takeIf { java.io.File(it).isFile }?.let(LuaValue::str),
                "stale" to (saved?.get("stale")==true),"freshness" to freshness(path!=null && java.io.File(path).isFile))
        }
        if (op == "cover") {
            val id = BookOrbitLibrary.id(owner,"book",a["key"]) ?: return mapOf("error" to "missing")
            val path = store.meta("cover_file_$id")?.let(LuaValue::utf8)
            val file = path?.let { java.io.File(it) }
            return mapOf("local_path" to file?.takeIf { it.isFile }?.path?.let(LuaValue::str),
                "stale" to (store.meta("cover_stale_$id") != null), "freshness" to freshness(file?.isFile == true))
        }
        if (op == "account.state") return accountState()
        if (op == "capabilities") {
            val remote = fallbackReadingStats(owner)
            val a = accountStats(owner).orEmpty()
            val server = accountState()
            val cachedDetail=(server["catalog"] as? Map<*,*>)?.get("cachedDetail")==true
            val managed = server["owner"] == owner
            val opds = (server["opds"] as? Map<*, *>)?.get("available") == true
            val sync = (server["sync"] as? Map<*, *>)?.get("available") == true
            return mapOf("collections" to (!managed || cachedDetail), "catalog" to (!managed || opds || cachedDetail), "detail" to (!managed || cachedDetail), "download" to opds,
                "lists" to mapOf("read" to (!managed || cachedDetail), "save" to false), "progress" to mapOf("read" to (!managed || sync || cachedDetail), "write" to sync, "syncCurrent" to (!managed || cachedDetail)),
                "status" to mapOf("read" to true, "write" to ((server["catalog"] as? Map<*,*>)?.get("canWriteStatus")==true)), "ratings" to mapOf("read" to true, "write" to false),
                "account" to server,
                "stats" to mapOf("days" to (a["days"] != null || remote?.days != null), "streak" to (remote?.streak != null),
                    "hours" to (a["hours"] != null), "sessions" to (a["sessions"] != null),
                    "goal" to (a["goal"] != null || remote?.goalAvailable == true),
                    "finished" to (a["finished"] != null || remote?.finished != null),
                    "yearReview" to false, "activityDetails" to false, "celebrations" to false),
                "retainedFinishedYears" to true,"retainedSeriesNext" to true,"readingStats" to true, "wantToRead" to true, "customFields" to false, "onDevice" to true,
                "series" to mapOf("read" to true, "downloadNext" to opds),
                "jobs" to mapOf("refresh" to BookOrbitLibrary.key(owner, "job", "refresh").takeIf { !managed || (server["catalog"] as? Map<*,*>)?.get("canRefresh")==true }),
                "limits" to mapOf("rows" to MAX_ROWS, "bytes" to MAX_BYTES, "batch" to MAX_BATCH))
        }
        val requestedSource=a["source"] as? Map<*,*>
        if(op in setOf("window","counts","facets","groups") && requestedSource?.get("kind")=="finished-year") {
            val year=if(requestedSource["key"]=="current") java.time.Instant.ofEpochSecond(clock()).atZone(java.time.ZoneId.systemDefault()).year else requestedSource["key"].toString().toIntOrNull() ?: throw IllegalArgumentException("invalid year")
            return FinishedYears.window(store,owner,year,a)
        }
        if(op in setOf("window","counts","facets","groups") && a["source"]=="series-next") return UpNextSelection.window(store,owner,a,clock())
        if (op == "sources") {
            val category=a["category"] as? String ?: "builtin"
            require(category in setOf("builtin","lists","series","authors","collections","libraries"))
            val offset=((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val limit=((a["limit"] as? Number)?.toInt() ?: 6).coerceIn(1,6)
            if (category=="lists" && a["allow_lists"]==false || category=="collections" && a["allow_collections"]==false) return empty(true)
            if (category in setOf("lists","series","collections","libraries")) return BookOrbitLibrary.sourceSections(store,owner,category,offset,limit)
            if (category=="authors") {
                val page=project(owner,mapOf("op" to "facets","source" to "library/all","field" to "author","offset" to offset,"limit" to limit))
                val rows=(page["items"] as? List<*>).orEmpty().map { raw ->
                    val row=raw as Map<*,*>
                    mapOf("src" to "author:${row["value"]}","title" to LuaValue.boundedText(LuaValue.utf8(row["label"].toString()),80),"count" to row["count"])
                }
                return page + mapOf("items" to rows,"total" to page["option_total"])
            }
            val definitions=listOf(Triple("custom","Custom filter","library/all"),Triple("recent","Recently added","recently-added"),
                Triple("wtr","Want to read","want-to-read"),Triple("reading","Reading now","reading"),
                Triple("finished","All finished","finished"),Triple("device","On this device","on-device"),Triple("pickup","Pick back up","pick-back-up"),Triple("upnext","Up next in series","series-next"),Triple("unopened","Unopened on this reader","unopened"))
                .filter { (src,_,_) -> !(src=="wtr" && a["allow_wtr"]==false || src=="device" && a["allow_device"]==false) }
            val builtins=definitions.map { (src,title,source) ->
                val count=if(src=="unopened") emptyMap() else project(owner,mapOf("op" to "counts","source" to source,"exclude_current" to (src=="reading")))
                mapOf("src" to src,"title" to title,"default_sort" to 0.takeIf { src in setOf("pickup","upnext","unopened") },"count" to if ((count["freshness"] as? Map<*,*>)?.get("saved")==true) count["total"] else null)
            }
            val options=builtins+FinishedYears.options(store,owner,clock())
            val rows=options.drop(offset).take(limit)
            return mapOf("items" to rows,"total" to options.size,"next" to (offset+rows.size).takeIf { it<options.size },
                "freshness" to freshness(store.meta("bulk_active")!=null))
        }
        if (op == "collections") {
            val g=store.meta("bulk_active")?.toLongOrNull() ?: return empty(false)
            if(store.meta("bulk_complete")?.toLongOrNull()!=g) return empty(false)
            val limit=((a["limit"] as? Number)?.toInt() ?: 6).coerceIn(1,6)
            val offset=((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val rows=store.db().query("SELECT id,name,n FROM bulk_sections WHERE g=? AND section='collections' ORDER BY pos LIMIT ? OFFSET ?",g,limit+1,offset) {
                mapOf("key" to BookOrbitLibrary.key(owner,"collection",it.text(0) ?: ""),"title" to LuaValue.boundedText(it.text(1) ?: "",80),"count" to it.long(2))
            }
            return mapOf("items" to rows.take(limit),"next" to (offset+limit).takeIf { rows.size>limit },"freshness" to freshness(true))
        }
        if (op == "lists") {
            val g = store.meta("bulk_active")?.toLongOrNull() ?: return empty(false)
            if (store.meta("bulk_complete")?.toLongOrNull() != g) return empty(false)
            val limit = ((a["limit"] as? Number)?.toInt() ?: 8).coerceIn(1, MAX_ROWS)
            val offset = ((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val rows = store.db().query("SELECT id,name,n FROM bulk_sections WHERE g=? AND section='smart-scopes' ORDER BY pos LIMIT ? OFFSET ?", g, limit, offset) {
                mapOf("key" to BookOrbitLibrary.key(owner, "list", it.text(0) ?: ""), "title" to it.text(1), "count" to it.long(2))
            }
            return mapOf("items" to rows, "freshness" to freshness(true))
        }
        if (op == "job") {
            require(a["key"] == BookOrbitLibrary.key(owner, "job", "refresh"))
            val states = store.db().query("SELECT state,count(*) FROM jobs GROUP BY state") { (it.long(0) ?: 0) to (it.long(1) ?: 0) }.toMap()
            return mapOf("key" to a["key"], "pending" to (states[0L] ?: 0), "done" to (states[1L] ?: 0), "failed" to (states[2L] ?: 0), "freshness" to freshness(true))
        }
        if (op in setOf("book", "progress", "status")) {
            val id = BookOrbitLibrary.id(owner, "book", a["key"]) ?: return mapOf("error" to "missing")
            val raw = store.bookItem(id) as? Map<*, *> ?: return mapOf("error" to "missing", "freshness" to freshness(false))
            val summary = summary(owner, raw, 0, null).toMutableMap()
            if (op == "book") {
                val entry = BookOrbitLibrary.localEntries(store, owner)?.firstOrNull { (it["book_id"] as? Number)?.toLong() == id }
                summary["stats"] = ReaderBookStats.read(store.root, entry)
            }
            val detail = store.detail(id)
            if (op == "book" && detail?.first is Map<*, *>) {
                val d = detail.first as Map<*, *>
                summary["description"] = (d["description"] as? String)?.let(LuaValue::utf8)?.replace(Regex("<[^>]*>"), "")?.take(2048)?.let(LuaValue::str)
                summary["files"] = (d["files"] as? List<*>)?.mapNotNull { it as? Map<*, *> }?.map { f ->
                    mapOf("key" to (f["id"] as? Number)?.let { BookOrbitLibrary.key(owner, "file", it.toLong()) }, "format" to (f["format"] as? String), "bytes" to (f["size"] as? Number), "revision" to (f["contentVersion"] as? String))
                }
                summary["available"] = (summary["available"] as? Map<*, *>).orEmpty() + mapOf("detail" to true, "cover" to false)
            }
            return when (op) {
                "progress" -> mapOf("key" to a["key"], "progress" to summary["progress"], "last_read" to summary["last_read"], "freshness" to freshness(true))
                "status" -> mapOf("key" to a["key"], "status" to summary["status"], "status_raw" to summary["status_raw"], "freshness" to freshness(true))
                else -> mapOf("items" to listOf(summary), "freshness" to freshness(true), "detail_at" to detail?.second)
            }
        }
        require(op == "series.preview" || op == "series" || op == "groups" || op == "window" || op == "counts" || op == "facets" || op == "library.summary")
        val f = a["query"] as? Map<*, *> ?: emptyMap<Any, Any>()
        BookOrbitLibrary.translate(f) // validates; same plan is available to future remote checks
        val source = if (op == "library.summary") "library/all" else if (op in setOf("series","series.preview")) mapOf("kind" to "series", "key" to a["key"]) else a["source"]
        val kind = if (source is String) source else (source as? Map<*, *>)?.get("kind") as? String
        val sourceKey = (source as? Map<*, *>)?.get("key")
        require(kind in setOf("library/all", "all", "reading", "want-to-read", "recently-added", "finished", "pick-back-up", "on-device", "list", "collection", "library", "series", "author", "search", "selection"))
        val activeGeneration = store.meta("bulk_active")?.toLongOrNull() ?: return empty(false)
        val completeGeneration=store.meta("bulk_complete")?.toLongOrNull()
        val incomplete=completeGeneration!=activeGeneration
        if(op=="series.preview" && incomplete) return mapOf("error" to "incomplete","items" to emptyList<Any>(),"row_count" to 1)
        val seriesContext=kind=="series" || op=="groups" && f["group"]=="series"
        val g=if(seriesContext && incomplete) completeGeneration ?: return empty(false) else activeGeneration
        // Secondary contexts are not complete at base publication; never turn an unknown source into an empty list.
        if (kind in setOf("list", "collection", "library") && incomplete) return empty(false)

        val localPaths = BookOrbitLibrary.localPaths(store, owner)
        val local = localPaths?.keys
        if ((a["field"] == "where" || kind == "on-device" || f["where"] in setOf("on-device", "server-only")) && local == null) return empty(false)
        val membership = when (kind) {
            "selection" -> {
                val selection=(source as? Map<*,*>)?.get("selection") as? Map<*,*> ?: emptyMap<Any,Any>()
                val selected=linkedMapOf<Long,Map<*,*>>()
                var offset=0
                while(true) {
                    val window=connectorCatalog(owner,mapOf("view" to "books","selection" to selection,"offset" to offset,"limit" to 24))
                    if((window["freshness"] as? Map<*,*>)?.get("saved")!=true) return empty(false)
                    val rows=(window["items"] as? List<*>).orEmpty()
                    for(raw in rows) {
                        val b=raw as? Map<*,*> ?: continue
                        (b["reference"] as? Number)?.toLong()?.let { selected[it]=emptyMap<Any,Any>() }
                    }
                    if(rows.isEmpty() || window["more"]!=true) break
                    offset+=rows.size
                }
                selected
            }
            "list", "series", "collection", "library" -> {
                val id = BookOrbitLibrary.id(owner, kind, sourceKey) ?: return mapOf("error" to "missing")
                val section = when(kind) { "list" -> "smart-scopes"; "collection" -> "collections";"library" -> "libraries"; else -> "series" }
                val exists = store.db().query("SELECT 1 FROM bulk_sections WHERE g=? AND section=? AND id=? LIMIT 1", g, section, if (kind == "series") "series:$id" else id.toString()) { true }.isNotEmpty()
                if (!exists) return mapOf("error" to "missing")
                store.db().query("SELECT id,context FROM bulk_members WHERE g=? AND kind=? AND value=?", g, when(kind) { "list" -> "smartScopeId"; "collection" -> "collectionId";"library" -> "libraryId"; else -> "seriesId" }, id.toString()) {
                    it.long(0)!! to (it.bytes(1)?.let(LuaValue::parse) as? Map<*, *>).orEmpty()
                }.toMap()
            }
            else -> null
        }
        val filter = f.entries.associate { it.key.toString() to it.value }.toMutableMap()
        val sourceFilter = mutableMapOf<String, Any?>()
        val excludeCurrent=a["exclude_current"]==true || kind=="pick-back-up"
        when (kind) {
            "reading" -> { sourceFilter["show"] = "reading"; if (filter["sort"] == null) { filter["sort"] = "last"; filter["dir"] = "desc" } }
            "pick-back-up" -> { sourceFilter["show"]="reading";if(filter["sort"]==null) { filter["sort"]="last";filter["dir"]="asc" } }
            "want-to-read" -> sourceFilter["wtr"] = true
            "finished" -> sourceFilter["show"] = "finished"
            "recently-added" -> if (filter["sort"] == null) { filter["sort"] = "added"; filter["dir"] = "desc" }
            "author" -> { require(sourceKey is String); sourceFilter["author"] = listOf(sourceKey) }
            "on-device" -> sourceFilter["where"] = "on-device"
            "series" -> if (filter["sort"] == null) filter["sort"] = "series"
            "search" -> if (filter["sort"] == null) filter["sort"] = "match"
        }
        val facet = if (op == "facets" && a["field"] != null) LibraryFacets(a["field"].toString(), filter, clock()) else null
        val selected = ArrayList<Map<String, Any?>>()
        // Bounded DB chunks; parsing, filter fallback, joins, sort and counts stay off KOReader.
        var current: Map<String, Any?>? = null
        val currentOrder=LibraryFilter.comparator(mapOf("sort" to "last","dir" to "desc"))
        var after = -1L
        while (true) {
            val batch = store.db().query("SELECT id,item FROM bulk_books WHERE g=? AND id>? ORDER BY id LIMIT 256", g, after) { it.long(0)!! to it.bytes(1)!! }
            if (batch.isEmpty()) break
            for ((id, bytes) in batch) {
                val raw = LuaValue.parse(bytes) as? Map<*, *> ?: continue
                val context = membership?.get(id).orEmpty()
                val enriched = raw.entries.associate { it.key to it.value } + context
                val b = summary(owner, enriched, (context["_booksyncRank"] as? Number)?.toLong() ?: id, local?.contains(id)).toMutableMap()
                b["local_path"] = localPaths?.get(id)
                val q = f["q"]?.toString()?.let(LuaValue::utf8)?.lowercase(java.util.Locale.ROOT).orEmpty()
                val title = b["title"]?.toString()?.let(LuaValue::utf8)?.lowercase(java.util.Locale.ROOT).orEmpty()
                b["match"] = when { title == q -> 0; title.startsWith(q) -> 1; q in title -> 2; else -> 3 }
                if (excludeCurrent && kind in setOf("reading","pick-back-up") && LibraryFilter.matches(b,mapOf("show" to "reading")) &&
                    (current==null || currentOrder.compare(b,current!!)<0)) current=b.toMap()
                if(kind=="pick-back-up" && (b["last_read"]==null || (b["last_read"] as? String)?.isBlank()==true)) {
                    b["last_read"]=null // the shared comparator keeps unknowns after dated rows
                    b["status_note"]=(b["status_note"] as? String)?.let { "$it; last read unknown" } ?: "Last read unknown"
                }
                if ((membership == null || id in membership) && LibraryFilter.matches(b, sourceFilter)) {
                    facet?.include(b)
                    if (LibraryFilter.matches(b, filter)) selected.add(b)
                }
            }
            after = batch.last().first
        }
        if (excludeCurrent && kind in setOf("reading","pick-back-up") && current!=null) {
            selected.removeAll { it["key"]==current!!["key"] }
            facet?.include(current!!,-1)
        }
        if(op=="series.preview") {
            if(incomplete || local==null) return mapOf("error" to "incomplete","items" to emptyList<Any>(),"row_count" to 1)
            val currentKey=localPaths.entries.firstOrNull { it.value==a["open_path"] }?.key?.let { BookOrbitLibrary.key(owner,"book",it) }
            val plan=SeriesDownloadPlan.select(selected,((a["count"] as? Number)?.toInt() ?: 3),currentKey,a["start_key"] as? String,CatalogTransfers.activeKeys(store.root,owner))
            val rows=plan.books.map { b ->
                val id=BookOrbitLibrary.id(owner,"book",b["key"])!!
                val d=store.detail(id)?.first as? Map<*,*>
                val files=(d?.get("files") as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }.filter { CopiesLogic.pick(listOf(it),it["id"])!=null }
                mapOf("key" to b["key"],"title" to b["title"],"number" to b["series_position"],"bytes" to files.singleOrNull()?.get("size"))
            }
            val fingerprint=LuaValue.encode(mapOf("g" to g,"series" to sourceKey,"anchor" to plan.anchor,"keys" to rows.map { it["key"] }))
            val token=java.security.MessageDigest.getInstance("SHA-256").digest(fingerprint).joinToString("") { "%02x".format(it) }
            return mapOf("items" to rows,"token" to token,"earlier_key" to plan.earlier?.get("key"),"earlier_title" to plan.earlier?.get("title"),"row_count" to (1+rows.size),"freshness" to freshness(true))
        }
        val total = selected.size
        if (op == "facets") {
            val offset = ((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val limit = ((a["limit"] as? Number)?.toInt() ?: MAX_ROWS).coerceIn(1, MAX_ROWS)
            return (facet?.page(offset, limit) ?: mapOf("items" to emptyList<Any>())) + mapOf("total" to total, "freshness" to freshness(true))
        }
        if (op == "library.summary") {
            // Root counts are known only after every secondary index is published.
            val roots=if(incomplete) emptyMap<String,Long>() else store.db().query(
                "SELECT section,count(*) FROM bulk_sections WHERE g=? AND section IN ('libraries','authors','series','collections','smart-scopes') GROUP BY section",g) { it.text(0)!! to it.long(1)!! }.toMap()
            val browse=mapOf("complete" to !incomplete)+listOf("libraries","authors","series","collections","lists").associateWith { name ->
                if(incomplete) null else roots[if(name=="lists") "smart-scopes" else name] ?: 0L
            }
            return mapOf("total" to total,"in_progress" to selected.count { it["status"] in setOf("reading","rereading") },
                "on_device" to local?.let { selected.count { b -> b["local_path"] != null } },"browse" to browse,
                "coverage" to if(incomplete) "Catalog indexes updating" else "Saved catalog indexes","freshness" to freshness(true))
        }
        val counts = selected.groupingBy { it["status"].toString() }.eachCount()
        if (op == "counts") return mapOf("total" to total, "statuses" to counts, "freshness" to freshness(true))
        if (op == "series" || op == "groups") {
            if (op == "groups") require(filter["group"] in setOf("series", "author"))
            val offset = ((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
            val limit = ((a["limit"] as? Number)?.toInt() ?: 12).coerceIn(5, MAX_ROWS)
            val result = if (op == "groups") SeriesPresentation.groups(selected, filter, offset, limit,
                ((a["preview"] as? Number)?.toInt() ?: 3).coerceIn(1,9), ((a["group_limit"] as? Number)?.toInt() ?: limit/4).coerceIn(1,12)) else {
                val id = BookOrbitLibrary.id(owner, "series", sourceKey)!!
                val title = store.db().query("SELECT name FROM bulk_sections WHERE g=? AND section='series' AND id=?", g, "series:$id") { it.text(0)?.let(LuaValue::str) }.firstOrNull()
                SeriesPresentation.series(selected, title, offset, limit)
            }
            val projected = if (op == "groups" && filter["group"] == "series") {
                val rows = (result["items"] as List<*>).map { raw ->
                    @Suppress("UNCHECKED_CAST") val row = raw as Map<String,Any?>
                    val key = row["series_key"]
                    if (key == null) row else {
                        val series = project(owner, mapOf("op" to "series","key" to key,"limit" to 5))
                        row + mapOf("dots" to series["dots"],"dot_caption" to series["dot_caption"])
                    }
                }
                result + mapOf("items" to rows)
            } else result
            return projected + mapOf("membership_incomplete" to incomplete,"freshness" to (freshness(true)+mapOf("stale" to incomplete)))
        }
        // Internal worker input only; UI window requests keep their original row cap.
        if (personal) return mapOf("items" to selected, "freshness" to freshness(true))
        selected.sortWith(LibraryFilter.comparator(filter))
        val offset = ((a["offset"] as? Number)?.toInt() ?: 0).coerceAtLeast(0)
        val limit = ((a["limit"] as? Number)?.toInt() ?: MAX_ROWS).coerceIn(1, MAX_ROWS)
        val window = selected.drop(offset).take(limit).map { it + ("group" to LibraryFilter.group(it, filter)) }
        return mapOf("items" to window, "total" to total, "offset" to offset, "next" to (offset + window.size).takeIf { it < total },
            "freshness" to freshness(true), "local_coverage" to if (local == null) "not-saved" else "tracked-files", "empty" to if (total == 0) "No books" else null)
    }
}
```

### server/bookorbit/CatalogPlan.kt

[server/bookorbit/CatalogPlan.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogPlan.kt#L1)

```kotlin
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*

/** Finite, non-search browse space from shared/fixtures/catalog/sections.json (P passes it in
 * the plan). Expansion runs on the companion writer, after the fresh section indexes land.
 * Screen size, page, offset, grid/list and letter jumps are windows of the same identity. */
class CatalogPlan(private val plan: CacheWorker.Plan) {
    private val catalog = plan.m["catalog"] as? Map<*, *> ?: emptyMap<String, Any?>()
    private fun values(key: String) = (catalog[key] as? List<*>)?.filterIsInstance<String>().orEmpty()

    private val limits = catalog["local_limits"] as? Map<*, *> ?: emptyMap<String, Any?>()
    val recentScanSize get() = (limits["not_on_device_scan_pages"] as? Number)?.toInt()?.times((limits["not_on_device_scan_size"] as? Number)?.toInt() ?: 100) ?: 500
    val absentLimit get() = (limits["not_on_device_max_ids"] as? Number)?.toInt() ?: 200

    fun sectionPaths(): Sequence<String> = sequence {
        for (section in listOf("authors", "series")) {
            for (sort in values("section_sorts")) for (filter in listOf("") + values("section_filters")) {
                val q = linkedMapOf<String, String>()
                if (sort != "name") q["sort"] = sort
                if (filter.isNotEmpty()) q["filter"] = filter
                yield(path("/koreader/plugin/catalog/sections/$section", q))
            }
        }
    }

    /** Every sort/direction/status/format/library/device combination offered by the book sheet.
     * Authors open in series order too; their page has no sheet, but legacy controls do. */
    fun bookPaths(base: String, libraries: List<String>, deviceIds: String?): Sequence<String> = sequence {
        if (catalog.isEmpty()) return@sequence
        val (endpoint, query) = MirrorLogic.splitPath(base)
        val scope = MirrorLogic.parseQuery(query).also {
            listOf("page", "size", "offset", "sort", "order", "buckets", "readStatus", "format").forEach(it::remove)
        }
        val series = "seriesId" in scope || "series" in scope
        val sorts = if (series) values("series_sorts") else (values("book_sorts") + values("list_sorts")).distinct()
        val libraryOptions = if (series) listOf(scope["libraryId"].orEmpty()) else (listOf(scope["libraryId"].orEmpty()) + libraries).distinct()
        val formats = if (series) listOf("") else listOf("") + values("formats")
        val devices = (listOf(scope["ids"].orEmpty()) + listOfNotNull(deviceIds)).distinct()
        for (sort in sorts) for (order in values("orders")) for (status in listOf("") + values("read_statuses")) {
            for (library in libraryOptions) for (format in formats) for (ids in if (series) listOf(scope["ids"].orEmpty()) else devices) {
                val q = LinkedHashMap(scope)
                q["sort"] = sort; q["order"] = order
                if (status.isNotEmpty()) q["readStatus"] = status
                if (library.isNotEmpty()) q["libraryId"] = library
                if (format.isNotEmpty()) q["format"] = format
                if (ids.isNotEmpty()) q["ids"] = ids
                // Both supported and legacy request shapes are browsable; cache keys include buckets.
                yield(path(endpoint, q))
                if (sort == "title" || sort == "author") { q["buckets"] = "1"; yield(path(endpoint, q)) }
            }
        }
    }

    private fun path(endpoint: String, q: Map<String, String>): String =
        endpoint + MirrorLogic.encQuery(q).let { if (it.isEmpty()) "" else "?$it" }

    /** Stable labels for the end-of-run audit, independent of ids and query ordering. */
    companion object {
        fun operation(action:String,state:Map<String,Any?>,limit:Long?,manual:Boolean,now:Long,last:Long):String? {
            require(action in setOf("full","resume","refresh","incremental","covers"))
            if (!manual && state["stopped"]==true) return null
            if (!manual && ((state["failures"] as? Number)?.toLong() ?: 0L) >= 5L) return null
            if (!manual && now < ((state["retry_at"] as? Number)?.toLong() ?: 0L)) return null
            val left=(state["left"] as? Number)?.toLong() ?: 0L
            if(left>0 && state["op"]=="full") {
                val blocked=((state["limit_note"] as? Map<*,*>)?.get("limit") as? Number)?.toLong()
                return if(manual || blocked==null || limit==null || limit>blocked) "resume" else null
            }
            if(action=="resume") return null
            if(state["why"]=="failed") return "Refresh paused: couldn't save your books. Try Full refresh again."
            val at=(state["at"] as? Number)?.toLong() ?: 0L
            if(action=="incremental" && (at<=0 || now-last<900)) return null
            return if(action=="refresh") if(at>0) "revalidate" else "full" else action
        }

        /** Account-scoped durable recovery; reconnects cannot bypass the cooldown or cap. */
        fun recordOutcome(store: CacheStore, why: String, now: Long) = store.transaction {
            if (why == "finished" || why == "stopped") {
                store.setMeta("catalog_failures", null); store.setMeta("catalog_retry_at", null)
                store.setMeta("catalog_failure_reason", null)
                store.setMeta("catalog_stopped",if(why=="stopped") 1L else null)
                if(why=="finished") store.setMeta("catalog_finished_at", now)
            } else {
                val failures = minOf(5L, (store.meta("catalog_failures")?.toLongOrNull() ?: 0L) + 1L)
                store.setMeta("catalog_failures", failures)
                store.setMeta("catalog_retry_at", now + minOf(3600L, 60L * (1L shl (failures.toInt() - 1))))
                store.setMeta("catalog_failure_reason", when (why) {
                    "storage limit" -> "storage is full"
                    "failed" -> "couldn't save your books"
                    "unreachable" -> "can't reach your server"
                    else -> "your server couldn't finish the refresh"
                })
            }
        }

        fun recovery(store: CacheStore, running: Boolean, resumable:Boolean=true): Map<String, Any?> {
            val failures = store.meta("catalog_failures")?.toLongOrNull() ?: 0L
            val reason = store.meta("catalog_failure_reason")
            val retryAt=store.meta("catalog_retry_at")?.toLongOrNull()
            val stopped=store.meta("catalog_stopped")=="1"
            val retry=if(!stopped && resumable && store.meta("run_op")=="full" && failures in 1L..4L && reason!="storage is full") retryAt else null
            return mapOf("failures" to failures, "retry_at" to retry, "stopped" to stopped,
                "pause_label" to if(stopped) "Refresh paused. Try Full refresh again." else if (!running && reason != null) "Refresh paused: $reason. " +
                    (if (retry!=null) "Trying again at ${timeLabel(retry)}." else "Try Full refresh again.") else null)
        }

        private fun timeLabel(at:Long)=java.text.SimpleDateFormat("HH:mm",java.util.Locale.getDefault()).format(java.util.Date(at*1000))

        fun display(state:Map<String,Any?>):String {
            (state["pause_label"] as? String)?.let { return it }
            if(state["why"]=="failed") return "Refresh paused: couldn't save your books. Try Full refresh again."
            val at=(state["at"] as? Number)?.toLong()
            if(state["why"]=="finished" && at!=null) return "Full refresh done at ${timeLabel(at)}"
            val pct=(state["pct"] as? Number)?.toLong()?.coerceIn(0,100) ?: 0L
            val eta=(state["eta_s"] as? Number)?.toLong() ?: 0L
            return "Full refresh · $pct%" + if(eta>0) " · about ${maxOf(1L,(eta+30)/60)} min left" else ""
        }

        /** Status contains no protocol data or credentials, and is one budgeted display row. */
        fun status(store: CacheStore): Map<String,Any?> {
            val file=java.io.File(store.root,"mirror/status.lua")
            val saved=if(file.isFile && file.length()<=16384) runCatching { LuaValue.parse(file.readBytes()) as? Map<*,*> }.getOrNull().orEmpty() else emptyMap<Any,Any>()
            // Existing bulk checkpoints are retained only with their matching private plan.
            val checkpointOwner=saved["owner"] ?: run {
                val plan=java.io.File(store.root,"mirror/plan.lua")
                if(plan.isFile && plan.length()<=131072) (runCatching { LuaValue.parse(plan.readBytes()) }.getOrNull() as? Map<*,*>)?.get("owner") else null
            }
            val raw=if(checkpointOwner!=null && checkpointOwner==store.meta("owner") && saved["engine"]=="bulk") saved else emptyMap<Any,Any>()
            val fields=listOf("run","running","beat","op","at","done","total","left","pct","rate","eta_s","skipped","errors","covers","cover_total","limit_note","revalidating","bytes","started_at","why","phase","phase_done","phase_total","phase_eta_s","failures","retry_at","pause_label","notice_label","stopped")
            val result=fields.associateWith { raw[it] }.toMutableMap()
            // The status file may predate a crash or an accepted retry. SQLite owns the budget.
            result.putAll(recovery(store, raw["running"] == true, ((raw["left"] as? Number)?.toLong() ?: 0)>0))
            if(result["why"]=="finished") result["at"]=store.meta("catalog_finished_at")?.toLongOrNull() ?: result["at"]
            result["notice_label"]=display(result)
            val at=(raw["at"] as? Number)?.toLong()?.takeIf { it>0 }
            result["saved_label"]=if(at==null) "Not saved for offline yet (hold refresh for a Full refresh)" else
                "Saved for offline · "+java.text.SimpleDateFormat("EEE HH:mm",java.util.Locale.getDefault()).format(java.util.Date(at*1000))+
                    (if(raw["limit_note"]!=null) " · storage limit reached" else "")
            result["row_count"]=1L
            return result
        }

        // Protocol inventory stays in this adapter. CatalogPlanTest verifies the shared source.
        val inventory: Map<*, *> by lazy { LuaValue.fromJson(INVENTORY) as Map<*, *> }
        private const val INVENTORY = """{
  "schema": 1,
  "source_sha256": {
    "catalog": "44268faca149407f0a5bf5e37f733ded03af63d81669b3bef0e92e03458195ef",
    "catalog_board": "9b15c2a8db85e0be7d68f95faf886dcb82eed8bbea1d4b1b5ae4c6911acd2470",
    "catalog_lists": "06cba6b3e3ba56338f0ea899ab369f9efac428c4ef21b92527cb34c9558a45f1",
    "catalog_dashboard": "721ecd6ed4553460e08a175a30c6053816a879b95a7064c14f69f636485cad10",
    "catalog_util": "5842c592af18d716e3cadeb4d0d6ef11c47113e6edaf0cb5b432943c009aeb75",
    "dashboard_sections": "90bbb02b9d99033b4fe9b55d2c9dc04a3f00626d4335c0fda6f008f98b8f58bf",
    "api": "5055593ddaa37831c8cc8b696ef7c9f4cdaf127166540368aa6ecdd5d87acfe1"
  },
  "root_sections": [
    "continue-reading",
    "recent",
    "libraries",
    "collections",
    "smart-scopes",
    "authors",
    "series",
    "all-books"
  ],
  "root_books": {
    "continue-reading": {
      "sort": "recently_read",
      "readStatus": "reading"
    },
    "recent": {
      "sort": "recently_added"
    },
    "all-books": {
      "sort": "title"
    }
  },
  "sections": [
    "libraries",
    "collections",
    "smart-scopes",
    "authors",
    "series"
  ],
  "selectors": {
    "libraries": [
      "libraryId"
    ],
    "collections": [
      "collectionId"
    ],
    "smart-scopes": [
      "smartScopeId"
    ],
    "authors": [
      "author"
    ],
    "series": [
      "seriesId",
      "series"
    ]
  },
  "home_books": {
    "recently-added": {
      "sort": "recently_added"
    },
    "pick-back-up": {
      "readStatus": "reading",
      "sort": "recently_read",
      "order": "asc"
    },
    "finished": {
      "readStatus": "finished",
      "sort": "recently_read"
    },
    "in-progress": {
      "sort": "recently_read",
      "readStatus": "reading"
    },
    "random": {
      "sort": "title"
    }
  },
  "dashboard_sections": [
    "want-to-read",
    "up-next-in-series"
  ],
  "book_sorts": [
    "title",
    "author",
    "recently_added",
    "recently_updated",
    "recently_read",
    "series"
  ],
  "list_sorts": [
    "title",
    "author",
    "series",
    "recently_added",
    "recently_read"
  ],
  "series_sorts": [
    "series",
    "published",
    "title",
    "recently_read",
    "recently_added"
  ],
  "read_statuses": [
    "unread",
    "reading",
    "finished"
  ],
  "formats": [
    "epub",
    "pdf",
    "cbz",
    "cbr",
    "mobi",
    "azw3",
    "fb2",
    "djvu",
    "txt"
  ],
  "section_sorts": [
    "name",
    "books",
    "name_desc"
  ],
  "section_filters": [
    "reading",
    "finished"
  ],
  "orders": [
    "asc",
    "desc"
  ],
  "local_limits": {
    "on_device_max_ids": 200,
    "not_on_device_max_ids": 200,
    "not_on_device_scan_pages": 5,
    "not_on_device_scan_size": 100
  },
  "local_lists": [
    "on-device",
    "not-on-device"
  ],
  "entries": [
    "root",
    "dashboard",
    "dashboard/discover"
  ]
}"""

        /** Build protocol templates on the worker, never in a plugin paint or IPC payload. */
        fun create(owner: String, operation: String, localIds: List<Long>, covers: Boolean,
            directory: String, limit: Long?, manual: Boolean, run: String = java.util.UUID.randomUUID().toString(), server: String = owner.substringAfter('|')): CacheWorker.Plan {
            require(operation in setOf("full","resume","revalidate","incremental","covers"))
            fun path(endpoint: String, query: Map<String,String> = emptyMap()): String = endpoint +
                MirrorLogic.encQuery(query).let { if(it.isEmpty()) "" else "?$it" }
            val endpoint="/koreader/plugin/catalog/books"
            val sections=(inventory["sections"] as List<*>).filterIsInstance<String>()
            val selectors=inventory["selectors"] as Map<*,*>
            val templates=sections.associateWith { section ->
                val keys=(selectors[section] as List<*>).filterIsInstance<String>()
                keys.mapIndexed { i,key -> (if(i==0) "path" else "series_name_path") to
                    path(endpoint,mapOf(key to MirrorLogic.SENTINEL,"sort" to "recently_added","order" to "desc")) }.toMap()
            }
            val browse=listOf("home_books","root_books").flatMap { name ->
                (inventory[name] as Map<*,*>).values.map { raw ->
                    val q=(raw as Map<*,*>).entries.associate { it.key.toString() to it.value.toString() }.toMutableMap()
                    q.putIfAbsent("order",if(q["sort"]?.startsWith("recently_")==true) "desc" else "asc")
                    path(endpoint,q)
                }
            }.distinct()
            val ids=localIds.distinct().sorted()
            return CacheWorker.Plan(mapOf("run" to run,"owner" to owner,"op" to operation,"manual" to manual,
                "server" to server,"catalog" to inventory,"sentinel" to MirrorLogic.SENTINEL,"templates" to templates,
                "detail_template" to "$endpoint/${MirrorLogic.SENTINEL}","all_books" to path(endpoint,mapOf("sort" to "title","order" to "asc")),
                "sections" to sections.map { catalogSectionName -> "/koreader/plugin/catalog/sections/$catalogSectionName" },"browse_lists" to browse,
                "dynamic_lists" to browse.filter(CatalogPlan::dynamic),
                "seed_details" to ids,"seed_lists" to if(ids.isEmpty()) emptyList<String>() else listOf(path(endpoint,mapOf("ids" to ids.take(200).joinToString(","),"sort" to "title","order" to "asc"))),
                "entries" to (inventory["entries"] as List<*>).map { catalogEntryName -> "/koreader/plugin/catalog/$catalogEntryName" } +
                    (inventory["dashboard_sections"] as List<*>).map { catalogShelfName -> "/koreader/plugin/catalog/dashboard/sections/$catalogShelfName" },
                "covers_on" to covers,"cover_dir" to directory,"limit" to limit))
        }

        /** Library picks are already the global base's library dimension. Keep the first base
         * (All books), avoiding repeated expansion through Home aliases and per-library rows. */
        fun scope(path: String): String {
            val (endpoint, encoded) = MirrorLogic.splitPath(path)
            val q = MirrorLogic.parseQuery(encoded)
            listOf("page", "size", "offset", "sort", "order", "buckets", "readStatus", "format", "libraryId").forEach(q::remove)
            return endpoint + "?" + MirrorLogic.encQuery(q)
        }

        fun dynamic(identity: String): Boolean {
            val q = MirrorLogic.parseQuery(MirrorLogic.splitPath(identity).second)
            return "readStatus" in q || "filter" in q || q["sort"] in setOf("recently_added", "recently_read")
        }

        fun kind(identity: String): String {
            val w = MirrorLogic.listWindow(identity) ?: return "other"
            w.section?.let { return "index:$it" }
            val q = MirrorLogic.parseQuery(MirrorLogic.splitPath(identity).second)
            return when {
                "seriesId" in q || "series" in q -> "series"
                "author" in q -> "author"
                "collectionId" in q -> "collection"
                "smartScopeId" in q -> "smart-scope"
                "libraryId" in q -> "library"
                "ids" in q -> "device"
                q["readStatus"] == "finished" -> "finished"
                q["readStatus"] == "reading" -> "reading"
                q["sort"] == "recently_added" -> "recently-added"
                else -> "books"
            }
        }
    }
}
```

### server/bookorbit/CatalogTransfers.kt

[server/bookorbit/CatalogTransfers.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/CatalogTransfers.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.io.File

/** Small durable control plane. Transfer IO still runs on the catalog's sole worker;
 * status/cancel never wait behind that IO. No credentials or expiring locators persist here. */
internal class CatalogTransfers(private val root:File) {
    private val file=File(root,"transfer-jobs.lua")
    private val jobs=linkedMapOf<String,MutableMap<String,Any?>>()
    init {
        val saved=CatalogWorkflow.load(file)["jobs"] as? List<*>
        for(raw in saved.orEmpty().takeLast(128)) {
            val row=raw as? Map<*,*> ?: continue
            val id=row["id"] as? String ?: continue
            val j=row.entries.associate { it.key.toString() to it.value }.toMutableMap()
            if(j["state"] in setOf("queued","running","canceling")) j["state"]="paused"
            jobs[id]=j
        }
    }
    companion object {
        val activeStates=setOf("queued","running","paused","canceling","error")
        fun activeKeys(root:File,owner:String):Set<String> = ((CatalogWorkflow.load(File(root,"transfer-jobs.lua"))["jobs"] as? List<*>).orEmpty())
            .mapNotNull { it as? Map<*,*> }.filter { it["owner"]==owner && it["state"] in activeStates }.mapNotNull { it["key"] as? String }.toSet()
    }
    @Synchronized fun activeKeys(owner:String)=jobs.values.filter { it["owner"]==owner && it["state"] in activeStates }.mapNotNull { it["key"] as? String }.toSet()
    @Synchronized fun makeRoom(owner:String,count:Int) {
        require(count in 0..10)
        val terminal=setOf("complete","canceled")
        if(jobs.values.count { it["owner"]==owner && it["state"] !in terminal }+count>32 ||
            jobs.values.count { it["state"] !in terminal }+count>128) throw ServerFailure("busy")
        while(jobs.values.count { it["owner"]==owner }+count>32) jobs.remove(jobs.entries.first { it.value["owner"]==owner && it.value["state"] in terminal }.key)
        while(jobs.size+count>128) jobs.remove(jobs.entries.first { it.value["state"] in terminal }.key)
    }
    private fun discardStage(job:Map<String,Any?>) {
        val destination=job["destination"] as? String ?: return
        val stage=job["staging"] as? String
        if(stage!=null && !stage.matches(Regex("[a-f0-9-]{36}"))) return
        // Old interrupted jobs retain their original staging name. Never discard
        // a legacy shared stage while another old job is actively writing it.
        if(stage==null && jobs.values.any { it!==job && it["destination"]==destination && it["staging"]==null && it["state"] in setOf("running","canceling") }) return
        val volume=root.parentFile?.parentFile?.parentFile ?: return
        val name=LuaValue.utf8(destination)+".booksync-part"+(stage?.let { ".$it" } ?: "")
        for(suffix in listOf("",".http-resume",".http-resume.new")) {
            val candidate=File(name+suffix)
            if(Places.inside(candidate,listOf(volume))!=null && !java.nio.file.Files.isSymbolicLink(candidate.toPath())) candidate.delete()
        }
    }
    private fun save() {
        root.mkdirs();val tmp=File(file.path+".new")
        tmp.outputStream().use { it.write(LuaValue.encode(mapOf("jobs" to jobs.values.toList())));it.fd.sync() }
        check(tmp.renameTo(file))
    }
    private fun owned(owner:String,id:String):MutableMap<String,Any?> = jobs[id]?.takeIf { it["owner"]==owner } ?: throw ServerFailure("missing")
    @Synchronized fun start(owner:String,args:Map<*,*>):Map<String,Any?> {
        val key=args["key"] as? String ?: throw ServerFailure("invalid")
        require(key.length in 1..512)
        val reference=args["file_reference"]
        jobs.values.firstOrNull { it["owner"]==owner && it["key"]==key && it["file_reference"]==reference && it["variant"]==args["variant"] && it["state"] in activeStates }?.let { return snapshot(it) }
        makeRoom(owner,1)
        val id=java.util.UUID.randomUUID().toString()
        jobs[id]=mutableMapOf("id" to id,"owner" to owner,"key" to key,"file_reference" to reference,
            "destination" to args["destination"],"root" to args["root"],"staging" to id,"variant" to args["variant"],"state" to "queued","received" to 0L,"sequence" to 0L)
        save();return snapshot(jobs[id]!!)
    }
    private fun snapshot(j:Map<String,Any?>):Map<String,Any?> {
        val received=(j["received"] as? Number)?.toLong() ?: 0L
        val total=(j["total"] as? Number)?.toLong()?.takeIf { it>0 }
        val bytesText=DeviceStorage.format(received)+(total?.let { " / "+DeviceStorage.format(it) } ?: " received")
        val label=when(j["state"]) {
            "complete"->"Saved on this reader"
            "canceled"->"Canceled · $bytesText"
            "canceling"->"Canceling · $bytesText"
            "paused"->"Paused · $bytesText"
            "error"->when(j["error"]) {"space"->"Not enough free space";"unauthorized"->"Sign in to download";"offline"->"Connection lost · Resume when online";"invalid"->"File validation failed · Retry";else->"Download stopped · Retry"}
            else->bytesText
        }
        return j.filterKeys { it in setOf("id","key","state","received","total","sequence","local_path","error") }+
            mapOf("progress_text" to label,"row_count" to 1)
    }
    private fun advance(j:MutableMap<String,Any?>) { j["sequence"]=((j["sequence"] as? Number)?.toLong() ?: 0L)+1 }
    @Synchronized fun read(owner:String,id:String)=snapshot(owned(owner,id))
    @Synchronized fun cancel(owner:String,id:String):Map<String,Any?> {
        val j=owned(owner,id)
        if(j["state"] in setOf("running","canceling")) j["state"]="canceling"
        else if(j["state"]!="complete") j["state"]="canceled"
        advance(j);save();if(j["state"]=="canceled") discardStage(j);return snapshot(j)
    }
    @Synchronized fun resume(owner:String,id:String):Map<String,Any?> {
        val j=owned(owner,id)
        if(j["state"] in setOf("paused","error","canceled")) { if(j["state"]=="canceled") j["received"]=0L;j["state"]="queued";j.remove("error");advance(j);save() }
        return snapshot(j)
    }
    @Synchronized fun pause(owner:String,id:String) {
        val j=owned(owner,id)
        if(j["state"]=="queued") { j["state"]="paused";advance(j);save() }
    }
    @Synchronized fun canceled(owner:String,id:String)=owned(owner,id)["state"] in setOf("canceling","canceled")
    @Synchronized fun progress(owner:String,id:String,bytes:Long,total:Long?) {
        val j=owned(owner,id)
        if(j["state"]!="running") return
        j["received"]=bytes;j["total"]=total;j["sequence"]=((j["sequence"] as? Number)?.toLong() ?: 0L)+1;save()
    }
    fun run(owner:String,id:String,perform:(Map<String,Any?>)->Map<String,Any?>) {
        val args=synchronized(this) {
            val j=owned(owner,id)
            if(j["state"]!="queued") return
            j["state"]="running";advance(j);save();j.toMap()
        }
        val result=runCatching { perform(args).also { require(it["local_path"] is String) } }
        synchronized(this) {
            val j=owned(owner,id)
            result.fold({ value ->
                // Publication wins a final Cancel race, but the UI's canceled intent never opens it.
                j["local_path"]=value["local_path"];j["state"]="complete"
            },{ failure ->
                j["state"]=if(j["state"]=="canceling") "canceled" else "error"
                j["error"]=(failure as? ServerFailure)?.kind ?: "retryable"
            })
            j["sequence"]=((j["sequence"] as? Number)?.toLong() ?: 0L)+1;save()
        }
    }
}
```

### server/bookorbit/FinishLogic.kt

[server/bookorbit/FinishLogic.kt:1](../../android/companion/app/src/main/java/net/fledgewing/orbitcompanion/server/bookorbit/FinishLogic.kt#L1)

```kotlin
// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion.server.bookorbit

import net.fledgewing.orbitcompanion.*
import java.io.File

/** Worker-only finish decisions; sheets receive two preselected display cards, never catalogs. */
internal object FinishLogic {
    fun sendStatus(seen:Any?,remote:Any?) = remote!="read" && !(remote in setOf("rereading","on_hold","abandoned") && remote!=seen)
    private fun number(v:Any?)=(v as? Number)?.toDouble() ?: (v as? String)?.toDoubleOrNull()
    private fun fmt(n:Double)=if(n==n.toLong().toDouble()) n.toLong().toString() else n.toString()
    fun snapshot(store:CacheStore,owner:String,args:Map<*,*>):Map<String,Any?> {
        val path=args["path"] as? String
        val entry=BookOrbitLibrary.localEntries(store,owner)?.firstOrNull { it["path"]==path }
        val id=BookOrbitLibrary.id(owner,"book",args["key"]) ?: (entry?.get("book_id") as? Number)?.toLong()
        val d=id?.let { (store.detail(it)?.first ?: store.bookItem(it)) as? Map<*,*> }.orEmpty()
        val state=CatalogWorkflow.load(File(store.root,"workflows/${BookOrbitLibrary.namespace(owner)}.lua"))
        val hash=args["document"] as? String ?: entry?.get("md5")
        val job=((state["finishes"] as? Map<*,*>)?.get(hash) as? Map<*,*>)?.takeIf { it["manual_status"]==null || it["manual_status"]=="read" }
        val paths=BookOrbitLibrary.localPaths(store,owner).orEmpty()
        fun card(b:Map<*,*>,line:String):Map<String,Any?> {
            val bid=(b["id"] as? Number)?.toLong()
            return mapOf("line" to LuaValue.str(line),"title" to (b["title"] as? String)?.let { LuaValue.boundedText(LuaValue.utf8(it),160) },"book_id" to bid?.let { BookOrbitLibrary.key(owner,"book",it) },
                "book" to mapOf("cover_path" to bid?.let { store.meta("cover_file_$it") }?.takeIf { File(LuaValue.utf8(it)).isFile }),
                "local_path" to paths[bid],"action" to if(paths[bid]!=null) "open" else "download")
        }
        val members=(d["seriesMembers"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }
        val index=number(d["seriesIndex"])
        var next:Map<String,Any?>?=null
        var nextId:Any?=null
        if(d["seriesId"]!=null && index!=null) {
            val sorted=members.filter { it["id"]!=id && number(it["seriesIndex"])!=null }
                .sortedWith(compareBy<Map<*,*>> { number(it["seriesIndex"]) }.thenBy { (it["id"] as? Number)?.toLong() })
            val after=sorted.firstOrNull { number(it["seriesIndex"])!!>index }
            if(after!=null) {
                val n=number(after["seriesIndex"])!!;val whole=kotlin.math.floor(index)+1
                next=if(n>whole) mapOf("line" to LuaValue.str("Book ${fmt(whole)} isn't in your library")) else {
                    nextId=after["id"];card(after,"Next in series · Book ${fmt(n)}"+(if(after["readStatus"]=="read") " · Read" else ""))
                }
            } else {
                val unread=sorted.firstOrNull { it["readStatus"]!="read" }
                next=if(unread==null) mapOf("line" to LuaValue.str("You've finished the series")) else {
                    nextId=unread["id"];card(unread,"Last book · not read yet: Book ${fmt(number(unread["seriesIndex"])!!)}")
                }
            }
        }
        val read=members.filter { it["readStatus"]=="read" }.map { it["id"] }.toSet()
        val related=(d["relatedSections"] as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }.associateBy { it["id"] }
        val author=(d["authors"] as? List<*>)?.firstOrNull() as? String
        var suggestion:Map<String,Any?>?=null
        for(source in listOf("author","similar")) {
            val selected=(related[source]?.get("books") as? List<*>).orEmpty().mapNotNull { it as? Map<*,*> }
                .firstOrNull { it["id"]!=id && it["id"]!=nextId && it["id"] !in read && it["readStatus"]!="read" } ?: continue
            suggestion=card(selected,if(source=="author" && author!=null) "Also by ${LuaValue.utf8(author)}" else "You might like");break
        }
        val title=d["title"] ?: path?.substringAfterLast('/') ?: ""
        return mapOf("key" to id?.let { BookOrbitLibrary.key(owner,"book",it) },"title" to LuaValue.boundedText(LuaValue.utf8(title.toString()),256),"author" to author?.let { LuaValue.boundedText(LuaValue.utf8(it),80) },
            "series_key" to (d["seriesId"] as? Number)?.toLong()?.takeIf { it > 0 }?.let { BookOrbitLibrary.key(owner,"series",it) },
            "stars" to (job?.get("rating") ?: args["rating"]).takeIf { it!="clear" },"undo" to (job!=null),"can_mark" to (job==null),
            "status" to LuaValue.str(if(job!=null) "✓ Marked as finished" else "Not marked as finished"),
            "next" to next,"suggestion" to suggestion,"row_count" to (1+(if(next?.get("book_id")!=null) 1 else 0)+(if(suggestion!=null) 1 else 0)),
            "freshness" to mapOf("saved" to d.isNotEmpty()))
    }
}
```

## Implementation constraints

Use the real plugin loader and all existing screens. Kindle transport is injected before `ko/library.lua` installs the Android default adapter. Shared UI stays on Library. Android-only provider methods must not be emulated as successful JNI calls. Daemon protocol mapping belongs behind Library and the server adapter; no vendor identifiers, routes or authentication enter Lua UI.

The existing daemon at foundation `f735ad460` supplies binary SignIn/SignInStatus/Query/Detail/Download/DownloadStatus/CancelDownload plus local receipts. Those do not yet satisfy this contract: there is no capability/read-model publication, account-shaped state, transfer-shaped options, or complete reading-sync owner. Do not label a local journal receipt as remote lifecycle success.

No device acceptance is implied by host tests. PW11 and Oasis (`kindlehf`) are first; `kindlepw2` follows. On-device userspace Tailscale is required; no external SOCKS proxy fallback. Login URL is a secret IPC display value only and must never enter logs.

## Kindle runtime binding (Step 2)

BASIC operation request/response fields above are unchanged. The shipping loader
now enables Kindle and selects the portable device/companion services and
`LibraryAdapter` implementation. It loads the same Home, Library, account,
reader-panel, settings and reading-sync modules as Android; there are no separate
Kindle screens. Android retains its existing JNI transport and load order.

### IPC agreement for the daemon worker

- Header/protocol version remains BSIP v1. **Hello must advertise capability bit
  `8`** for this Library envelope, with exactly the packaged plugin product
  identity. A daemon with only the old reader-command bit `4` is unavailable to
  this plugin. Capability/version mismatch never starts a replacement writer.
- Command **32** accepts UTF-8 JSON, at most **8192 bytes**:
  `{"kind":"read","owner":"<opaque owner>","requests":[...]}`,
  `{"kind":"state"}`, or
  `{"kind":"command","owner":"<opaque owner>","op":"...","args":{...}}`. `requests` contains the
  existing bounded Library requests, including `op`, `limit` and `bytes`.
  **The read/command envelope now carries the captured neutral Library `owner`.**
  This is an envelope addition, not a change to BASIC operation arguments/results.
  The daemon must compare it before doing any work; mismatch returns BSIP
  `StaleAccount` (result 5), without executing under a replacement account.
  `device-local` is the reserved unsigned/local owner, not authority for a signed-in
  account. The state envelope intentionally reads the current identity and has no
  captured owner. Never replace a stale request's owner with the current one.
  Empty argument/query maps are JSON objects, not arrays. Secrets appear only in
  the transient command request, never in results, argv, fixtures or logs.
- A read response body is little-endian **u16 count**, then for each request in
  order **u32 literal-byte length + Lua literal bytes**. Maximum total frame body
  is **131072 bytes**, including these prefixes. Each record must also fit its
  request's remaining `bytes` (maximum 16384) and display-row `limit` (maximum 24).
  Truncate no record; report a bounded budget/unavailable result instead.
- State/command responses are one data-only Lua literal of at most **16384
  bytes**, using the Account/result shapes audited above. Command 32 waits
  asynchronously for a final result; Android provider `{pending=true}` tickets
  are not final replies and are never treated as acknowledgements. Embedded UTF-8 remains
  bytes. `Cache.decode` validates literal grammar before sandboxed evaluation.
  Malformed, mismatched and oversized data never publishes a partial batch.
- The transport retains u64 request/epoch/view identities as opaque eight-byte
  strings. A changed daemon epoch invalidates cached account authority, views
  and sync activation. Owner-bound commands carry the expected epoch; a new
  daemon cannot execute a command captured under an old handshake.
- Reads paint from retained small snapshots; one asynchronous batch follows
  each paint. LATER commands settle as `{error="unsupported"}` and LATER reads
  expose a final unavailable record. Unsupported work is never sent to the
  daemon. The capability projection sets existing flags false and adds optional
  neutral `widgets`/`unsupportedSources` maps for the shared Home resolver.
  The daemon need not implement those extra maps.
- Native Wi-Fi, frontlight, battery scalars and sleep actions belong to KOReader's
  device/network/power layers. Battery predictions remain unavailable. Sleep
  delay edits use an active KOReader AutoSuspend instance; unavailable native
  support and Never return unsupported. No Android activity is emulated.
- The prerender-only synchronous preview returns unavailable immediately on
  Kindle. Normal open/wake/manual comparisons use the unchanged asynchronous
  `sync.capture` / `sync.decide` / `sync.answer` path. Lua never evaluates position
  policy or performs a blocking IPC wait to draw a book.

### Startup metadata and supervisor lifetime

The installer/runtime must provide **`/var/local/booksync/bootstrap.literal`**
**before KOReader loads plugins**. It is a bounded data-only literal, generated
by the daemon's server-adapter encoder and stamped with the exact product:

```lua
{version="<packaged product>",plan={plugins={...},modules={...},row_count=1}}
```

`plan` is the existing neutral retirement descriptor from LIBRARY_BOOTSTRAP,
including any adapter-supplied native settings/actions/home identifiers. Do not
put adapter names/identifiers in production Lua code to substitute for this file.
The plugin reads it once through generic Store, before any plugin instances
start. A missing, malformed, mismatched or late descriptor leaves sync activation
blocked; Home and saved native reading still work, and status asks for setup and
a KOReader restart. A matching descriptor alone grants no writer authority: the
live daemon handshake must also match, and `sync.activate` must acknowledge the
single-owner handoff. Existing source queues stay available to the daemon.

The plugin starts **one** `kindle/supervisor.sh` child for the KOReader process.
Its stdin is a lifetime pipe, **not** daemon configuration. Linux parent-death
SIGTERM also covers killed readers whose background children inherited a pipe.
Closing a book or switching to FileManager does not stop the service. Exit and
plugin stop give queued local commands up to two seconds to settle before
closing the pipe/signalling its owned supervisor; an unconfirmed delivery is never reported as acknowledged.
The implicit KOReader quit gate remains alive during that local drain. Native
KOReader reading files/sidecars are preserved even when no service is running.

The launcher uses the private **`/var/local/booksync`** tree (0700, outside USB
storage; provisioned by the installer). `BOOKSYNC_PRIVATE_DIR` is an optional
host-test/runtime override and must identify an equally private non-USB tree.
It execs **`runtime/booksync-supervisor`** when the complete packaged daemon/
Tailscale supervisor exists. That supervisor must consume the same lifetime pipe,
handle EOF and SIGTERM, terminate/reap only its owned children, keep durable
outboxes, and never log the Tailnet login URL or other private data.

Without that complete runtime supervisor, the plugin launcher can supervise
**`runtime/booksyncd`** directly, supplying **`daemon.conf`** on the daemon's stdin.
The six configuration lines remain the daemon's existing private contract. This
fallback owns only process lifetime; it does not implement a network or Library
fallback in Lua. On-device Tailscale configuration/binaries remain runtime/
packaging work. An absent runtime/configuration produces an honest disconnected
status. It never blocks native cached reading, navigates, or raises a popup in a
foreground book. This is plugin integration, not device acceptance.

### Daemon-generated cross-language fixtures

Generate the encoder export in the firmware worktree at:

```text
~/booksync-review/wt/kindle-013/reports/kindle/library-ops.json
```

This is an output path, not an instruction to edit firmware from the plugin task.
Run the plugin-side consumer with:

```sh
luajit android/koreader/test/test_kindle_fixtures.lua
# An explicit path is required to exist and never silently falls back:
BOOKSYNC_KINDLE_FIXTURES=<encoder-export.json> luajit android/koreader/test/test_kindle_fixtures.lua
# Or select the firmware root for the default reports/kindle/library-ops.json:
BOOKSYNC_FIRMWARE_ROOT=<firmware-checkout> luajit android/koreader/test/test_kindle_fixtures.lua
```

Until that export exists, the default uses
`shared/fixtures/kindle/library-ops-hand.json`, explicitly marked **hand**. These
examples come from the audited shapes and are not claimed as daemon evidence.
An existing malformed export fails; it is not replaced by hand fixtures. Publish
exports atomically so parallel consumers cannot observe a torn file.

The export format is UTF-8 JSON:

```json
{
  "schema": 1,
  "origin": "daemon",
  "product": "<packaged product>",
  "cases": [
    {
      "name": "state",
      "request": {"kind": "state"},
      "response_hex": "<hex of the actual daemon encoder BODY bytes>",
      "expect": {"signedIn": true, "owner": "fixture-owner"}
    }
  ]
}
```

Each case must provide its complete logical request and actual encoder body
bytes. `expect` is a semantic subset of the decoded result; for read batches it
is an array of expected view objects in request order. Hex includes the u16/u32
read-batch prefixes, but not the 72-byte BSIP header. State/command hex contains
only the literal. Use synthetic values, never captured account/server data.
The consumer submits through the same adapter factory, checks actual JSON
request encoding, literal decoding, exact frame boundaries and per-view row/byte
limits. Socket/header fragmentation/version/cancellation tests run separately.

The hand file covers state, capabilities, browse/detail/Home projections,
download prepare/start/completion, activation/capture/decision/answer/drain,
verification and unsupported results. Export equivalent cases from the daemon
encoder; do not turn hand bytes into a claimed encoder export by relabeling them.


## Kindle private connection extension (2026-12-04)

Two BASIC runtime commands extend the original 178-row Android audit. They use
command 32's existing `{kind="command",owner,op,args={}}` envelope and return one
final Lua literal, at most 4 KiB. They are device operations, not server adapter
protocol. Android retains its existing setup and receives no new settings entry.

| Operation | Phase | Request | Response | Daemon source |
|---|---|---|---|---|
| `network.status` | BASIC | empty args | `{state=string}` or `{error="unavailable"/"invalid"}`; never a challenge | `host/kindle/library/Bridge.cpp:802`, `host/kindle/library/Tailnet.cpp:152` |
| `network.pair` | BASIC | empty args | `{state=string,login_url?=string}` or `{error="unavailable"/"invalid"}`; URL at most 2048 bytes | `host/kindle/library/Bridge.cpp:802`, `host/kindle/library/Tailnet.cpp:143` |

Source inspected in the firmware worktree: `Supervisor.cpp` starts userspace
Tailscale only when a default Wi-Fi route exists. The current tree dispatches
these operations in `library/Bridge.cpp`, rather than a separate `Dispatch.cpp`.
`Tailnet.cpp` owns interactive login, its 120-second throttle, and validation of
the challenge. The plugin neither calls Tailscale directly nor persists its URL.

The Kindle-only **Private connection** settings page maps `Running` to Connected,
`NeedsLogin` to Needs sign-in, `Stopped`/`NoState` to Not set up, and other states
to Connecting. Native Wi-Fi-off and unavailable-service messages take priority.
Opening the page requests status asynchronously; Connect requests pairing. Only
that explicitly opened, still-visible page may show KOReader's native QRMessage.
It checks status every two seconds until connected. While an explicit pairing
request is awaiting its challenge, another pairing request may retrieve it;
the daemon owns interactive-login throttling. Dismissing the QR stops challenge
retrieval, while status polling continues on the page. Closing the page cancels
polling and retires late callbacks. Successful connection closes the QR.

The challenge is removed from the decoded response before presentation and is
excluded from read-model caching/publication. QR text, its nested widget text,
and its bitmap references are released on dismissal, connection, timeout or page
close. No login URL is written to a file or logged. Lua immutable strings cannot
promise physical zeroing of allocator pages; the implementation removes retained
references. Sign-in opens pairing before collecting credentials when disconnected,
and checks again before dispatching credentials.

The current daemon export in
`~/booksync-review/wt/kindle-013/test/fixtures/kindle-library-ops/library-ops.json`
passes the same fixture consumer (explicit path argument); it has no network
cases. Four **hand-authored** cases in `shared/fixtures/kindle/library-ops-hand.json`
cover status, connected status, unavailable pairing and the challenge field shape.
The challenge fixture is a synthetic non-URL token, never a real login challenge.
The real-loader test separately drives native QR presentation, dismissal, late
reply cancellation, polling completion, Wi-Fi-off and sign-in gating with a
synthetic test-only challenge. These are host checks, not device acceptance.
