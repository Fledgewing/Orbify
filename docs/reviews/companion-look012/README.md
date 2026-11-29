# Companion 0.11 appearance restoration

Status: maintainer review corrections implemented; PR validation in progress. Base: `37c580a1`
(`origin/feature/0.12.1`). This is an Android companion regression fix. X4 Pro,
X4 and X3 have no Android View theme, SP conversion or companion app to restore.

The local review gallery is `fx/LOOK012/index.html` in the requested scratchpad.
It retains the supplied device captures and labels supplemental emulator renders.
Device captures are not committed: they contain real library/account context.

## Cause

The Android theme and SDK targets did not change between `v0.11.4-rc.2` and the
review base. `android/companion/app/src/main/res/values/styles.xml:4` still uses
`Theme.DeviceDefault.Light.NoActionBar`. The palette in `Ui.kt:261` also did not
change: black, white, #555 subtitles and #BBB rules. There is no evidence here
of a changed device font-scale preference or physical density.

Three commits changed the native presentation:

- `ae1c02fed305f3fdc76c161c519a70a5f6b1a3bf` (Restyle native companion surfaces
  with shared View components) introduced CompanionStyle, enlarged generic
  roles/insets/cards, bold setting labels and icons, and changed font metrics.
- `d4afeb41a604ee20153ca3a0982a72a351659eee` (Match approved companion scale
  and fix reader acceptance seed) added a second, viewport-dependent multiplier
  over Android SP, plus separate form and launcher roles.
- `23714b8e539fef702e2780c0a18a781a8d698a8d` (Use one readable companion scale
  and guard every native screen) spread the large roles across screens and
  imposed a 24 sp minimum. This erased the old body/caption hierarchy. Its test
  enforced that restyle, rather than the 0.11 appearance.

At the immutable review base, the evidence is:

- `android/companion/app/src/main/java/net/fledgewing/orbitcompanion/CompanionStyle.kt:15`:
  34/36/30/24 sp title/label/body/caption roles.
- The same file, `:48`: `maxOf(sp, MIN_BODY)` followed by width/749 clamped to
  0.75–1.5. At 1404 px and 300 dpi this factor is approximately 0.9997; it does
  not explain the M8C regression by itself. The enlarged roles and minimum do.
- The same file, `:53` and `:57`: 25 dp inset and explicit sans-serif family.
- `Ui.kt:299`: SP conversion through that function; `:301`: font padding off;
  `:302`: 1.15 line-spacing multiplier.
- `Ui.kt:419` and `:434`: Settings minimum 112 dp, 36 sp bold row labels and
  30 sp subtitles. The 0.11 equivalents were 76 dp, 21 sp regular and 16 sp.
- `ChecklistUi.kt:142`: enlarged summary padding/type/action; these also made
  setup substantially taller.

The font family changed from Android's DEFAULT/DEFAULT_BOLD to an explicitly
named sans-serif. Both usually resolve to Roboto on the emulator; the M8C's OEM
font substitution and display processing cannot be inferred from a bitmap alone.
The fix uses the original Android defaults instead of guessing an OEM font.

## Measurements

All physical captures are 1404 × 1872. At 300 dpi, density is 1.875 px/dp.
Source SP-to-pixel numbers below assume font scale 1; glyph ink boxes are separate
measurements, not nominal font sizes. OCR boxes were visually checked against the
full captures. The external gallery includes raw measurements and filenames.

| Role/geometry | 0.11 | 0.12 review base | Restored default |
|---|---:|---:|---:|
| Page title | 30 sp / 56.25 px | 34 sp / about 63.73 px | 30 sp |
| Setting label | 21 sp regular / 39.38 px | 36 sp bold / about 67.48 px | 21 sp regular |
| Row subtitle | 16 sp / 30 px | 30 sp / about 56.23 px | 16 sp |
| Compact status label/subtitle | 19/15 sp | 28/24 sp | 19/15 sp |
| Native status values/toggles and app pager | 18 sp | large shared roles | 18 sp |
| Ordinary minimum row | 76 dp / 143 px rounded | 76 dp, Settings 112 dp / 210 px | 76 dp |
| Compact minimum row | 48 dp / 90 px | 64 dp / 120 px | 48 dp |
| Page horizontal inset | 20 dp / 38 px | 25 dp / 47 px | 20 dp |
| Card inset (horizontal/vertical) | 12/6 dp | 20/20 dp | 12/6 dp |
| Font padding / extra line multiplier | on / 1.0 | off / 1.15 | on / 1.0 |

