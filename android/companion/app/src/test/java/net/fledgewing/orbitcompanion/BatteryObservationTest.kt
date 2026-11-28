// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import android.content.Intent
import android.os.BatteryManager
import android.os.PowerManager
import org.junit.Assert.*
import org.junit.Before
import org.junit.After
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.time.ZoneId
import java.util.TimeZone

@RunWith(RobolectricTestRunner::class)
@Config(sdk=[34])
class BatteryObservationTest {
    private val app get()=RuntimeEnvironment.getApplication()
    private val zone=ZoneId.of("America/Los_Angeles")
    private val start=LocalDate.of(2026,11,28).atTime(9,0).atZone(zone).toInstant().toEpochMilli()
    private val h=3_600_000L
    private lateinit var previousZone: TimeZone
    private val store get()=StatsStore.get(app)
    @Before fun prepare() {
        previousZone=TimeZone.getDefault();TimeZone.setDefault(TimeZone.getTimeZone(zone))
        for(table in listOf("snap","daily","daily_cat","meta")) store.writableDatabase.delete(table,null,null)
    }
    @After fun restore() { TimeZone.setDefault(previousZone) }
    private fun batch(reading:Boolean=true)=Intent().putExtra("open","1").putExtra("content","text").putExtra("reading",if(reading) "1" else "0")
    private fun battery(level:Int,plugged:Boolean=false)=Intent(Intent.ACTION_BATTERY_CHANGED)
        .putExtra(BatteryManager.EXTRA_LEVEL,level).putExtra(BatteryManager.EXTRA_SCALE,100)
        .putExtra(BatteryManager.EXTRA_PLUGGED,if(plugged) BatteryManager.BATTERY_PLUGGED_USB else 0)
    private fun days(snapshot:Map<String,Any?>)=(snapshot["pct_used_per_day"] as List<*>).map { it as Map<*,*> }
    @Test fun foregroundReadingSamplesNinetyMinutesAndDrainWithoutBatteryCallbacks() {
        val base=start-57*h
        val points=listOf(Triple(0,100,false),Triple(12,94,false),Triple(22,89,true),Triple(23,85,true),
            Triple(24,81,false),Triple(36,75,false),Triple(46,70,true),Triple(47,66,true),Triple(48,62,false))
        for((i,p) in points.withIndex()) store.insert(Snap(base+p.first*h,if(i==0) Snap.START else "battery",p.second,false,p.third,
            wmode="jit",content=if(p.third) "text" else null,elapsed=1_000_000+p.first*h))
        var now=start;var level=62
        // The fixture intentionally delivers no battery receiver callbacks. Every existing
        // STATS interval must read current sticky state and trust the book's foreground report.
        shadowOf(app.getSystemService(PowerManager::class.java)).setIsInteractive(false)
        val recorder=StatsRecorder(app,Prefs(app),{now},{1_000_000+now-base},{battery(level)})
        recorder.start()
        try {
            recorder.onStats(batch())
            val before=days(store.batterySnapshot(now,zone)).last()["used_pct"] as Number
            for(step in 1..18) {
                now=start+step*5*60_000L;level=62-step/3
                recorder.onStats(batch())
            }
            val snapshot=store.batterySnapshot(now,zone)
            val today=days(snapshot).last()
            assertEquals(90.0,(today["screen_on_minutes"] as Number).toDouble(),1e-9)
            assertEquals(before.toInt()+6,(today["used_pct"] as Number).toInt())
            assertEquals(56,snapshot["level"])
            assertEquals(4.0,(snapshot["screen_on"] as Map<*,*>)["pct_per_hour"] as Double,0.05)
            assertNotNull("multi-day measured history must leave Learning",snapshot["hours_usual_use"])
            val text=LuaValue.utf8((snapshot["display"] as Map<*,*>)["page_estimate"] as String)
            assertFalse(text.contains("Learning"))
            val rows=store.snapsSince(start)
            assertTrue(rows.drop(1).all { it.screen && it.content=="text" })
            val count=rows.size
            recorder.onStats(batch().putExtra("visibility_only","1"))
            assertEquals(count,store.snapsSince(start).size)
        } finally { recorder.stop() }
    }
    @Test fun pluggedInReadingCountsAsScreenTimeButNotDischargeEvidence() {
        var now=start
        shadowOf(app.getSystemService(PowerManager::class.java)).setIsInteractive(true)
        val recorder=StatsRecorder(app,Prefs(app),{now},{1_000_000+now-start},{battery(90,true)})
        recorder.start()
        try {
            recorder.onStats(batch())
            for(step in 1..18) { now=start+step*5*60_000L;recorder.onStats(batch()) }
            val snapshot=store.batterySnapshot(now,zone)
            assertEquals(90.0,(days(snapshot).last()["screen_on_minutes"] as Number).toDouble(),1e-9)
            assertEquals(0,(days(snapshot).last()["used_pct"] as Number).toInt())
            assertEquals(0.0,((snapshot["usual_use"] as Map<*,*>)["hours_observed"] as Number).toDouble(),1e-9)
            assertNull(snapshot["hours_usual_use"])
            assertNull((snapshot["screen_on"] as Map<*,*>)["pct_per_hour"])
        } finally { recorder.stop() }
    }
    @Test fun screenOffEndsReadingEvenIfPowerManagerTransitionIsLate() {
        var now=start
        shadowOf(app.getSystemService(PowerManager::class.java)).setIsInteractive(true)
        val recorder=StatsRecorder(app,Prefs(app),{now},{1_000_000+now-start},{battery(80)})
        recorder.start()
        try {
            recorder.onStats(batch());now+=h;recorder.record("screen_off")
            val off=store.snapsSince(start).last();assertFalse(off.screen);assertNull(off.content)
            // Correctly sampled off state survives a later battery observation.
            shadowOf(app.getSystemService(PowerManager::class.java)).setIsInteractive(false)
            now+=h;recorder.record("battery")
            val today=days(store.batterySnapshot(now,zone)).last()
            assertEquals(60.0,(today["screen_on_minutes"] as Number).toDouble(),1e-9)
            assertEquals(60.0,store.view(now,zone).days.last().standbyMin,1e-9)
        } finally { recorder.stop() }
    }
}
