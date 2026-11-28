// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.view.View
import android.view.ViewGroup
import android.widget.ScrollView
import android.widget.TextView
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w749dp-h998dp-port-300dpi")
class PinLayoutTest {
    private fun views(v: View): List<View> = listOf(v) + if (v is ViewGroup)
        (0 until v.childCount).flatMap { views(v.getChildAt(it)) } else emptyList()

    @Test fun everyModeKeepsKeysAtScreenBottomAcrossPromptsAndHeights() {
        val app = RuntimeEnvironment.getApplication()
        Prefs(app).mode = OrbitMode.FULL
        for (mode in PinActivity.Mode.entries) {
            Pin.clear(app, "test")
            if (mode != PinActivity.Mode.SET) { Pin.set(app, "1111"); Pin.onScreenOff() }
            val intent = PinActivity.intent(app, mode, "com.android.settings")
            val controller = Robolectric.buildActivity(PinActivity::class.java, intent).setup()
            val a = controller.get()
            val content = a.findViewById<ViewGroup>(android.R.id.content)
            fun layout(height: Int): Int {
                content.measure(View.MeasureSpec.makeMeasureSpec(1404, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY))
                content.layout(0, 0, 1404, height)
                val all = views(content)
                assertTrue("keypad must use the fixed viewport", all.none { it is ScrollView })
                val keys = all.filterIsInstance<TextView>().filter { it.text.toString() in listOf("⌫", "0", "OK") }
                val locations = keys.map { key -> IntArray(2).also { key.getLocationInWindow(it) }[1] + key.height }
                assertEquals(3, keys.size)
                assertEquals(1, locations.distinct().size)
                val origin = IntArray(2).also { content.getLocationInWindow(it) }[1]
                val gap = origin + height - locations.first()
                assertTrue("$mode bottom gap $gap at $height", gap in 0..24)
                assertEquals(Ui.dp(a, 96), keys.first().height)
                return gap
            }
            val gap = layout(1872)
            views(content).filterIsInstance<TextView>().single { it.text.toString() == "OK" }.performClick()
            // Empty PIN validation changes the message; the keypad must not move.
            assertEquals(gap, layout(1872))
            assertEquals(gap, layout(1404))
            controller.pause().stop().destroy()
        }
        Pin.clear(app, "test cleanup")
    }
}
