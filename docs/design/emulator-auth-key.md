# Emulator auth-key provisioning

Implementation requested by the maintainer for parallel signed-in emulator
clones. X4 Pro, X4 Classic and X3 share the provisioning path. Android is
unchanged: this is test tooling with no UI or account-setting changes.

The shim reads optional NVS strings `tailnet/auth_key` and
`tailnet/device_name` before `microlink_init`. With neither provisioned, both
config pointers remain null. Buffers have handle lifetime because MicroLink
copies the config pointers (`xteink/third_party/microlink/components/microlink/src/microlink.c:470`,
submodule ca6ea5c02dfabe47404b95fa1a7a5abe3bb334d4). The key is used by the
registration request (`src/ml_coord.c:1267` at that same submodule commit).
No key, substring or length is passed to a diagnostic sink or UI.

The first CONNECTED observation erases and commits `auth_key`; failed storage
operations are retried on subsequent observations. The RAM copy remains valid
for MicroLink's automatic renewal until reboot. ESP-IDF erase is logical NVS
deletion, not guaranteed forensic erasure of flash cells. Emulator flash copies
remain private credential material.

The optional `tailnet/reader_id` overrides the server-facing reader ID without
changing the MAC used to decode signed-in credentials. Without it, the existing
MAC-derived identity remains. The pinned CrossInk BookOrbit implementation uses
a 24-byte buffer (`lib/BookOrbitSync/BookOrbitSyncClient.cpp:53`,
0695f2e1456e2cfcaa7218027f1b3b71050a8f7b); provisioned values must fit including
the terminating NUL. The runner uses fresh random values within that bound.

`tools/emu-loop` lives on the tooling branch. It copies the immutable signed-in
flash/card pair under `emu-runs`, scrubs only the MicroLink machine and node key
entries, and provisions the three strings. It never edits an original snapshot,
changes an eFuse identity, or changes account credentials. The reader override
also applies to native sync so a clone cannot impersonate another reader there.

Regression checks compile the production initialization function with synthetic
NVS/MicroLink, verify null config without provisioning and exact synthetic-key
config with provisioning, require committed deletion after success, and assert
no diagnostic output. Private-log guards reject key/provisioning arguments.
No physical device is involved. Optional local Headscale conformance requires
already-present Docker images; missing images must not be downloaded.
