# Native Android emulator release tests

The guarded transport and KOReader user-patch driver are shared with the 0.12.1
native capture harness. Every ADB invocation selects an explicit emulator serial
and verifies ro.kernel.qemu=1 before mutation.

Release gate (stage 3): `release.py` reuses this guarded Emulator/command driver,
but installs the ref's ordinary companion APK and uses the production HTTP adapter
against stage 0. It does **not** use `build.py` or `E2eServerAdapters.kt`. Run
`prepare.py` to seed several hundred books, `fetch.py --out <inputs>` for pinned
KOReader/connector inputs, then `release.py --serial emulator-N --apk <real-debug-apk>
--koreader <inputs>/koreader.apk --upstream <inputs>/bookorbit --apksigner <tool>
--tag release --out <evidence>`. The four scenarios are mandatory for release;
`--scenario` exists only for diagnosis. See design §9 for the JSONL/logcat oracle,
runtime target and artifact contents. Never use a physical reader.

A restored AVD whose Android services remain unavailable for 30 seconds is rebooted
once, after verifying `ro.kernel.qemu=1`, before app installation. This recovers
stale cross-runner framework state; scenarios themselves are never retried.
