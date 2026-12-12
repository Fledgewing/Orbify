// SPDX-License-Identifier: MIT
package net.fledgewing.orbitcompanion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** KOReader's databases are read through one long-lived connection (BorrowedSql): per-read
 * open/close made this process the first/last WAL connection, and KOReader's statistics plugin,
 * which has no busy handler, failed to start with "database is locked" (parity 2026-12-11). */
class BorrowedSqlTest {
    private class Counting(val file: File) : Sql {
        val inner = JdbcSql(file)
        var closed = false
        override fun exec(sql: String, vararg args: Any?) = inner.exec(sql, *args)
        override fun <T> query(sql: String, vararg args: Any?, row: (Sql.Row) -> T) = inner.query(sql, *args, row = row)
        override fun <T> transaction(block: () -> T) = inner.transaction(block)
        override fun close() { closed = true; inner.close() }
    }

    private fun fixture(): File {
        val dir = Files.createTempDirectory("borrowed").toFile()
        val file = File(dir, "statistics.sqlite3")
        JdbcSql(file).use { it.exec("CREATE TABLE book(id INTEGER PRIMARY KEY, md5 TEXT)"); it.exec("INSERT INTO book(md5) VALUES('a')") }
        return file
    }

    @Test fun handlesShareOneConnectionThatTheirCloseKeepsOpen() {
        val file = fixture()
        val opened = mutableListOf<Counting>()
        val readers = BorrowedReaders({ Counting(it).also(opened::add) }) { "inode-1" }
        repeat(3) { readers.open(file).use { sql -> assertEquals(listOf("a"), sql.query("SELECT md5 FROM book") { it.text(0) }) } }
        assertEquals(1, opened.size)
        assertTrue(!opened.single().closed)
    }

    @Test fun replacedFileReopensAndClosesTheOldConnection() {
        val file = fixture()
        val opened = mutableListOf<Counting>()
        var identity = "inode-1"
        val readers = BorrowedReaders({ Counting(it).also(opened::add) }) { identity }
        readers.open(file).use { it.query("SELECT 1") { r -> r.long(0) } }
        identity = "inode-2"
        readers.open(file).use { it.query("SELECT 1") { r -> r.long(0) } }
        assertEquals(2, opened.size)
        assertTrue(opened[0].closed)
        assertTrue(!opened[1].closed)
    }

    @Test fun missingIdentityKeepsNothing() {
        val file = fixture()
        val opened = mutableListOf<Counting>()
        val readers = BorrowedReaders({ Counting(it).also(opened::add) }) { null }
        repeat(2) { readers.open(file).use { it.query("SELECT 1") { r -> r.long(0) } } }
        assertEquals(2, opened.size)
        assertTrue(opened.all { it.closed })
    }

    @Test fun failedStatementDropsTheConnection() {
        val file = fixture()
        val opened = mutableListOf<Counting>()
        val readers = BorrowedReaders({ Counting(it).also(opened::add) }) { "inode-1" }
        try { readers.open(file).query("SELECT nope FROM missing") { it.long(0) }; fail("expected an error") } catch (_: Exception) {}
        assertTrue(opened.single().closed)
        assertEquals(listOf("a"), readers.open(file).query("SELECT md5 FROM book") { it.text(0) })
        assertEquals(2, opened.size)
    }

    @Test fun koreaderDatabasesAreNeverOpenedPerRead() {
        val marker = Regex("""statistics\.sqlite3|page_stat|FROM vocabulary""")
        val perRead = Regex("""AndroidSql\([^)]*readOnly""")
        val offenders = File("src/main/java").walkTopDown().filter { it.isFile && it.extension == "kt" }
            .filter { val text = it.readText(); marker.containsMatchIn(text) && perRead.containsMatchIn(text) }
            .map { it.name }.toList()
        assertEquals("open KOReader's databases with BorrowedSql.open", emptyList<String>(), offenders)
    }

    /** Device 2026-12-11 (release run 48890102644): ReadingStats.aggregate wrapped its reads in
     * BEGIN IMMEDIATE on the read-only connection, "attempt to write a readonly database" on every
     * read, so local reading stats always showed an error. */
    @Test fun koreaderReadersNeverOpenATransaction() {
        val begin = Regex("""\.transaction\s*[{(]|beginTransaction|BEGIN\s+(IMMEDIATE|EXCLUSIVE)""")
        val offenders = File("src/main/java").walkTopDown().filter { it.isFile && it.extension == "kt" && it.name != "BorrowedSql.kt" }
            .filter { val text = it.readText(); "BorrowedSql.open" in text && begin.containsMatchIn(text) }
            .map { it.name }.toList()
        assertEquals("KOReader's databases are read-only here: no BEGIN IMMEDIATE/EXCLUSIVE or transaction", emptyList<String>(), offenders)
    }

    @Test fun borrowedHandlesRefuseTransactions() {
        val file = fixture()
        val opened = mutableListOf<Counting>()
        val readers = BorrowedReaders({ Counting(it).also(opened::add) }) { "inode-1" }
        val sql = readers.open(file)
        for (begin in listOf("BEGIN IMMEDIATE", "BEGIN EXCLUSIVE", "  begin immediate transaction", "BEGIN", "SAVEPOINT s")) {
            try { sql.exec(begin); fail("$begin was allowed") } catch (_: UnsupportedOperationException) {}
        }
        try { sql.transaction { 1 }; fail("transaction() was allowed") } catch (_: UnsupportedOperationException) {}
        assertTrue("refused before reaching the connection", opened.isEmpty())
        assertEquals(listOf("a"), sql.query("SELECT md5 FROM book") { it.text(0) })
    }

    @Test fun localReadingStatsAggregateOnAReadOnlyBorrowedConnection() {
        val file = fixture()
        val now = 1_796_000_000L
        JdbcSql(file).use { db ->
            db.exec("CREATE TABLE page_stat_data(id_book INTEGER, page INTEGER, start_time INTEGER, duration INTEGER)")
            for (i in 1..300) db.exec("INSERT INTO page_stat_data VALUES(1,?,?,60)", i, now - 86400 + i * 60)
        }
        val zone = java.time.ZoneOffset.UTC
        // Through BorrowedSql's handle over a read-only connection, as ReadingStats.read uses it.
        val readers = BorrowedReaders({ JdbcSql(it, readOnly = true) }) { "inode-1" }
        val v = ReadingStats.aggregate(readers.open(file), now, zone)
        assertEquals("ready", v["state"])
        assertEquals(300L, (v["records"] as Map<*, *>)["recorded_pages"])
    }
}
