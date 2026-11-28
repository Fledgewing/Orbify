# HOMEED review evidence

The maintainer approved the Home header with the settings gear. These are the
reviewed 1404×1872 / 300 dpi native Android emulator comparisons from the original
HOMEED gallery. Synthetic covers, library content and native fonts differ from
the approved mockups. No physical reader or external BookOrbit endpoint was used.

The captures predate the latest target integration; they document the reviewed
HOMEED implementation, not a new post-merge emulator run. The touched Lua flow,
logic and feature-matrix tests are rerun after merging `feature/0.12.1`.

![Approved settings gear: native before and after](header-design.webp)

![Approved reference and native header](header-reference.webp)

![Placed widgets retain their empty states](empty.webp)

![Editor page controls have a separate band](bar-before-after.webp)

![Selected widget controls have a bottom margin](size-before-after.webp)

![Home after Done and a real Search tap](exit-done.webp)

![Home after Back and a real Search tap](exit-back.webp)

`native-checks.json` records Done/Back, cover readiness, unchanged publication,
real Search taps, empty placements and settings discovery. `baseline.json` records
the original host replacing its painted tree without dirty regions, leaving cover
nodes unstarted and failing to deliver a real Android Search tap.

Post-merge validation: 368 Lua flows passed; 286 Lua logic tests passed (plus
12 auxiliary tests and 13 Home presentation assertions); 4 feature-matrix checks
passed. `git diff --check` is clean. The only merge conflict was the shared roadmap
insertion; both the HOMEED and FONTS outcomes are retained.

The latest LOOK integration retains its owner-scoped decoded-cover cache. Its
scope lookup now goes through `Library.coverScope()` so renderers respect the
existing adapter boundary; the owner-change test and unsuppressed boundary guard pass.
