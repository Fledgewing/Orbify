package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files
import java.time.Instant
import java.time.ZoneId

class ReadingStatsTest {
    private val zone = ZoneId.of("UTC")
    private fun at(s: String) = Instant.parse(s).epochSecond
    private fun fixture(block: (Sql) -> Unit) {
        // Initialize in the plain test classloader even when a selected Robolectric test runs first.
        Class.forName("org.sqlite.JDBC")
        val dir = Files.createTempDirectory("reading-fixture").toFile()
        try { JdbcSql(java.io.File(dir,"statistics.db")).use { db ->
            db.exec("CREATE TABLE page_stat_data(id_book INTEGER, page INTEGER, start_time INTEGER, duration INTEGER)")
            block(db)
        } } finally { dir.deleteRecursively() }
    }
    private fun row(db: Sql, time: String, seconds: Long) = db.exec("INSERT INTO page_stat_data VALUES(1,1,?,?)",at(time),seconds)
    @Test fun batteryPagesUseNormalizedViewDistinctBookPagesAndLocalDayBoundaries() = fixture { db ->
        db.exec("CREATE TABLE page_stat(id_book INTEGER,page INTEGER,start_time INTEGER,duration INTEGER)")
        val z=ZoneId.of("America/New_York")
        val now=at("2026-11-02T12:00:00Z")
        fun add(book:Int,page:Int,time:String) = db.exec("INSERT INTO page_stat VALUES(?,?,?,60)",book,page,at(time))
        add(1,1,"2026-11-01T05:30:00Z") // first 01:30 before fall-back
        add(1,1,"2026-11-01T06:30:00Z") // same page, second 01:30
        add(2,1,"2026-11-01T07:00:00Z") // another book counts separately
        add(1,2,"2026-11-02T04:30:00Z") // still Nov 1 locally, a 25-hour day
        add(1,1,"2026-11-02T06:00:00Z")
        add(1,9,"2026-11-02T13:00:00Z") // future, excluded
        add(1,9,"2026-10-01T06:00:00Z") // outside fourteen days
        row(db,"2026-11-01T12:00:00Z",60) // raw-table decoy: use page_stat instead
        val pages=ReadingStats.dailyPages(db,now,z)
        assertEquals(14,pages.size)
        assertEquals(3L,pages[java.time.LocalDate.parse("2026-11-01").toEpochDay()])
        assertEquals(1L,pages[java.time.LocalDate.parse("2026-11-02").toEpochDay()])
        assertEquals(0L,pages[java.time.LocalDate.parse("2026-10-31").toEpochDay()])
        assertNull(ReadingStats.dailyPages(java.io.File("/missing-battery-pages"),now,z))
    }
    @Suppress("UNCHECKED_CAST")
    @Test fun calendarWeekHoursRecordsStreakAndGoalAreSmallMaterializedValues() = fixture { db ->
        row(db,"2026-11-23T17:30:00Z",3600)
        row(db,"2026-11-24T23:30:00Z",3600)
        row(db,"2026-11-25T12:00:00Z",-1)
        val v=ReadingStats.aggregate(db,at("2026-11-25T13:00:00Z"),zone)
        val year=v["year"] as Map<String,Any>
        assertEquals(365,(year["seconds"] as List<*>).size)
        assertEquals(3,year["days_read"])
        val week=v["week"] as Map<String,Any>
        assertEquals(listOf(3600L,1800L,1800L,0L,0L,0L,0L),week["seconds"])
        assertEquals(1800L,(v["hours"] as List<Long>)[0])
        assertEquals(50,v["after_18_percent"])
        assertEquals(0,v["peak_hour"])
        val records=v["records"] as Map<String,Any?>
        assertEquals(2L,records["recorded_pages"])
        assertEquals(0L,(records["today_pages"] as Number).toLong()) // midnight time spills, the visit starts yesterday
        assertEquals(3600L,records["longest_session_seconds"])
        assertEquals(3,records["streak"])
        assertNull(records["books_this_year"])
        assertTrue(LuaValue.encode(v).size < LibraryReadModel.MAX_BYTES)
    }
    @Test fun fourteenDaysReadHaveFourteenNonzeroYearCells() = fixture { db ->
        val now=at("2026-11-28T13:00:00Z")
        for (day in 0L..13L) db.exec("INSERT INTO page_stat_data VALUES(1,1,?,?)",now-day*86400-3600,if(day==0L) 3600 else 1)
        val year=ReadingStats.aggregate(db,now,zone)["year"] as Map<*,*>
        assertEquals(14,year["days_read"])
        val cells=year["intensity"] as List<*>
        assertEquals(365,cells.size)
        assertEquals(14,cells.count { (it as Number).toInt()>0 })
    }
    @Test fun emptyMissingInvalidAndLeapYearStayExplicit() = fixture { db ->
        val now=at("2024-03-01T00:00:00Z")
        assertEquals("empty",ReadingStats.aggregate(db,now,zone)["state"])
        row(db,"2024-02-29T12:00:00Z",60)
        row(db,"2025-01-01T00:00:00Z",60)
        val v=ReadingStats.aggregate(db,now,zone)
        assertEquals("ready",v["state"])
        assertEquals("not-saved",ReadingStats.read(java.io.File("/missing-reading-fixture"),now)["state"])
    }
    @Suppress("UNCHECKED_CAST")
    @Test fun chunkBoundarySessionMergingAndDstAreDeterministic() = fixture { db ->
        val base=at("2026-11-01T05:00:00Z")
        for (i in 0..300) db.exec("INSERT INTO page_stat_data VALUES(1,?, ?,60)",i,base+i*60)
        val v=ReadingStats.aggregate(db,base+301*60,ZoneId.of("America/New_York"))
        assertEquals(301*60L,(v["records"] as Map<String,Any>)["longest_session_seconds"])
        assertEquals(301L,((v["records"] as Map<String,Any>)["today_pages"] as Number).toLong())
        val h=v["hours"] as List<Long>
        assertEquals(7200L,h[1]) // both occurrences of 01:00 on the fall-back day
        assertEquals(301*60L,h.sum())
        assertTrue(LuaValue.encode(v).size <= 16384)
    }
}
