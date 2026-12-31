# Build 996: unreachable server looked frozen

The server peer was offline, as independently confirmed by the coordinator.
No server change is part of this fix. The normal Home refresh ran synchronously
in the activity loop, so its network waits prevented input handling and progress
painting. Root failure was ignored; subsequent shelf and sleep-cover work still
ran. The catalog's two-attempt loop enclosed a downloader with a default retry
budget of twenty. A known peer also passed `tailnet_ensure_peer()` even when
WireGuard session establishment failed, allowing a further TCP timeout.

The Home refresh now has a single worker owning its request buffers, session,
scan, and progress. The activity only polls a snapshot and sends cancellation.
Back leaves immediately; no worker retains an activity or renderer pointer.
Cancellation drains cooperatively before another generation or a restart/sleep
transition can reuse its resources. The worker uses the matching caps allocation
and deletion APIs. Device scan progress is published through the snapshot too.

Scoped refresh operations make one attempt, with **zero automatic retries**.
An explicit Retry starts a new attempt after the previous owner drains. A stale
kept socket is not silently reconnected/replayed. Connect/TLS budgets are five
seconds; an outstanding connect has a ten-second visible watchdog. A tailnet
connect requires an actual session, so an offline peer never falls through into
a second TCP wait. Existing memory and storage deadlines remain separate.
DNS, TLS, connection timeout and missing Tailscale session have distinct plain
messages, with Retry and Back. HTTP 401 retains the earlier no-retry sign-in
pause, and normal Home refresh now uses sign-in wording for it as well.

The supplied private device log shows a user action at **35,718 ms**:
`Home: refresh asked for from the sync tile`. This is followed by a software
reset (`reset=3(SW)`) and **network boot target 36 at 946 ms** of the next boot.
Thus the observed early refresh/Wi-Fi association followed an explicit user
request. Independently, a retained Full refresh checkpoint previously scheduled
work on ordinary boot. It now remains paused until explicit user Retry/start;
opening a status view does not authorize network work. The checkpoint is retained.

`refresh_unreachable_test.py` drives the real X4 Pro activity and worker with a
fake transport returning no session, errno 113, DNS or TLS failure. It asserts
visible failure within 2.5 seconds of its one-second connect fixture, no further
automatic attempt, exactly one new attempt on Retry, Cancel/Back within 300 ms
while connecting, and no cold-boot network start from a retained request.
`tailnet_unreachable_test.py` compiles the production lwIP wrapper and asserts
that a known peer without a session fails with EHOSTUNREACH before real TCP.
The pre-fix resolver fails that assertion; the unpatched simulator fails the
new activity test because the transport blocks its UI loop. Raw firmware output
and request bytes remain in memory; test output contains no auth values or
private device-log data. Host bounds are regression checks, not device acceptance.
