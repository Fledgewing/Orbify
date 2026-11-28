// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.time.ZoneOffset
import java.util.Locale

@RunWith(RobolectricTestRunner::class)
@Config(sdk=[34])
class BatteryDateLabelsTest {
    @Test fun batteryAndStatsUseNamedEnglishMonthsEvenWithRootOrOtherDeviceLocale() {
        val previous=Locale.getDefault()
        val zone=ZoneOffset.UTC
        val today=LocalDate.of(2026,11,28)
        val now=today.atTime(12,0).toInstant(zone)
        fun text(value:Any?)=LuaValue.utf8(value as String)
        try {
            // Android's ROOT month names are M01...M12, not English abbreviations.
            for(locale in listOf(Locale.ROOT,Locale.FRANCE)) {
                Locale.setDefault(locale)
                val input=mapOf<String,Any?>("pct_used_per_day" to (0L..3L).map {
                    mapOf("day" to today.minusDays(it).toEpochDay()) },
                    "recent_charges" to listOf(mapOf("start" to now.toEpochMilli(),"hours" to 1.0,"from_pct" to 80,"to_pct" to 90)))
                val battery=BatteryEstimate.display(input,zone,now.toEpochMilli())["display"] as Map<*,*>
                assertEquals(listOf("Wed 25 Nov","Thu 26 Nov","Yesterday","Today"),
                    (battery["daily"] as List<*>).map { text((it as Map<*,*>)["day"]) })
                assertTrue(text((battery["charges"] as List<*>)[0]).startsWith("Sat 12:00"))
                val statsInput=mapOf<String,Any?>("year" to mapOf("start" to "2026-01-01","seconds" to List(365) { 0L }),
                    "records" to mapOf("best_day" to "2026-11-26"))
                val stats=ReadingStats.display(statsInput,now.epochSecond,zone)["display"] as Map<*,*>
                val names=listOf("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec")
                assertEquals(names,(stats["months"] as List<*>).map { text((it as Map<*,*>)["label"]) })
                assertEquals("26 Nov",text(stats["record_day"]))
                val metrics=RetainedMetrics.snapshot(statsInput,now.epochSecond,zone)["metrics"] as Map<*,*>
                val monthly=metrics["monthly-reading"] as Map<*,*>
                assertEquals(names.drop(11)+names.take(11),(monthly["labels"] as List<*>).map { text(it) })
                assertEquals("Dec 2025 – Nov 2026",text(monthly["period"]))
            }
        } finally { Locale.setDefault(previous) }
    }
}
