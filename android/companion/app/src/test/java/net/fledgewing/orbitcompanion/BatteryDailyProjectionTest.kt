// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import net.fledgewing.orbitcompanion.server.bookorbit.CacheStore
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.nio.file.Files
import java.time.Instant
import java.time.ZoneId

@RunWith(RobolectricTestRunner::class)
@Config(sdk=[34])
class BatteryDailyProjectionTest {
    @Test fun borrowedDatabaseCountsReachThePublishedBatteryWithoutChangingTheBorrowedFile() {
        val dir=Files.createTempDirectory("battery-publication").toFile()
        val now=Instant.parse("2026-11-28T20:00:00Z").epochSecond
        val zone=ZoneId.systemDefault()
        val day=Instant.ofEpochSecond(now).atZone(zone).toLocalDate()
        val start=day.atStartOfDay(zone).toEpochSecond()+60
        try {
            val file=File(dir,"statistics.sqlite3")
            AndroidSql(file).use { db ->
                db.exec("CREATE TABLE page_stat_data(id_book INTEGER,page INTEGER,start_time INTEGER,duration INTEGER)")
                db.exec("CREATE VIEW page_stat AS SELECT * FROM page_stat_data")
                db.exec("INSERT INTO page_stat_data VALUES(1,7,?,60)",start)
                db.exec("INSERT INTO page_stat_data VALUES(1,7,?,60)",start+120)
                db.exec("INSERT INTO page_stat_data VALUES(2,7,?,60)",start+240)
            }
            val original=file.readBytes()
            AndroidSql(file,readOnly=true).use { db -> assertEquals(2L,ReadingStats.dailyPages(db,now,zone)[day.toEpochDay()]) }
            assertEquals(2L,ReadingStats.dailyPages(file,now,zone)?.get(day.toEpochDay()))
            CacheStore(File(dir,"orbit-cache"),{}, { JdbcSql(it) }).use { store ->
                val power=BatteryEstimate.snapshot(emptyMap(),listOf(DayTotals(day.toEpochDay(),usedPct=4,full=9)),null,emptyList(),now*1000,zone)
                val request=String(LuaValue.encode(mapOf("op" to "battery","limit" to 1)),Charsets.ISO_8859_1)
                assertTrue(LibraryReadModel(store,clock={now},log={},battery={power},changedEvent={}).publish(DeviceLibrary.OWNER,listOf(request)))
                val body=store.db().query("SELECT body FROM library_views WHERE request=?",request) { it.bytes(0)!! }.single()
                val display=(LuaValue.parse(body) as Map<*,*>)["display"] as Map<*,*>
                val row=(display["daily"] as List<*>).single() as Map<*,*>
                assertEquals("2",LuaValue.utf8(row["pages"] as String))
                assertEquals("9 full",LuaValue.utf8(row["refreshes"] as String))
                assertTrue(body.size<=16384)
            }
            assertArrayEquals(original,file.readBytes())
        } finally { dir.deleteRecursively() }
    }
}
