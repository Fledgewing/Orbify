// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.app.Activity
import android.text.Spanned
import android.text.style.RelativeSizeSpan
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import java.io.File
import java.lang.reflect.Modifier
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/** Preserve Android SP semantics and the distinct 0.11 body/caption roles on every screen. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w749dp-h998dp-port-xxhdpi")
class CompanionTypeScaleTest {
    @Before fun setup() {
        SettingsStore.useSchema(SettingsSchema.parse(File("../../../shared/settings/schema.json").readText()))
        Prefs(RuntimeEnvironment.getApplication()).mode = OrbitMode.FULL
        SettingsPage.forceLocked = false
    }
    @After fun cleanup() { SettingsPage.forceLocked = null }

    private fun captionPx(a: Activity): Float {
        val dm = a.resources.displayMetrics
        return 15f * dm.scaledDensity
    }

    @Test fun legacyRolesRetainTheirSizesWeightAndFontMetrics() {
        val a = Robolectric.buildActivity(Activity::class.java).get()
        val row = Ui.row(a, "Library and storage", "Limit 5 GB")
        val col = row.findViewWithTag<ViewGroup>(Ui.ROW_TEXT_TAG)
        val label = col.getChildAt(0) as TextView
        val sub = col.getChildAt(1) as TextView
        assertEquals(21f * a.resources.displayMetrics.scaledDensity, label.textSize, 0.01f)
        assertEquals(16f * a.resources.displayMetrics.scaledDensity, sub.textSize, 0.01f)
        assertTrue(!label.typeface.isBold)
        assertTrue(label.includeFontPadding)
        assertEquals(1f, label.lineSpacingMultiplier, 0f)
        assertEquals(76, Ui.ROW_DP)
        assertEquals(48, Ui.INFO_ROW_DP)
        assertEquals(20, CompanionStyle.PAGE_INSET)
    }

    @Test @Config(qualifiers = "w400dp-h800dp-port-xhdpi")
    fun smallViewportDoesNotApplyAnotherTextScale() {
        val a = Robolectric.buildActivity(Activity::class.java).get()
        assertEquals(16f * a.resources.displayMetrics.scaledDensity, Ui.text(a, "Caption", 16f).textSize, 0.01f)
    }

    @Test fun everyDeclaredCompanionScreenHonorsAndroidSp() {
        val manifest = DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .parse(File("src/main/AndroidManifest.xml"))
        val activities = manifest.getElementsByTagName("activity")
        var checked = 0
        val neutral = Robolectric.buildActivity(Activity::class.java).get()
        for (i in 0 until activities.length) {
            val name = activities.item(i).attributes.getNamedItem("android:name").nodeValue
            val type = Class.forName(if (name.startsWith(".")) "net.fledgewing.orbitcompanion$name" else name)
            if (!EinkActivity::class.java.isAssignableFrom(type) || Modifier.isAbstract(type.modifiers)) continue
            // Attach the real Activity context without executing launch/permission/routing actions.
            val a = Robolectric.buildActivity(type.asSubclass(Activity::class.java)).get()
            for (requested in listOf(15f, 16f, 20f, 24f, 28f, CompanionStyle.TITLE, CompanionStyle.LABEL)) {
                val body = Ui.text(a, "Readable companion body", requested)
                assertTrue("${type.simpleName}: $requested sp request changed size",
                    kotlin.math.abs(body.textSize - requested * a.resources.displayMetrics.scaledDensity) < 0.5f)
                assertEquals("${type.simpleName}: an Activity changed the shared role's size",
                    Ui.text(neutral, "Neutral body", requested).textSize, body.textSize, 0.5f)
            }
            assertTrue("${type.simpleName}: numeric/text input fell below the minimum", Ui.input(a).textSize >= captionPx(a) - 0.5f)
            assertTrue("${type.simpleName}: checkbox label fell below the minimum", Ui.checkBox(a, "Readable option").textSize >= captionPx(a) - 0.5f)
            checked++
        }
        assertTrue("exercise the manifest, not an empty or handpicked screen list", checked >= 20)
    }

    @Test fun newScreensCannotBypassTheSharedTextFactories() {
        val dir = File("src/main/java/net/fledgewing/orbitcompanion")
        val directView = Regex("\\b(?:TextView|EditText|CheckBox)\\s*\\(")
        for (file in dir.walkTopDown().filter { it.isFile && it.extension == "kt" && it != File(dir, "Ui.kt") }) {
            assertTrue("${file.name}: construct body text through Ui's factories", !directView.containsMatchIn(file.readText()))
            // SleepCanvas paints a sleep image, not an Android TextView screen.
            if (file != File(dir, "SleepCanvas.kt")) file.readLines().forEach { line ->
                if (Regex("(?:textSize\\s*=|setTextSize\\s*\\()").containsMatchIn(line)) {
                    assertTrue("${file.name}: raw text size bypasses the shared factory", line.contains("CompanionStyle.textSize"))
                }
            }
        }
    }

    private fun verifyTree(a: Activity) {
        var checked = 0
        fun visit(v: View) {
            if (v is HeaderBar) {
                val title = v.getChildAt(0) as TextView
                assertEquals("${a.javaClass.simpleName}: page title does not use the common title role",
                    (if (a is LauncherActivity && Prefs(a).mode != OrbitMode.ADDON) 34f else 30f) * a.resources.displayMetrics.scaledDensity, title.textSize, 0.5f)
            }
            if (v is TextView && (v.text.isNotEmpty() || !v.hint.isNullOrEmpty())) {
                assertTrue("${a.javaClass.simpleName}: '${v.text.toString().ifEmpty { v.hint?.toString().orEmpty() }}' is too small",
                    v.textSize >= 12f * a.resources.displayMetrics.scaledDensity - 0.5f)
                (v.text as? Spanned)?.let { text ->
                    for (span in text.getSpans(0, text.length, RelativeSizeSpan::class.java)) {
                        assertTrue("${a.javaClass.simpleName}: subtitle span is too small",
                            span.sizeChange > 0f && span.sizeChange <= 1f)
                    }
                }
                checked++
            }
            if (v is ViewGroup) (0 until v.childCount).forEach { visit(v.getChildAt(it)) }
        }
        visit(a.findViewById(android.R.id.content))
        assertTrue("the screen must actually draw text", checked > 0)
    }

    @Test fun launcherSubtitlesRetainTheirApprovedSizeAndWeight() {
        val app = RuntimeEnvironment.getApplication()
        val prefs = Prefs(app)
        val previous = prefs.homeApp
        try {
            for (choice in listOf(HomeApp.KOREADER_LIBRARY, app.packageName)) {
                prefs.homeApp = choice
                val launcher = Robolectric.buildActivity(LauncherActivity::class.java).setup()
                verifyTree(launcher.get())
                fun checkSubtitle(v: View) {
                    if(v is TextView && v.text.toString() in listOf("opens on BookSync Home","back to your book")) {
                        assertTrue("launcher destination must be regular",!v.typeface.isBold)
                    }
                    if(v is ViewGroup) (0 until v.childCount).forEach { checkSubtitle(v.getChildAt(it)) }
                }
                checkSubtitle(launcher.get().window.decorView)
                launcher.pause().stop().destroy()
            }
        } finally { prefs.homeApp = previous }
    }

    @Test fun renderedSettingsSectionsControlsAndLockedViewKeepTheirText() {
        val top = Robolectric.buildActivity(SettingsActivity::class.java).setup()
        verifyTree(top.get())
        top.pause().stop().destroy()
        for (section in listOf("reading", "sync", "library", "sleep", "buttons", "kids", "setup", "updates")) {
            val app = RuntimeEnvironment.getApplication()
            val intent = SettingsPage.section(app, section).setClass(app, SettingsSectionActivity::class.java)
            val controller = Robolectric.buildActivity(SettingsSectionActivity::class.java, intent).setup()
            verifyTree(controller.get())
            controller.pause().stop().destroy()
        }
        SettingsPage.forceLocked = true
        val locked = Robolectric.buildActivity(SettingsActivity::class.java).setup()
        verifyTree(locked.get())
        locked.pause().stop().destroy()
    }
}
