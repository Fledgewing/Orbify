# NAV Round 1: compact companion launcher

The double-Home page follows the approved Android launcher reference: an Open
KOReader hero with a regular-weight destination, Other apps / Companion tiles,
and a two-line Network / Last sleep sync card. A needed setup prompt is one
compact row. Ordinary double Home adds no explanation banner.

The Companion tile opens the existing detailed status content in CompanionActivity,
including Wi-Fi control, recovery, battery and updates, with Settings in its header.
Settings retains its PIN/read-only behavior. The app-icon task root and Add-on page
keep their existing lifecycle behavior. This implements the maintainer's Round 1
ruling superseding the earlier consolidation in companion-settings §5.9.

Launcher dimensions, type roles and drawn icons live in CompanionStyle. All text
uses the shared Ui factories and minimum; the hero uses separate title and subtitle
views so the destination cannot inherit bold from its parent.

![Approved reference and native M8C launcher](launcher-pair.webp)

![Alternate back-to-book destination](launcher-smart-pair.webp)

The reference is the unchanged approved image retained in #273. The gallery removes
its device bezel and scales the display crop proportionally to M8C width. Native
captures are unmodified 1404×1872 at 300 dpi, Android 14 ARM64, using the fake server
interface and synthetic library. No physical device or external BookOrbit was used.

Validation: 21 targeted JVM tests (HomeLandingTest, SettingsPagesTest and
CompanionTypeScaleTest), lintDebug, four feature-registry checks and six native
checks in checks.json. The native test injects actual double Home from a book;
checks compact content and setup height; taps Companion → Settings → Back, Other
apps and the KOReader hero; and verifies both Home destination subtitles.
The launcher subtitle's regular weight is also a regression assertion.

Reproduce with tools/e2e/android/launcher_round1.py after fixture setup, then
launcher_gallery.py. Full local screenshots and logcat accompany the local gallery;
only the compact page's UI tree, native checks and paired images are committed.

Remaining differences: Android's shared system sans, path rasterization and OS
status/navigation chrome differ from the raster mockup. The old BookOrbit name is
now BookSync Home. Network/setup values reflect the emulator, and 09:12 / 4 s is a
synthetic last-sleep display record. Native clock formatting follows the system's
12/24-hour preference. The compact setup row is present because setup needs attention.
