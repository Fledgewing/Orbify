package net.fledgewing.orbitcompanion

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.provider.Settings
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w702dp-h936dp-port-xhdpi")
class SetupReturnTest {
    private val app get() = RuntimeEnvironment.getApplication()

    @Before fun prepare() {
        SetupReturn.end(app)
        EinkActivity.forgetPages()
        Prefs(app).mode = OrbitMode.FULL
    }

    private fun texts(v: View): List<String> = when (v) {
        is TextView -> listOf(v.text.toString())
        is ViewGroup -> (0 until v.childCount).flatMap { texts(v.getChildAt(it)) }
        else -> emptyList()
    }

    private fun capture(a: Activity, name: String) {
        val v = a.window.decorView
        v.measure(View.MeasureSpec.makeMeasureSpec(1404, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(1872, View.MeasureSpec.EXACTLY))
        v.layout(0, 0, 1404, 1872)
        val bitmap = Bitmap.createBitmap(1404, 1872, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(bitmap))
        val dir = File("build/screenshots/setup-011").apply { mkdirs() }
        File(dir, "$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    @Test fun eachSettingsReturnStaysOnChecklistIncludingCancellation() {
        val controller = Robolectric.buildActivity(SetupActivity::class.java).setup().visible()
        val a = controller.get()
        val actions = listOf(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Settings.ACTION_HOME_SETTINGS,
            Settings.ACTION_APP_NOTIFICATION_SETTINGS, Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
            "android.app.action.ADD_DEVICE_ADMIN", Settings.ACTION_ACCESSIBILITY_SETTINGS,
            Settings.ACTION_INPUT_METHOD_SETTINGS, Settings.ACTION_VPN_SETTINGS,
        )
        for ((n, action) in actions.withIndex()) {
            val intent = Intent(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            assertTrue(a.tryStart(intent, "test permission page"))
            val started = shadowOf(a).nextStartedActivityForResult
            assertEquals(action, started.intent.action)
            assertEquals(SetupReturn.SETTINGS_REQUEST, started.requestCode)
            assertEquals(0, started.intent.flags and Intent.FLAG_ACTIVITY_NEW_TASK)
            assertTrue(started.intent.flags and Intent.FLAG_ACTIVITY_NO_ANIMATION != 0)
            while (shadowOf(a).nextStartedActivity != null) { /* consume the settings launch */ }
            controller.pause().stop().start().resume().visible()
            shadowOf(a).receiveResult(started.intent, if (n % 2 == 0) Activity.RESULT_OK else Activity.RESULT_CANCELED, null)
            assertTrue(texts(a.window.decorView).contains("Setup"))
            assertTrue(SetupReturn.active(a))
            assertNull("no Home or reader launch on return", shadowOf(a).nextStartedActivity)
            capture(a, "return-${action.substringAfterLast('.').lowercase()}")
        }
        controller.pause().stop().destroy()
    }

    @Test fun batteryPermissionReturnsToSetupInsteadOfDetail() {
        val setup = Robolectric.buildActivity(SetupActivity::class.java).setup()
        setup.pause().stop()
        val battery = Robolectric.buildActivity(SetupBatteryActivity::class.java).setup().visible()
        val a = battery.get()
        assertTrue(a.tryStart(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS), "battery"))
        val started = shadowOf(a).nextStartedActivityForResult
        shadowOf(a).receiveResult(started.intent, Activity.RESULT_CANCELED, null)
        val next = shadowOf(a).nextStartedActivity
        assertEquals(SetupActivity::class.java.name, next.component!!.className)
        assertTrue(next.flags and Intent.FLAG_ACTIVITY_CLEAR_TOP != 0)
        setup.start().resume().visible()
        capture(setup.get(), "return-battery-detail")
    }

    @Test fun homeRecoversSetupBeforeAttentionOrReaderAndExplicitExitReleasesIt() {
        val setup = Robolectric.buildActivity(SetupActivity::class.java).setup()
        setup.pause().stop()
        // The hold lives in preferences, so it also survives a new Home process/activity.
        EinkActivity.forgetPages()
        val home = Robolectric.buildActivity(HomeActivity::class.java).create().get()
        val decide = HomeActivity::class.java.getDeclaredMethod("decide", Boolean::class.javaPrimitiveType)
        decide.isAccessible = true
        for (press in listOf(true, false)) {
            decide.invoke(home, press)
            assertEquals(SetupActivity::class.java.name, shadowOf(home).nextStartedActivity.component!!.className)
            assertNull(shadowOf(home).nextStartedActivity)
        }
        setup.start().resume().visible()
        capture(setup.get(), "return-home-choice")
        setup.get().finish()
        assertFalse(SetupReturn.active(app))
    }

    @Test fun explicitReaderSetupActionReleasesHold() {
        val a = Robolectric.buildActivity(SetupActivity::class.java).setup().get()
        a.startActivity(Intent().setClassName(Koreader.PKG, "${Koreader.PKG}.MainActivity"))
        assertFalse(SetupReturn.active(a))
    }
}
