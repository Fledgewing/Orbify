Round 1: full grouped Library pages show five rows at 1404×1872 / 300 dpi.

Cover dimensions remain 126×188 physical pixels. Row stride uses 288 pixels, reducing inter-row padding. The worker reserves visible groups before distributing the existing 24-record budget among cover previews. Page totals count groups: 10 authors → 2 pages; 11 series groups → 3 pages. Both modes retain cached Next/Back first paint.

The fixture keeps 59 generated books and covers, assigning the 48 standalone titles to eight extra synthetic series to exercise series paging. Run ordinary emulator setup/home.seed, then `tools/e2e/android/grouped_pages.py --serial emulator-N --seed --out <captures>`.

Paired images retain the approved cover/type reference on the left. Round 1 explicitly requests five rows instead of the reference’s four. Full local gallery, native PNGs and before/after pairs: scratchpad/fx/AUTHOR-R1/index.html.

The first cold fixture request exceeded the unchanged 20-second deadline behind unrelated Home refreshes. The capture harness now reuses its signed-in account and active host. Initial failure/diagnostic evidence is retained locally; captures establish cached navigation, not cold-start performance.

Remaining differences are synthetic content/artwork and existing shared icon/filter styling. Page fill and cached navigation match Round 1. A final partial page naturally has fewer rows.