In `m8c-011/cap2-152336.png`, the Settings title ink box is 52 px high, and the
word Library is 40 px high at x=53. In `m8c-012/cap2-144329.png`, those are 59 px
and 64 px, with Library at x=177. Settings row rules are about 143 px apart in
0.11 and 210 px apart in 0.12 before wrapping adds further height. Removing the
unapproved generic section icons restores the original text alignment as well
as the inset.

The two Settings captures contain the same dominant white/black/subtitle/rule
pixel colours: #FFF, #000, #3B3B3B and #E9E9E9. These sampled colours differ from
some source palette constants, consistently in both device captures; they are
not justification for changing the palette. Source contrast ratios remain
21:1 for black on white and about 7.46:1 for #555 on white. Larger/bolder ink and
lost whitespace changed the apparent contrast and hierarchy.

## Reference coverage and deliberate exceptions

| Screen | 0.11 supplied companion reference | 0.12 supplied companion reference |
|---|---|---|
| Setup checklist | cap2-144719.png | No matching native checklist capture; supplemental base emulator render |
| Home/launcher | cap2-144934.png | cap2-144318.png; this predates the later approved compact launcher |
| Settings | cap2-152336.png | cap2-144329.png |
| Storage | cap2-152338.png | No native storage page; the similarly named morning page is KOReader |
| Updates | No native updates section | No native updates section |
| About | cap2-150730.png | No native About page |
| Sign-in | No native companion form | No native companion form |

The sign-in sheets over reading panels and the morning BookSync settings pages
are KOReader, not native companion evidence. They are excluded. Missing native
references are marked absent, not substituted with KOReader screenshots. The
late `m8c-012/cap2-144549.png` has the older compact inline-button launcher and
is not evidence of the oversized morning launcher treatment.

The approved launcher header in PR #278 (`23569a90`) supersedes the oversized
launcher in the supplied morning evidence. The subsequent LOOK012 maintainer
review consolidates it with the full status page: hero, Other apps / Settings,
setup summary and all status rows, with no separate Companion activity.
See `docs/reviews/nav-launcher-round1/README.md:3` and its approved reference.
About comes directly from `origin/fix/about-bookorbit-r012`, including commits
`e6e9ac57` and `ee7d88c4`; it is not reimplemented here. BookSync licences precede
one outlined BookOrbit credit box, and the opening line is server-neutral.
The 0.12 goal/crash form roles (36/30/37 sp, year 52 sp, heading 48 sp, 96 dp
actions and square form corners) remain explicit rather than becoming defaults
for ordinary settings. Their 25 dp form insets, 34 sp titles and form font metrics stay explicit, as does
the compact launcher's 34 sp title. Their content and layouts stay; reader-side approved
screens and the KOReader kit are outside this fix.

## Verification and reproduction

The external gallery records same-state base/fixed native captures at M8C size,
full-resolution originals, view hierarchies and missing-reference labels.
Disposable APKs export native activities solely for capture and omit FLAG_SECURE
solely on the empty Account form; neither change exists in the shipping sources.
No credential is entered, no sign-in is dispatched and radios are disabled.

The existing tests now verify Android SP conversion on every declared native
screen context, the 21/16 sp regular row hierarchy, original padding and spacing,
small-viewport SP independence, and explicit launcher subtitle weight. Wrapping
is exercised at 360 dp, where the restored smaller labels actually wrap. Header
pinning, scrolling, no overlap and factory-bypass guards remain.

Validation on this worktree:

- Full companion suite: 1,065 tests, zero failures, four existing skips.
- Final focused UI/form suite: 37 tests, zero failures or skips.
- `verifySharedVersion`, `assembleDebug` and `lintDebug` pass.
- Four feature-registry checks pass; `git diff --check` passes.
- Nine base and nine fixed native screens at 1404 × 1872 / 300 dpi, plus an exact
  `v0.11.4-rc.2` source render for the missing Updates reference. Native XML and
  image inspection exclude startup system-error overlays and blank paint frames.

The review-only builder, capture script, PNGs, XML, colour/text-bound measurements
and lossless comparison exports live next to the local gallery. Reproduction
pins the before build to `37c580a1`; it does not follow the subsequently fixed HEAD.

Maintainer review follow-up: the full companion suite passes again (1,065 tests,
zero failures, four existing skips), including the consolidated-page layout and
navigation tests. The reading-gate inventory removes only the two launch paths
that were deleted with the compact setup link and separate Companion page; no
new gate exemptions were added. Credits tests (3), feature checks (4) and emulator
driver safety tests (18) pass. All eight comparison rows were recaptured, with
`companion.png` now showing the same BookSync page scrolled to the full status list.
