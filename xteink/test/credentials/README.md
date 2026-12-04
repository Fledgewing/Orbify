# Credential regression (dummy inputs only)

`xteink/test/run-host-tests.sh <patched-crossink>` compiles the actual upstream
credential decoder and BookOrbit store, using synthetic MAC/base64 and storage
shims. No real files, card, NVS, server, device or credentials are used. Test
assertions print case names only.

The damaged-marker case fails against the original decoder at pinned CrossInk
`0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`. The separate store test also fails
against that decoder: a valid outer checksum previously allowed binary garbage
into the editor and authentication state. Normal Unicode/text legacy imports and
five load/edit/save cycles must preserve the original plaintext and encoding.

## What is established

At that pin, `lib/Serialization/ObfuscationUtils.cpp:155-177` decodes Base64,
XORs with the hardware key, and treats every non-CPV1 result as LEGACY without
validating its text. The bool overload also calls LEGACY successful (`:112-116`).
`lib/BookOrbitSync/BookOrbitCredentialStore.cpp:79-86` accepts that result;
`:57` encodes it on save. `src/activities/settings/BookOrbitSettingsActivity.cpp`
at lines 190-197 prefills the password keyboard from getPassword and passes the edited text back
to setCredentials. Thus a bad decode can reach the editor, be used for requests,
and be wrapped in a valid checksum on any later settings save. The second
regression covers that already-resaved state.

A synthetic key and three marker changes reproduce the displayed S2- prefix
followed by binary data. This reproduces the failure class, **not evidence that
those exact bytes changed on the maintainer's reader**. No literal S2- scheme or
double-encoding writer was found in either repository's credential code or the
Xteink patches/history. Neither #308 nor #310 changes the credential codec.
The earlier installed build and original damaged bytes are unavailable; the
first cause of this device's corruption and its introducing build are unknown.

The unchecked fallback arrived with the CPV1 format in upstream commit
`06b3e5081` (Release/v1.3.0, #179; see git log -S VALIDATED_PREFIX in
booksync-firmware). It predates the reported builds; this dates the decoder
weakness, not the incident. No upstream contribution is made.

## Recovery policy

Reject binary/control/invalid UTF-8 decoded material, including checksum-valid
outer envelopes. Keep valid text legacy migration and genuine text passwords,
including S2- text. Clear the affected BookOrbit password, request its persisted
resave, disable credential readiness and ask for re-entry in the editor. Logs
contain no input, ciphertext or plaintext. There is no demonstrated second
encoding format to reverse safely; do not guess a key, brute force a checksum,
or silently unwrap an ordinary user's Base64-looking password.

A maintainer can later verify on X4 Pro, Classic and X3 with synthetic corrupted
credentials: open the password editor, expect an empty field with re-entry
wording, enter a dummy login, save, reboot and verify repeated edits preserve it.
Agents do not access a device. Existing garbled source files on 0.12 remain
untouched: F26b refuses to publish them and requires an independent fresh login.
