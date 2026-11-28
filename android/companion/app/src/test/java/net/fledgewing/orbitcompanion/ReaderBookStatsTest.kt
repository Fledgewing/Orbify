// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.time.Instant

class ReaderBookStatsTest {
    private val md5="a".repeat(32)
    private val now=Instant.parse("2026-11-28T12:00:00Z").epochSecond
    private fun fixture(work:(File,Sql)->Unit) {
        val dir=Files.createTempDirectory("reader-book-stats").toFile()
        try { JdbcSql(File(dir,"statistics.sqlite3")).use { db ->
            db.exec("CREATE TABLE book(id INTEGER PRIMARY KEY,md5 TEXT,total_read_time INTEGER,total_read_pages INTEGER)")
            db.exec("CREATE TABLE page_stat_data(id_book INTEGER,page INTEGER,start_time INTEGER,duration INTEGER)")
            db.exec("INSERT INTO book VALUES(1,?,0,0),(2,?,99999,999)",md5,"b".repeat(32))
            work(File(dir,"orbit"),db)
        } } finally { dir.deleteRecursively() }
    }
    @Test fun openChecksumFindsLifetimeStatisticsWithoutAnyCatalogOrSidecar() = fixture { root,db ->
        db.exec("CREATE VIEW page_stat AS SELECT * FROM page_stat_data")
        db.exec("INSERT INTO page_stat_data VALUES(1,1,?,3600),(1,2,?,300),(2,1,?,99999)",now-5*86400,now-86400,now-86400)
        val result=ReaderBookStats.forReader(root,md5,mapOf("items" to emptyList<Any>()),now,::JdbcSql)
        val row=(result["items"] as List<*>).single() as Map<*,*>
        val stats=row["stats"] as Map<*,*>
        assertEquals(3900L,stats["reading_seconds"])
        assertEquals(2L,stats["pages_read"])
        assertEquals("2026-11-23",stats["started_date"])
        assertNotNull(stats["started"])
        assertEquals(3L,db.query("SELECT COUNT(*) FROM page_stat_data") { it.long(0) }.single())
    }
    @Test fun nativeDatabaseWinsOverLibraryWhileMissingIdentityKeepsFallback() = fixture { root,db ->
        db.exec("INSERT INTO page_stat_data VALUES(1,1,?,120)",now-86400)
        val fallback=mapOf<String,Any?>("items" to listOf(mapOf("description" to "Saved library description","stats" to mapOf("reading_seconds" to 0L,"started" to "Wrong"))))
        val result=ReaderBookStats.forReader(root,md5,fallback,now,::JdbcSql)
        val row=(result["items"] as List<*>).single() as Map<*,*>
        assertEquals("Saved library description",row["description"])
        assertEquals(120L,(row["stats"] as Map<*,*>)["reading_seconds"])
        assertNotEquals("Wrong",(row["stats"] as Map<*,*>)["started"])
        assertEquals(fallback,ReaderBookStats.forReader(root,"c".repeat(32),fallback,now,::JdbcSql))
        assertEquals(fallback,ReaderBookStats.forReader(root,"invalid",fallback,now,::JdbcSql))
    }
    @Test fun importedBookTotalsProvideTimeWithoutInventingAFirstReadDate() = fixture { root,db ->
        db.exec("UPDATE book SET total_read_time=7200,total_read_pages=80 WHERE id=1")
        val stats=ReaderBookStats.read(root,mapOf("md5" to md5),now,::JdbcSql)
        assertEquals(7200L,stats["reading_seconds"])
        assertNull(stats["started_date"])
    }
}
