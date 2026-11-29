# Setup fixes for 0.11.4

The maintainer approved this small split from the setup proposal on 2026-11-28.
Only Android changes. X4 Pro, X4 and X3 have no Android permissions, Home role,
or companion checklist; their setup remains unchanged.

Setup compares the companion release, installed BookSync plugin and last-running
plugin identities. A newer or older file needs installation of the matching release;
a different running plugin needs restart. No worker version fallback is added.
Automatic app-update repair retains its existing forward-only policy.

While Setup is open, Home returns to its checklist before attention prompts or
reader launch. Android settings opened by Setup (including Battery detail) return
to that checklist after grant, denial or Back. Explicitly leaving Setup or opening
KOReader for the existing sign-in/review actions releases this navigation hold.
Recreation retains the return destination, without adding a durable setup itinerary.

The existing walk, account, recommendations, row ordering, permissions and final
summary are unchanged. The larger proposal is deferred to the feature line.

Validation: companion JVM navigation/version regression tests and M8C-sized native
Robolectric captures. Physical-device validation belongs to the maintainer.
